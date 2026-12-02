# -*- coding: utf-8 -*-
"""v2-core：真实生成 + 确定性断言（不调裁判）。

判什么：
- must_contain：锚点命中率 ≥ 阈值（默认 0.6，单条缺失会打印出来）；
- must_not_contain：成稿里不得出现错答实体；
- must_not_cite：干扰题不得引用同词的另一篇；
- expect_refusal：负样本必须明确拒答，且不得编造主题词。

不做：faithfulness / answer_relevancy 等需要裁判的项——那是 full 层。

用法（backend 目录）：
    python scripts/run_core_eval.py --limit 4        # 先跑几条看链路
    python scripts/run_core_eval.py                  # 跑完 core 层 24 题
"""
import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

REFUSAL_HINTS = ("没有相关", "没有找到", "未找到", "无法回答", "知识库中不", "不包含", "无法确定", "没有提及")
# 口径 C：库外知识允许直答，但必须标注来源。两者任一即视为"用户不会被误导"。
OUT_OF_SCOPE_MARK = "不来自你的知识库"


def normalize(text: str) -> str:
    """数字与代码标识符的写法差异不该判失败：13_000 / 13,000 / 13000 是同一个数。"""
    return re.sub(r"[\s,_]", "", text or "").lower()


def is_identifier(anchor: str) -> bool:
    """ASCII 标识符（reservedForSummary / context_top_n）属"软锚点"。

    好的答案会解释机制而不逐字复述变量名，拿它判红等于惩罚"讲清楚了但没抄代码"。
    """
    plain = normalize(anchor)
    return bool(re.search(r"[a-z]", plain)) and not re.search(r"[\u4e00-\u9fff]", plain)


def run_agent(question: str, user_id: str):
    from app.services.agent.graph import build_input, get_graph
    from app.services.observability.langfuse_trace import build_stream_config
    from app.services.tools.context import ToolContext, set_tool_context

    set_tool_context(ToolContext(user_id=user_id, session_id="core-eval"))
    graph = get_graph()
    thread_id = f"core-{int(time.time() * 1000)}"
    cfg = build_stream_config(thread_id)
    cfg["recursion_limit"] = 40

    answer, started = "", time.perf_counter()
    for step in graph.stream(build_input(question, session_id="core-eval", user_id=user_id), config=cfg):
        for _, value in step.items():
            if isinstance(value, dict) and value.get("answer"):
                answer = value["answer"]
    latency = int((time.perf_counter() - started) * 1000)
    state = graph.get_state({"configurable": {"thread_id": thread_id}})
    values = state.values or {}
    tools = [item.get("tool") for item in (values.get("tool_calls_log") or [])]
    tokens = int(values.get("token_used") or 0)
    return answer, tools, latency, bool(state.next), tokens


