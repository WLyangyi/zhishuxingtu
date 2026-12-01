# -*- coding: utf-8 -*-
"""裁判状态归因：把「没有分数」拆成跳过 / 不适用 / 裁判失败 / 部分失败。

背景：`eval_runs.metrics_json` 里 faithfulness 为 null 的记录有 1254 条，其中
922 条是 skip-judge、182 条是真实裁判轮次。后者到底是"裁判报错"还是"没跑到"
无从分辨，按题聚合找弱项时会把它们一起当缺失值丢掉。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.llm.judge_status import (
    classify_legacy_judge_status,
    summarize_judge_status,
)


class TestSummarizeJudgeStatus:
    def test_all_scores_present_is_ok(self):
        metrics = {"faithfulness": 0.9, "relevancy": 0.8,
                   "context_recall": 0.7, "answer_coverage": 0.6}
        status, errors = summarize_judge_status(metrics, "glm / glm-5.3-flash")
        assert status == "ok"
        assert errors == {}

    def test_zero_score_is_ok_not_error(self):
        """真 0 分必须仍是 ok：0 是有效评分，不能和裁判失败混为一谈。"""
        metrics = {"faithfulness": 0.0, "relevancy": 0.0}
        status, _ = summarize_judge_status(metrics, "glm / glm-5.3-flash")
        assert status == "ok"

    def test_skip_judge_is_skipped(self):
        status, errors = summarize_judge_status({}, "skip-judge")
        assert status == "skipped"
        assert errors == {}

    def test_primary_metric_failure_is_error_with_reason(self):
        metrics = {"faithfulness": None, "relevancy": 0.8}
        status, errors = summarize_judge_status(
            metrics, "glm / glm-5.3-flash", {"faithfulness": "JSON 解析失败"}
        )
        assert status == "error"
        assert errors["faithfulness"] == "JSON 解析失败"

    def test_secondary_metric_failure_is_partial(self):
        """context_recall / answer_coverage 缺失只降级为 partial，主指标仍然可用。"""
        metrics = {"faithfulness": 0.9, "relevancy": 0.8, "context_recall": None}
        status, errors = summarize_judge_status(
            metrics, "glm / glm-5.3-flash", {"context_recall": "超时"}
        )
        assert status == "partial"
        assert errors == {"context_recall": "超时"}

    def test_no_applicable_metric_is_not_applicable(self):
        """一侧压根没答案（没有调用裁判），不能算裁判失败。"""
        status, errors = summarize_judge_status({}, "glm / glm-5.3-flash")
        assert status == "not_applicable"
        assert errors == {}

    def test_none_score_without_error_message_still_error(self):
        """没有 error 文本也不能当 ok：分数是 None 就是没结果。"""
        status, _ = summarize_judge_status({"faithfulness": None}, "glm / glm-5.3-flash")
        assert status == "error"


class TestClassifyLegacy:
    def test_legacy_without_judge_label_is_unknown(self):
        status, _ = classify_legacy_judge_status(None, {"faithfulness": 0.0})
        assert status == "legacy_unknown"

    def test_legacy_zero_score_with_judge_label_is_ok(self):
        status, _ = classify_legacy_judge_status("glm / glm-5.3-flash", {"faithfulness": 0.0})
        assert status == "ok"

    def test_legacy_null_score_with_judge_label_is_unscored(self):
        """历史记录没留错误信息，只能标注"裁判跑了但没有分"，不能断言是失败。"""
        status, errors = classify_legacy_judge_status(
            "glm / glm-5.3-flash", {"faithfulness": None, "relevancy": 0.7}
        )
        assert status == "unknown_no_score"
        assert "faithfulness" in errors["_legacy"]

    def test_legacy_skip_judge_is_skipped(self):
        status, _ = classify_legacy_judge_status("skip-judge", {})
        assert status == "skipped"
