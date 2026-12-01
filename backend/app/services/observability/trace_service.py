"""M5 trace 查询：Langfuse 优先，本地 agent_tool_calls 自动降级。"""
import json
from collections import Counter
from datetime import timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.agent_session import AgentSession, AgentToolCall, UserPreference


def langfuse_configured() -> bool:
    return bool(settings.LANGFUSE_PUBLIC_KEY and settings.LANGFUSE_SECRET_KEY)


def _safe_json(value: Optional[str]) -> Any:
    if not value:
        return None
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return value


def list_local_traces(
    db: Session,
    user_id: str,
    page: int = 1,
    limit: int = 20,
) -> Dict[str, Any]:
    query = db.query(AgentSession).filter(AgentSession.user_id == user_id)
    total = query.count()
    sessions = (
        query.order_by(AgentSession.updated_at.desc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    data: List[dict] = []
    for session in sessions:
        calls = (
            db.query(AgentToolCall)
            .filter(AgentToolCall.session_id == session.id)
            .order_by(AgentToolCall.created_at.asc())
            .all()
        )
        statuses = [call.status or "success" for call in calls]
        if "pending" in statuses:
            status = "pending"
        elif "error" in statuses:
            status = "error"
        elif "rejected" in statuses:
            status = "rejected"
        else:
            status = "success"
        data.append(
            {
                "id": session.id,
                "session_id": session.id,
                "name": session.title or "Agent 会话",
                "timestamp": session.updated_at.isoformat() if session.updated_at else None,
                "latency_ms": sum(call.latency_ms or 0 for call in calls),
                "total_cost": None,
                "total_tokens": None,
                "tool_calls": len(calls),
                "status": status,
                "source": "local",
                "url": None,
            }
        )
    return {
        "source": "local",
        "data": data,
        "meta": {
            "page": page,
            "limit": limit,
            "total_items": total,
            "total_pages": (total + limit - 1) // limit,
        },
    }


def _aggregate_generation_usage(client: Any, roots: List[Any]) -> Dict[str, Dict[str, Any]]:
    # v2 root observation 自身不带 usage；token/成本记在 GENERATION 子节点上，
    # 按本页 root 的时间窗一次取回再按 trace_id 聚合，避免逐 trace N+1 查询。
    if not roots:
        return {}
    trace_ids = {o.trace_id for o in roots}
    window_end = max(o.end_time or o.start_time for o in roots) + timedelta(seconds=1)
    resp = client.api.observations.get_many(
        type="GENERATION",
        from_start_time=min(o.start_time for o in roots),
        to_start_time=window_end,
        fields="core,usage,metrics",
        limit=1000,
    )
    agg: Dict[str, Dict[str, Any]] = {}
    for obs in resp.data:
        if obs.trace_id not in trace_ids:
            continue
        usage = obs.usage_details or {}
        tokens = usage.get("total")
        if tokens is None:
            tokens = (usage.get("input") or 0) + (usage.get("output") or 0)
        entry = agg.setdefault(obs.trace_id, {"tokens": 0, "cost": 0.0, "has_cost": False})
        entry["tokens"] += tokens or 0
        if obs.total_cost is not None:
            entry["cost"] += obs.total_cost
            entry["has_cost"] = True
    return agg


def list_langfuse_traces(
    user_id: str,
    limit: int = 20,
    cursor: Optional[str] = None,
) -> Dict[str, Any]:
    if not langfuse_configured():
        raise RuntimeError("Langfuse 未配置")

    from langfuse import Langfuse

    from app.services.observability.langfuse_trace import sanitize_no_proxy

    sanitize_no_proxy()
    client = Langfuse(
        public_key=settings.LANGFUSE_PUBLIC_KEY,
        secret_key=settings.LANGFUSE_SECRET_KEY,
        base_url=settings.LANGFUSE_BASE_URL,
        timeout=settings.LANGFUSE_TIMEOUT,
        tracing_enabled=False,
    )
    # Langfuse v4 云端已下线 /api/public/traces(410),改读 v2 observations 的逻辑根 span,cursor 分页。
    response = client.api.observations.get_many(
        user_id=user_id,
        is_root_observation=True,
        limit=limit,
        cursor=cursor,
        fields="core,basic,time,usage,metrics,trace_context",
    )
    base = settings.LANGFUSE_BASE_URL.rstrip("/")
    agg = _aggregate_generation_usage(client, response.data)
    data: List[dict] = []
    for obs in response.data:
        usage = obs.usage_details or {}
        root_tokens = usage.get("total")
        if root_tokens is None:
            root_tokens = (usage.get("input") or 0) + (usage.get("output") or 0) or None
        entry = agg.get(obs.trace_id)
        total_tokens = (entry["tokens"] or None) if entry else root_tokens
        total_cost = (entry["cost"] if entry["has_cost"] else None) if entry else obs.total_cost
        data.append(
            {
                "id": obs.trace_id,
                "session_id": obs.session_id,
                "name": obs.trace_name or obs.name or "Agent trace",
                "timestamp": obs.start_time.isoformat(),
                "latency_ms": round((obs.latency or 0) * 1000),
                "total_cost": total_cost,
                "total_tokens": total_tokens,
                "tool_calls": 0,
                "status": "error" if (obs.level or "").upper() == "ERROR" else "success",
                "source": "langfuse",
                "url": f"{base}/project/{obs.project_id}/traces/{obs.trace_id}",
            }
        )
    next_cursor = response.meta.cursor
    return {
        "source": "langfuse",
        "data": data,
        "meta": {"limit": limit, "next_cursor": next_cursor, "has_more": bool(next_cursor)},
    }


def list_traces(
    db: Session,
    user_id: str,
    source: str = "auto",
    page: int = 1,
    limit: int = 20,
    cursor: Optional[str] = None,
) -> Dict[str, Any]:
    if source in {"auto", "langfuse"} and langfuse_configured():
        try:
            return list_langfuse_traces(user_id, limit=limit, cursor=cursor)
        except Exception as exc:  # noqa: BLE001
            if source == "langfuse":
                raise
            result = list_local_traces(db, user_id, page, limit)
            result["fallback_reason"] = str(exc)
            return result
    return list_local_traces(db, user_id, page, limit)


def observability_summary(db: Session, user_id: str) -> Dict[str, Any]:
    session_rows = (
        db.query(AgentSession.id, AgentSession.agent_route)
        .filter(AgentSession.user_id == user_id)
        .all()
    )
    session_ids = [row[0] for row in session_rows]
    calls = (
        db.query(AgentToolCall)
        .filter(AgentToolCall.session_id.in_(session_ids))
        .all()
        if session_ids
        else []
    )
    statuses = Counter(call.status or "success" for call in calls)
    distribution = Counter(call.tool_name or "unknown" for call in calls)
    total_calls = len(calls)
    successful = statuses.get("success", 0)
    avg_latency = round(sum(call.latency_ms or 0 for call in calls) / total_calls) if total_calls else 0
    # M7.4:agent 路由分布(最近一轮命中的子 Agent;空串为 M7 前的旧会话)
    route_counter = Counter(row[1] or "" for row in session_rows)
    return {
        "sessions": len(session_ids),
        "tool_calls": total_calls,
        "avg_tool_latency_ms": avg_latency,
        "success_rate": round(successful / total_calls, 4) if total_calls else 1.0,
        "pending_approvals": statuses.get("pending", 0),
        "rejected_calls": statuses.get("rejected", 0),
        "preferences": db.query(func.count(UserPreference.id)).filter(UserPreference.user_id == user_id).scalar() or 0,
        "tool_distribution": [
            {"name": name, "count": count}
            for name, count in distribution.most_common()
        ],
        "agent_route_distribution": [
            {"name": name or "legacy", "count": count}
            for name, count in route_counter.most_common()
        ],
        "langfuse_configured": langfuse_configured(),
    }


def session_timeline(db: Session, session_id: str) -> List[dict]:
    calls = (
        db.query(AgentToolCall)
        .filter(AgentToolCall.session_id == session_id)
        .order_by(AgentToolCall.created_at.asc())
        .all()
    )
    return [
        {
            "id": call.id,
            "type": "tool",
            "tool_name": call.tool_name,
            "args": _safe_json(call.args_json),
            "result": _safe_json(call.result_json),
            "latency_ms": call.latency_ms or 0,
            "status": call.status or "success",
            "created_at": call.created_at.isoformat() if call.created_at else None,
        }
        for call in calls
    ]
