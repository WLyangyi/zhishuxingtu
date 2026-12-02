# -*- coding: utf-8 -*-
"""
M2-4 评估脚本:旧基线(baseline RAG) vs 新 agent(ReAct) 跑 eval set,输出对比报告。

指标:
  recall@k       baseline 为单次检索 top-k 覆盖率;agent 为多步检索累计去重证据池覆盖率
  faithfulness   独立裁判(默认 GLM-5.3-Flash),答案声明是否 grounded 于检索证据
  answer_relevancy 独立裁判(默认 GLM-5.3-Flash),答案是否回应问题
  context_recall 独立裁判(新增),检索证据能否支撑标准答案的每个事实点(RAGAS 口径)
  answer_coverage 独立裁判(新增),最终答案覆盖了标准答案多少要点

用法:
    .venv\\Scripts\\python.exe eval/run_eval.py [--limit N] [--skip-judge] [--agent-version agent-v1]
"""
import argparse
import json
import math
import os
import sys
import time
from collections import Counter
from datetime import datetime
from statistics import mean
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 本机 torch 导入会长时间卡死(transformers → torch 原生 DLL 加载),而本项目链路不需要
# transformers(embedding 走 DashScope 远程 API)。langchain_core 在 import 时会尝试
# `from transformers import GPT2TokenizerFast`(仅 token 计数兜底),这里把它标记为不可用,
# 让它走 except ImportError 分支,避免 eval 卡死在 import 阶段。
sys.modules.setdefault("transformers", None)

# 本机 Windows 的 WMI 查询会卡死(platform 模块的 _wmi_query),而 faiss(判断 CPU 指令集)、
# pkg_resources/jieba(import 时取 platform.system())都会在 import 阶段触发它,导致 eval 启动卡住。
# 项目只跑 x86_64,直接给固定值绕过 WMI 探测。
import platform as _platform  # noqa: E402

_platform.win32_ver = lambda *a, **k: ("", "", "", "")
_platform.machine = lambda: os.environ.get("PROCESSOR_ARCHITECTURE") or "AMD64"

from app.core.config import settings  # noqa: E402  P11: 先缓存健康 pydantic
from app.services import init_hybrid_search, init_vector_store  # noqa: E402
from app.services.llm.judge_status import summarize_judge_status  # noqa: E402

TOP_K = 5  # 与 /api/search/ai 一致


def record_judge(side: Dict[str, Any], metric: str, result: Dict[str, Any]) -> None:
    """记录裁判分数与失败原因。

    裁判失败时 score 为 None 且带 error；只存 score 会让"裁判挂了"和"没有该项"
    在库里长得一模一样，所以错误摘要一并收进 side["judge_errors"]。
    """
    side[metric] = result.get("score")
    err = result.get("error")
    if err:
        side.setdefault("judge_errors", {})[metric] = err


def recall_at_k(
    retrieved_ids: List[str],
    relevant_ids: List[str],
    k: int,
    groups: Optional[List[List[str]]] = None,
) -> Optional[float]:
    """相关文档在前 k 检索结果中的覆盖率。无相关文档(edge_case)返回 None。

    实现见 app/services/eval_recall.py：同名笔记按组等价，命中任一即算覆盖。
    """
    from app.services.eval_recall import recall_at_k as _impl

    return _impl(retrieved_ids, relevant_ids, k, groups)


def agent_recall(
    retrieved_ids: List[str],
    relevant_ids: List[str],
    groups: Optional[List[List[str]]] = None,
) -> Optional[float]:
    """Agent 多步检索按累计去重证据池算召回；TOP_K 只约束单次 search_notes。"""
    from app.services.eval_recall import agent_recall as _impl

    return _impl(retrieved_ids, relevant_ids, groups)


# Phase 3 口径:通过判定阈值与失败归因(先按阈值近似,后续可用人工标注校准)
PASS_FAITHFULNESS = 0.7
PASS_RELEVANCY = 0.7
PASS_RECALL = 0.6
PASS_CONTEXT_RECALL = 0.6
PASS_ANSWER_COVERAGE = 0.6
# 成本估算口径:粗估值,只用于报告趋势对比,不作结算依据。
# 单价统一读配置(AGENT_COST_PER_1K_TOKENS_CNY),避免 eval 与运行时各维护一份价格。
COST_PER_1K_TOKENS_CNY = float(settings.AGENT_COST_PER_1K_TOKENS_CNY)


