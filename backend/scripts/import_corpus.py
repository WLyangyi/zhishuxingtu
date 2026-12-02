# -*- coding: utf-8 -*-
"""按清单导入公开技术文章到知识库（补足评测语料规模）。

背景：主集 50 题只落在 9 篇笔记上、全库仅 35 个 chunk，recall@k 无区分度。
本脚本按 eval/corpus_sources.json 抓取公开技术文档，走与线上「创建笔记」一致的
链路写入：notes 表 + 分块向量 + BM25。不做任何非幂等副作用，重复执行会跳过已导入的 URL。

运行（backend 目录，先停后端；应用退出时会用内存索引覆盖 FAISS 文件）：
    ./.venv/Scripts/python.exe scripts/import_corpus.py --dry-run
    ./.venv/Scripts/python.exe scripts/import_corpus.py --apply
    ./.venv/Scripts/python.exe scripts/import_corpus.py --apply --limit 5

幂等：笔记正文末尾写「原文链接: <url>」，已存在同链接的笔记即跳过。
"""
import argparse
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 先 import config，避免 embedding_service 的 user-site sys.path hack 拽到坏 pydantic。
from app.core.config import settings  # noqa: E402

MANIFEST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "eval", "corpus_sources.json")
DEFAULT_FOLDER = "评测语料"


