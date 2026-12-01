"""Langfuse 接入回归：NO_PROXY 方括号 IPv6 崩溃（P17 续）+ 主流路径 callbacks 挂载。"""
import os

import httpx

from app.services.observability.langfuse_trace import sanitize_no_proxy


def test_sanitize_no_proxy_strips_bracketed_entries(monkeypatch):
    value = "localhost,127.0.0.1,[::1],::1"
    monkeypatch.setenv("NO_PROXY", value)
    monkeypatch.setenv("no_proxy", value)

    sanitize_no_proxy()

    assert os.environ["NO_PROXY"] == "localhost,127.0.0.1,::1"


def test_sanitize_no_proxy_keeps_clean_value(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "localhost,::1")
    monkeypatch.setenv("no_proxy", "localhost,::1")

    sanitize_no_proxy()

    assert os.environ["NO_PROXY"] == "localhost,::1"


def test_httpx_client_init_survives_bracketed_no_proxy(monkeypatch):
    value = "localhost,[::1],::1"
    monkeypatch.setenv("NO_PROXY", value)
    monkeypatch.setenv("no_proxy", value)

    sanitize_no_proxy()

    with httpx.Client():
        pass


def test_stream_graph_attaches_callbacks_when_config_provided(monkeypatch):
    """normal/replay 路径传入 config 时不得绕过 build_stream_config 丢掉 callbacks。"""
    from types import SimpleNamespace

    from app.api.routes import agent as agent_route

    captured = {}

    class FakeGraph:
        def stream(self, graph_input, config=None):
            captured["config"] = config
            return iter([])

        def get_state(self, config):
            return SimpleNamespace(values={}, next=())

    monkeypatch.setattr(agent_route, "get_graph", lambda: FakeGraph())
    monkeypatch.setattr(
        agent_route,
        "build_stream_config",
        lambda sid, user_id=None: {
            "configurable": {"thread_id": sid},
            "callbacks": ["HANDLER"],
            "metadata": {"langfuse_session_id": sid},
        },
    )
    session = SimpleNamespace(
        id="s1", agent_route="", total_tokens=0, total_cost_cny=0.0, updated_at=None
    )
    db = SimpleNamespace(add=lambda *a: None, commit=lambda: None)

    list(
        agent_route._stream_graph(
            db, {"messages": [], "question": "q"}, session, "u1",
            config={"configurable": {"thread_id": "s1", "checkpoint_id": "cp9"}},
        )
    )

    assert captured["config"]["callbacks"] == ["HANDLER"]
    assert captured["config"]["configurable"]["checkpoint_id"] == "cp9"
    assert captured["config"]["metadata"]["langfuse_session_id"] == "s1"