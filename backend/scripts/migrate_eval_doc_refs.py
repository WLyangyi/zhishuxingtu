# -*- coding: utf-8 -*-
"""把评测题集里的 uuid 引用迁移成稳定引用（原文链接 / 标题）。

背景：`relevant_doc_ids` 是 note 的 uuid，知识库一旦重建就全部失效，而且失效是静默的
（题目照跑，recall 永远算错）。q050 曾把一篇编码损坏的笔记当依据，笔记删除后这条题
不会报错，只会安静地给出错误结论。

迁移后每题写成：
    "relevant_docs": [{"title": "…", "source_url": "https://…"}]
运行期由 eval_doc_refs.resolve_items 解析回 note id。

对无法映射的 id 一律上报并拒绝写入，避免把"标注缺失"变成"没有相关文档"。
无相关文档的题（edge_case）写空数组，与解析失败区分开。

用法（backend 目录）：
    .venv\\Scripts\\python.exe scripts/migrate_eval_doc_refs.py            # 干跑，只报告
    .venv\\Scripts\\python.exe scripts/migrate_eval_doc_refs.py --apply    # 写回文件
"""
import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import settings  # noqa: E402,F401
from app.services.eval_doc_refs import build_note_index, resolve_items  # noqa: E402

EVAL_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "eval")
DEFAULT_FILES = (
    "eval_set_v1.json",
    "eval_set_similar_docs.json",
    "eval_set_web_v1.json",
    "multi_turn_set.json",
)


@dataclass
class Plan:
    items: List[Dict[str, Any]]
    unresolved: List[Dict[str, str]] = field(default_factory=list)
    skipped: int = 0
    converted: int = 0


def _convert_doc_ids(container: Dict[str, Any], index, plan: Plan, label: str) -> None:
    """把容器里的 relevant_doc_ids 就地替换成 relevant_docs，无法映射的记入计划。"""
    ids = container.get("relevant_doc_ids")
    if ids is None:
        return

    refs: List[Dict[str, str]] = []
    seen = set()
    for doc_id in ids:
        ref = index.by_id.get(doc_id)
        if not ref:
            plan.unresolved.append({"id": label, "doc_id": doc_id})
            continue
        key = (ref.get("title"), ref.get("source_url"))
        if key in seen:  # 同名同源的重复笔记折叠成一条引用
            continue
        seen.add(key)
        refs.append(ref)

    container.pop("relevant_doc_ids", None)
    container["relevant_docs"] = refs
    plan.converted += 1


def build_plan(items: List[Dict[str, Any]], index) -> Plan:
    """把每题的 relevant_doc_ids 换成 relevant_docs；已迁移的题原样保留。

    多轮题集的标注在 turn 级别，逐 turn 转换，未命中的记成 `m001#turn2` 便于定位。
    """
    plan = Plan(items=[])
    for item in items:
        new_item = dict(item)
        if "turns" in item:
            turns = []
            for i, turn in enumerate(item["turns"], 1):
                new_turn = dict(turn)
                _convert_doc_ids(new_turn, index, plan, f"{item.get('id')}#turn{i}")
                turns.append(new_turn)
            new_item["turns"] = turns
            plan.items.append(new_item)
            continue

        if "relevant_docs" in item:
            plan.skipped += 1
            plan.items.append(new_item)
            continue

        _convert_doc_ids(new_item, index, plan, str(item.get("id")))
        plan.items.append(new_item)
    return plan


def apply_plan(items: List[Dict[str, Any]], path: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(items, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def _load(path: str) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return data if isinstance(data, list) else data.get("items", [])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="写回文件；否则只干跑报告")
    ap.add_argument("files", nargs="*", default=list(DEFAULT_FILES))
    args = ap.parse_args()

    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        index = build_note_index(db)
    finally:
        db.close()

    exit_code = 0
    for name in args.files:
        path = name if os.path.isabs(name) else os.path.join(EVAL_DIR, name)
        items = _load(path)
        plan = build_plan(items, index)

        print(f"{os.path.basename(path)}: 共 {len(items)} 题，转换 {plan.converted}，已迁移 {plan.skipped}")
        if plan.unresolved:
            exit_code = 1
            print(f"  [拒绝写入] {len(plan.unresolved)} 个 id 无法映射到现有笔记：")
            for miss in plan.unresolved[:10]:
                print(f"    {miss['id']} -> {miss['doc_id']}")
            continue

        if not args.apply:
            continue

        apply_plan(plan.items, path)

        # 写完立刻用运行时路径回读，确保解析回来不丢标注
        resolved, problems = resolve_items(_load(path), index)
        if problems:
            exit_code = 1
            print(f"  [校验失败] 迁移后仍有 {len(problems)} 题引用解析不到")
            continue
        empty = [r["id"] for r in resolved if not r["relevant_doc_ids"] and r.get("relevant_docs")]
        print(f"  已写入；解析校验通过{('，注意空解析题: ' + ', '.join(empty)) if empty else ''}")

    if not args.apply:
        print("\n干跑结束，加 --apply 写回。")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
