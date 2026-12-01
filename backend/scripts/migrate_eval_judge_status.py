# -*- coding: utf-8 -*-
"""给 eval_runs 补裁判状态列，并回填历史记录。

为什么需要：`metrics_json` 里 faithfulness 为 null 的记录共 1254 条，其中 922 条是
`--skip-judge` 轮次，182 条是真实裁判轮次。后者无法判断是"裁判报错"还是"没跑到"，
按题聚合找弱项时只能整批丢掉，等于放弃了 182 条本来有诊断价值的样本。

历史数据没有保存错误信息，回填只能做保守推断（见 judge_status.classify_legacy_judge_status）：
  judge 标识缺失        → legacy_unknown
  skip-judge            → skipped
  有标识 + 主指标有分    → ok（0.0 也算有分）
  有标识 + 主指标为 null → unknown_no_score（不武断认定为失败）

幂等：ALTER TABLE 前用 PRAGMA 探测列，回填只处理 judge_status 为 NULL 的行。
运行（backend 目录，先停后端）：
    .venv\\Scripts\\python.exe scripts/migrate_eval_judge_status.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text  # noqa: E402

from app.core.config import settings  # noqa: E402,F401
from app.models.eval import EvalRun  # noqa: E402,F401  （保证新列注册进 metadata）
from app.services.llm.judge_status import (  # noqa: E402
    ALL_METRICS,
    classify_legacy_judge_status,
)

COLUMNS = (
    ("judge_status", "VARCHAR(20)"),
    ("judge_model", "VARCHAR(64)"),
    ("judge_errors", "TEXT"),
)


def _has_column(db, table: str, column: str) -> bool:
    cols = db.execute(text(f"PRAGMA table_info({table})")).fetchall()
    return any(c[1] == column for c in cols)


def ensure_columns(db) -> list:
    added = []
    for name, ddl in COLUMNS:
        if not _has_column(db, "eval_runs", name):
            db.execute(text(f"ALTER TABLE eval_runs ADD COLUMN {name} {ddl}"))
            added.append(name)
            print(f"已添加列:eval_runs.{name}")
        else:
            print(f"列已存在,跳过:{name}")
    db.commit()
    return added


def backfill(db) -> dict:
    """回填 judge_status / judge_model / judge_errors；只处理未回填的行。"""
    rows = db.execute(text(
        "SELECT id, metrics_json FROM eval_runs WHERE judge_status IS NULL"
    )).fetchall()

    counts = {}
    for row_id, metrics_json in rows:
        try:
            metrics = json.loads(metrics_json or "{}")
        except (TypeError, ValueError):
            metrics = {}

        judge_label = metrics.get("judge")
        status, errors = classify_legacy_judge_status(
            judge_label, {k: metrics.get(k) for k in ALL_METRICS if k in metrics}
        )
        db.execute(
            text(
                "UPDATE eval_runs SET judge_status = :s, judge_model = :m, "
                "judge_errors = :e WHERE id = :i"
            ),
            {
                "s": status,
                "m": None if status == "skipped" else judge_label,
                "e": json.dumps(errors, ensure_ascii=False) if errors else None,
                "i": row_id,
            },
        )
        counts[status] = counts.get(status, 0) + 1

    db.commit()
    return counts


if __name__ == "__main__":
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        ensure_columns(db)
        result = backfill(db)
        print("回填结果:", result or "没有待回填记录")
        total = db.execute(text("SELECT count(*) FROM eval_runs")).scalar()
        print(f"eval_runs 总记录:{total}")
    finally:
        db.close()
