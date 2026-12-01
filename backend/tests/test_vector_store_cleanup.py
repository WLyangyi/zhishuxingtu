# -*- coding: utf-8 -*-
"""重建索引时的旧块清理：换进程后必须能按 note_id 前缀清掉旧向量。

背景：`reindex_all` 在独立进程里跑，`VectorStoreAdapter._note_chunks_map` 是空的，
`remove_note_chunks` 只翻这张内存表，结果旧块一个都没删，新块直接叠加。
线上表现：修复分块规则后重建，索引从 592 个 chunk 膨胀到 875 个（旧碎片 283 个残留），
检索会把「800 字正常块」和「50 字旧碎片」放在一起算相似度。
"""
import os
import shutil
import sys
import uuid

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.vector_store import VectorStore


@pytest.fixture
def store_dir():
    """放在 cwd 下：faiss 的窄字符 fopen 写不了含中文的绝对路径（用户名带中文就会失败），
    `_faiss_safe_path` 对 cwd 之下的目标会改写成 ASCII 相对路径。"""
    path = os.path.join(os.getcwd(), f"_faiss_test_{uuid.uuid4().hex[:8]}")
    os.makedirs(path, exist_ok=True)
    yield path
    shutil.rmtree(path, ignore_errors=True)


def _store(path, dim=8):
    return VectorStore(index_path=path, dimension=dim)


def test_remove_note_vectors_by_prefix_without_memory_map(store_dir):
    store = _store(store_dir)
    rng = np.random.default_rng(0)
    note_a, note_b = "note-aaaa", "note-bbbb"

    for i in range(5):
        store.add_vector(f"{note_a}_chunk_{i}", rng.random(8).astype("float32"))
    for i in range(3):
        store.add_vector(f"{note_b}_chunk_{i}", rng.random(8).astype("float32"))

    removed = store.remove_note_vectors(note_a)

    assert removed == 5
    remaining = list(store.reverse_map.keys())
    assert all(not k.startswith(note_a) for k in remaining)
    assert len(remaining) == 3
    assert store.get_stats()["total_vectors"] == 3


def test_remove_note_vectors_is_idempotent(store_dir):
    store = _store(store_dir)
    store.add_vector("note-x_chunk_0", np.ones(8, dtype="float32"))

    assert store.remove_note_vectors("note-x") == 1
    assert store.remove_note_vectors("note-x") == 0
    assert store.get_stats()["total_vectors"] == 0


def test_remove_note_vectors_survives_reload(store_dir):
    """模拟换进程：重新加载索引后仍能按前缀清理（内存映射表已丢失）。"""
    store = _store(store_dir)
    store.add_vector("note-r_chunk_0", np.ones(8, dtype="float32"))
    store.add_vector("note-r_chunk_1", np.ones(8, dtype="float32"))
    store.save()

    reloaded = VectorStore(index_path=store_dir, dimension=8)

    assert reloaded.get_stats()["total_vectors"] == 2
    assert reloaded.remove_note_vectors("note-r") == 2
    assert reloaded.get_stats()["total_vectors"] == 0
