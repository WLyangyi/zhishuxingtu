# -*- coding: utf-8 -*-
"""CI 检查：题库锚点必须真的出现在金标原文里（对照全文，不是前 6000 字）。

为什么单独做一个检查：生成候选时 `load_notes` 只喂了前 6000 字给模型，锚点逐字
校验也只比对了这 6000 字；实测有一条题的锚点（"源消息 ID"）在两篇原文里都不存在，
却通过了生成阶段的校验。锚点不存在 → 答案永远判不过 → 把"题坏了"记成"模型不行"。

用法（backend 目录）：
    python scripts/check_eval_anchors.py
    python scripts/check_eval_anchors.py --set eval/eval_set_v2.json
退出码：0=全部锚点可定位；1=存在无法定位的锚点
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DEFAULT_SET = "eval/eval_set_v2.json"


def normalize(text: str) -> str:
    return re.sub(r"[\s,_]", "", text or "").lower()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default=DEFAULT_SET)
    ap.add_argument("--allow-missing", action="store_true", help="只报告不失败")
    args = ap.parse_args()

    from app.db.session import SessionLocal
    from app.models.note import Note

    with open(args.set, encoding="utf-8") as fh:
        items = json.load(fh)
    if isinstance(items, dict):
        items = items.get("items", [])

    db = SessionLocal()
    try:
        docs = {
            title: normalize(content)
            for title, content in db.query(Note.title, Note.content).filter(Note.user_id.isnot(None))
        }
    finally:
        db.close()

    bad = []
    checked = 0
    for item in items:
        anchors = [m for m in item.get("must_contain") or [] if m]
        if not anchors:
            continue
        source = "".join(docs.get(ref["title"], "") for ref in item.get("relevant_docs") or [])
        if not source:
            bad.append((item["id"], "金标文档在库里找不到", []))
            continue
        missing = [m for m in anchors if normalize(m) not in source]
        checked += 1
        if missing:
            bad.append((item["id"], f"{len(missing)}/{len(anchors)} 锚点不在原文", missing))

    print(f"题库: {args.set}  检查 {checked} 题")
    for qid, why, missing in bad:
        print(f"  [坏锚点] {qid}: {why}")
        if missing:
            print(f"            {missing[:4]}")
    if bad and not args.allow_missing:
        print("处理：删掉这些锚点、换用原文实体，或整题重出——别当模型失败看")
        return 1
    print("锚点全部可定位")
    return 0


if __name__ == "__main__":
    sys.exit(main())
