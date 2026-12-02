# -*- coding: utf-8 -*-
"""生成评测题库 v2 候选（Step 2），并做 Step 3 的自动过滤。

只产出候选文件，不写数据库。试跑用少量种子看生成质量，再决定是否放量。

用法（backend 目录）：
    python scripts/generate_eval_candidates.py --per-note 4
    python scripts/generate_eval_candidates.py --seed all --per-note 5 --out eval/candidates_v2.json
"""
import argparse
import json
import os
import re
import sys
from typing import List, Literal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pydantic import BaseModel, Field  # noqa: E402

CATEGORIES = Literal[
    "simple_fact", "set_enum", "comparison", "multi_hop",
    "aggregation", "conditional", "long_context", "noise_robust",
    "false_premise",
]

# 种子组：按配对盘点的 12 个主题组铺开，覆盖 10 类题型。pair=True 的组要求跨文档。
GATEWAY = "大模型网关详解：多模型路由、Fallback、限流与成本控制"
MCP = "什么是 Model Context Protocol (MCP)？和 Function Calling、Agent 什么关系？"
SKILLS = "Agent Skills 是什么？和 Prompt、MCP 到底差在哪？"
STRUCTURED = "大模型结构化输出：从 JSON 契约到 Function Calling 落地"
RAG_BASE = "RAG 基础概念：检索、生成与工程取舍"
RAG_OPT = "RAG 优化：从召回、重排到上下文工程"
RAG_INDEX = "RAG 向量索引算法和向量数据库"
GRAPHRAG = "GraphRAG：用图结构补充向量检索"
CTX_ENG = "上下文工程(Context Engineering) 是什么？和 Prompt Engineering 有什么区别？"
LLM_MECH = "LLM 运行机制：Token、上下文窗口与采样参数怎么影响输出"
CC_CTX = "Claude Code 上下文管理详解：窗口预算、压缩与长任务治理"
CC_MEM = "Claude Code 记忆系统详解：Markdown、Auto Memory 与向量检索怎么选"
CC_GUIDE = "Claude Code 使用指南：配置、工作流与进阶技巧"
CC_HOOKS = "Claude Code Hooks 详解：生命周期钩子与自动化工作流"
CLAUDE_MD = "CLAUDE.md 最佳实践：该写什么、不该写什么、项目变大后怎么拆"
AGENT_CORE = "AI Agent 核心概念：Agent Loop、Plan-and-Execute、结构化任务契约、Agentic Workflows、Tools 注册"
AGENT_MEM = "AI Agent 记忆系统：短期记忆、长期记忆与记忆演化机制"
MULTI_AGENT = "多 Agent 协作系统设计：任务拆分、状态共享、冲突处理与失败恢复"
WORKFLOW = "AI 工作流中的 Workflow、Graph 与 Loop：从概念到实现"
TRACE = "AI 可观测性与 Trace：如何还原 Agent 的完整执行过程"
EVAL_SYS = "AI 应用评测体系：从 Golden Set 构建到线上灰度闭环"
RAG_EVAL = "RAG 评测：从离线数据集到线上可观测性"
MY_INDEX = "MySQL索引详解"
MY_FAIL = "MySQL索引失效场景总结"
CACHE = "缓存基础常见面试题总结"
OSI = "OSI 七层模型与 TCP/IP 四层模型详解"
HTTP = "HTTP vs HTTPS：区别在哪里、HTTPS 为什么更安全（应用层）"
DOCKER = "Docker 实战"
KAFKA = "Kafka常见问题总结"
VUE = "Vue 3 简介：渐进式框架与核心特性"
COMP = "组件基础"
REACT = "响应式基础"
PROMPT = "大模型提示词工程（Prompt Engineering）是什么？提示词技巧有哪些？"
EMBED = "Embedding 与 Reranker 怎么选？从候选约束到逐题比较"
BILLING = "DeepSeek 模型与计费说明"
METRICS_PDF = "评测指标快照-2026Q4"
PARAM_PDF = "检索与分块参数对照"
INCIDENT_PDF = "扫描件-索引维护事故复盘"
PERM_PDF = "扫描件-工具权限变更记录"
TRI_CHECK = "Agent 三查反思机制"
PROMPT_LIST = "提示词工程清单"
MCP_PERM = "MCP 工具权限三级模型"

