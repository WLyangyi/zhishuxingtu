# -*- coding: utf-8 -*-
"""把本地 PDF 导入知识库（复用线上 PDF 抽取链路，含混排 OCR 与表格文字层）。

用途：补齐评测语料的 PDF 覆盖——扫描件走 DeepSeek OCR，文字层含表格的走 PyMuPDF。

运行（backend 目录，先停后端；应用退出会用内存索引覆盖 FAISS 文件）：
    python scripts/import_pdf_corpus.py --dry-run
    python scripts/import_pdf_corpus.py --apply --user-id <uid>
"""
import argparse
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import settings  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models.folder import Folder  # noqa: E402
from app.models.note import Note  # noqa: E402
from app.services.pdf_service import PDFParseError, get_pdf_service  # noqa: E402

DEFAULT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "eval_pdfs")


def ensure_folder(db, user_id: str, name: str) -> Folder:
    folder = db.query(Folder).filter(Folder.name == name, Folder.user_id == user_id).first()
    if folder:
        return folder
    folder = Folder(name=name, user_id=user_id)
    db.add(folder)
    db.commit()
    db.refresh(folder)
    return folder


def build_content(text: str, filename: str) -> str:
    stamp = datetime.now().strftime("%Y-%m-%d")
    return f"{text.strip()}\n\n[PDF来源: {filename}]\n[导入日期: {stamp}]"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=DEFAULT_DIR)
    ap.add_argument("--folder", default="评测语料")
    ap.add_argument("--user-id", default="", help="归属用户；为空则取库里第一个用户")
    ap.add_argument("--apply", action="store_true", help="真正写入，否则只抽取并报告")
    args = ap.parse_args()

    from app.models.user import User

    db = SessionLocal()
    try:
        if args.user_id:
            user = db.query(User).filter(User.id == args.user_id).first()
        else:
            user = db.query(User).first()
        if not user:
            raise SystemExit("数据库里没有用户")
        print(f"归属用户: {user.username} ({user.id})")

        files = sorted(f for f in os.listdir(args.dir) if f.lower().endswith(".pdf"))
        if not files:
            raise SystemExit(f"目录下没有 PDF: {args.dir}")

        service = get_pdf_service()
        rows = []
        for name in files:
            path = os.path.join(args.dir, name)
            title = os.path.splitext(name)[0]
            if db.query(Note).filter(Note.title == title, Note.user_id == user.id).first():
                print(f"SKIP  {name}  已存在同名笔记")
                continue
            try:
                result = service.extract_document(path)
            except PDFParseError as exc:
                print(f"FAIL  {name}  {exc}")
                continue
            text = result.text.strip()
            if len(text) < 200:
                print(f"FAIL  {name}  正文过短({len(text)})")
                continue
            rows.append({"title": title, "text": text, "source": result.source, "pages": result.page_count})
            print(f"OK    {name}  pages={result.page_count} source={result.source} 字数={len(text)}")

        if not args.apply or not rows:
            print("\nDRY-RUN 结束，未写入。" if not args.apply else "\n没有可写入的新文件。")
            return

        from app.services.embedding_service import embedding_service
        from app.services.vector_store_adapter import get_vector_store_adapter

        if not embedding_service.available:
            raise SystemExit("embedding 服务不可用，拒绝写入（会留下检索不到的笔记）")

        folder = ensure_folder(db, user.id, args.folder)
        store = get_vector_store_adapter()
        total_chunks = 0
        for row in rows:
            note = Note(
                title=row["title"],
                content=build_content(row["text"], f"{row['title']}.pdf"),
                folder_id=folder.id,
                user_id=user.id,
            )
            db.add(note)
            db.commit()
            db.refresh(note)

            chunks, vectors = embedding_service.embed_chunks(note.id, note.title, note.content)
            if chunks and len(vectors) > 0:
                store.add_note_chunks(note.id, chunks, vectors)
                total_chunks += len(chunks)
            print(f"  写入 {note.title[:32]:32s} chunks={len(chunks)}")

        store.save()
        print(f"向量已保存，新增 {total_chunks} chunk")

        try:
            from app.services.bm25_service import get_bm25_service

            print("BM25 重建:", get_bm25_service().rebuild_index(db))
        except Exception as exc:  # noqa: BLE001
            print(f"BM25 重建失败（重启后端会重建）: {str(exc)[:80]}")

        print(f"\n完成: {len(rows)} 篇，目录「{args.folder}」。下一步重启后端。")
    finally:
        db.close()


if __name__ == "__main__":
    main()
