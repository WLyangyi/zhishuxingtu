"""Langfuse trace 真实上报与云端读取冒烟（TODO-4/5 验收）。

前置：backend 目录下先用 start_dev.py 起后端（默认 :8000，含本机 WMI/代理 workaround）。
运行：.venv\\Scripts\\python.exe scripts\\verify_langfuse_trace.py

验证项：
  1. 冒烟用户注册/登录 → 真实 agent 问答 SSE 正常收尾
  2. 云端读回：本轮 session 的 root trace 出现在 v2 observations（延迟/token 有值）
  3. GET /api/agent/traces?source=langfuse 返回云端行与 cursor meta
  4. GET /api/agent/observability/summary 正常且 langfuse_configured=true
"""
import json
import os
import sys
import time
import uuid

import httpx

BASE = os.environ.get("VERIFY_BASE", "http://127.0.0.1:8000")
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)

from app.core.config import settings  # noqa: E402
from app.services.observability.langfuse_trace import sanitize_no_proxy  # noqa: E402
from app.services.observability.trace_service import list_langfuse_traces  # noqa: E402

sanitize_no_proxy()

results = []


def record(name, ok, detail=""):
    results.append((name, ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""), flush=True)


def sse_question(client, headers, question, sid):
    events = []
    done = False
    with client.stream(
        "POST", f"{BASE}/api/agent/chat/stream",
        params={"question": question, "session_id": sid},
        headers=headers, timeout=180,
    ) as resp:
        assert resp.status_code == 200, f"请求失败: {resp.status_code} {resp.read()[:300]}"
        for line in resp.iter_lines():
            line = (line or "").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                done = True
                break
            try:
                events.append(json.loads(payload))
            except json.JSONDecodeError:
                pass
    return events, done


def main():
    if not (settings.LANGFUSE_PUBLIC_KEY and settings.LANGFUSE_SECRET_KEY):
        print("[失败] LANGFUSE key 未配置，无法验证上报")
        sys.exit(1)

    client = httpx.Client(timeout=180)
    username = f"lfsmoke_{uuid.uuid4().hex[:8]}"
    password = "LfSmoke#2026"
    r = client.post(f"{BASE}/api/auth/register", json={"username": username, "password": password})
    assert r.status_code in (200, 201), f"注册失败: {r.text[:200]}"
    r = client.post(f"{BASE}/api/auth/login", data={"username": username, "password": password})
    assert r.status_code == 200, f"登录失败: {r.text[:200]}"
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    me = client.get(f"{BASE}/api/auth/me", headers=headers).json()["data"]
    user_id = me["id"]
    record("注册/登录", True, username)

    sid = str(uuid.uuid4())
    events, done = sse_question(client, headers, "根据我的知识库，什么是双向链接？", sid)
    final = next((e.get("answer", "") for e in events if e.get("type") == "final_answer"), "")
    record("SSE 正常收尾且有答案", done and bool(final.strip()), f"长度 {len(final)}")

    # 云端 ingestion 是异步的，轮询读回（最多 90s；跨境网络抖动允许重试）
    row = None
    for _ in range(30):
        try:
            cloud = list_langfuse_traces(user_id, limit=10)
            row = next((t for t in cloud["data"] if t["session_id"] == sid), None)
            if row:
                break
        except Exception as exc:  # noqa: BLE001 轮询期间的瞬时网络错误不致命
            print(f"    [retry] 读回暂时失败: {type(exc).__name__}", flush=True)
        time.sleep(3)
    record("云端出现本轮 trace", row is not None, f"session={sid[:8]}")
    if row:
        record("trace 延迟有值", row["latency_ms"] > 0, f"{row['latency_ms']}ms")
        record("trace token 有值", bool(row["total_tokens"]), f"tokens={row['total_tokens']} cost={row['total_cost']}")
        print(f"    url: {row['url']}")

    # 云端查询有秒级一致性延迟，端点核对允许短暂重试
    body = {}
    ok = False
    for _ in range(5):
        r = client.get(f"{BASE}/api/agent/traces", params={"source": "langfuse", "limit": 5}, headers=headers)
        ok = r.status_code == 200
        body = r.json().get("data", {}) if ok else {}
        if ok and any(t["session_id"] == sid for t in body.get("data", [])):
            break
        time.sleep(3)
    record("traces 端点返回云端源", ok and body.get("source") == "langfuse", f"HTTP {r.status_code}")
    if ok:
        meta = body.get("meta", {})
        record("meta 为 cursor 契约", "next_cursor" in meta and "has_more" in meta, json.dumps(meta)[:80])
        record("端点行与云端读回一致", any(t["session_id"] == sid for t in body.get("data", [])))

    r = client.get(f"{BASE}/api/agent/observability/summary", headers=headers)
    ok = r.status_code == 200 and r.json()["data"]["langfuse_configured"] is True
    record("observability summary 正常", ok, f"HTTP {r.status_code}")

    failed = [name for name, passed in results if not passed]
    print(f"\n{len(results) - len(failed)}/{len(results)} 通过")
    if failed:
        print("失败项:", ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()