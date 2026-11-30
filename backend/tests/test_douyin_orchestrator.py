# -*- coding: utf-8 -*-
"""抖音导入编排器测试（TDD）：转写存全文 + 元数据，第一期不生成摘要。"""
import pytest

from app.services.import_task_store import ImportTask, get_import_task_store
from app.services.import_orchestrator import DouyinImportOrchestrator


class TestDouyinOrchestrator:
    """行为8-9：解析→转写→存全文和元数据，不生成摘要。"""

    def test_execute_stores_full_text_and_metadata_without_summary(self, monkeypatch):
        # 前置：用公开接口创建并注册任务
        task = get_import_task_store().create_task(
            user_id="1", source_type="douyin", source_path="口令"
        )
        orchestrator = DouyinImportOrchestrator(task, "抖音分享口令")

        # 边界 mock：下载音频 + ASR 转写
        monkeypatch.setattr(
            orchestrator, "_extract_content",
            lambda: _async_return("Redis 是高性能数据库。这是一段很长的转写文字。"),
        )
        monkeypatch.setattr(
            orchestrator, "_build_source_info",
            lambda: __import__("app.services.import_task_store", fromlist=["SourceInfo"]).SourceInfo(
                type="douyin", url="https://v.douyin.com/x/", duration=1440, platform="douyin"
            ),
        )
        # 摘要服务不该被调用
        def forbidden_summary(*args, **kwargs):
            pytest.fail("第一期不应生成摘要")

        monkeypatch.setattr(orchestrator.summarizer, "summarize", forbidden_summary)

        import asyncio
        asyncio.run(orchestrator.execute())

        stored = orchestrator.task_store.get_task(task.task_id)
        assert stored.status == "completed"
        assert stored.extracted_content == "Redis 是高性能数据库。这是一段很长的转写文字。"
        assert stored.result.title  # 标题来自解析
        assert stored.result.source_info.type == "douyin"
        assert stored.result.summary == ""

    def test_extract_content_uses_asr_service(self, monkeypatch):
        """转写走统一 ASR 服务（SenseVoice 主 / DeepSeek 兜底）。"""
        task = ImportTask(task_id="t2", user_id=1, source_type="douyin", source_path="口令")
        orchestrator = DouyinImportOrchestrator(task, "https://v.douyin.com/x/")
        monkeypatch.setattr(
            orchestrator, "fetch_audio",
            lambda: {"audio_path": "a.wav", "title": "测试标题", "video_id": "123"},
        )

        asr_called = []

        def fake_transcribe(audio_path, progress=None):
            asr_called.append(audio_path)
            return "转写文本"

        monkeypatch.setattr(orchestrator.asr, "transcribe", fake_transcribe)

        import asyncio
        text = asyncio.run(orchestrator._extract_content())
        assert text == "转写文本"
        assert asr_called == ["a.wav"]
        assert orchestrator.title == "测试标题"


async def _async_return(value):
    return value
