# -*- coding: utf-8 -*-
"""评测题目的文档引用解析。

题目原本用 note 的 uuid 标注相关文档，换机器重建知识库后引用全部失效，而且是静默失效：
题目照常跑，只是 recall 永远算错。这里改用两种稳定键：

  source_url  导入笔记正文末尾的「原文链接」，跨库重建不变
  title       人工笔记没有链接时的兜底；同名笔记视为等价证据，命中任一即算召回

解析顺序：先按 url 精确匹配，未命中再退回 title —— 笔记重抓后摘要变了但标题没变时仍可用。
解析不到必须作为问题上报，由调用方决定中止，绝不静默丢弃。
"""
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

SOURCE_URL_RE = re.compile(r"原文链接\s*[:：]\s*(https?://\S+)")


def extract_source_url(content: Optional[str]) -> Optional[str]:
    """从笔记正文尾部取出原文链接（导入语料时会写入这一行）。"""
    if not content:
        return None
    match = SOURCE_URL_RE.search(content)
    return match.group(1).strip() if match else None


def note_ref(note: Any) -> Dict[str, str]:
    """把笔记转成稳定引用；有原文链接就带上，标题始终保留。"""
    if isinstance(note, dict):
        title, content = note.get("title") or "", note.get("content") or ""
    else:
        title = getattr(note, "title", "") or ""
        content = getattr(note, "content", "") or ""
    ref = {"title": title}
    url = extract_source_url(content)
    if url:
        ref["source_url"] = url
    return ref


@dataclass
class NoteIndex:
    by_url: Dict[str, List[str]] = field(default_factory=dict)
    by_title: Dict[str, List[str]] = field(default_factory=dict)
    by_id: Dict[str, Dict[str, str]] = field(default_factory=dict)


def index_from_rows(rows: Iterable[Tuple[str, str, str]]) -> NoteIndex:
    """rows: (id, title, content)。按 url 与标题建倒排，url 命中优先。"""
    index = NoteIndex()
    for note_id, title, content in rows:
        if title:
            index.by_title.setdefault(title, []).append(note_id)
        index.by_id[note_id] = note_ref({"title": title, "content": content})
        url = extract_source_url(content)
        if url:
            index.by_url.setdefault(url, []).append(note_id)
    return index


def build_note_index(db) -> NoteIndex:
    from app.models.note import Note

    rows = db.query(Note.id, Note.title, Note.content).all()
    return index_from_rows(rows)


def resolve_groups(
    refs: List[Dict[str, str]], index: NoteIndex
) -> Tuple[List[str], List[List[str]], List[Dict[str, str]], Dict[str, List[str]]]:
    """按引用分组解析：一个引用对应一组候选 id（同名笔记互为等价证据）。

    返回 (扁平的 id 去重列表, 分组, 未命中的引用, 同名多篇的歧义说明)。
    """
    ids: List[str] = []
    groups: List[List[str]] = []
    missing: List[Dict[str, str]] = []
    ambiguous: Dict[str, List[str]] = {}

    for ref in refs or []:
        url = (ref or {}).get("source_url")
        title = (ref or {}).get("title")

        hits: List[str] = []
        if url:
            hits = index.by_url.get(url, [])
        if not hits and title:
            hits = index.by_title.get(title, [])
            if len(hits) > 1:
                ambiguous[title] = list(hits)

        if not hits:
            missing.append(dict(ref))
            continue

        group = [note_id for note_id in hits if note_id not in ids]
        if not group:
            continue
        ids.extend(group)
        groups.append(group)

    return ids, groups, missing, ambiguous


def resolve_refs(
    refs: List[Dict[str, str]], index: NoteIndex
) -> Tuple[List[str], List[Dict[str, str]], Dict[str, List[str]]]:
    """返回 (命中的 note id 去重列表, 未命中的引用, 同名多篇的歧义说明)。"""
    ids, _groups, missing, ambiguous = resolve_groups(refs, index)
    return ids, missing, ambiguous


def resolve_items(
    items: List[Dict[str, Any]], index: NoteIndex
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """把题集里的 `relevant_docs` 解析成运行期 `relevant_doc_ids`。

    返回 (解析后的题目, 问题列表)。问题列表非空时调用方应中止本轮评测：
    标注失效却继续跑，指标会变成"看起来正常但是错的"。
    """
    resolved_items: List[Dict[str, Any]] = []
    problems: List[Dict[str, Any]] = []

    for item in items:
        resolved = dict(item)
        if "relevant_docs" in item:
            ids, groups, missing, _ = resolve_groups(item.get("relevant_docs") or [], index)
            resolved["relevant_doc_ids"] = ids
            resolved["relevant_doc_groups"] = groups
            if missing:
                problems.append({"id": item.get("id"), "missing": missing})
        elif "relevant_doc_ids" in item:
            # 兼容未迁移的旧题集：按原 id 使用，但标记出来，迁移脚本据此提醒。
            resolved.setdefault("relevant_doc_ids", item["relevant_doc_ids"])
            resolved["_legacy_doc_ids"] = True
        else:
            resolved["relevant_doc_ids"] = []
            resolved["relevant_doc_groups"] = []
        resolved_items.append(resolved)

    return resolved_items, problems
