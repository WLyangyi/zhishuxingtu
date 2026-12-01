# -*- coding: utf-8 -*-
"""裁判结果状态归因。

问题：`eval_runs.metrics_json` 只有一个 score 字段，裁判失败、跳过裁判、该侧没有答案
三种情况全落成 `null`，历史数据里 182 条真实裁判轮次的 faithfulness 为 null，
既无法判断是不是裁判故障，也不能在聚合时正确剔除。

这里把「没有分数」拆成四个可区分状态：
  ok             所有本应打分的指标都有分（0 分也算有分）
  partial        主指标（faithfulness / relevancy）有分，次要指标（context_recall /
                 answer_coverage）缺分，指标仍可用但要标注
  error          主指标缺分，本轮该侧不可用于质量判断
  not_applicable 该侧没有答案，压根没调用裁判（不是故障）
  skipped        本轮未启用裁判（--skip-judge）
"""
from typing import Any, Dict, Optional, Tuple

STATUS_OK = "ok"
STATUS_PARTIAL = "partial"
STATUS_ERROR = "error"
STATUS_NOT_APPLICABLE = "not_applicable"
STATUS_SKIPPED = "skipped"
# 迁移历史数据专用：裁判跑过、但当时没记错误信息，只能标注"没有分数"
STATUS_UNKNOWN_NO_SCORE = "unknown_no_score"
# 迁移历史数据专用：老记录连裁判标识都没有
STATUS_LEGACY_UNKNOWN = "legacy_unknown"

PRIMARY_METRICS = ("faithfulness", "relevancy")
SECONDARY_METRICS = ("context_recall", "answer_coverage")
ALL_METRICS = PRIMARY_METRICS + SECONDARY_METRICS

SKIP_JUDGE_LABELS = {"", "skip-judge", "none", "null"}


def _is_skipped(judge_desc: Optional[str]) -> bool:
    return (judge_desc or "").strip().lower() in SKIP_JUDGE_LABELS


def summarize_judge_status(
    metrics: Dict[str, Any],
    judge_desc: Optional[str],
    errors: Optional[Dict[str, str]] = None,
) -> Tuple[str, Dict[str, str]]:
    """根据单侧指标与裁判错误信息给出状态。

    metrics 里「键不存在」表示该指标不适用（例如没有答案、没有标准答案），
    「键存在但值为 None」表示裁判调用了却没给出分数 —— 这是失败。
    """
    if _is_skipped(judge_desc):
        return STATUS_SKIPPED, {}

    clean_errors = {k: str(v) for k, v in (errors or {}).items() if v}
    applicable = [m for m in ALL_METRICS if m in metrics]
    if not applicable:
        return STATUS_NOT_APPLICABLE, {}

    missing = [m for m in applicable if metrics.get(m) is None]
    if not missing:
        return STATUS_OK, clean_errors

    if all(m in SECONDARY_METRICS for m in missing):
        return STATUS_PARTIAL, clean_errors

    # 主指标缺分但裁判没留错误信息，也要标成失败并写明是哪个指标
    for m in missing:
        clean_errors.setdefault(m, "裁判未返回分数")
    return STATUS_ERROR, clean_errors


def classify_legacy_judge_status(
    judge_label: Optional[str],
    metrics: Dict[str, Any],
) -> Tuple[str, Dict[str, Any]]:
    """迁移历史记录时用：老数据没存错误信息，只能按已有标识做保守推断。

    - 没有 judge 标识：无法判断是否跑过裁判 → legacy_unknown
    - skip-judge：确实跳过 → skipped
    - 有裁判标识且主指标有分（含 0.0）→ ok
    - 有裁判标识但主指标为 null → unknown_no_score（不武断认定为失败）
    """
    label = (judge_label or "").strip().lower()
    if not label:
        return STATUS_LEGACY_UNKNOWN, {}
    if label in SKIP_JUDGE_LABELS:
        return STATUS_SKIPPED, {}

    primary = [m for m in PRIMARY_METRICS if m in metrics]
    if not primary:
        return STATUS_LEGACY_UNKNOWN, {}
    missing = [m for m in primary if metrics.get(m) is None]
    if not missing:
        return STATUS_OK, {}
    return STATUS_UNKNOWN_NO_SCORE, {
        "_legacy": "历史记录未保存裁判错误信息，仅有空分数：" + ", ".join(missing)
    }
