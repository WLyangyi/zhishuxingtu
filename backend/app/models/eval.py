from sqlalchemy import Column, Index, Integer, String, Text

from app.db.base import Base, TimestampMixin, generate_uuid


class EvalSet(Base, TimestampMixin):
    __tablename__ = "eval_sets"
    __table_args__ = (Index("idx_eval_sets_category", "category"),)

    id = Column(String(36), primary_key=True, default=generate_uuid)
    eval_id = Column(String(20), index=True)  # 外部编号 q001...
    question = Column(Text)
    expected_answer = Column(Text)
    relevant_doc_ids = Column(Text)  # JSON 数组字符串
    category = Column(String(50))


class EvalRun(Base, TimestampMixin):
    __tablename__ = "eval_runs"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    eval_set_id = Column(String(36), index=True)  # 关联 eval_sets.id
    agent_version = Column(String(50), default="agent-v1")  # baseline / agent-v1
    metrics_json = Column(Text)  # JSON: {recall@k, faithfulness, answer_relevancy, ...}
    # 裁判状态：把「没有分数」拆成跳过/不适用/失败，避免失败样本被当成缺失值静默丢弃。
    # ok / partial / error / not_applicable / skipped / legacy_unknown / unknown_no_score
    judge_status = Column(String(20), index=True)
    judge_model = Column(String(64))  # 裁判标识，便于不解析 metrics_json 直接分组
    judge_errors = Column(Text)  # JSON: {指标名: 错误摘要}，legacy 记录只有推断说明