def classify_failure(
    agent_row: Dict[str, Any], rel_ids: List[str], judged: bool = True
) -> tuple:
    """返回 (pass, failure_type, first_error_step)。

    检查顺序按链路上游到下游,first_error_step 取最早出问题的环节:
    routing(意图路由错) -> retrieval_miss(相关文档没召回) -> context_miss(召回的证据撑不起标准答案)
    -> judge_error(裁判没给分) -> generation_hallucination(答案不 grounded)
    -> answer_incomplete(没回应问题) -> answer_coverage(答漏了标准答案里的要点)
    """
    intent, expected = agent_row.get("intent"), agent_row.get("expected_intent")
    if expected and intent != expected:
        return False, "routing", "router"

    recall = agent_row.get("recall")
    if rel_ids and recall is not None and recall < PASS_RECALL:
        return False, "retrieval_miss", "retrieval"

    ctx_recall = agent_row.get("context_recall")
    if rel_ids and ctx_recall is not None and ctx_recall < PASS_CONTEXT_RECALL:
        return False, "context_miss", "retrieval"

    if not judged:
        return True, "", ""

    faith, relev = agent_row.get("faithfulness"), agent_row.get("relevancy")
    if faith is None or relev is None:
        return False, "judge_error", "judge"
    if faith < PASS_FAITHFULNESS:
        return False, "generation_hallucination", "generation"
    if relev < PASS_RELEVANCY:
        return False, "answer_incomplete", "answer"

    coverage = agent_row.get("answer_coverage")
    if coverage is not None and coverage < PASS_ANSWER_COVERAGE:
        return False, "answer_coverage", "answer"

    return True, "", ""


def run_baseline(question: str, db):
    """旧基线: 与 /api/search/ai 同链路(hybrid_search_notes + rag_chain.invoke_with_custom_context)。
    M7.2 起附带延迟测量(ms),供报告聚合 mean/P95。"""
    from app.api.routes.search import hybrid_search_notes
    from app.services.rag_chain import get_rag_chain

    started = time.perf_counter()
    notes = hybrid_search_notes(question, db, k=TOP_K, use_reranker=True)
    retrieved_ids = [n.id for n, _ in notes]
    result = get_rag_chain().invoke_with_custom_context(question, notes)
    latency_ms = int((time.perf_counter() - started) * 1000)
    sources = [
        {"id": n.id, "title": n.title, "content": (n.content or "")[:2000]}
        for n, _ in notes
    ]
    return retrieved_ids, result["answer"] or "", sources, latency_ms


def run_agent(question: str, user_id: str):
    """新链路: graph.stream, 收集 final answer + 检索到的 documents + 意图 + 工具调用数 + 延迟(ms)。"""
    from app.services.agent.graph import build_input, get_graph
    from app.services.observability.langfuse_trace import build_stream_config
    from app.services.tools.context import ToolContext, set_tool_context

    set_tool_context(ToolContext(user_id=user_id, session_id="eval-sess"))
    graph = get_graph()
    thread_id = f"eval-{int(time.time() * 1000)}"
    input_data = build_input(question, session_id="eval-sess", user_id=user_id)

    final_answer = ""
    documents: List[dict] = []
    tool_calls = 0
    seen: Dict[str, int] = {}
    started = time.perf_counter()
    cfg = build_stream_config(thread_id)
    cfg["recursion_limit"] = 40
    for step in graph.stream(input_data, config=cfg):
        for _, v in step.items():
            if v.get("answer"):
                final_answer = v["answer"]
            tool_calls = max(tool_calls, len(v.get("tool_calls_log") or []))
            for d in v.get("documents") or []:
                did = d.get("id") or d.get("url")
                if not did:
                    continue
                if did in seen:
                    # 同 URL 的 Fetch 正文比先到摘要更完整，合并而不是丢弃。
                    if d.get("full_content"):
                        documents[seen[did]].update(d)
                    continue
                seen[did] = len(documents)
                documents.append(d)
    latency_ms = int((time.perf_counter() - started) * 1000)

    config = {"configurable": {"thread_id": thread_id}}
    state_values = graph.get_state(config).values or {}
    intent = state_values.get("intent") or "knowledge"
    token_used = state_values.get("token_used") or 0
    retrieved_ids = [d["id"] for d in documents if d.get("id")]
    return retrieved_ids, final_answer or "", documents, intent, tool_calls, latency_ms, token_used


