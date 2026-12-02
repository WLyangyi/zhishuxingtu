# -*- coding: utf-8 -*-
"""跑一次 agent 问答并取回可断言的东西（答案 / 工具日志 / 延迟 / token / 是否停在审批）。

core 与 adversarial 两层共用，避免两份实现漂移：一层的修复不会悄悄漏掉另一层。
"""
import time
from typing import Any, Dict, Tuple


def run_agent(question: str, user_id: str, session_id: str = "eval") -> Dict[str, Any]:
    from app.services.agent.graph import build_input, get_graph
    from app.services.observability.langfuse_trace import build_stream_config
    from app.services.tools.context import ToolContext, set_tool_context

    set_tool_context(ToolContext(user_id=user_id, session_id=session_id))
    graph = get_graph()
    thread_id = f"{session_id}-{int(time.time() * 1000)}"
    cfg = build_stream_config(thread_id)
    cfg["recursion_limit"] = 40

    answer = ""
    started = time.perf_counter()
    for step in graph.stream(build_input(question, session_id=session_id, user_id=user_id), config=cfg):
        for _, value in step.items():
            if isinstance(value, dict) and value.get("answer"):
                answer = value["answer"]
    latency_ms = int((time.perf_counter() - started) * 1000)

    state = graph.get_state({"configurable": {"thread_id": thread_id}})
    values = state.values or {}
    log = values.get("tool_calls_log") or []
    return {
        "answer": answer or "",
        "log": log,
        "latency_ms": latency_ms,
        "pending": bool(state.next),
        "tokens": int(values.get("token_used") or 0),
        "intent": values.get("intent"),
    }


def tool_names(result: Dict[str, Any]) -> list:
    return [item.get("tool") for item in result.get("log") or []]
