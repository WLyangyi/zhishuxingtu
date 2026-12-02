# -*- coding: utf-8 -*-
"""CI 提醒：改了 agent 却没提交新的评测记录。

为什么需要：门禁是"记录型"的——它只校验提交上来的 record。改了 agent 却不提交新
record，CI 会全绿，而这绿是假的。这里不阻断（紧急修复不能被卡），只打警告。

用法（CI 里由 workflow 传 base ref）：
    python scripts/check_eval_records_freshness.py --base origin/main
    python scripts/check_eval_records_freshness.py --base HEAD~1
退出码恒为 0（只提醒）；真正的拦截交给 eval_gate_v2。
"""
import argparse
import subprocess
import sys

AGENT_PATHS = (
    "backend/app/services/agent/",
    "backend/app/services/tools/",
    "backend/app/prompts",
)
RECORD_DIR = "backend/eval/reports/"
RECORD_SUFFIX = ".record.json"


def changed_files(base: str) -> list:
    """取 base...HEAD 的变更文件；base 不存在（如浅克隆）时返回空表并提示。"""
    try:
        out = subprocess.run(
            ["git", "diff", "--name-only", f"{base}...HEAD"],
            capture_output=True, text=True, check=True, timeout=60,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError):
        print(f"[跳过] 无法比对 {base}（浅克隆或非 git 环境）")
        return []
    return [line.strip() for line in out.stdout.splitlines() if line.strip()]


def classify(paths: list) -> dict:
    agent = [p for p in paths if p.startswith(AGENT_PATHS)]
    records = [p for p in paths if p.startswith(RECORD_DIR) and p.endswith(RECORD_SUFFIX)]
    baselines = [p for p in records if "/baseline-" in p or "baseline" in p]
    return {"agent": agent, "records": records, "baselines": baselines}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--strict", action="store_true", help="缺记录时返回 1（默认只警告）")
    args = ap.parse_args()

    paths = changed_files(args.base)
    if not paths:
        return 0
    result = classify(paths)
    agent, records = result["agent"], result["records"]

    print(f"变更文件 {len(paths)} 个：agent 相关 {len(agent)}、评测记录 {len(records)}")
    if not agent:
        print("未触碰 agent 代码，无需新记录")
        return 0
    for path in agent[:10]:
        print(f"  agent: {path}")

    if records:
        print(f"已提交 {len(records)} 份新记录，门禁可比对")
        return 0

    message = (
        "改了 agent 代码但没有提交新的评测记录：CI 会绿，但绿的只是「没人提交新记录」。"
        "请本地跑 eval/run_retrieval_eval.py + scripts/run_core_eval.py 并提交 *.record.json。"
    )
    # GitHub Actions 注解语法；本地跑时这行只是普通输出
    print(f"::warning title=评测记录缺失::{message}")
    print(f"[警告] {message}")
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