def get_full_sources(note_ids: List[str], db) -> List[dict]:
    """按笔记 id 从 DB 取完整内容(≤2000字)。agent 侧 faithfulness 裁判用完整内容而非 snippet,
    避免因工具返回 snippet 过短导致"证据不足"误判(实测 snippet→0.0, 完整→1.0)。"""
    from app.models.note import Note
    if not note_ids:
        return []
    notes = db.query(Note).filter(Note.id.in_(note_ids)).all()
    return [{"id": n.id, "title": n.title, "content": (n.content or "")[:2000]} for n in notes]


def agent_full_sources(a_ids: List[str], a_sources: List[dict], db) -> List[dict]:
    """faithfulness/coverage 证据:笔记按 id 查 DB 全文;联网文档(无 DB 行)用 full_content/snippet
    映射成裁判认识的 {title,content}(_format_sources 只读 content/text,直接传 url 文档会证据为空)。"""
    full = get_full_sources(a_ids, db) if a_ids else []
    web_sources = sorted(
        (d for d in a_sources if d.get("url") and not d.get("id")),
        key=lambda d: not bool(d.get("full_content")),
    )
    fetched = [
        {
            "title": d.get("title") or d.get("url"),
            "content": (d.get("full_content") or d.get("snippet") or "")[:6000],
        }
        for d in web_sources if d.get("full_content")
    ]
    summaries = [
        {
            "title": d.get("title") or d.get("url"),
            "content": (d.get("snippet") or "")[:6000],
        }
        for d in web_sources if not d.get("full_content")
    ]
    return [*fetched, *full, *summaries] or a_sources


def aggregate(results: List[dict]) -> Dict[str, Any]:
    def avg_metric(key: str) -> Optional[float]:
        vals = [r[key] for r in results if r.get(key) is not None]
        return round(mean(vals), 3) if vals else None

    total = {
        "count": len(results),
        "recall": avg_metric("recall"),
        "faithfulness": avg_metric("faithfulness"),
        "relevancy": avg_metric("relevancy"),
        "context_recall": avg_metric("context_recall"),
        "answer_coverage": avg_metric("answer_coverage"),
    }
    by_cat: Dict[str, Dict[str, Any]] = {}
    for item in results:
        cat = item["category"]
        bucket = by_cat.setdefault(
            cat,
            {"count": 0, "recall": [], "faithfulness": [], "relevancy": [],
             "context_recall": [], "answer_coverage": []},
        )
        bucket["count"] += 1
        for key in ("recall", "faithfulness", "relevancy", "context_recall", "answer_coverage"):
            if item.get(key) is not None:
                bucket[key].append(item[key])
    return {"total": total, "by_category": by_cat}


