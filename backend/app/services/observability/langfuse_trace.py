"""M2-6 Langfuse 可观测接入(fail-silent)。

key 缺失或初始化失败时静默降级(返回 None),绝不影响 agent 主流程。
"""
import os
from typing import Any, Optional

from app.core.config import settings

_handler: Optional[Any] = None
_attempted = False


def sanitize_no_proxy() -> None:
    # httpx 0.28+ 把 NO_PROXY 条目按 URL 解析,方括号 IPv6([::1])会抛 InvalidURL,
    # 导致 Langfuse 客户端初始化失败;无括号写法(::1)语义等价,去掉方括号条目即可。
    for key in ("NO_PROXY", "no_proxy"):
        value = os.environ.get(key)
        if value and "[" in value:
            os.environ[key] = ",".join(e for e in value.split(",") if "[" not in e)


def get_langfuse_handler() -> Optional[Any]:
    """返回 Langfuse LangChain CallbackHandler,未配置/失败时返回 None。"""
    global _handler, _attempted
    if _attempted:
        return _handler
    _attempted = True

    if not settings.LANGFUSE_ENABLED:
        print("[Langfuse] LANGFUSE_ENABLED=false,跳过上报")
        return None

    if not (settings.LANGFUSE_PUBLIC_KEY and settings.LANGFUSE_SECRET_KEY):
        print("[Langfuse] 未配置 key,跳过(不影响主流程)")
        return None
    try:
        from langfuse import Langfuse
        from langfuse.langchain import CallbackHandler

        # langfuse 4.x: handler 只收 public_key,client 需先显式实例化注册(secret_key/base_url 由 client 持有)。
        sanitize_no_proxy()
        Langfuse(
            public_key=settings.LANGFUSE_PUBLIC_KEY,
            secret_key=settings.LANGFUSE_SECRET_KEY,
            base_url=settings.LANGFUSE_BASE_URL,
        )
        _handler = CallbackHandler(public_key=settings.LANGFUSE_PUBLIC_KEY)
        print("[Langfuse] 已启用(fail-silent)")
    except Exception as e:  # noqa: BLE001 任何异常都降级
        print(f"[Langfuse] 初始化失败,静默降级: {e}")
        _handler = None
    return _handler


def build_stream_config(thread_id: str, user_id: str = "", run_name: str = "agent-chat") -> dict:
    """构造 LangGraph stream config，并把用户/会话映射到 Langfuse trace。"""
    # M7.4:静态标识多 Agent 图(A′)。agent 维度无法做成动态 tag——intent 在图内运行时才确定,
    # LangGraph config 不可中途修改;云端 trace 的 agent 维度由 intent_classify span 承载,
    # 本地审计的 agent 维度以 agent_sessions.agent_route 为准。
    from app.services.agent.config import MULTI_AGENT

    tags = ["agentic-rag", "m4-m5"] + (["multi-agent"] if MULTI_AGENT else [])
    cfg = {
        "configurable": {"thread_id": thread_id},
        "run_name": run_name,
        "metadata": {
            "langfuse_session_id": thread_id,
            "langfuse_user_id": user_id,
            "langfuse_tags": tags,
        },
    }
    handler = get_langfuse_handler()
    if handler:
        cfg["callbacks"] = [handler]
    return cfg
