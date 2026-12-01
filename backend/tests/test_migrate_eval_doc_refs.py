# -*- coding: utf-8 -*-
"""doc id → 稳定引用 的转换逻辑（纯函数，便于测试）。"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.eval_doc_refs import index_from_rows, resolve_items
from scripts.migrate_eval_doc_refs import apply_plan, build_plan

ROWS = [
    ("id-cc1", "15个Cloud Code实用技巧与优化方法", "> 原文链接: https://example.com/cc-1"),
    ("id-cc2", "Cloud Code六个小技巧", "正文"),
    ("id-pdf-a", "Test PDF", "A"),
    ("id-pdf-b", "Test PDF", "B"),
]


class TestBuildPlan:
    def test_converts_ids_to_refs(self):
        index = index_from_rows(ROWS)
        items = [{"id": "q1", "relevant_doc_ids": ["id-cc1"], "question": "问"}]
        plan = build_plan(items, index)
        assert plan.items[0]["relevant_docs"] == [
            {"title": "15个Cloud Code实用技巧与优化方法", "source_url": "https://example.com/cc-1"}
        ]
        assert "relevant_doc_ids" not in plan.items[0]
        assert plan.items[0]["question"] == "问"
        assert plan.unresolved == []

    def test_empty_list_stays_empty_not_missing(self):
        index = index_from_rows(ROWS)
        plan = build_plan([{"id": "q46", "relevant_doc_ids": []}], index)
        assert plan.items[0]["relevant_docs"] == []
        assert plan.unresolved == []

    def test_duplicate_title_ids_collapse_to_one_ref(self):
        index = index_from_rows(ROWS)
        plan = build_plan([{"id": "s01", "relevant_doc_ids": ["id-pdf-a", "id-pdf-b"]}], index)
        assert plan.items[0]["relevant_docs"] == [{"title": "Test PDF"}]

    def test_unknown_id_is_reported(self):
        index = index_from_rows(ROWS)
        plan = build_plan([{"id": "q50", "relevant_doc_ids": ["gone"]}], index)
        assert plan.unresolved == [{"id": "q50", "doc_id": "gone"}]

    def test_already_migrated_item_is_untouched(self):
        index = index_from_rows(ROWS)
        items = [{"id": "q1", "relevant_docs": [{"title": "Cloud Code六个小技巧"}]}]
        plan = build_plan(items, index)
        assert plan.items[0] == items[0]
        assert plan.skipped == 1

    def test_turns_are_converted_per_turn(self):
        index = index_from_rows(ROWS)
        items = [{
            "id": "m001",
            "turns": [
                {"question": "第一问", "relevant_doc_ids": ["id-cc2"]},
                {"question": "第二问", "relevant_doc_ids": []},
            ],
        }]
        plan = build_plan(items, index)
        turns = plan.items[0]["turns"]
        assert turns[0]["relevant_docs"] == [{"title": "Cloud Code六个小技巧"}]
        assert "relevant_doc_ids" not in turns[0]
        assert turns[1]["relevant_docs"] == []
        assert plan.converted == 2

    def test_turn_unresolved_is_located(self):
        index = index_from_rows(ROWS)
        items = [{"id": "m002", "turns": [{"question": "x", "relevant_doc_ids": ["gone"]}]}]
        plan = build_plan(items, index)
        assert plan.unresolved == [{"id": "m002#turn1", "doc_id": "gone"}]


class TestRoundTrip:
    def test_refs_resolve_back_to_original_ids(self):
        """迁移后的题集必须解析回同一批 id，否则就是把标注弄丢了。"""
        index = index_from_rows(ROWS)
        original = [
            {"id": "q1", "relevant_doc_ids": ["id-cc1"]},
            {"id": "s01", "relevant_doc_ids": ["id-pdf-a", "id-pdf-b"]},
        ]
        migrated = build_plan(original, index).items
        resolved, problems = resolve_items(migrated, index)

        assert problems == []
        assert resolved[0]["relevant_doc_ids"] == ["id-cc1"]
        assert sorted(resolved[1]["relevant_doc_ids"]) == ["id-pdf-a", "id-pdf-b"]


def test_apply_plan_preserves_unicode(tmp_path):
    index = index_from_rows(ROWS)
    plan = build_plan([{"id": "q1", "question": "中文问题", "relevant_doc_ids": ["id-cc2"]}], index)
    path = tmp_path / "set.json"
    apply_plan(plan.items, str(path))

    text = path.read_text(encoding="utf-8")
    assert "中文问题" in text and "\\u" not in text
