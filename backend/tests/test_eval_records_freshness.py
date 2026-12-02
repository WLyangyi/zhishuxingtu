# -*- coding: utf-8 -*-
"""「改了 agent 却没交新记录」分类逻辑测试（纯函数，不碰 git 与网络）。"""
import importlib.util
import os

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location(
    "freshness", os.path.join(BACKEND, "scripts", "check_eval_records_freshness.py")
)
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


def test_agent_change_without_record_is_flagged():
    result = mod.classify(["backend/app/services/agent/nodes.py", "README.md"])
    assert result["agent"] and not result["records"]


def test_agent_change_with_record_passes():
    result = mod.classify([
        "backend/app/services/agent/nodes.py",
        "backend/eval/reports/v2_core.record.json",
    ])
    assert result["agent"] and result["records"]
    assert result["baselines"] == []


def test_agent_change_with_only_baseline_counts_as_record():
    result = mod.classify([
        "backend/app/services/tools/search_tools.py",
        "backend/eval/reports/baseline-core-20261203.record.json",
    ])
    assert result["records"] and result["baselines"]


def test_frontend_change_is_ignored():
    result = mod.classify(["frontend/src/views/AIAssistant.vue"])
    assert not result["agent"] and not result["records"]


def test_prompts_path_is_covered():
    result = mod.classify(["backend/app/prompts/rag_prompt.py"])
    assert result["agent"]


def test_non_record_json_is_not_counted():
    result = mod.classify([
        "backend/app/services/agent/graph.py",
        "backend/eval/reports/v2_core.json",
    ])
    assert not result["records"]
