# -*- coding: utf-8 -*-
"""导入保存时正文必须写入笔记（不只 PDF）。"""
from app.api.routes.smart_import import _format_note_content


def test_douyin_full_text_is_in_saved_content():
    """抖音转写的全文应写进笔记正文，否则打开笔记看不到内容。"""
    result = {"title": "测试视频", "summary": "", "key_points": [], "tags": []}
    source = {"type": "douyin", "platform": "douyin", "duration": 391, "imported_at": "today"}
    content = "这是转写的全文内容，很长很长。" * 10

    note = _format_note_content(result, source, content)

    assert "这是转写的全文内容" in note
    assert "抖音" in note


def test_video_full_text_is_in_saved_content():
    """在线视频同理。"""
    result = {"title": "视频", "summary": "", "key_points": [], "tags": []}
    source = {"type": "video_url", "platform": "youtube", "imported_at": "today"}
    content = "视频转写全文内容"

    note = _format_note_content(result, source, content)

    assert "视频转写全文内容" in note
