# -*- coding: utf-8 -*-
"""召回指标：同名笔记按组等价，避免重复导入把分母翻倍。"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.eval_recall import agent_recall, recall_at_k


class TestRecallAtK:
    def test_flat_ids_behaviour_unchanged(self):
        assert recall_at_k(["a", "b"], ["a"], 5) == 1.0
        assert recall_at_k(["b"], ["a"], 5) == 0.0

    def test_no_relevant_docs_returns_none(self):
        assert recall_at_k(["a"], [], 5) is None

    def test_duplicate_note_group_counts_once(self):
        """两篇同名笔记是等价证据，命中其中一篇就该满分，而不是 0.5。"""
        groups = [["id-a", "id-b"]]
        assert recall_at_k(["id-b", "x"], ["id-a", "id-b"], 5, groups=groups) == 1.0
        assert recall_at_k(["x"], ["id-a", "id-b"], 5, groups=groups) == 0.0

    def test_two_groups_hit_one_is_half(self):
        groups = [["id-a"], ["id-b"]]
        assert recall_at_k(["id-a"], ["id-a", "id-b"], 5, groups=groups) == 0.5

    def test_respects_k_window(self):
        groups = [["id-a"], ["id-b"]]
        assert recall_at_k(["x", "id-a", "id-b"], ["id-a", "id-b"], 2, groups=groups) == 0.5

    def test_empty_groups_falls_back_to_none(self):
        assert recall_at_k(["a"], [], 5, groups=[]) is None


class TestAgentRecall:
    def test_uses_full_pool_without_k(self):
        groups = [["id-a"], ["id-b"]]
        assert agent_recall(["x", "y", "z", "id-a", "id-b"], [], groups=groups) == 1.0

    def test_flat_fallback(self):
        assert agent_recall(["a"], ["a", "b"]) == 0.5
        assert agent_recall(["a"], []) is None