def load_manifest(path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return data.get("items", [])


def derive_title(text, fallback):
    """取正文第一行当标题：trafilatura 的 title 常退化成站点名。"""
    for line in text.splitlines():
        line = line.strip().lstrip("#").strip()
        if len(line) >= 4:
            return line[:120]
    return fallback[:120]


def build_content(text, url, fetched_at):
    footer = (
        "\n\n---\n"
        f"> 原文链接: {url}\n"
        f"> 抓取时间: {fetched_at}\n"
    )
    return text.rstrip() + footer


def ensure_folder(db, user_id, name):
    from app.models.folder import Folder

    folder = db.query(Folder).filter(Folder.name == name).first()
    if folder:
        return folder, False
    folder = Folder(name=name, user_id=user_id)
    db.add(folder)
    db.commit()
    db.refresh(folder)
    return folder, True


def resolve_user_id(db, user_id: str = ""):
    """确定语料归属用户。

    显式传 user_id 时优先用；否则沿用库里已有笔记的归属；再否则取第一个用户。
    历史上这里取"第一篇笔记的 user_id"，在多人/多账号库里会把语料写进一个非主账号，
    而评测按 User.first() 取身份——两边不一致时，检索隔离后会直接查不到语料。
    """
    from app.models.note import Note
    from app.models.user import User

    if user_id:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise SystemExit(f"指定的 user_id 不存在: {user_id}")
        return user.id
    row = db.query(Note).filter(Note.user_id.isnot(None)).first()
    if row:
        return row.user_id
    user = db.query(User).first()
    if not user:
        raise SystemExit("数据库里没有用户，先初始化账号")
    return user.id


def already_imported(db, url):
    from app.models.note import Note

    return db.query(Note).filter(Note.content.like(f"%{url}%")).first() is not None


def reindex_folder(args):
    """把目标目录下所有笔记重新分块向量化并重建 BM25。

    用于导入中途被打断、向量索引与 notes 表不一致的场景：notes 已落库但没写进 FAISS，
    这些笔记会静默变成检索不到的孤儿（BM25 也查不到，因为只有向量侧缺）。
    """
    from app.db.session import SessionLocal
    from app.models.folder import Folder
    from app.models.note import Note
    from app.services.embedding_service import embedding_service
    from app.services.vector_store_adapter import get_vector_store_adapter

    db = SessionLocal()
    folder = db.query(Folder).filter(Folder.name == args.folder).first()
    if not folder:
        raise SystemExit(f"目录不存在: {args.folder}")
    notes = db.query(Note).filter(Note.folder_id == folder.id).all()
    print(f"目录「{folder.name}」共 {len(notes)} 篇，开始重建向量")

    if not embedding_service.available:
        raise SystemExit("embedding 服务不可用")

    vector_store = get_vector_store_adapter()
    total = 0
    for note in notes:
        if not note.content:
            continue
        try:
            chunks, vectors = embedding_service.embed_chunks(note.id, note.title, note.content)
            if chunks and len(vectors) > 0:
                vector_store.add_note_chunks(note.id, chunks, vectors)
                total += len(chunks)
                print(f"  {len(chunks):3d} chunks  {note.title[:40]}")
        except Exception as exc:  # noqa: BLE001
            print(f"  失败 {note.title[:30]}: {str(exc)[:60]}")

    vector_store.save()
    print(f"向量已保存，共 {total} 个 chunk")

    try:
        from app.services.bm25_service import get_bm25_service

        stats = get_bm25_service().rebuild_index(db)
        print(f"BM25 重建: {stats}")
    except Exception as exc:  # noqa: BLE001
        print(f"BM25 重建失败（重启后端会重建）: {str(exc)[:80]}")


def reindex_all(args):
    """按当前分块规则重建全库向量与 BM25。

    分块逻辑修复（小节合并 + 重叠降比例）之后必须全库重建，否则新旧笔记的块粒度不一致，
    检索会把 800 字块和 50 字碎片混在一起算相似度。
    """
    from app.db.session import SessionLocal
    from app.models.note import Note
    from app.services.embedding_service import embedding_service
    from app.services.vector_store_adapter import get_vector_store_adapter

    db = SessionLocal()
    notes = db.query(Note).all()
    print(f"全库 {len(notes)} 篇，开始重建向量")

    if not embedding_service.available:
        raise SystemExit("embedding 服务不可用")

    vector_store = get_vector_store_adapter()
    total, failed = 0, 0
    for note in notes:
        if not note.content:
            continue
        try:
            chunks, vectors = embedding_service.embed_chunks(note.id, note.title, note.content)
            if chunks and len(vectors) > 0:
                vector_store.add_note_chunks(note.id, chunks, vectors)
                total += len(chunks)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  失败 {note.title[:30]}: {str(exc)[:60]}")

    # 已从库里删掉、但向量还留在索引里的笔记，会让检索命中不存在的 id。
    known = {n.id for n in notes}
    orphans = vector_store.note_ids_in_index() - known
    for oid in orphans:
        removed = vector_store.remove_note_chunks(oid)
        print(f"  清理孤儿向量 {oid[:8]}… {removed} 块")

    vector_store.save()
    print(f"向量已保存：{total} 个 chunk（失败 {failed} 篇）")

    try:
        from app.services.bm25_service import get_bm25_service

        stats = get_bm25_service().rebuild_index(db)
        print(f"BM25 重建: {stats}")
    except Exception as exc:  # noqa: BLE001
        print(f"BM25 重建失败（重启后端会重建）: {str(exc)[:80]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=MANIFEST)
    ap.add_argument("--folder", default=DEFAULT_FOLDER)
    ap.add_argument("--user-id", default="", help="语料归属用户 id（默认沿用已有笔记的归属，易在多账号库踩坑）")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 条（0=全部）")
    ap.add_argument("--min-chars", type=int, default=800, help="正文低于该长度视为抓取失败")
    ap.add_argument("--apply", action="store_true", help="真正写入；否则只抓取并报告")
    ap.add_argument("--skip-index", action="store_true", help="只写 notes 表，不做向量与 BM25")
    ap.add_argument("--reindex-folder", action="store_true",
                    help="不抓取，只把目标目录下所有笔记重新分块向量化并重建 BM25（中断后的兜底）")
    ap.add_argument("--reindex-all", action="store_true",
                    help="不抓取，把库里全部笔记按当前分块规则重建向量与 BM25")
    args = ap.parse_args()

    if args.reindex_all:
        reindex_all(args)
        return
    if args.reindex_folder:
        reindex_folder(args)
        return

    items = load_manifest(args.manifest)
    if args.limit:
        items = items[: args.limit]
    print(f"清单条目: {len(items)}  ({args.manifest})")
    print(f"模式: {'APPLY 写入' if args.apply else 'DRY-RUN 只抓取'}")

    from app.db.session import SessionLocal
    from app.services.crawler_service import get_crawler_service

    crawler = get_crawler_service()
    db = SessionLocal()
    fetched_at = datetime.now().strftime("%Y-%m-%d")

    ok, skipped, failed = [], [], []
    folder = None
    if args.apply:
        user_id = resolve_user_id(db, args.user_id)
        folder, created = ensure_folder(db, user_id, args.folder)
        print(f"归属用户: {user_id}")
        print(f"目标目录: {folder.name} ({folder.id}){' [新建]' if created else ''}")

    rows = []
    for idx, item in enumerate(items, 1):
        url = item["url"]
        if args.apply and already_imported(db, url):
            skipped.append((url, "已导入"))
            print(f"[{idx:02d}/{len(items)}] SKIP  已存在  {url}")
            continue
        try:
            text, _raw_title, _src = crawler.extract_content(url)
        except Exception as exc:  # noqa: BLE001
            failed.append((url, str(exc)[:60]))
            print(f"[{idx:02d}/{len(items)}] FAIL  抓取失败 {url} :: {str(exc)[:40]}")
            continue
        if len(text) < args.min_chars:
            failed.append((url, f"正文过短 {len(text)}"))
            print(f"[{idx:02d}/{len(items)}] FAIL  正文过短({len(text)}) {url}")
            continue

        title = item.get("title") or derive_title(text, item.get("label") or url)
        rows.append({"url": url, "title": title, "text": text, "topic": item.get("topic", "")})
        print(f"[{idx:02d}/{len(items)}] OK    {len(text):6d} 字  {title[:36]}")

    print(f"\n抓取结果: 成功 {len(rows)} / 跳过 {len(skipped)} / 失败 {len(failed)}")
    if failed:
        for url, why in failed:
            print(f"  失败: {why}  {url}")
    if not args.apply or not rows:
        print("\nDRY-RUN 结束，未写入数据库。" if not args.apply else "\n没有可写入的新文章。")
        return

    # 写入 notes + 向量
    from app.models.note import Note
    from app.services.embedding_service import embedding_service
    from app.services.vector_store_adapter import get_vector_store_adapter

    vector_store = get_vector_store_adapter() if not args.skip_index else None
    if not args.skip_index and not embedding_service.available:
        raise SystemExit("embedding 服务不可用，拒绝写入（会留下检索不到的笔记）")

    total_chunks = 0
    written = []
    for row in rows:
        content = build_content(row["text"], row["url"], fetched_at)
        note = Note(title=row["title"], content=content, folder_id=folder.id, user_id=user_id)
        db.add(note)
        db.commit()
        db.refresh(note)
        written.append(note)

        nchunks = 0
        if not args.skip_index:
            try:
                chunks, vectors = embedding_service.embed_chunks(note.id, note.title, note.content)
                if chunks and len(vectors) > 0:
                    vector_store.add_note_chunks(note.id, chunks, vectors)
                    nchunks = len(chunks)
                    total_chunks += nchunks
            except Exception as exc:  # noqa: BLE001
                print(f"  向量化失败 {note.title[:24]}: {str(exc)[:60]}")
        print(f"  写入 {note.title[:34]:34s} chunks={nchunks}")

    if not args.skip_index:
        vector_store.save()
        print(f"向量索引已保存，新增 {total_chunks} 个 chunk")

        try:
            from app.services.bm25_service import get_bm25_service

            bm25 = get_bm25_service()
            stats = bm25.rebuild_index(db)
            print(f"BM25 重建: {stats}")
        except Exception as exc:  # noqa: BLE001
            print(f"BM25 重建失败（重启后端会重建）: {str(exc)[:80]}")

    print(f"\n完成: 新增 {len(written)} 篇，目录「{args.folder}」")
    print("下一步：重启后端，让进程加载新索引。")


if __name__ == "__main__":
    main()
