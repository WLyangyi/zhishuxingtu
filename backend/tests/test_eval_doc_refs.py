# -*- coding: utf-8 -*-
"""评测题目的文档引用：从 uuid 换成可移植的稳定键（原文链接 / 标题）。

为什么：`relevant_doc_ids` 存的是 note 的 uuid，换机器重建知识库后全部失效；
更糟的是失效是静默的 —— q050 曾把一篇编码损坏的垃圾笔记当依据，笔记一旦删除，
这条题不会报错，只会永远算出错误的 recall。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.eval_doc_refs import (
    extract_source_url,
    index_from_rows,
    note_ref,
    resolve_items,
    resolve_refs,
)


ROWS = [
    ("id-cc1", "15个Cloud Code实用技巧与优化方法", "正文…\n\n> 原文链接: https://example.com/cc-1\n"),
    ("id-cc2", "Cloud Code六个小技巧", "正文…"),
    ("id-pdf-a", "Test PDF", "同一批导入的 A"),
    ("id-pdf-b", "Test PDF", "同一批导入的 B"),
    ("id-empty", "空白笔记", ""),
]


class TestExtractSourceUrl:
    def test_reads_url_from_footer(self):
        assert extract_source_url("正文\n\n> 原文链接: https://a.com/x\n") == "https://a.com/x"

    def test_handles_fullwidth_colon(self):
        assert extract_source_url("> 原文链接：https://b.com/y") == "https://b.com/y"

    def test_returns_none_without_footer(self):
        assert extract_source_url("只是正文，没有来源") is None
        assert extract_source_url("") is None


class TestNoteRef:
    def test_prefers_url_when_available(self):
        ref = note_ref({"title": "标题", "content": "> 原文链接: https://a.com/x"})
        assert ref == {"title": "标题", "source_url": "https://a.com/x"}

    def test_title_only_when_no_url(self):
        ref = note_ref({"title": "标题", "content": "正文"})
        assert ref == {"title": "标题"}


class TestResolveRefs:
    def test_resolve_by_url(self):
        index = index_from_rows(ROWS)
        ids, missing, _ = resolve_refs([{"title": "任意", "source_url": "https://example.com/cc-1"}], index)
        assert ids == ["id-cc1"]
        assert missing == []

    def test_resolve_by_title(self):
        index = index_from_rows(ROWS)
        ids, missing, _ = resolve_refs([{"title": "Cloud Code六个小技巧"}], index)
        assert ids == ["id-cc2"]
        assert missing == []

    def test_duplicate_title_resolves_to_all_matches(self):
        """同名笔记内容一致，任何一篇命中都算召回，不应二选一。"""
        index = index_from_rows(ROWS)
        ids, missing, ambiguous = resolve_refs([{"title": "Test PDF"}], index)
        assert sorted(ids) == ["id-pdf-a", "id-pdf-b"]
        assert missing == []
        assert ambiguous["Test PDF"] == ["id-pdf-a", "id-pdf-b"]

    def test_missing_ref_is_reported_not_dropped(self):
        index = index_from_rows(ROWS)
        ids, missing, _ = resolve_refs([{"title": "已删除的笔记"}], index)
        assert ids == []
        assert missing == [{"title": "已删除的笔记"}]

    def test_url_miss_falls_back_to_title(self):
        """笔记重建后摘要有变、标题还在时，不该判定为失效。"""
        index = index_from_rows(ROWS)
        ids, missing, _ = resolve_refs(
            [{"title": "Cloud Code六个小技巧", "source_url": "https://example.com/old"}], index
        )
        assert ids == ["id-cc2"]
        assert missing == []


class TestResolveItems:
    def test_injects_relevant_doc_ids(self):
        index = index_from_rows(ROWS)
        items = [{"id": "q001", "question": "问", "relevant_docs": [{"title": "Test PDF"}]}]
        resolved, problems = resolve_items(items, index)
        assert sorted(resolved[0]["relevant_doc_ids"]) == ["id-pdf-a", "id-pdf-b"]
        assert problems == []

    def test_empty_refs_stay_empty(self):
        index = index_from_rows(ROWS)
        resolved, problems = resolve_items([{"id": "q046", "relevant_docs": []}], index)
        assert resolved[0]["relevant_doc_ids"] == []
        assert problems == []

    def test_missing_ref_surfaces_as_problem(self):
        index = index_from_rows(ROWS)
        items = [{"id": "q050", "relevant_docs": [{"title": "垃圾笔记"}]}]
        resolved, problems = resolve_items(items, index)
        assert resolved[0]["relevant_doc_ids"] == []
        assert problems == [{"id": "q050", "missing": [{"title": "垃圾笔记"}]}]

    def test_duplicate_title_becomes_one_group(self):
        """同名笔记归入同一组：召回时命中任一即可，不能把分母翻倍。"""
        index = index_from_rows(ROWS)
        items = [{"id": "s01", "relevant_docs": [{"title": "Test PDF"}]}]
        resolved, _ = resolve_items(items, index)
        assert resolved[0]["relevant_doc_groups"] == [["id-pdf-a", "id-pdf-b"]]

    def test_distinct_refs_are_separate_groups(self):
        index = index_from_rows(ROWS)
        items = [{"id": "q049", "relevant_docs": [
            {"title": "15个Cloud Code实用技巧与优化方法"},
            {"title": "Cloud Code六个小技巧"},
        ]}]
        resolved, _ = resolve_items(items, index)
        assert resolved[0]["relevant_doc_groups"] == [["id-cc1"], ["id-cc2"]]

    def test_legacy_item_without_refs_keeps_ids(self):
        """兼容尚未迁移的题集：没有 relevant_docs 时按原 id 使用，但要给出提示。"""
        index = index_from_rows(ROWS)
        items = [{"id": "q001", "relevant_doc_ids": ["id-cc2"]}]
        resolved, problems = resolve_items(items, index)
        assert resolved[0]["relevant_doc_ids"] == ["id-cc2"]
        assert problems == []
        assert resolved[0].get("_legacy_doc_ids") is True