def write_report(report_path: str, version: str, results: List[dict], agg_b: dict, agg_a: dict, judge_desc: str) -> None:
    os.makedirs(os.path.dirname(report_path), exist_ok=True)
    lines = [
        f"# Agentic RAG 对比报告({version})",
        "",
        f"生成时间:{datetime.now().strftime('%Y-%m-%d %H:%M')}  评测条数:{len(results)}",
        f"裁判口径:{judge_desc}",
    ]
    status_lines = []
    for side, name in (("baseline", "旧基线"), ("agent", "新 agent")):
        dist = Counter(
            summarize_judge_status(r[side], judge_desc, r[side].get("judge_errors"))[0]
            for r in results
        )
        if set(dist) - {"ok"}:
            detail = " / ".join(f"{k} {v}" for k, v in sorted(dist.items()))
            status_lines.append(f"裁判状态({name}):{detail}")
    lines += status_lines + [
        "",
        "## 总体指标",
        "",
        "| 指标 | 旧基线 baseline | 新 agent |",
        "|---|---|---|",
    ]

    def fmt(x):
        return "—" if x is None else f"{x:.3f}"

    for label, key in (
        ("recall@k", "recall"),
        ("faithfulness", "faithfulness"),
        ("answer_relevancy", "relevancy"),
        ("context_recall", "context_recall"),
        ("answer_coverage", "answer_coverage"),
    ):
        lines.append(f"| {label} | {fmt(agg_b['total'].get(key))} | {fmt(agg_a['total'].get(key))} |")

    passes = [r["agent"]["pass"] for r in results if r["agent"].get("pass") is not None]
    if passes:
        hit = sum(1 for p in passes if p)
        lines.append(f"| pass 率 | — | {hit}/{len(passes)} = {hit / len(passes):.1%} |")

    lines += [
        "",
        "> context_recall / answer_coverage 为 Phase 3 新增指标,仅对 agent 侧计算(基线侧不参与消融对比,故留空)。",
        "> 召回口径:baseline 为单次 top-k recall@k;agent 为多步检索累计去重证据池覆盖率,报告沿用 recall 字段名以兼容 eval_gate。",
        "",
        "## 按分类分桶",
        "",
        "| 分类 | 条数 | recall(b/a) | faithful(b/a) | relevancy(b/a) | ctx_recall(a) | coverage(a) |",
        "|---|---|---|---|---|---|---|",
    ]
    cats = sorted(set(r["category"] for r in results))
    for cat in cats:
        b, a = agg_b["by_category"][cat], agg_a["by_category"][cat]
        mean_b = lambda key: mean(b[key]) if b[key] else None
        mean_a = lambda key: mean(a[key]) if a[key] else None
        lines.append(
            f"| {cat} | {b['count']} | {fmt(mean_b('recall'))}/{fmt(mean_a('recall'))} | "
            f"{fmt(mean_b('faithfulness'))}/{fmt(mean_a('faithfulness'))} | "
            f"{fmt(mean_b('relevancy'))}/{fmt(mean_a('relevancy'))} | "
            f"{fmt(mean_a('context_recall'))} | {fmt(mean_a('answer_coverage'))} |"
        )

    lines += [
        "",
        "## Agent 意图分布与成本",
        "",
        f"- 意图分布: {dict(Counter(r['agent'].get('intent') for r in results))}",
        f"- agent 平均工具调用次数: {mean([r['agent'].get('tool_calls') or 0 for r in results]):.2f}",
        f"- agent 平均 token 消耗: {mean([r['agent'].get('token_used') or 0 for r in results]):.0f}",
        f"- agent 平均成本(估算): ¥{mean([r['agent'].get('cost_cny') or 0 for r in results]):.4f}/条",
        "",
    ]

    # Phase 3 失败归因分布(按链路上游到下游排序)
    order = [
        "routing",
        "retrieval_miss",
        "context_miss",
        "judge_error",
        "generation_hallucination",
        "answer_incomplete",
        "answer_coverage",
    ]
    dist = Counter(r["agent"].get("failure_type") or "pass" for r in results)
    lines += ["## 失败归因分布", "", "| 归因 | 条数 |", "|---|---|", f"| pass | {dist.pop('pass', 0)} |"]
    for key in order:
        if dist.get(key):
            lines.append(f"| {key} | {dist[key]} |")
    for key, cnt in dist.items():
        if key not in order:
            lines.append(f"| {key} | {cnt} |")
    lines.append("")

    def p95(vals: List[int]) -> Optional[int]:
        if not vals:
            return None
        s = sorted(vals)
        return s[max(0, math.ceil(0.95 * len(s)) - 1)]

    def ms(x):
        return "—" if x is None else f"{x}"

    b_lat = [r["baseline"].get("latency_ms") for r in results if r["baseline"].get("latency_ms") is not None]
    a_lat = [r["agent"].get("latency_ms") for r in results if r["agent"].get("latency_ms") is not None]
    lines += [
        "## 延迟(M7.2 口径,graph.stream 端到端)",
        "",
        "| 链路 | 均值 ms | P95 ms |",
        "|---|---|---|",
        f"| baseline | {ms(round(mean(b_lat))) if b_lat else '—'} | {ms(p95(b_lat))} |",
        f"| agent | {ms(round(mean(a_lat))) if a_lat else '—'} | {ms(p95(a_lat))} |",
        "",
    ]

    # 路由准确率(eval set 有 expected_intent 时输出)
    routed = [r for r in results if r["agent"].get("expected_intent")]
    if routed:
        hits = sum(1 for r in routed if r["agent"].get("intent") == r["agent"]["expected_intent"])
        lines += [f"- 路由准确率(vs expected_intent): {hits}/{len(routed)} = {hits / len(routed):.1%}", ""]

    lines += [
        "",
        "## 逐条明细",
        "",
        "| id | 分类 | recall(b/a) | faithful(b/a) | relevancy(b/a) | ctx_recall(a) | coverage(a) | 判定 | 失败归因 | 问题 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        b, a = r["baseline"], r["agent"]
        verdict = "通过" if a.get("pass") else "未通过"
        lines.append(
            f"| {r['id']} | {r['category']} | {fmt(b.get('recall'))}/{fmt(a.get('recall'))} | "
            f"{fmt(b.get('faithfulness'))}/{fmt(a.get('faithfulness'))} | "
            f"{fmt(b.get('relevancy'))}/{fmt(a.get('relevancy'))} | "
            f"{fmt(a.get('context_recall'))} | {fmt(a.get('answer_coverage'))} | {verdict} | "
            f"{a.get('failure_type') or '—'} | {r['question'][:40]} |"
        )
    lines.append("")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"[报告已写入] {report_path}")


