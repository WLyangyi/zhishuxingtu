# -*- coding: utf-8 -*-
"""召回指标。

为什么不直接用「命中 id 数 / 标注 id 数」：库里存在重复导入的同名笔记
（例如两篇《5月10日科技行业动态与产品发布》，内容略有差异）。它们对题目而言是
等价证据，检索命中任意一篇就应该算召回成功。用扁平 id 列表计算时，命中一篇只得 0.5，
指标会因"库里有重复"而虚低。

所以标注解析成「分组」形式：一个 ref 对应一组候选 id，命中组内任意一个即算覆盖；
recall = 覆盖组数 / 总组数。题集没有分组信息时退回旧的扁平口径。
"""
from typing import List, Optional, Sequence


def _covered(pool: set, relevant_ids: Sequence[str], groups: Optional[List[List[str]]]) -> tuple:
    if groups:
        return sum(1 for group in groups if pool & set(group)), len(groups)
    return len(pool & set(relevant_ids or [])), len(relevant_ids or [])


def recall_at_k(
    retrieved_ids: List[str],
    relevant_ids: List[str],
    k: int,
    groups: Optional[List[List[str]]] = None,
) -> Optional[float]:
    """相关文档在前 k 检索结果中的覆盖率。无相关文档(edge_case)返回 None。"""
    pool = set(retrieved_ids[:k])
    covered, total = _covered(pool, relevant_ids, groups)
    if not total:
        return None
    return covered / total


def agent_recall(
    retrieved_ids: List[str],
    relevant_ids: List[str],
    groups: Optional[List[List[str]]] = None,
) -> Optional[float]:
    """Agent 多步检索按累计去重证据池算召回；TOP_K 只约束单次 search_notes。"""
    pool = set(retrieved_ids)
    covered, total = _covered(pool, relevant_ids, groups)
    if not total:
        return None
    return covered / total
