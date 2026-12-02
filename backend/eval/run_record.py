# -*- coding: utf-8 -*-
"""评测运行记录（run record）：把各层结果统一成一个可比对的信封。

为什么需要它：retrieval / core / full 三层产出的 JSON 形状不同（列表、带 problems
的行、带裁判分数的行），门禁没法直接比。这里统一成：

    {"layer": "core", "set": "eval/eval_set_v2.json", "set_version": "v2.0",
     "generated_at": "...", "n": 31, "metrics": {...}, "by_category": {...},
     "items": [...]}

门禁只认这个信封，跑批脚本负责产出。
"""
import json
import math
import os
from datetime import datetime
from typing import Any, Dict, List, Optional


def _rate(values: List[bool]) -> Optional[float]:
    if not values:
        return None
    return sum(1 for v in values if v) / len(values)


def stderr_of_rate(p: Optional[float], n: int) -> float:
    """比例指标的标准误：门禁带宽的下限依据。

    20 题的集子单题权重 5%，光靠生成抖动就能漂 5 个点；带宽必须随 n 走，
    否则要么过严（小集子天天红），要么过松（大集子退化拦不住）。
    """
    if not p or n <= 0:
        return 0.0
    return math.sqrt(max(p * (1 - p), 0.0) / n)


def build_record(
    layer: str,
    set_path: str,
    rows: List[Dict[str, Any]],
    set_version: str = "",
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    items = rows or []
    n = len(items)
    by_category: Dict[str, Dict[str, Any]] = {}

    if layer == "retrieval":
        recall = [bool(r.get("recall")) for r in items]
        full_cite = [bool(r.get("full_cite")) for r in items]
        metrics = {
            "recall": _rate(recall),
            "full_cite": _rate(full_cite),
            "n": n,
        }
        for row in items:
            cat = row.get("category") or "unknown"
            bucket = by_category.setdefault(cat, {"n": 0, "recall": 0, "full_cite": 0})
            bucket["n"] += 1
            bucket["recall"] += int(bool(row.get("recall")))
            bucket["full_cite"] += int(bool(row.get("full_cite")))
        for bucket in by_category.values():
            bucket["recall"] = bucket["recall"] / bucket["n"]
            bucket["full_cite"] = bucket["full_cite"] / bucket["n"]
    else:
        passed = [bool(r.get("passed")) for r in items]
        metrics = {"pass_rate": _rate(passed), "n": n}
        tokens = sum(int(r.get("tokens") or 0) for r in items)
        if tokens:
            metrics["tokens_total"] = tokens
            metrics["tokens_per_item"] = tokens // max(1, n)
        for row in items:
            cat = row.get("category") or "unknown"
            bucket = by_category.setdefault(cat, {"n": 0, "passed": 0})
            bucket["n"] += 1
            bucket["passed"] += int(bool(row.get("passed")))
        for bucket in by_category.values():
            bucket["pass_rate"] = bucket["passed"] / bucket["n"]

    record = {
        "layer": layer,
        "set": set_path,
        "set_version": set_version,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "n": n,
        "metrics": metrics,
        "by_category": by_category,
        "items": items,
    }
    if extra:
        record.update(extra)
    return record


def save_record(record: Dict[str, Any], path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(record, fh, ensure_ascii=False, indent=2)
    return os.path.abspath(path)
