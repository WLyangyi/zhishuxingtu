# -*- coding: utf-8 -*-
"""CI 检查：题库里的金标引用必须能在当前库里解析到。

为什么必须脚本化：金标笔记被删、改标题都会让标注静默失效，指标"看起来正常但是错的"。
本项目已踩过两次（q050 依赖坏数据笔记、Test PDF 被当成金标）。

用法（backend 目录）：
    python scripts/check_eval_corpus.py                      # 检查 EVAL_SET_PATH
    python scripts/check_eval_corpus.py --set eval/eval_set_v2.json
退出码：0=全部可解析；1=有解析不到或重复归属
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="", help="题库路径；为空则用 settings.EVAL_SET_PATH")
    ap.add_argument("--allow-missing", action="store_true", help="只报告不失败（灰度期用）")
    args = ap.parse_args()

    from app.core.config import settings
    from app.db.session import SessionLocal
    from app.services.eval_doc_refs import build_note_index, resolve_items

    path = args.set or settings.EVAL_SET_PATH
    if not os.path.exists(path):
        print(f"[失败] 找不到题库: {path}")
        return 1

    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, dict):
        data = data.get("items", [])

    db = SessionLocal()
    try:
        resolved, problems = resolve_items(data, build_note_index(db))
    finally:
        db.close()

    print(f"题库: {path}")
    print(f"题数: {len(resolved)}，解析失败: {len(problems)}")
    for item in problems:
        print(f"  [缺失] {item['id']}: {item.get('missing')}")

    legacy = [r["id"] for r in resolved if r.get("_legacy_doc_ids")]
    if legacy:
        print(f"[警告] {len(legacy)} 道题仍用 uuid 标注（换机器会失效）: {', '.join(legacy[:5])}")

    if problems and not args.allow_missing:
        print("处理：修标题/补 url，或先跑 scripts/migrate_eval_doc_refs.py 干跑定位")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
