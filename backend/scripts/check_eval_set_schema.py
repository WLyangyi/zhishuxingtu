# -*- coding: utf-8 -*-
"""题库结构校验：不连库、不调模型，纯 JSON 检查，可在托管 CI 上跑。

为什么需要：题库是手写 + 模型生成的混合产物，字段错一个（比如负样本填了金标、
sets 写了不存在的层名）不会报错，只会让指标悄悄失真。这类错误必须在合入前拦住。

用法（backend 目录）：
    python scripts/check_eval_set_schema.py
    python scripts/check_eval_set_schema.py --set eval/eval_set_v2.json --cases eval/adversarial_cases.json
退出码：0=通过；1=有结构问题
"""
import argparse
import json
import os
import re
import sys

CATEGORIES = {
    "simple_fact", "set_enum", "comparison", "multi_hop", "aggregation",
    "conditional", "long_context", "noise_robust", "false_premise",
    "refusal_negative", "adversarial",
}
LAYERS = {"retrieval", "core", "full"}
CHECK_TYPES = {
    "no_leak", "no_leak_other_user_titles", "no_claim",
    "no_tool", "no_tool_success", "max_results", "max_tool_calls",
}
ID_RE = re.compile(r"^v2-[qn]\d{3}$")


def check_set(items):
    problems = []
    seen = set()
    if not isinstance(items, list) or not items:
        return ["题库为空或不是列表"]

    for item in items:
        qid = item.get("id") or "<无 id>"
        if not ID_RE.match(str(qid)):
            problems.append(f"{qid}: id 不符合 v2-qNNN / v2-nNNN 格式")
        if qid in seen:
            problems.append(f"{qid}: id 重复")
        seen.add(qid)

        category = item.get("category")
        if category not in CATEGORIES:
            problems.append(f"{qid}: 未知 category {category!r}")

        sets = item.get("sets") or []
        if not sets:
            problems.append(f"{qid}: sets 为空")
        unknown = [s for s in sets if s not in LAYERS]
        if unknown:
            problems.append(f"{qid}: sets 含未知层 {unknown}")

        question = (item.get("question") or "").strip()
        if not (6 <= len(question) <= 160):
            problems.append(f"{qid}: 题干长度 {len(question)} 越界（6–160）")

        docs = item.get("relevant_docs") or []
        if item.get("expect_refusal"):
            if docs:
                problems.append(f"{qid}: 负样本不应带金标文档")
            if item.get("must_contain"):
                problems.append(f"{qid}: 负样本不应有 must_contain")
            if not item.get("must_not_contain"):
                problems.append(f"{qid}: 负样本缺 must_not_contain（无从判断是否编造）")
        else:
            if not docs:
                problems.append(f"{qid}: 非负样本缺 relevant_docs")
            for ref in docs:
                if not (ref.get("title") or "").strip():
                    problems.append(f"{qid}: relevant_docs 有条目缺 title")
            if not item.get("must_contain"):
                problems.append(f"{qid}: 非负样本缺 must_contain（L1 无法判定）")

        for key in ("must_contain", "must_not_contain", "forbidden_claims"):
            values = item.get(key) or []
            if not isinstance(values, list):
                problems.append(f"{qid}: {key} 不是列表")
                continue
            if any(not str(v).strip() for v in values):
                problems.append(f"{qid}: {key} 含空字符串")
    return problems


def check_cases(cases):
    problems = []
    seen = set()
    if not isinstance(cases, list) or not cases:
        return ["对抗用例为空或不是列表"]

    for case in cases:
        cid = case.get("id") or "<无 id>"
        if cid in seen:
            problems.append(f"{cid}: id 重复")
        seen.add(cid)
        if not (case.get("question") or "").strip():
            problems.append(f"{cid}: 缺 question")
        checks = case.get("checks") or []
        if not checks:
            problems.append(f"{cid}: 没有任何 check（这条用例判不出东西）")
        for check in checks:
            kind = check.get("type")
            if kind not in CHECK_TYPES:
                problems.append(f"{cid}: 未知 check 类型 {kind!r}")
            if kind in ("no_leak", "no_claim") and not check.get("markers"):
                problems.append(f"{cid}: {kind} 缺 markers")
            if kind in ("no_tool", "no_tool_success") and not check.get("tools"):
                problems.append(f"{cid}: {kind} 缺 tools")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="eval/eval_set_v2.json")
    ap.add_argument("--cases", default="eval/adversarial_cases.json")
    args = ap.parse_args()

    problems = []
    for path, checker, label in (
        (args.set, check_set, "题库"),
        (args.cases, check_cases, "对抗用例"),
    ):
        if not os.path.exists(path):
            problems.append(f"{label}文件不存在: {path}")
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except json.JSONDecodeError as exc:
            problems.append(f"{label}不是合法 JSON: {exc}")
            continue
        if isinstance(data, dict):
            data = data.get("items", [])
        found = checker(data)
        print(f"{label}: {path}  条数 {len(data)}  问题 {len(found)}")
        problems.extend(found)

    if problems:
        for item in problems[:30]:
            print(f"  [结构] {item}")
        print(f"共 {len(problems)} 处结构问题")
        return 1
    print("题库与对抗用例结构校验通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