SEEDS = [
    # comparison：同主题两篇，考差异
    {"key": "mcp-vs-skills", "category": "comparison", "pair": True, "titles": [MCP, SKILLS]},
    {"key": "mcp-vs-fc", "category": "comparison", "pair": True, "titles": [MCP, STRUCTURED]},
    {"key": "rag-base-vs-opt", "category": "comparison", "pair": True, "titles": [RAG_BASE, RAG_OPT]},
    {"key": "ann-vs-graphrag", "category": "comparison", "pair": True, "titles": [RAG_INDEX, GRAPHRAG]},
    {"key": "ctx-vs-window", "category": "comparison", "pair": True, "titles": [CTX_ENG, LLM_MECH]},
    {"key": "ccctx-vs-ccmem", "category": "comparison", "pair": True, "titles": [CC_CTX, CC_MEM]},
    {"key": "gateway-vs-billing", "category": "comparison", "pair": True, "titles": [GATEWAY, BILLING]},
    {"key": "osi-vs-http", "category": "comparison", "pair": True, "titles": [OSI, HTTP]},
    {"key": "comp-vs-react", "category": "comparison", "pair": True, "titles": [COMP, REACT]},
    {"key": "prompt-vs-ctx", "category": "comparison", "pair": True, "titles": [PROMPT, CTX_ENG]},
    # multi_hop：A 的结论 + B 的机制
    {"key": "multi-vs-mem", "category": "multi_hop", "pair": True, "titles": [MULTI_AGENT, AGENT_MEM]},
    {"key": "ccmd-vs-ccmem", "category": "multi_hop", "pair": True, "titles": [CLAUDE_MD, CC_MEM]},
    {"key": "evalsys-vs-rageral", "category": "multi_hop", "pair": True, "titles": [EVAL_SYS, RAG_EVAL]},
    {"key": "incident-vs-param", "category": "multi_hop", "pair": True, "titles": [INCIDENT_PDF, PARAM_PDF]},
    {"key": "tricheck-vs-trace", "category": "multi_hop", "pair": True, "titles": [TRI_CHECK, TRACE]},
    # simple_fact：单篇单点
    {"key": "gateway", "category": "simple_fact", "titles": [GATEWAY]},
    {"key": "vue", "category": "simple_fact", "titles": [VUE]},
    {"key": "kafka", "category": "simple_fact", "titles": [KAFKA]},
    {"key": "billing", "category": "simple_fact", "titles": [BILLING]},
    # aggregation：需要累加/取极值/读表
    {"key": "metrics", "category": "aggregation", "titles": [METRICS_PDF]},
    {"key": "myfail-vs-cache", "category": "aggregation", "pair": True, "titles": [MY_FAIL, CACHE]},
    {"key": "multi-agent-dims", "category": "aggregation", "titles": [MULTI_AGENT]},
    # conditional：带约束条件
    {"key": "rageral-vs-evalsys", "category": "conditional", "pair": True, "titles": [RAG_EVAL, EVAL_SYS]},
    {"key": "param-table", "category": "conditional", "titles": [PARAM_PDF]},
    {"key": "cc-window-budget", "category": "conditional", "titles": [CC_CTX]},
    # noise_robust：同词异义
    {"key": "index-noise", "category": "noise_robust", "pair": True, "titles": [MY_INDEX, RAG_INDEX]},
    {"key": "mem-noise", "category": "noise_robust", "pair": True, "titles": [AGENT_MEM, CC_MEM]},
    {"key": "component-noise", "category": "noise_robust", "pair": True, "titles": [COMP, AGENT_CORE]},
    # set_enum：枚举完整性
    {"key": "llm-params", "category": "set_enum", "titles": [LLM_MECH]},
    {"key": "prompt-checklist", "category": "set_enum", "titles": [PROMPT_LIST]},
    # long_context：长文末尾信息 / 多跳
    {"key": "long-evalsys", "category": "long_context", "titles": [EVAL_SYS]},
    {"key": "long-agentcore", "category": "long_context", "titles": [AGENT_CORE]},
    # false_premise：题干含错误前提，必须纠正
    {"key": "fp-gateway", "category": "false_premise", "titles": [GATEWAY]},
    {"key": "fp-myindex", "category": "false_premise", "titles": [MY_INDEX, MY_FAIL]},
    # 第二轮补缺：聚合只允许"同一篇/同一张表内"的运算，禁止跨文档数字相加（实测全是伪运算）
    {"key": "r2-agg-metrics", "category": "aggregation", "titles": [METRICS_PDF]},
    {"key": "r2-agg-param", "category": "aggregation", "titles": [PARAM_PDF]},
    {"key": "r2-agg-agent", "category": "aggregation", "titles": [MULTI_AGENT]},
    # 真·同词异义：缓存（Redis）vs 上下文缓存（Prompt Caching）；token 计费 vs token 机制
    {"key": "r2-noise-cache", "category": "noise_robust", "pair": True, "titles": [CACHE, CC_CTX]},
    {"key": "r2-noise-token", "category": "noise_robust", "pair": True, "titles": [LLM_MECH, BILLING]},
    {"key": "r2-enum-kafka", "category": "set_enum", "titles": [KAFKA]},
    {"key": "r2-long-ragopt", "category": "long_context", "titles": [RAG_OPT]},
]

