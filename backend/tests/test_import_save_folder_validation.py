# -*- coding: utf-8 -*-
"""import/save 时 folder_id 归属校验：不能存到别人的文件夹。"""
import pytest


def test_rejects_foreign_folder(monkeypatch):
    from app.api.routes import smart_import as module
    from app.services.import_task_store import ImportTask, ImportResult

    task = ImportTask(task_id="t1", user_id=1, source_type="douyin", status="completed")
    task.result = ImportResult(title="标题")
    monkeypatch.setattr(
        module, "get_import_task_store",
        lambda: type("S", (), {"get_task": staticmethod(lambda tid: task)})(),
    )

    class FakeQuery:
        def filter(self, *args):
            return self

        def first(self):
            return None  # 文件夹不属于当前用户

    class FakeDB:
        def query(self, model):
            return FakeQuery()

    import asyncio
    from fastapi import HTTPException

    async def run():
        return await module.save_as_note(
            body={"task_id": "t1", "folder_id": "foreign-folder"},
            current_user=type("U", (), {"id": 1})(),
            db=FakeDB(),
        )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(run())
    assert exc.value.status_code == 400
