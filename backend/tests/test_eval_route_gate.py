# -*- coding: utf-8 -*-
"""路由门禁的基线选取:验证索引优先于 mtime,且与 eval_gate 共用同一索引。"""
import importlib.util
import json
import os

BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_gate():
    path = os.path.join(BACKEND_ROOT, "eval", "eval_route_gate.py")
    spec = importlib.util.spec_from_file_location("eval_route_gate_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_summary(tmp_path, name, judge, routing):
    target = tmp_path / name
    target.write_text(json.dumps({"judge": judge, "routing_accuracy": routing}), encoding="utf-8")
    return target


def test_route_index_overrides_mtime(tmp_path, monkeypatch):
    gate = _load_gate()
    monkeypatch.setattr(gate, "REPORT_DIR", str(tmp_path))
    _write_summary(tmp_path, "2026-10-27-comparison.json", "glm", 1.0)
    newer = _write_summary(tmp_path, "2026-11-27-comparison.json", "skip-judge", 1.0)
    os.utime(newer, (2_000_000_000, 2_000_000_000))
    (tmp_path / "baseline-index.json").write_text(
        json.dumps({"baseline": "2026-10-27-comparison.json"}), encoding="utf-8"
    )
    chosen = gate.latest_eval_summary()
    assert chosen.endswith("2026-10-27-comparison.json")


def test_route_index_missing_target_fails_loudly(tmp_path, monkeypatch):
    gate = _load_gate()
    monkeypatch.setattr(gate, "REPORT_DIR", str(tmp_path))
    _write_summary(tmp_path, "2026-10-27-comparison.json", "glm", 1.0)
    (tmp_path / "baseline-index.json").write_text(
        json.dumps({"baseline": "nope.json"}), encoding="utf-8"
    )
    try:
        gate.latest_eval_summary()
    except FileNotFoundError:
        return
    raise AssertionError("索引指向不存在的基线时应抛 FileNotFoundError")


def test_route_no_index_falls_back_to_mtime(tmp_path, monkeypatch):
    gate = _load_gate()
    monkeypatch.setattr(gate, "REPORT_DIR", str(tmp_path))
    _write_summary(tmp_path, "2026-10-27-comparison.json", "glm", 1.0)
    chosen = gate.latest_eval_summary()
    assert chosen.endswith("2026-10-27-comparison.json")
