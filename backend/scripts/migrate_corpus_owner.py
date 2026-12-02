# -*- coding: utf-8 -*-
"""把评测语料归属从 testuser 迁到主用户，统一评测与 App 的检索身份。

背景：import_corpus 的 resolve_user_id 取"第一篇笔记的 user_id"，当时落在 testuser；
run_eval 取 User.first() → user。工具隔离上线后，user 身份看不到 testuser 名下的 36 篇语料。

只改 notes.user_id 与 folders.user_id，不动向量（向量键是 note_id，与归属无关）。
用法（backend 目录，先停后端）：
    python scripts/migrate_corpus_owner.py            # 干跑
    python scripts/migrate_corpus_owner.py --apply
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402

FROM_OWNER = "5127472f-b211-4f38-bb01-0a638625b5ec"  # testuser
TO_OWNER = "38dbbd5e-6f47-47fa-9a45-fd5743acf890"    # user（主用户 / 评测身份）
FOLDER_NAMES = ("评测语料",)


def counts(db):
    rows = db.execute(text("select user_id, count(*) from notes group by user_id")).fetchall()
    return {uid: n for uid, n in rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        print("迁移前归属:", counts(db))
        origin = db.execute(
            text("select count(*) from notes where user_id=:u"), {"u": FROM_OWNER}
        ).scalar()
        print(f"待迁笔记: {origin} 篇（来自 {FROM_OWNER}）")

        folders = db.execute(
            text("select id, name from folders where user_id=:u"),
            {"u": FROM_OWNER},
        ).fetchall()
        target_folders = [(fid, name) for fid, name in folders if name in FOLDER_NAMES]
        print(f"待迁目录: {target_folders}")
        untouched = [f for f in folders if f[1] not in FOLDER_NAMES]
        if untouched:
            print(f"保留不动（空目录/杂物）: {untouched}")

        if not args.apply:
            print("dry-run：未做修改")
            return

        moved = db.execute(
            text("update notes set user_id=:to where user_id=:frm"),
            {"to": TO_OWNER, "frm": FROM_OWNER},
        ).rowcount
        folder_moved = 0
        for fid, _name in target_folders:
            folder_moved += db.execute(
                text("update folders set user_id=:to where id=:i"),
                {"to": TO_OWNER, "i": fid},
            ).rowcount
        db.commit()
        print(f"已迁移笔记 {moved} 篇、目录 {folder_moved} 个")
        print("迁移后归属:", counts(db))
        remain = db.execute(
            text("select count(*) from notes where user_id=:u"), {"u": FROM_OWNER}
        ).scalar()
        print(f"原账号剩余笔记: {remain}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
