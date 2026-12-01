"""一期 1.1 一次性迁移:agent_sessions 增加 core_intent 意图锚点三列。

core_intent 是意图锚点的查询镜像(checkpoint 是唯一真相源);
intent_version 每次意图变更 +1;intent_versions 是变更历史快照(JSON 数组)。

SQLite 不支持优雅加列,脚本按幂等方式执行:列已存在就跳过。
运行方式(backend 目录下):
  .venv\\Scripts\\python.exe scripts\\migrate_core_intent.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import settings  # noqa: E402  P11: 先缓存健康 pydantic
from app.db.session import SessionLocal  # noqa: E402

from sqlalchemy import text  # noqa: E402

COLUMNS = (
    ("core_intent", "TEXT"),
    ("intent_version", "INTEGER DEFAULT 0"),
    ("intent_versions", "TEXT"),
)

db = SessionLocal()
try:
    cols = [row[1] for row in db.execute(text("PRAGMA table_info(agent_sessions)")).fetchall()]
    for name, ddl in COLUMNS:
        if name in cols:
            print(f"列已存在,跳过:{name}")
            continue
        db.execute(text(f"ALTER TABLE agent_sessions ADD COLUMN {name} {ddl}"))
        db.commit()
        print(f"已添加 agent_sessions.{name}")
finally:
    db.close()
