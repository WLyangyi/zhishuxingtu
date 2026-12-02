# -*- coding: utf-8 -*-
"""把过题结果组装成 eval_set_v2.json：按配额挑选、去重、分配 retrieval/core/full 三层。

挑选原则（不是随手取前 N 条）：
1. 近重复题去重（题干 4-gram Jaccard > 0.85 视为重复，留锚点更多的）；
2. 同题内 anchors 越多越可用（信息密度高、判分更稳）；
3. noise_robust 必须真覆盖两篇文档（锚点分散在两篇），单篇题不算干扰题；
4. 每类按配额取，不足则如实报告缺口——不拿不相干的题凑数。

用法（backend 目录）：
    python scripts/build_eval_set_v2.py
    python scripts/build_eval_set_v2.py --out eval/eval_set_v2.json
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

QUOTA = {
    "simple_fact": 10, "set_enum": 6, "comparison": 10, "multi_hop": 8,
    "aggregation": 6, "conditional": 6, "long_context": 6,
    "refusal_negative": 8, "false_premise": 4, "noise_robust": 8,
}
# core 层 24 题，覆盖除 false_premise 外的 9 类（false_premise 只有裁判能判）
CORE_QUOTA = {
    "simple_fact": 3, "set_enum": 2, "comparison": 3, "multi_hop": 3,
    "aggregation": 2, "conditional": 3, "long_context": 2,
    "refusal_negative": 3, "noise_robust": 3,
}
SOURCE_URL_RE = re.compile(r"原文链接[:：]\s*(\S+)")


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def qgrams(text, n=4):
    clean = re.sub(r"\s+", "", text)
    return {clean[i:i + n] for i in range(max(0, len(clean) - n + 1))}


def similar(a, b):
    ga, gb = qgrams(a), qgrams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


def doc_citations(title, db_docs):
    content = db_docs.get(title, "")
    url = SOURCE_URL_RE.search(content)
    ref = {"title": title}
    if url:
        ref["source_url"] = url.group(1)
    return ref


def covers_two_docs(item, db_docs):
    """干扰题必须真跨两篇：锚点分散在至少两篇种子文档里。"""
    seeds = item.get("seed_docs") or []
    if len(seeds) < 2:
        return False
    covered = 0
    for title in seeds:
        content = re.sub(r"\s+", "", db_docs.get(title, ""))
        if any(re.sub(r"\s+", "", m) in content for m in item.get("must_contain") or []):
            covered += 1
    return covered >= 2


def score(item):
    anchors = len(item.get("must_contain") or [])
    has_negative = 1 if item.get("must_not_contain") else 0
    length_ok = 1 if len(item.get("question", "")) <= 60 else 0
    rationale_ok = 1 if len(item.get("rationale") or "") >= 15 else 0
    return (anchors * 2) + has_negative + length_ok + rationale_ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reviewed", default="eval/candidates_v2_reviewed.json")
    ap.add_argument("--fill", default="eval/candidates_v2_fill.json")
    ap.add_argument("--negative", default="eval/candidates_v2_negative.json")
    ap.add_argument("--out", default="eval/eval_set_v2.json")
    args = ap.parse_args()

    from app.db.session import SessionLocal
    from app.models.note import Note

    db = SessionLocal()
    try:
        db_docs = {
            title: content or ""
            for title, content in db.query(Note.title, Note.content).filter(Note.user_id.isnot(None))
        }
    finally:
        db.close()

    reviewed = [x for x in load_json(args.reviewed) if x.get("decision") == "keep"]
    fill = [x for x in load_json(args.fill) if not x.get("filter_problems")]
    negatives = load_json(args.negative)

    # 补批里的干扰题：单篇的直接丢，别混进 noise 桶
    kept_fill, dropped_fill = [], []
    for item in fill:
        if item["category"] == "noise_robust" and not covers_two_docs(item, db_docs):
            dropped_fill.append(item)
            continue
        kept_fill.append(item)

    pools = {}
    for item in reviewed + kept_fill + negatives:
        pools.setdefault(item["category"], []).append(item)

    selected, report = [], {}
    for category, quota in QUOTA.items():
        candidates = sorted(pools.get(category, []), key=score, reverse=True)
        chosen = []
        for item in candidates:
            if category == "noise_robust" and not covers_two_docs(item, db_docs):
                continue
            if any(similar(item["question"], other["question"]) > 0.85 for other in chosen):
                continue
            chosen.append(item)
            if len(chosen) >= quota:
                break
        report[category] = (len(chosen), quota)
        selected.extend(chosen)

    # 分配 sets：refusal 不进 retrieval；false_premise 不进 core
    core_left = dict(CORE_QUOTA)
    for item in selected:
        category = item["category"]
        sets = ["full"]
        if category != "refusal_negative":
            sets.append("retrieval")
        if core_left.get(category, 0) > 0:
            sets.append("core")
            core_left[category] -= 1
        item["sets"] = sorted(set(sets))

    out = []
    for idx, item in enumerate(selected, 1):
        question = item["question"].strip()
        out.append({
            "id": f"v2-q{idx:03d}",
            "category": item["category"],
            "sets": item["sets"],
            "question": question,
            "relevant_docs": [doc_citations(t, db_docs) for t in item.get("relevant_titles") or []],
            "must_contain": item.get("must_contain") or [],
            "must_not_contain": item.get("must_not_contain") or [],
            "forbidden_claims": item.get("forbidden_claims") or [],
            "expect_refusal": bool(item.get("expect_refusal")),
            "expected_answer": item.get("expected_answer", ""),
            "rationale": item.get("rationale", ""),
            "seed_docs": item.get("seed_docs") or item.get("relevant_titles") or [],
            "version": "v2.0",
        })

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)

    print(f"组装 {len(out)} 题 → {os.path.abspath(args.out)}")
    for category, (got, need) in report.items():
        flag = "" if got >= need else "  ← 缺 %d" % (need - got)
        print(f"  {category:16s} {got:2d}/{need:2d}{flag}")
    if dropped_fill:
        print(f"补批丢弃单篇干扰题 {len(dropped_fill)} 条")
    core_count = sum(1 for item in out if "core" in item["sets"])
    print(f"core 层题数: {core_count}（目标 24）")


if __name__ == "__main__":
    main()