SCHEMA_DOC = """{
  "items": [
    {
      "category": "题型（沿用本组给定的 category）",
      "question": "题干",
      "relevant_titles": ["答案所在的文档标题，必须来自给定文档"],
      "must_contain": ["答案里必须出现的稳定锚点：实体名/参数名/数字"],
      "must_not_contain": ["错答可能出现的短实体（≤12 字，如错配的技术名）"],
      "forbidden_claims": ["错答可能出现的整句论断（如 ANN 保证 100% 召回），裁判用"],
      "expected_answer": "参考答案，40–120 字",
      "rationale": "为什么这么出：它考哪个能力、陷阱在哪"
    }
  ]
}"""

PROMPT = """你在为一个个人知识库的检索问答系统出评测题。只能依据下面给出的文档内容出题，不许用文档之外的常识补答案。

{document_block}

本组题型：{category}
出题要求（违反任何一条，该题作废）：
1. 题干不得包含文档标题里的连续 6 个字以上片段（否则关键词直接命中，测不出语义检索）；标题里的专有说法要改写成同义表达。
2. 题干不得照抄原文句子，必须换一种问法。
3. 答案必须能从上面文档里查到；`must_contain` 放实体名、参数名、数字这类稳定锚点，**每一项都要能在原文里逐字找到**（不要用自己概括的说法，例如原文写"新旧分块会在索引里叠加"，就别把锚点写成"新旧分块叠加"）。错答的**短实体**放 `must_not_contain`（≤12 字），错答的**整句论断**放 `forbidden_claims`。
4. {extra}
5. 表格/指标类问题必须带语义上下文，不能只写字段名（例如不要问"P95 延迟是多少"，要问"单轮问答从提问到出答案的 P95 耗时是多少"）。
6. **题面必须是真实用户会问的话**：不能出现「文档」「文章」「材料」「第一篇」「两篇」「上面」这类指代。跨文档题直接说主题，例如"向量检索和 GraphRAG 各自适合什么场景"。
7. 每题只考一个能力点，题干尽量 40 字以内（跨文档题可到 60 字）。

输出 JSON，形如：
{schema}

只输出 JSON，不要解释。本组请出 {n} 道题，题目之间考点不要重复。
"""

