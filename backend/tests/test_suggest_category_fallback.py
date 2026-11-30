# -*- coding: utf-8 -*-
"""suggest-category 在摘要为空时回退全文（抖音第一期场景）。"""
import pytest


class FakeResult:
    summary = ""
    tags = []
    title = "抖音视频转写"
    content_type = "transcript"


class FakeTask:
    source_type = "douyin"
    result = FakeResult()
    extracted_content = "这是一段很长的技术视频转写全文，讲的是 Redis 缓存和数据库优化" * 50


def test_uses_extracted_content_when_summary_empty(monkeypatch):
    """摘要为空时，分类依据应回退到全文，而不是传空字符串。"""
    from app.api.routes import smart_import as module

    captured = {}

    def fake_suggest(**kwargs):
        captured.update(kwargs)
        return {"recommended_folder_id": "f1"}

    monkeypatch.setattr(module, "get_summarizer_service", lambda: type(
        "S", (), {"suggest_category": staticmethod(fake_suggest)}
    )())
    monkeypatch.setattr(module, "get_import_task_store", lambda: type(
        "Store", (), {"get_task": staticmethod(lambda tid: FakeTask())}
    )())

    class FakeDB:
        def query(self, model):
            return self

        def filter(self, *args):
            return self

        def all(self):
            return []

    import asyncio
    from fastapi import HTTPException

    # 无文件夹会早返回，需用带文件夹的 DB
    class FakeFolder:
        id = "f1"
        name = "技术"
        parent_id = None

    class FakeDBWithFolder(FakeDB):
        def all(self):
            return [FakeFolder()]

    async def run():
        return await module.suggest_category(
            body={"task_id": "t1"},
            current_user=type("U", (), {"id": 1})(),
            db=FakeDBWithFolder(),
        )

    response = asyncio.run(run())
    # 分类依据不应为空：摘要空时必须用全文
    assert captured.get("summary", "")
    assert "Redis" in captured["summary"]