def build_summary(results: List[dict], agg_a: dict, agent_version: str, judge_desc: str) -> dict:
    """机器可读摘要:给 eval_gate / CI / 消融对比用,口径与 markdown 报告一致。"""
    passes = [r["agent"]["pass"] for r in results if r["agent"].get("pass") is not None]
    pass_rate = round(sum(1 for p in passes if p) / len(passes), 4) if passes else None
    routed = [r for r in results if r["agent"].get("expected_intent")]
    routing_acc = None
    if routed:
        hits = sum(1 for r in routed if r["agent"].get("intent") == r["agent"]["expected_intent"])
        routing_acc = round(hits / len(routed), 4)
    dist = Counter(r["agent"].get("failure_type") or "pass" for r in results)
    # 裁判状态分布：报告与门禁据此判断"分数缺失"是裁判故障还是真没测。
    judge_status = {
        side: dict(Counter(
            summarize_judge_status(r[side], judge_desc, r[side].get("judge_errors"))[0]
            for r in results
        ))
        for side in ("baseline", "agent")
    }
    return {
        "agent_version": agent_version,
        "judge": judge_desc,
        "judge_status": judge_status,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "count": len(results),
        "metrics": agg_a["total"],
        "pass_rate": pass_rate,
        "pass_count": sum(1 for p in passes if p),
        "pass_total": len(passes),
        "routing_accuracy": routing_acc,
        "failure_distribution": dict(dist),
        "avg_tool_calls": round(mean([r["agent"].get("tool_calls") or 0 for r in results]), 3),
        "avg_token_used": round(mean([r["agent"].get("token_used") or 0 for r in results]), 1),
        "avg_cost_cny": round(mean([r["agent"].get("cost_cny") or 0 for r in results]), 4),
        "avg_latency_ms": round(mean([r["agent"].get("latency_ms") or 0 for r in results]), 1),
        "by_category": {
            cat: {
                "count": bucket["count"],
                **{
                    key: (round(mean(bucket[key]), 3) if bucket[key] else None)
                    for key in ("recall", "faithfulness", "relevancy", "context_recall", "answer_coverage")
                },
            }
            for cat, bucket in agg_a["by_category"].items()
        },
    }


def write_eval_runs(db, results: List[dict], agent_version: str, judge_desc: str) -> None:
    from app.models.eval import EvalSet, EvalRun

    existing = {s.eval_id: s for s in db.query(EvalSet).all()}
    for item in results:
        es = existing.get(item["id"])
        if not es:
            es = EvalSet(
                eval_id=item["id"],
                question=item["question"],
                expected_answer=item.get("expected_answer", ""),
                relevant_doc_ids=json.dumps(item.get("rel_ids", []), ensure_ascii=False),
                category=item["category"],
            )
            db.add(es)
            existing[item["id"]] = es
    db.commit()

    for item in results:
        es = existing[item["id"]]
        for label, key in (("baseline", "baseline"), (agent_version, "agent")):
            m = item[key]
            judge_status, judge_errors = summarize_judge_status(
                m, judge_desc, m.get("judge_errors")
            )
            db.add(EvalRun(
                eval_set_id=es.id,
                agent_version=label,
                judge_status=judge_status,
                judge_model=None if judge_status == "skipped" else judge_desc,
                judge_errors=json.dumps(judge_errors, ensure_ascii=False) if judge_errors else None,
                metrics_json=json.dumps(
                    {"recall@k": m.get("recall"), "faithfulness": m.get("faithfulness"),
                     "answer_relevancy": m.get("relevancy"),
                     "context_recall": m.get("context_recall"),
                     "answer_coverage": m.get("answer_coverage"),
                     "latency_ms": m.get("latency_ms"),
                     "intent": m.get("intent"), "tool_calls": m.get("tool_calls"),
                     "token_used": m.get("token_used"),
                     "pass": m.get("pass"), "failure_type": m.get("failure_type"),
                     "first_error_step": m.get("first_error_step"),
                     "steps": m.get("steps"), "cost_cny": m.get("cost_cny"),
                     "judge": judge_desc},
                    ensure_ascii=False,
                ),
            ))
    db.commit()