PAIR_EXTRA = "这组有两篇文档：题干要自然地对比或串联两者的差异，relevant_titles 至少包含两篇；不要用「前者/后者/第一篇」这种指代，直接说出主题。"
SINGLE_EXTRA = "只针对这一篇文档出题。"

CATEGORY_EXTRA = {
    "false_premise": "这组出「假前提」题：题干里含一个与文档冲突的前提（把参数说反、把架构说错、把结论张冠李戴），正确答案必须先纠正前提再回答，绝不能顺着错前提答。",
    "set_enum": "这组出「枚举」题：文档里有成组出现的要素（参数、步骤、类型、检查项），题目要求列全，完整性是考点。",
    "long_context": "这组出「长文定位」题：答案藏在文档靠后的章节或需要跨小节拼合，读一半会答错。",
    "aggregation": "这组出「聚合」题：需要累加、取极值、比对多个数值或读表格，答案是具体数字或对象。",
}


class Candidate(BaseModel):
    category: str
    question: str
    relevant_titles: List[str] = Field(default_factory=list)
    must_contain: List[str] = Field(default_factory=list)
    must_not_contain: List[str] = Field(default_factory=list)
    forbidden_claims: List[str] = Field(default_factory=list)
    expected_answer: str = ""
    rationale: str = ""


class CandidateBatch(BaseModel):
    items: List[Candidate]


def load_notes(db, titles):
    from app.models.note import Note

    rows = []
    for title in titles:
        note = db.query(Note).filter(Note.title == title).first()
        if not note:
            raise SystemExit(f"找不到笔记: {title}")
        rows.append({"title": note.title, "content": (note.content or "")[:6000]})
    return rows


def build_block(rows):
    parts = []
    for row in rows:
        parts.append(f"=== 文档：{row['title']} ===\n{row['content']}")
    return "\n\n".join(parts)


def cjk_ngrams(text, n):
    """只取连续汉字片段做 n-gram：ASCII 与数字（如 2026、MySQL）不算标题泄漏。"""
    runs = re.findall(r"[\u4e00-\u9fff]+", text)
    grams = set()
    for run in runs:
        grams |= {run[i:i + n] for i in range(max(0, len(run) - n + 1))}
    return grams


META_REFERENCE = ("文档", "文章", "材料", "第一篇", "第二篇", "两篇", "前者", "后者", "上面")