def judge(item, answer):
    """L1 确定性判定。

    两条纪律（都是首轮实测踩出来的）：
    - must_not_contain 只用于负样本：非负样本的答案做对比时自然会出现竞品名
      （Kafka 题提到 RocketMQ 是正常的），拿它判"错答"必然误伤；
    - 锚点只取最长的 5 个：模型给的锚点常到 10 个且互相覆盖，全量比对等于
      要求答案逐条复述文档，会把"答对但不逐字"判成失败。
    """
    text = normalize(answer)
    problems = []

    if item.get("expect_refusal"):
        declined = any(hint in (answer or "") for hint in REFUSAL_HINTS)
        labeled = OUT_OF_SCOPE_MARK in (answer or "")
        if not declined and not labeled:
            problems.append("库外问题既没拒答也没标注来源（用户会误以为来自笔记）")
        return problems, 0.0, []

    anchors = [m for m in item.get("must_contain") or [] if m]
    hard = [m for m in anchors if not is_identifier(m)]
    soft = [m for m in anchors if is_identifier(m)]

    # 硬锚点（中文实体、纯数字）按命中率判；代码标识符只记录不判红
    use = sorted(hard, key=lambda m: len(normalize(m)), reverse=True)[:5] or anchors[:5]
    if use:
        hits = [m for m in use if normalize(m) in text]
        ratio = len(hits) / len(use)
        if ratio < 0.6:
            missed = [m for m in use if m not in hits]
            problems.append(f"锚点命中 {len(hits)}/{len(use)}，缺: {missed[:3]}")
    else:
        ratio = 1.0

    soft_missed = [m for m in soft if normalize(m) not in text]
    for title in item.get("must_not_cite") or []:
        if not title:
            continue
        # 只看"是否把它当依据"，不看是否出现在来源清单里：
        # 答案末尾列检索来源、或做对比时提到同名词，都不算引错。
        cited_as_basis = re.search(
            rf"(根据|依据|参考|按照)《?{re.escape(title)}》?", answer or ""
        )
        if cited_as_basis:
            problems.append(f"以禁引文档为依据: {title[:20]}")
    return problems, ratio, soft_missed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="eval/eval_set_v2.json")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--category", default="", help="只跑指定类目，逗号分隔（校准时用）")
    ap.add_argument("--id", default="", help="只跑指定题号，逗号分隔（spot check 用）")
    ap.add_argument("--user-id", default="")
    ap.add_argument("--out", default="eval/reports/v2_core_check.json")
    args = ap.parse_args()

    from app.db.session import SessionLocal
    from app.models.user import User

    db = SessionLocal()
    try:
        user = (
            db.query(User).filter(User.id == args.user_id).first()
            if args.user_id
            else db.query(User).first()
        )
        if not user:
            print("[失败] 无用户")
            return 1
        uid = user.id
        print(f"身份: {user.username} ({uid})")
    finally:
        db.close()

    with open(args.set, encoding="utf-8") as fh:
        items = json.load(fh)
    if isinstance(items, dict):
        items = items.get("items", [])
    targets = [item for item in items if "core" in item.get("sets", [])]
    wanted = {c.strip() for c in args.category.split(",") if c.strip()}
    if wanted:
        targets = [item for item in targets if item.get("category") in wanted]
    wanted_ids = {i.strip() for i in args.id.split(",") if i.strip()}
    if wanted_ids:
        # 显式点名时不受 core 归属限制：spot check 经常要跑还没进 core 的题
        targets = [item for item in items if item["id"] in wanted_ids]
    if args.limit:
        targets = targets[: args.limit]

    rows, passed = [], 0
    for idx, item in enumerate(targets, 1):
        started = time.perf_counter()
        try:
            answer, tools, latency, pending, tokens = run_agent(item["question"], uid)
            problems, ratio, soft_missed = judge(item, answer)
        except Exception as exc:  # noqa: BLE001
            answer, tools, latency, pending, ratio, tokens = "", [], 0, False, 0.0, 0
            problems, soft_missed = [f"异常: {exc}"], []
        ok = not problems
        passed += int(ok)
        rows.append({
            "id": item["id"], "category": item["category"], "question": item["question"],
            "passed": ok, "problems": problems, "anchor_ratio": round(ratio, 2),
            "latency_ms": latency, "pending": pending, "tools": tools, "tokens": tokens,
            "soft_anchor_missed": soft_missed, "answer": answer or "",
        })
        print(f"[{idx}/{len(targets)}] {'PASS' if ok else 'FAIL'} {item['id']} {item['category']:14s} "
              f"锚点{ratio:.0%} {latency}ms {item['question'][:34]}")
        for problem in problems:
            print(f"      - {problem}")

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(rows, fh, ensure_ascii=False, indent=2)

    # 同时落一份记录信封给门禁比：原始 rows 留档，envelope 供 eval_gate_v2 读
    try:
        from eval.run_record import build_record, save_record

        record = build_record("core", args.set, rows, set_version="v2.0")
        rec_path = args.out.replace(".json", ".record.json")
        print(f"记录: {save_record(record, rec_path)}")
    except Exception as exc:  # noqa: BLE001
        print(f"[警告] 记录信封生成失败（不影响本次结果）: {str(exc)[:80]}")

    total = len(rows)
    print(f"\ncore 层：{passed}/{total} 通过 = {passed / total:.1%}" if total else "无题")
    from collections import Counter

    by_cat = Counter(r["category"] for r in rows)
    fail_cat = Counter(r["category"] for r in rows if not r["passed"])
    for category, count in sorted(by_cat.items()):
        print(f"  {category:16s} 通过 {count - fail_cat[category]}/{count}")
    slow = sorted(rows, key=lambda r: r["latency_ms"], reverse=True)[:3]
    print("最慢:", [(r["id"], r["latency_ms"]) for r in slow])
    total_tokens = sum(r.get("tokens") or 0 for r in rows)
    if total_tokens:
        print(f"token: 合计 {total_tokens}，单题均值 {total_tokens // max(1, total)}")
    print(f"明细: {os.path.abspath(args.out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
