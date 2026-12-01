# -*- coding: utf-8 -*-
"""eval_runs 裁判状态列迁移：加列幂等 + 历史记录保守回填。"""
import importlib.util
import json
import os
import sys

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _load_script():
    path = os.path.join(ROOT, "scripts", "migrate_eval_judge_status.py")
    spec = importlib.util.spec_from_file_location("migrate_eval_judge_status", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE eval_runs ("
            "id VARCHAR(36) PRIMARY KEY, eval_set_id VARCHAR(36), "
            "agent_version VARCHAR(50), metrics_json TEXT)"
        ))
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _insert(db, row_id, metrics):
    db.execute(
        text("INSERT INTO eval_runs (id, eval_set_id, agent_version, metrics_json) "
             "VALUES (:i, 'set-1', 'agent-v1', :m)"),
        {"i": row_id, "m": json.dumps(metrics, ensure_ascii=False)},
    )
    db.commit()


def test_ensure_columns_is_idempotent(db):
    script = _load_script()

    added = script.ensure_columns(db)
    assert set(added) == {"judge_status", "judge_model", "judge_errors"}

    assert script.ensure_columns(db) == []
    cols = {r[1] for r in db.execute(text("PRAGMA table_info(eval_runs)")).fetchall()}
    assert {"judge_status", "judge_model", "judge_errors"} <= cols


def test_backfill_classifies_legacy_rows(db):
    script = _load_script()
    script.ensure_columns(db)

    _insert(db, "r-skip", {"judge": "skip-judge", "faithfulness": None})
    _insert(db, "r-zero", {"judge": "glm / glm-5.3-flash", "faithfulness": 0.0, "answer_relevancy": 0.0})
    _insert(db, "r-null", {"judge": "glm / glm-5.3-flash", "faithfulness": None, "answer_relevancy": 0.8})
    _insert(db, "r-legacy", {"faithfulness": 0.6})

    counts = script.backfill(db)

    assert counts == {"skipped": 1, "ok": 1, "unknown_no_score": 1, "legacy_unknown": 1}

    rows = dict(db.execute(text(
        "SELECT id, judge_status FROM eval_runs"
    )).fetchall())
    assert rows["r-skip"] == "skipped"
    assert rows["r-zero"] == "ok"
    assert rows["r-null"] == "unknown_no_score"
    assert rows["r-legacy"] == "legacy_unknown"

    # 已回填的行不会被二次改写
    assert script.backfill(db) == {}


def test_backfill_records_legacy_reason(db):
    script = _load_script()
    script.ensure_columns(db)
    _insert(db, "r-null", {"judge": "glm / glm-5.3-flash", "faithfulness": None})

    script.backfill(db)

    errors = db.execute(text("SELECT judge_errors FROM eval_runs WHERE id='r-null'")).scalar()
    parsed = json.loads(errors)
    assert "faithfulness" in parsed["_legacy"]