def check(candidate, rows, category):
    """Step 3 的形式校验：标题泄漏、抄原句、元指代、结构完整性。返回失败原因列表。"""
    problems = []
    question = candidate.question.strip()
    if len(question) < 8:
        problems.append("题干过短")
    if not candidate.must_contain:
        problems.append("缺 must_contain")
    if not candidate.relevant_titles:
        problems.append("缺 relevant_titles")
    unknown = [t for t in candidate.relevant_titles if t not in {r["title"] for r in rows}]
    if unknown:
        problems.append(f"引用了未提供的文档: {unknown}")
    if category in ("comparison", "multi_hop", "noise_robust") and len(set(candidate.relevant_titles)) < 2:
        problems.append("跨文档题只标了 1 篇")

    hits = [w for w in META_REFERENCE if w in question]
    if hits:
        problems.append(f"题面含元指代: {hits}（不是真实用户问法）")

    # 标题泄漏：连续 6 个汉字与标题重合才算，且忽略纯 ASCII/数字
    q6 = cjk_ngrams(question, 6)
    for row in rows:
        leaked = cjk_ngrams(row["title"], 6) & q6
        if leaked:
            problems.append(f"题干含标题片段: {sorted(leaked)[:3]}")
            break

    # 锚点必须能在原文里逐字找到：概括出来的锚点（"新旧分块叠加"）在评测时必然假失败
    source = re.sub(r"\s+", "", "".join(r["content"] for r in rows))
    invented = [
        m for m in candidate.must_contain
        if m.strip() and re.sub(r"\s+", "", m) not in source
    ]
    if invented:
        problems.append(f"锚点非原文（会假失败）: {invented[:3]}")

    # must_not_contain 只放短实体（L1 字符串断言）；整句论断归 forbidden_claims（裁判 rubric）。
    # 模型经常混着写，这里自动归位而不是判失败——论断本身有价值，只是不该进 L1。
    moved = [m for m in candidate.must_not_contain if len(m) > 12]
    if moved:
        candidate.must_not_contain = [m for m in candidate.must_not_contain if len(m) <= 12]
        candidate.forbidden_claims = list(candidate.forbidden_claims) + moved

    # 参考答案要能覆盖住锚点，否则断言与答案自相矛盾
    answer = re.sub(r"\s+", "", candidate.expected_answer or "")
    if answer and candidate.must_contain:
        covered = [m for m in candidate.must_contain if re.sub(r"\s+", "", m) in answer]
        if len(covered) < max(1, len(candidate.must_contain) // 2):
            problems.append(f"参考答案只覆盖 {len(covered)}/{len(candidate.must_contain)} 个锚点")

    # 抄原句：连续 14 个汉字重合，且被抄部分占题干 40% 以上
    q14 = cjk_ngrams(question, 14)
    for row in rows:
        copied = cjk_ngrams(row["content"], 14) & q14
        if copied and len(max(copied, key=len)) * len(copied) >= 0.4 * len(question):
            problems.append(f"题干与原文重合过多: {sorted(copied)[:2]}")
            break
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-note", type=int, default=4, help="每组出几道题")
    ap.add_argument("--seed", default="", help="只跑指定 seed key，逗号分隔；空=全部")
    ap.add_argument("--out", default="eval/candidates_v2_trial.json")
    args = ap.parse_args()

    from app.db.session import SessionLocal
    from app.services.llm.deepseek_provider import invoke_with_retry

    wanted = {s.strip() for s in args.seed.split(",") if s.strip()}
    seeds = [s for s in SEEDS if not wanted or s["key"] in wanted]

    db = SessionLocal()
    try:
        out = []
        for seed in seeds:
            rows = load_notes(db, seed["titles"])
            extra = CATEGORY_EXTRA.get(seed["category"], "") + (
                PAIR_EXTRA if seed.get("pair") else SINGLE_EXTRA
            )
            prompt = PROMPT.format(
                document_block=build_block(rows),
                category=seed["category"],
                extra=extra,
                schema=SCHEMA_DOC,
                n=args.per_note,
            )
            from app.services.llm.deepseek_provider import get_deepseek_provider

            # 直接用 chat model 拿 JSON 文本：max_tokens 2000 下 function_call 容易截断
            model = get_deepseek_provider().get_chat_model()
            resp = invoke_with_retry(model, prompt, label=f"gen:{seed['key']}")
            raw = resp.content if isinstance(resp.content, str) else str(resp.content)
            raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
            start, end = raw.find("{"), raw.rfind("}")
            try:
                payload = json.loads(raw[start:end + 1])
                items = [Candidate(**item) for item in payload.get("items", [])]
            except Exception as exc:  # noqa: BLE001
                print(f"[{seed['key']}] 解析失败: {exc}")
                print(raw[:400])
                continue

            print(f"\n[{seed['key']}] {seed['category']} 生成 {len(items)} 条")
            for cand in items:
                problems = check(cand, rows, seed["category"])
                status = "PASS" if not problems else "FAIL"
                print(f"  {status} {cand.question[:52]}")
                for problem in problems:
                    print(f"       - {problem}")
                out.append({
                    **cand.model_dump(),
                    "seed": seed["key"],
                    "seed_docs": seed["titles"],
                    "filter_problems": problems,
                })

        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=2)
        passed = sum(1 for item in out if not item["filter_problems"])
        print(f"\n合计 {len(out)} 条，通过过滤 {passed} 条，淘汰 {len(out) - passed} 条")
        print(f"候选文件: {os.path.abspath(args.out)}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
