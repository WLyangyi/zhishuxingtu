# -*- coding: utf-8 -*-
"""三层门禁的判定逻辑测试（纯函数，不连 DB、不调模型）。

门禁本身出错比评测出错更糟：放行退化或误拦正常抖动，都会让人不再信它。
"""
import importlib.util
import json
import os

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location("eval_gate_v2", os.path.join(BACKEND, "eval", "eval_gate_v2.py"))
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)


def record(layer="core", pass_rate=0.935, n=31):
    return {"layer": layer, "n": n, "metrics": {"pass_rate": pass_rate, "n": n}, "set": "x"}


def test_no_data_counts_as_failure():
    """指标缺失必须判不通过——裁判全挂时不能静默放行。"""
    rec = {"layer": "core", "n": 10, "metrics": {}}
    failures = gate.judge_layer(rec, None, report_only=False)
    assert failures and "pass_rate(无数据)" in failures[0]


def test_floor_blocks_bad_score():
    failures = gate.judge_layer(record(pass_rate=0.60), None, report_only=False)
    assert any("pass_rate" in f for f in failures)


def test_report_only_swallows_failures():
    """灰度期只报告不阻断：返回空列表，但打印仍要红。"""
    failures = gate.judge_layer(record(pass_rate=0.60), None, report_only=True)
    assert failures == []


def test_regression_bandwidth_grows_with_small_n():
    """小集子的允许回退必须更宽：20 题单题就 5 个点，固定 0.05 会天天误报。"""
    small = gate.stderr_of_rate(0.9, 20)
    large = gate.stderr_of_rate(0.9, 400)
    assert small > large
    assert round(2 * small, 3) > 0.05


def test_regression_within_bandwidth_passes():
    rec = record(pass_rate=0.90, n=31)
    base = record(pass_rate=0.935, n=31)
    base["_path"] = "baseline.json"
    failures = gate.judge_layer(rec, base, report_only=False)
    assert not any("回退" in f for f in failures)


def test_regression_beyond_bandwidth_fails():
    rec = record(pass_rate=0.60, n=31)
    base = record(pass_rate=0.935, n=31)
    base["_path"] = "baseline.json"
    failures = gate.judge_layer(rec, base, report_only=False)
    assert any("回退" in f for f in failures)


def test_baseline_index_is_explicit(tmp_path, monkeypatch):
    """基线必须走索引，不按 mtime 猜——猜会拿到 skip-judge 或消融记录。"""
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "baseline-index-v2.json").write_text(
        json.dumps({"layers": {"core": "not-there.record.json"}}), encoding="utf-8"
    )
    monkeypatch.setattr(gate, "REPORT_DIR", str(reports))
    monkeypatch.setattr(gate, "BASELINE_INDEX", str(reports / "baseline-index-v2.json"))
    assert gate.baseline_for("core") is None
