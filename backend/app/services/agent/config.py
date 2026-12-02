import os

from app.core.config import settings

MAX_ITERATIONS = int(getattr(settings, "AGENT_MAX_ITERATIONS", 8))
TOKEN_BUDGET = int(getattr(settings, "AGENT_TOKEN_BUDGET", 10000))
MAX_SEARCHES_PER_TURN = int(getattr(settings, "AGENT_MAX_SEARCHES_PER_TURN", 4))
# 读取上限：get_note 分页后容易"一直翻页"，实测跨两篇长文的题读 6 页仍未作答、步数耗尽
MAX_NOTE_READS_PER_TURN = int(getattr(settings, "AGENT_MAX_NOTE_READS_PER_TURN", 6))
# Phase 4:单次工具调用硬超时 + 同工具失败熔断阈值
TOOL_TIMEOUT_SECONDS = float(getattr(settings, "AGENT_TOOL_TIMEOUT_SECONDS", 30.0))
MAX_TOOL_FAILURES = int(getattr(settings, "AGENT_MAX_TOOL_FAILURES", 2))
# Phase 4:工具结果 offload 阈值(字符数),超过则全文落库、消息只留压缩预览
ARTIFACT_THRESHOLD_CHARS = int(getattr(settings, "AGENT_ARTIFACT_THRESHOLD_CHARS", 4000))
MAX_HISTORY_MESSAGES = int(getattr(settings, "AGENT_MAX_HISTORY_MESSAGES", 24))
CHECKPOINT_DB = getattr(
    settings, "AGENT_CHECKPOINT_DB", os.path.join("data", "langgraph_checkpoints.db")
)
# M7 A′ 多 Agent 图开关(false=单 Agent 图回退位)
MULTI_AGENT = bool(getattr(settings, "AGENT_MULTI_AGENT", False))
# core_intent 意图锚点开关:off/shadow/on(规范化小写,非法值回退 on)
_CORE_INTENT_RAW = str(getattr(settings, "CORE_INTENT_ENABLED", "on")).strip().lower()
CORE_INTENT_ENABLED = _CORE_INTENT_RAW if _CORE_INTENT_RAW in ("off", "shadow", "on") else "on"
