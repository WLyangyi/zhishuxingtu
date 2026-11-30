# -*- coding: utf-8 -*-
"""抖音导入 API 测试（TDD）：POST /import/douyin 接受口令、创建任务。"""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.api.deps import get_current_user


client = TestClient(app)


@pytest.fixture(autouse=True)
def override_auth():
    fake_user = type("U", (), {"id": 1})()
    app.dependency_overrides[get_current_user] = lambda: fake_user
    yield
    app.dependency_overrides.clear()


class TestDouyinAPI:
    """行为8：POST /import/douyin 接受分享口令，返回 task_id。"""

    def test_rejects_empty_text(self):
        response = client.post("/api/import/douyin", json={"text": ""})
        assert response.status_code in (400, 401, 403)

    def test_accepts_share_text_and_returns_task_id(self, monkeypatch):
        from app.api.routes import smart_import as module

        created = []
        executed = []

        class FakeStore:
            def create_task(self, user_id, source_type, source_path=""):
                task = type("T", (), {"task_id": "task-douyin-1"})()
                created.append((user_id, source_type, source_path))
                return task

        monkeypatch.setattr(module, "get_import_task_store", lambda: FakeStore())

        import asyncio
        def fake_create_task(coro):
            executed.append(coro)
            coro.close()

        monkeypatch.setattr(asyncio, "create_task", fake_create_task)

        response = client.post(
            "/api/import/douyin",
            json={"text": "复制打开抖音 https://v.douyin.com/abc/"},
        )
        assert response.status_code == 200
        assert response.json()["data"]["task_id"] == "task-douyin-1"
        assert created[0][1] == "douyin"
        assert len(executed) == 1

    def test_sse_completed_message_includes_full_text(self):
        """行为9b：SSE 完成消息必须带全文，否则前端结果页看不到转写内容。"""
        from app.api.routes.smart_import import _result_to_dict
        from app.services.import_task_store import ImportTask, ImportResult

        task = ImportTask(task_id="t", user_id="1", source_type="douyin")
        task.extracted_content = "这是转写的全文内容" * 100
        task.result = ImportResult(title="标题", summary="", source_info=None)

        data = _result_to_dict(task)
        # 全文通过 result 里的 extracted_content 字段带给前端
        assert "extracted_content" in data
        assert data["extracted_content"] == task.extracted_content
