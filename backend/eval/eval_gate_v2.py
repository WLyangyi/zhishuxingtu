# -*- coding: utf-8 -*-
"""三层评测门禁（retrieval / core / adversarial）：读记录信封，按层判定放行。

与老 `eval_gate.py` 的区别：
- 老门禁读 run_eval 的 comparison 摘要（单层、50 题主集、带裁判指标）；
- 新门禁读 `run_record.py` 的信封，按层比，支持多集命名空间，
  带宽随样本量走（小集子允许更大抖动），并支持 `--report-only` 灰度。

用法：
    python eval/eval_gate_v2.py                    # 所有有记录的层都判
    python eval/eval_gate_v2.py --layer core
    python eval/eval_gate_v2.py --report-only      # 只报告不阻断（灰度期）
    python eval/eval_gate_v2.py --baseline eval/reports/baseline-core.record.json

退出码：0 = 达标（或 report-only）；1 = 有不达标项或数据缺失。
"""
import argparse
import glob
import json
import math
import os
import sys
from typing import Any, Dict, List, Optional

REPORT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports")
BASELINE_INDEX = os.path.join(REPORT_DIR, "baseline-index-v2.json")

# 每层的绝对下限：低于它就是"本来就差"，与基线无关
LAYER_FLOORS: Dict[str, Dict[str, float]] = {
    "retrieval": {"recall": 0.95, "full_cite": 0.70},
    "core": {"pass_rate": 0.85},
    "adversarial": {"pass_rate": 1.0},
}

# 静态回退上限（绝对百分点）。实际允许回退取 max(静态值, 2×标准误)，
# 因为 20 题集子单题就 5 个点，固定阈值会把正常抖动判成退化。
STATIC_REGRESSION: Dict[str, Dict[str, float]] = {
    "retrieval": {"recall": 0.02, "full_cite": 0.08},
    "core": {"pass_rate": 0.05},
    "adversarial": {"pass_rate": 0.0},
}


def stderr_of_rate(p: Optional[float], n: int) -> float:
    if not p or n <= 0:
        return 0.0
    return math.sqrt(max(p * (1 - p), 0.0) / n)


def load_json(path: str) -> Dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def baseline_for(layer: str) -> Optional[str]:
    """基线走显式索引，不按 mtime 猜（会误拿 skip-judge 或消融记录）。"""
    if not os.path.exists(BASELINE_INDEX):
        return None
    index = load_json(BASELINE_INDEX)
    target = (index.get("layers") or {}).get(layer)
    if not target:
        return None
    resolved = os.path.join(REPORT_DIR, target)
    return resolved if os.path.exists(resolved) else None


def latest_record(layer: str) -> Optional[str]:
    paths = glob.glob(os.path.join(REPORT_DIR, f"*{layer}*.record.json"))
    paths = [p for p in paths if "baseline" not in os.path.basename(p)]
    if not paths:
        return None
    return max(paths, key=os.path.getmtime)


def judge_layer(
    record: Dict[str, Any],
    baseline: Optional[Dict[str, Any]],
    report_only: bool,
) -> List[str]:
    layer = record.get("layer") or "unknown"
    metrics = record.get("metrics") or {}
    n = int(record.get("n") or 0)
    floors = LAYER_FLOORS.get(layer, {})
    failures: List[str] = []

    print(f"\n=== 层 {layer}  集 {os.path.basename(record.get('set') or '-')}  n={n} ===")
    print("| 指标 | 实测 | 下限 | 结果 |")
    print("|---|---|---|---|")
    for key, floor in floors.items():
        value = metrics.get(key)
        if value is None:
            print(f"| {key} | 无数据 | {floor:.2f} | 未通过 |")
            failures.append(f"{key}(无数据)")
            continue
        ok = value >= floor
        print(f"| {key} | {value:.3f} | {floor:.2f} | {'通过' if ok else '未通过'} |")
        if not ok:
            failures.append(f"{key}={value:.3f}<{floor:.2f}")

    if baseline:
        base_metrics = baseline.get("metrics") or {}
        base_n = int(baseline.get("n") or 0)
        print(f"\n基线: {os.path.basename(baseline.get('_path') or '')}")
        print("| 指标 | 基线 | 本次 | 允许回退 | 结果 |")
        print("|---|---|---|---|---|")
        for key, static_limit in (STATIC_REGRESSION.get(layer) or {}).items():
            base_value = base_metrics.get(key)
            cur_value = metrics.get(key)
            if base_value is None or cur_value is None:
                print(f"| {key} | — | — | — | 跳过(无数据) |")
                continue
            # 带宽随样本量走：σ 用基线口径算，取 2σ 与静态值里更宽的那个
            limit = max(static_limit, 2 * stderr_of_rate(base_value, base_n))
            drop = base_value - cur_value
            ok = drop <= limit + 1e-9
            print(
                f"| {key} | {base_value:.3f} | {cur_value:.3f} | {limit:.3f} "
                f"| {'通过' if ok else '未通过'} |"
            )
            if not ok:
                failures.append(f"{key}(回退{drop:+.3f}>{limit:.3f})")

    if failures and report_only:
        print(f"[report-only] {len(failures)} 项不达标（不阻断）: " + "、".join(failures))
        return []
    return failures


def main() -> int:
    ap = argparse.ArgumentParser(description="三层评测门禁")
    ap.add_argument("--layer", default="", help="只判某层，逗号分隔；默认自动发现")
    ap.add_argument("--record", default="", help="指定某层的记录文件（单层模式下用）")
    ap.add_argument("--baseline", default="", help="指定基线记录文件，覆盖索引")
    ap.add_argument("--report-only", action="store_true", help="只报告不阻断（灰度期）")
    args = ap.parse_args()

    layers = [x.strip() for x in args.layer.split(",") if x.strip()]
    if not layers:
        layers = [name for name in LAYER_FLOORS if glob.glob(os.path.join(REPORT_DIR, f"*{name}*.record.json"))]
    if not layers:
        print(f"[门禁失败] {REPORT_DIR} 下没有任何 *.record.json，先跑 retrieval/core 层")
        return 1

    all_failures: List[str] = []
    judged = 0
    for layer in layers:
        record_path = args.record if (args.record and len(layers) == 1) else latest_record(layer)
        if not record_path:
            print(f"\n=== 层 {layer} ===\n[跳过] 没有找到记录文件")
            continue
        record = load_json(record_path)
        baseline = None
        base_path = args.baseline or baseline_for(layer)
        if base_path:
            baseline = load_json(base_path)
            baseline["_path"] = base_path
        print(f"\n记录: {os.path.basename(record_path)}  生成: {record.get('generated_at')}")
        all_failures += judge_layer(record, baseline, args.report_only)
        judged += 1

    print("")
    if judged == 0:
        print("[门禁失败] 没有任何层被判定")
        return 1
    if all_failures:
        print(f"[门禁未通过] {len(all_failures)} 项: " + "、".join(all_failures))
        return 1
    print("[门禁通过] 所有层达到下限，且未超出允许回退")
    return 0


if __name__ == "__main__":
    sys.exit(main())
