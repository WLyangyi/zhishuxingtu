import json
import re

from langchain_core.tools import tool

SNIPPET_LEN = 600
NOTE_BODY_LEN = 2000
NOTE_MAX_PAGES = 3


def _bigrams(text: str) -> set:
    clean = re.sub(r"[\s\W_]+", "", text or "").lower()
    return {clean[i:i + 2] for i in range(max(0, len(clean) - 1))}


def _best_chunk(note, query: str):
    """在笔记内部挑与查询最贴近的块，作为返回给模型的片段。

    为什么不能直接截前 300 字：向量是在 chunk 上检索的，笔记却只能给开头——命中
    第 5000 字附近的段落时，模型看到的是一段无关的开头（实测答案在 4130 字处的题
    因此答不出来）。这里用同一套分块器重切，再按查询二元组重合度挑块，纯本地计算。
    """
    from app.services.text_chunker import build_chunker

    chunks = build_chunker().chunk(note.id, note.title or "", note.content or "")
    if not chunks:
        return None, 0
    query_grams = _bigrams(query)
    scored = [
        (len(_bigrams(chunk.content) & query_grams), -chunk.chunk_index, chunk)
        for chunk in chunks
    ]
    best = max(scored, key=lambda item: (item[0], item[1]))[2]
    return best, len(chunks)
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
            chunk, chunk_total = _best_chunk(n, query)
            if chunk is not None:
                content = chunk.content[:SNIPPET_LEN]
            else:
                content = (n.content or "")[:SNIPPET_LEN]
            item = {"id": n.id, "title": (n.title or "")[:100], "snippet": content}
            if chunk is not None:
                item["chunk_index"] = chunk.chunk_index
                item["chunk_total"] = chunk_total
            if origin == INBOUND_MARK:
                item["via"] = "link"
            elif origin:
                item["via"] = f"link:{origin}"[:120]
            out.append(item)
        return json.dumps(out, ensure_ascii=False)
    finally:
        db.close()


@tool
def get_note(note_id: str, offset: int = 0) -> str:
    """按 id 读取笔记正文的分页窗口（单次最多 2000 字）。

    note_id 通常来自 search_notes 返回的 id 字段。
    长文只看开头会漏掉后段的答案：返回体里的 next_offset 字段指示下一段的起点，
    需要继续读时带上 offset 再调用一次；next_offset 为 null 表示已到文末。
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
        total = len(content)
        try:
            start = max(0, int(offset))
        except (TypeError, ValueError):
            start = 0
        end = min(total, start + NOTE_BODY_LEN)
        body = content[start:end]
        next_offset = end if end < total else None
        suffix = ""
        if next_offset is not None:
            suffix = f"\n[本段 {start}-{end} 字，全文 {total} 字；用 offset={next_offset} 续读]"
        # 长文分页容易被"一直往下读"拖死：实测一条题连读 7 页仍未作答、步数耗尽。
        # 读到第 3 页就给个明确出口，把决定权交回模型（先答已读部分，或换更准的检索词）。
        if start >= NOTE_BODY_LEN * NOTE_MAX_PAGES:
            suffix += "\n[已连读 3 页：请现在基于已读内容作答，或改用更精确的检索词，不要再续读]"
        return json.dumps(
            {
                "id": n.id,
                "title": n.title,
                "content": body + suffix,
                "offset": start,
                "total": total,
                "next_offset": next_offset,
            },
            ensure_ascii=False,
        )
    finally:
        db.close()