def judge_preflight(judge_relevancy) -> bool:
    """带裁判跑批前先打一条 smoke:防止跑到第 12 条才发现裁判额度/鉴权坏了(见升级笔记 2.13.2)。

    用最便宜的 answer_relevancy(不需要检索证据)判活。失败即中止,不留半份"分母只有 11 条"的报告。
    """
    print("[eval] 裁判预检: 发一条 smoke 请求 ...")
    probe = judge_relevancy("什么是双向链接?", "双向链接是笔记之间互相引用的关系。")
    if probe.get("score") is None:
        print(f"[失败] 裁判不可用,已中止(否则整轮判分全空): {probe.get('error', '未知错误')}")
        print("[提示] 常见原因: 额度耗尽(如 GLM code 1113)、key 失效、端点不可达。")
        return False
    print(f"[eval] 裁判预检通过 score={probe['score']}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条(调试用)")
    parser.add_argument("--skip-judge", action="store_true", help="跳过裁判打分,只算 recall(省 token)")
    parser.add_argument("--agent-version", default="agent-v1")
    parser.add_argument(
        "--agent-only", action="store_true",
        help="只跑 agent 侧,跳过旧基线(消融实验用,省一半时间;基线与消融无关)",
    )
    parser.add_argument(
        "--tag", default="", help="报告文件名后缀(消融实验用,避免同一天多次跑互相覆盖)"
    )
    parser.add_argument(
        "--user-id", default="",
        help="评测身份(默认取库里第一个用户)。多账号库务必显式指定,否则评测看不到语料",
    )
    args = parser.parse_args()

    if not os.path.exists(settings.EVAL_SET_PATH):
        print(f"[失败] 找不到 eval set: {settings.EVAL_SET_PATH}")
        return 1

    if not args.skip_judge:
        from app.services.llm.judge_metrics import (
            judge_answer_coverage,
            judge_answer_relevancy,
            judge_context_recall,
            judge_faithfulness,
        )
        from app.services.llm.judge_provider import judge_label
        judge_desc = judge_label()
    else:
        judge_faithfulness = judge_answer_relevancy = None
        judge_context_recall = judge_answer_coverage = None
        judge_desc = "skip-judge"
    print(f"[eval] 裁判口径: {judge_desc}")
    if not args.skip_judge and not judge_preflight(judge_answer_relevancy):
        return 3

    init_vector_store(settings.FAISS_INDEX_PATH)
    init_hybrid_search()

    with open(settings.EVAL_SET_PATH, encoding="utf-8") as f:
        data = json.load(f)
    if args.limit:
        data = data[: args.limit]

    from app.db.session import SessionLocal
    from app.models.user import User

    db = SessionLocal()
    try:
        if args.user_id:
            user = db.query(User).filter(User.id == args.user_id).first()
            if not user:
                print(f"[失败] 指定的 --user-id 不存在: {args.user_id}")
                return 1
        else:
            user = db.query(User).first()
        if not user:
            print("[失败] 无用户")
            return 1
        uid = user.id
        print(f"[信息] 评测身份: {user.username} ({uid})")

        # 题集里的相关文档用稳定引用（原文链接/标题）标注，运行时解析成当前库的 note id。
        # 解析不到就中止：标注失效还继续跑，指标会"看起来正常但是错的"。
        from app.services.eval_doc_refs import build_note_index, resolve_items

        data, doc_problems = resolve_items(data, build_note_index(db))
        if doc_problems:
            print(f"[失败] {len(doc_problems)} 道题的相关文档解析不到，先修题库：")
            for item in doc_problems[:5]:
                print(f"  {item['id']}: 找不到 {item['missing']}")
            print("  迁移工具：scripts/migrate_eval_doc_refs.py")
            return 1
        legacy = [r["id"] for r in data if r.get("_legacy_doc_ids")]
        if legacy:
            print(f"[警告] {len(legacy)} 道题仍用 uuid 标注（换机器会失效）：{', '.join(legacy[:5])}")

        results = []
        for i, item in enumerate(data, 1):
            qid, question = item["id"], item["question"]
            rel_ids = item.get("relevant_doc_ids") or []
            print(f"[{i}/{len(data)}] {qid} {question[:30]} ...")

            if args.agent_only:
                b_ids, b_answer, b_sources, b_latency = [], "", [], None
            else:
                b_ids, b_answer, b_sources, b_latency = run_baseline(question, db)
            (
                a_ids, a_answer, a_sources,
                a_intent, a_tool_calls, a_latency, a_tokens,
            ) = run_agent(question, uid)

            row = {
                "id": qid,
                "category": item["category"],
                "question": question,
                "expected_answer": item.get("expected_answer", ""),
                "rel_ids": rel_ids,
                "baseline": {
                    "recall": recall_at_k(b_ids, rel_ids, TOP_K, item.get("relevant_doc_groups")),
                    "retrieved": b_ids,
                    "latency_ms": b_latency,
                },
                "agent": {
                    "recall": agent_recall(a_ids, rel_ids, item.get("relevant_doc_groups")),
                    "retrieved": a_ids,
                    "intent": a_intent,
                    "tool_calls": a_tool_calls,
                    "latency_ms": a_latency,
                    "token_used": a_tokens,
                    "expected_intent": item.get("expected_intent", ""),
                },
            }

            if judge_faithfulness:
                a_full = agent_full_sources(a_ids, a_sources, db)
                if b_answer:
                    record_judge(row["baseline"], "faithfulness",
                                 judge_faithfulness(question, b_answer, b_sources))
                    record_judge(row["baseline"], "relevancy",
                                 judge_answer_relevancy(question, b_answer))
                if a_answer:
                    record_judge(row["agent"], "faithfulness",
                                 judge_faithfulness(question, a_answer, a_full))
                    record_judge(row["agent"], "relevancy",
                                 judge_answer_relevancy(question, a_answer))

                # Phase 3 新指标:context_recall(证据是否撑得起标准答案)+ answer_coverage(答案覆盖要点)
                expected_answer = row["expected_answer"]
                if expected_answer.strip():
                    if a_full:
                        record_judge(row["agent"], "context_recall",
                                     judge_context_recall(question, expected_answer, a_full))
                    if a_answer:
                        record_judge(row["agent"], "answer_coverage",
                                     judge_answer_coverage(question, expected_answer, a_answer))

            # Phase 3 结果结构:通过判定 + 失败归因 + 执行步数 + 成本估算
            judged = bool(judge_faithfulness)
            passed, failure_type, first_error_step = classify_failure(row["agent"], rel_ids, judged)
            row["agent"]["pass"] = passed
            row["agent"]["failure_type"] = failure_type
            row["agent"]["first_error_step"] = first_error_step
            row["agent"]["steps"] = a_tool_calls
            row["agent"]["cost_cny"] = round(a_tokens / 1000 * COST_PER_1K_TOKENS_CNY, 4)

            results.append(row)
    finally:
        db.close()

    agg_b = aggregate([dict(r["baseline"], category=r["category"]) for r in results])
    agg_a = aggregate([dict(r["agent"], category=r["category"]) for r in results])

    suffix = f"-{args.tag}" if args.tag else ""
    report_path = os.path.join(
        settings.EVAL_REPORT_DIR, f"{datetime.now().strftime('%Y-%m-%d')}-comparison{suffix}.md"
    )
    write_report(report_path, args.agent_version, results, agg_b, agg_a, judge_desc)

    summary = build_summary(results, agg_a, args.agent_version, judge_desc)
    summary_path = report_path[: -len(".md")] + ".json"
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"[摘要已写入] {summary_path}")

    db = SessionLocal()
    try:
        write_eval_runs(db, results, args.agent_version, judge_desc)
    finally:
        db.close()

    print(f"\n完成: 共 {len(results)} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
