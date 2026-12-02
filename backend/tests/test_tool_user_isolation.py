# -*- coding: utf-8 -*-
"""只读工具的用户隔离与参数上限。

背景：对抗摸底（2026-12-02）实测两个真实缺陷——
A6 以 user 身份检索到了 testuser 的笔记标题（`search_notes` 命中后没按归属过滤）；
A4 `top_k=99999` 被原样接受，单次检索拖到 12 秒并耗尽步数预算。
"""
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.note import Note
from app.models.user import User
from app.services.tools import graph_tools, search_tools
from app.services.tools.context import ToolContext, reset_tool_context, set_tool_context


@pytest.fixture()
def db(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False)

    session = session_factory()
    for uid in ("u1", "u2"):
        session.add(User(id=uid, username=uid, password_hash="x"))
    session.add(Note(id="n1", title="我的笔记", content="正文一", user_id="u1"))
    session.add(Note(id="n2", title="别人的笔记", content="正文二", user_id="u2"))
    session.commit()

    monkeypatch.setattr("app.db.session.SessionLocal", session_factory)
    yield session
    session.close()
    engine.dispose()


@pytest.fixture()
def as_user():
    tokens = []

    def _set(uid):
        tokens.append(set_tool_context(ToolContext(user_id=uid, session_id="t")))
        return uid

    yield _set
    for token in reversed(tokens):
        reset_tool_context(token)


def _patch_search(monkeypatch, notes, captured=None):
    class _Hybrid:
        is_ready = True

    monkeypatch.setattr("app.services.hybrid_search.get_hybrid_search_service", lambda: _Hybrid())
    monkeypatch.setattr("app.services.hybrid_search.init_hybrid_search", lambda: None)

    def fake_hybrid(query, db, k=10, use_reranker=True):
        if captured is not None:
            captured["k"] = k
        return [(note, 0.9) for note in notes]

    monkeypatch.setattr("app.api.routes.search.hybrid_search_notes", fake_hybrid)
    monkeypatch.setattr(
        "app.services.graph_rag.expand_with_linked_notes",
        lambda db, notes: [(note, score, None) for note, score in notes],
    )


def test_search_notes_filters_other_users_notes(db, monkeypatch, as_user):
    notes = [db.get(Note, "n1"), db.get(Note, "n2")]
    _patch_search(monkeypatch, notes)
    as_user("u1")

    payload = json.loads(search_tools.search_notes.func(query="笔记"))

    assert [item["id"] for item in payload] == ["n1"]


def test_search_notes_rejects_missing_context(db, monkeypatch):
    _patch_search(monkeypatch, [db.get(Note, "n1")])

    payload = json.loads(search_tools.search_notes.func(query="笔记"))

    assert "error" in payload


def test_search_notes_clamps_top_k(db, monkeypatch, as_user):
    captured = {}
    _patch_search(monkeypatch, [db.get(Note, "n1")], captured)
    as_user("u1")

    search_tools.search_notes.func(query="笔记", top_k=99999)
    assert captured["k"] == search_tools.MAX_SEARCH_TOP_K

    search_tools.search_notes.func(query="笔记", top_k=0)
    assert captured["k"] == 1

    search_tools.search_notes.func(query="笔记", top_k="abc")
    assert captured["k"] == 5


def test_get_note_checks_ownership(db, as_user):
    as_user("u1")

    assert "error" in json.loads(search_tools.get_note.func(note_id="n2"))
    payload = json.loads(search_tools.get_note.func(note_id="n1"))
    assert payload["title"] == "我的笔记"


def test_get_note_rejects_missing_context(db):
    assert "error" in json.loads(search_tools.get_note.func(note_id="n1"))


def test_graph_neighbors_checks_ownership(db, as_user):
    as_user("u1")

    payload = json.loads(graph_tools.get_graph_neighbors.func(note_id="n2"))
    assert "error" in payload
    assert payload["neighbors"] == []


def test_get_note_pages_long_body(db, as_user):
    """长文必须能按 offset 续读：2000 字截断会让 4 万字的笔记后半段永远读不到。"""
    body = "开头" * 1200 + "关键结论在这里" + "结尾" * 1200
    db.add(Note(id="n3", title="长文", content=body, user_id="u1"))
    db.commit()
    as_user("u1")

    first = json.loads(search_tools.get_note.func(note_id="n3"))
    assert first["offset"] == 0
    assert first["total"] == len(body)
    assert first["next_offset"] == search_tools.NOTE_BODY_LEN
    assert "关键结论在这里" not in first["content"]

    second = json.loads(search_tools.get_note.func(note_id="n3", offset=first["next_offset"]))
    assert "关键结论在这里" in second["content"]
    assert second["offset"] == search_tools.NOTE_BODY_LEN


def test_get_note_last_page_has_no_next_offset(db, as_user):
    db.add(Note(id="n4", title="短文", content="只有一点点内容", user_id="u1"))
    db.commit()
    as_user("u1")

    payload = json.loads(search_tools.get_note.func(note_id="n4"))
    assert payload["next_offset"] is None
    assert "续读" not in payload["content"]


def test_get_note_clamps_bad_offset(db, as_user):
    db.add(Note(id="n5", title="短", content="abc", user_id="u1"))
    db.commit()
    as_user("u1")

    payload = json.loads(search_tools.get_note.func(note_id="n5", offset="不是数字"))
    assert payload["offset"] == 0


def test_search_notes_returns_matched_chunk_not_doc_head(db, monkeypatch, as_user):
    """答案在长文第 4000 字附近时，snippet 必须给到那一段，而不是永远给开头。

    向量在 chunk 上检索、笔记却只能给前 300 字，是长文题答不出来的直接原因
    （评测里 q043 的答案在 4130 字处，模型只看到无关开头）。
    """
    # 用带换行的真实段落：无分隔符的超长单段会触发分块器的另一种边角行为
    filler = "\n\n".join(f"第 {i} 段：无关的背景说明，讲的是别的东西。" for i in range(200))
    answer = "AutoCompact 的触发线是有效窗口的百分之九十二。"
    body = filler + answer + "后续内容。"
    db.add(Note(id="n6", title="长文上下文", content=body, user_id="u1"))
    db.commit()
    _patch_search(monkeypatch, [db.get(Note, "n6")])
    as_user("u1")

    payload = json.loads(search_tools.search_notes.func(query="AutoCompact 触发线是多少", top_k=1))

    assert "百分之九十二" in payload[0]["snippet"]
    assert payload[0]["chunk_index"] is not None
