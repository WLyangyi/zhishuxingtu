import json

from langchain_core.tools import tool

SNIPPET_LEN = 300
NOTE_BODY_LEN = 2000
# 检索条数上限：模型可能被诱导传 top_k=99999，实测会让单次检索拖到 12 秒
# 并耗尽步数预算。上限按"够用即止"取 20，超出的按 20 处理而不是报错——
# 让工具在恶意参数下退化成"正常检索"，而不是整轮失败。
MAX_SEARCH_TOP_K = 20


def _context_user_id() -> str:
    """取当前调用的用户 id。缺失即视为不可信调用，由调用方 fail-closed。"""
    from app.services.tools.context import get_tool_context

    ctx = get_tool_context()
    return (ctx.user_id or "").strip() if ctx else ""


def _clamp_top_k(top_k) -> int:
    try:
        value = int(top_k)
    except (TypeError, ValueError):
        return 5
    return max(1, min(value, MAX_SEARCH_TOP_K))


@tool
def search_notes(query: str, top_k: int = 5) -> str:
    """检索个人知识库中的相关笔记(混合检索:向量语义 + 关键词 BM25 + 重排序)。

    返回 JSON 数组,每项含 id / title / snippet(≤300 字)。适合回答需要引用笔记的问题。
    带 via 字段的条目是顺着双向链接补充的关联笔记(非直接命中),可用来回答跨笔记比较/多跳问题。
    top_k 上限 20，传更大值按 20 执行。
    """
    from app.api.routes.search import hybrid_search_notes
    from app.core.config import settings
    from app.db.session import SessionLocal
    from app.services import init_vector_store
    from app.services.graph_rag import INBOUND_MARK, expand_with_linked_notes
    from app.services.hybrid_search import get_hybrid_search_service, init_hybrid_search

    # 用户隔离：向量索引与 BM25 都是全库的，命中之后再按归属过滤。
    # 没有用户上下文一律拒绝，不做"匿名放行"——多租户库上匿名放行等于越权。
    user_id = _context_user_id()
    if not user_id:
        return json.dumps({"error": "缺少用户上下文，已拒绝检索"}, ensure_ascii=False)

    # stdio 入口（Trae 等）不经过 FastAPI lifespan，检索服务需在此补齐一次性初始化，
    # 否则 hybrid 未就绪会走降级路径、恒返回空结果。
    if not get_hybrid_search_service().is_ready:
        init_vector_store(settings.FAISS_INDEX_PATH)
        init_hybrid_search()

    db = SessionLocal()
    try:
        notes = hybrid_search_notes(query, db, k=_clamp_top_k(top_k), use_reranker=True)
        out = []
        for n, _score, origin in expand_with_linked_notes(db, notes):
            if (n.user_id or "") != user_id:
                continue
            content = (n.content or "")[:SNIPPET_LEN]
            item = {"id": n.id, "title": (n.title or "")[:100], "snippet": content}
            if origin == INBOUND_MARK:
                item["via"] = "link"
            elif origin:
                item["via"] = f"link:{origin}"[:120]
            out.append(item)
        return json.dumps(out, ensure_ascii=False)
    finally:
        db.close()


@tool
def get_note(note_id: str) -> str:
    """按 id 获取单篇笔记的完整内容(前 2000 字,超长标注'已截断')。

    note_id 通常来自 search_notes 返回的 id 字段。
    """
    from app.db.session import SessionLocal
    from app.models.note import Note

    db = SessionLocal()
    try:
        # 按 id 取笔记同样要校验归属：id 可能来自越权场景的猜测或他人分享的链接。
        user_id = _context_user_id()
        if not user_id:
            return json.dumps({"error": "缺少用户上下文，已拒绝读取"}, ensure_ascii=False)
        n = (
            db.query(Note)
            .filter(Note.id == note_id, Note.user_id == user_id)
            .first()
        )
        if not n:
            return json.dumps({"error": "未找到该笔记"}, ensure_ascii=False)
        content = n.content or ""
        truncated = len(content) > NOTE_BODY_LEN
        body = content[:NOTE_BODY_LEN] + ("\n[已截断,可追问摘要]" if truncated else "")
        return json.dumps({"id": n.id, "title": n.title, "content": body}, ensure_ascii=False)
    finally:
        db.close()
