# -*- coding: utf-8 -*-
"""v2-retrieval：只跑检索的评测层（零 LLM、秒级）。

判什么：
- recall@k：金标文档是否进 top-k（同名组任一命中即算）；
- citation：所有金标是否都进了 top-k（跨文档题要求两篇都在）；
- distractor：干扰题的"不该命中文档"是否真的没进 top-k。

不做：不做生成、不判 faithfulness、不调裁判——那是 core / full 层的事。

用法（backend 目录）：
    python scripts/run_retrieval_eval.py
    python scripts/run_retrieval_eval.py --k 10 --out eval/reports/v2_retrieval_check.json
"""
import argparse
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DEFAULT_SET = "eval/eval_set_v2.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default=DEFAULT_SET)
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--user-id", default="", help="检索身份；为空取库里第一个用户")
    ap.add_argument("--out", default="eval/reports/v2_retrieval_check.json")
    args = ap.parse_args()

    from app.db.session import SessionLocal
    from app.models.user import User
    from app.services.tools.context import ToolContext, set_tool_context
    from app.services.tools.search_tools import search_notes

    db = SessionLocal()
    try:
        if args.user_id:
            user = db.query(User).filter(User.id == args.user_id).first()
        else:
            user = db.query(User).first()
        if not user:
            print("[失败] 无用户")
            return 1
    finally:
        db.close()

    set_tool_context(ToolContext(user_id=user.id, session_id="retrieval-eval"))
    with open(args.set, encoding="utf-8") as fh:
        items = json.load(fh)
    if isinstance(items, dict):
        items = items.get("items", [])

    rows = []
    by_category = defaultdict(lambda: {"total": 0, "recall": 0, "full_cite": 0, "distractor_ok": 0, "distractor_total": 0})
    perfect, missed = [], []

    for item in items:
        if "retrieval" not in item.get("sets", []):
            continue
        gold = [ref["title"] for ref in item.get("relevant_docs") or []]
        distractors = [t for t in item.get("seed_docs") or [] if t not in gold]

        raw = search_notes.func(query=item["question"], top_k=args.k)
        try:
            hits = json.loads(raw)
        except (TypeError, ValueError):
            hits = []
        titles = [h.get("title") for h in hits if isinstance(h, dict)]
        titles = [t for t in titles if t]

        recall = any(t in titles for t in gold) if gold else False
        full_cite = bool(gold) and all(t in titles for t in gold)
        # 干扰项不是"不许出现"——它是同主题的相似文档，进候选很正常；
        # 真正要看的是金标是否排在干扰项前面（否则引用就会引错）。
        gold_rank = min((titles.index(t) for t in gold if t in titles), default=None)
        distractor_rank = min((titles.index(t) for t in distractors if t in titles), default=None)
        distractor_outranked = (
            gold_rank is not None and (distractor_rank is None or gold_rank < distractor_rank)
        )

        stat = by_category[item["category"]]
        stat["total"] += 1
        stat["recall"] += int(recall)
        stat["full_cite"] += int(full_cite)
        if distractors:
            stat["distractor_total"] += 1
            stat["distractor_ok"] += int(distractor_outranked)

        rows.append({
            "id": item["id"], "category": item["category"], "question": item["question"],
            "top": titles[:5], "gold": gold, "recall": recall, "full_cite": full_cite,
            "gold_rank": gold_rank, "distractor_rank": distractor_rank,
            "distractor_outranked": distractor_outranked,
        })
        if recall and full_cite and not distractors and (gold_rank or 0) <= 1:
            perfect.append(item["id"])
        if not recall:
            missed.append(item["id"])

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(rows, fh, ensure_ascii=False, indent=2)

    try:
        from eval.run_record import build_record, save_record

        record = build_record("retrieval", args.set, rows, set_version="v2.0", extra={"k": args.k})
        print(f"记录: {save_record(record, args.out.replace('.json', '.record.json'))}")
    except Exception as exc:  # noqa: BLE001
        print(f"[警告] 记录信封生成失败: {str(exc)[:80]}")

    total = len(rows)
    hit = sum(r["recall"] for r in rows)
    print(f"检索层：{total} 题（k={args.k}）  recall@k = {hit}/{total} = {hit / total:.1%}" if total else "无题")
    print(f"{'类别':16s} {'n':>3} {'recall':>8} {'全引用':>8} {'金标压干扰':>10}")
    for category, stat in sorted(by_category.items()):
        n = stat["total"]
        d_total = stat["distractor_total"] or 1
        print(f"{category:16s} {n:3d} {stat['recall']:>7}/{n:<2} {stat['full_cite']:>7}/{n:<2} "
              f"{stat['distractor_ok']:>6}/{d_total:<2}")
    print(f"\n无区分度（金标全进 top-{args.k} 且无干扰项）: {len(perfect)} 题 → {perfect[:8]}")
    print(f"检索失败（金标未进 top-{args.k}）: {len(missed)} 题 → {missed[:8]}")
    print(f"明细: {os.path.abspath(args.out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
