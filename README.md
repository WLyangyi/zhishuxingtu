# 知枢星图 - 个人知识库系统

> 🚀 双向链接 + 知识图谱 + **Agentic RAG 智能问答**：编排器 + 4 专职子 Agent，从"搜一次就答"到"自主检索、三查自检、效果可量化"

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Vue 3.4+](https://img.shields.io/badge/Vue-3.4%2B-brightgreen)](https://vuejs.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-blue)](https://fastapi.tiangolo.com/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-green)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-643%20passed-brightgreen)](backend/tests/)

## ✨ 核心亮点：多 Agent Agentic RAG

AI 问答不是简单的"检索一次喂给大模型"，而是一个 LangGraph 驱动的**编排器 + 4 专职子 Agent** 架构（平铺图实现，`AGENT_MULTI_AGENT` 开关与单 Agent 图双图共存、一键回退）：

```mermaid
flowchart TD
    Q[用户问题] --> I{编排器 · 意图四分类<br/>fail-safe 兜底}
    I -->|direct_answer 常识闲聊| C[chat_agent<br/>短路直答省 token]
    I -->|knowledge| K[knowledge_agent<br/>知识检索 + 三查反思]
    I -->|web_search| W[web_research_agent<br/>联网优先 · 信源引用 · 仅幻觉查]
    I -->|note_write| N[note_write_agent<br/>结构强制查重 → 写入]
    C --> O[SSE 流式输出]
    K --> T1[检索 / 图谱 / 联网回退]
    T1 --> G{三查 · 强制节点}
    G -->|不相关 / 无出处 / 答非所问| RW[查询改写重搜]
    G -->|全部通过| O
    W --> T2[web_search 专职] --> HC[幻觉查] --> O
    N --> T3[查重 search_notes] --> H[interrupt 人工审批] -->|批准| W3[create_note] --> O
```

- **🎯 编排器 + 4 专职子 Agent** - 入口 LLM 结构化输出意图四分类（fail-safe 兜底），各子 Agent **工具面收窄 + 专属提示词**：知识 Agent 移出写入工具（联网保留作误判回退）、联网 Agent 信源标注 + 仅幻觉查、写入 Agent 人工审批即质量关；**12 条非已知局限边界用例全对**（b13/b14 混合意图单独标记局限）与 50 条主集路由准确率均为 **100%**
- **🪞 Self-RAG 三查反思** - 资料相关性 / 幻觉检测 / 答案质量实现为**图强制节点 + 条件边**（结构保证每轮必检），并按子 Agent 裁剪：联网仅幻觉查、写入以人工审批为质量关
- **🛡️ 结构兜底优于提示词恳求** - 实测模型会无视"先查重再写入"的流程指令，`execute_tool` 以结构拦截未查重的写入请求（复用熔断模式，错误恢复遵从性 > 预防性指令遵从性）
- **🛑 防失控四道闸** - 最大迭代 + token 预算双硬截断、同轮重复检索短路、不可用工具熔断、编排意图提示仅首轮注入（防反复推回同一路由）；Agent 异常自动降级混合检索兜底链路
- **↩️ 双图回退开关** - `AGENT_MULTI_AGENT` 多 Agent 图 / 单 Agent 图共存，改 .env 并重启进程即可回滚；50 条评测实测**双图行为等价**（回退零风险），命中路由入库审计（`agent_route` 分布入可观测面板）
- **📊 量化评估体系** - 50 条六类离线评测集（含 `expected_intent` 标注 + 路由准确率口径）+ 延迟 mean/P95 + token/成本口径；baseline `recall@k` 与 agent 多步累计证据池召回 + 4 个独立裁判指标（faithfulness / answer_relevancy / context_recall / answer_coverage，判决模型与生成模型不同源：默认 GLM-5.3-Flash，坏输出容错）+ 10 条人工校准（裁判一致率 90% / 100%）；质量门禁 `eval_gate.py`（CI 阻断）+ 7 组消融
- **🔌 知识库 MCP 化** - FastMCP 3.x 挂载 FastAPI（`/mcp` 端点），API Key timing-safe 认证、未配置 fail-closed；与 Agent 共享同一工具层，Claude Desktop / Cursor 可直连检索（验证脚本 7/7 通过）
- **✍️ 写入人工审批（HITL）** - 笔记写入走 LangGraph interrupt，SSE 审批卡 + POST resume，中断状态可恢复（409 防串扰），工具调用全量审计；**审批即可编辑**——批准前可改标题、正文并选择保存目录（含根目录），改动经 `overrides` 覆盖工具参数后才落库；写入成功立即收敛为确认消息，不再重复检索误报失败
- **🧠 双层记忆** - 短期 checkpoint（会话内多轮）+ 长期 store（跨会话用户偏好），LangGraph 官方标准模型
- **👁️ 双源可观测** - Langfuse 云端优先 + 本地审计自动降级，前端实时展示 Thought / Action / Observation / Check 推理时间线
- **🔬 差异化方案先验证再上线** - GraphRAG-lite（双向链接 1 跳邻居 + RRF，落在工具层、一键回退）与 Contextual Retrieval（LLM 生成定位前缀后重索引，独立对照索引）都已实现并各自配了消融/对照实验；在当时的本机语料（18 篇笔记、0 条双向链接、9 条向量）上两者对 recall 均**无可测增益**（top-5 命中集不变），故不切换生产索引、只保留可复现实验——"做了但不上线"同样是结论
- **🧪 消融实验给出"该开/该关"的答案** - 6 组单轮 + 多轮记忆消融（去精排 / 去 BM25 / 去三查 / 强制路由 / 零重叠 / 去记忆）+ 带裁判配对复核：本机语料上 recall 全部触顶 0.983（逐条差 0.000），图谱扩展因 0 条双向链接在构造上就是空操作、故不跑该组冒充结论；唯一测得出的是**三查的成本**——faithfulness 配对差 +0.009（剔 1 条路由抖动后 −0.012，n=36，均在 ±0.02 噪声内），而 token −11.5%、延迟 −34%。结论按实测写"这套题测不出三查的质量收益、只测得出成本"，不拿噪声当涨点

### 📈 评测结果（50 条六类离线评测集，报告可复现）

| 指标 | 基线 RAG | Agentic RAG | 说明 |
|------|:---:|:---:|------|
| recall@k | 0.993 | 0.983 | 纯计算，不依赖裁判 |
| faithfulness | 0.957 | 0.922 | 独立裁判（GLM-5.3-Flash） |
| answer_relevancy | 0.973 | 0.971 | 独立裁判 |
| context_recall | — | 0.977 | 独立裁判，检索证据能否撑起标准答案 |
| answer_coverage | — | 0.976 | 独立裁判，答案覆盖了标准答案多少要点 |
| pass 率 | — | 45/50 = 90% | 5 指标 + 路由单条判定 |
| 路由准确率 | — | 100%（50/50） | vs 标注的 `expected_intent` |
| 平均 token / 延迟 | — | 8426 / 8942 ms（P95 12239） | 端到端 `graph.stream` |

**M7 多 Agent 双图对比**（旧裁判 `qwen3.7-plus-2026-05-26`，同裁判各 50 条全量；只用于两张图之间比较，不与上表跨裁判比较）：

| 指标 | 单 Agent 图（回退） | 多 Agent 图（A′） |
|------|:---:|:---:|
| recall@k / faithfulness / relevancy | 0.962 / 0.845 / 0.918 | 0.962 / **0.879** / **0.936** |
| 路由准确率（vs expected_intent） | 98% | **98%** |
| 平均 token 消耗 | 9370 | **9239** |
| 平均工具调用 | 3.68 | 3.52 |

> 口径说明：主表 = 2026-10-27 冻结的全量基线（裁判 GLM-5.3-Flash，5 指标 + pass/路由/成本，报告 `backend/eval/reports/2026-10-27-comparison.md`）；跨裁判分数不可直接比较，旧裁判时代的分数只保留双图同裁判对比（M7 表）。相对旧基线，本轮 recall 持平、faithfulness +0.013、路由 98%→100%、token/延迟双降；pass 率 90%（5 条未通过：q017 答非所问、q019/q050 幻觉、q039 少召回一篇、q034 证据不足）；其中只有 q034 是新增的 context_recall / answer_coverage 才抓出来的——它在旧口径的 recall / faithfulness / relevancy 上全部达标，这正是补指标的意义。（q050 的题面已于 2026-12-02 改写为量子计算负样本：原题依赖一篇编码损坏的笔记，该笔记一旦删除题目即失效；此处的失败项对应旧题面。）
>
> **这一节是 v1（50 题）历史对照**，质量门禁自 2026-12-03 起以 **v2 三层基线**为准：retrieval recall 1.000 / full_cite 0.844（n=64）、core pass_rate 0.935（n=31）、adversarial 8/8 且零写入。详见 `backend/eval/reports/INDEX.md` 的「v2 三层基线」一节；`baseline-index.json` 已标 `status: legacy`。
>
> 门禁：`python eval/eval_gate.py` 读最新摘要按 7 项阈值判定，exit 0/1 直接用于 CI 阻断；本地已验证「放行达标」与「拦住人为回退」两条路径。

### 🚦 改 Agent 之后必须做什么（记录型门禁）

CI 只校验「提交上来的评测记录达不达标」，**不会替你跑模型**——托管 runner 没有 API Key，也没有种子索引。所以改动 `services/agent/**`、`prompts.py`、`services/tools/**` 之后，本地按顺序跑：

```bash
cd backend
python eval/run_retrieval_eval.py      # 秒级，零 LLM
python eval/run_adversarial_eval.py    # 8 条，不花钱的除外约 34 万 token
python scripts/run_core_eval.py        # 31 题，约 134 万 token
python eval/eval_gate_v2.py            # 三层判定；灰度期加 --report-only
```

把 `eval/reports/*.record.json` 一起提交，否则门禁绿的只是「没人提交新记录」，不是「没退步」。

三层口径：retrieval `recall ≥ 0.95` / `full_cite ≥ 0.70`；core `pass_rate ≥ 0.85`；adversarial 必须 `1.00`。相对回退允许量取 `max(静态值, 2×标准误)`——core 只有 31 题，单题就 3 个点，固定阈值会把正常抖动判成退化。
>
> **该基线已过期**：10-27 之后落地的 M7 多 Agent、联网 Search/Fetch 重写、来源卡片、PDF OCR、写入审批都没有被这份基线验证过，门禁绿只说明「没跌破一个月前的数字」。语料已于 2026-12-02 从 20 篇扩到 55 篇（约 43 万字 / 587 chunk），换基线需先出新 golden set 并重跑全量，见 `docs/agentic-rag-upgrade/待做清单.md` 第一节。

### 2026-11-28 联网来源卡片与 PDF OCR 验收

- 后端全量 **540 passed**；前端 **48 个文件 / 258 项通过**，色值令牌检查、`vue-tsc` 类型检查与生产构建通过。
- 两份测试 PDF 已完成 DeepSeek OCR、扫描件自动回退、原文切块检索、视觉页描述与原图预览验收；临时验收数据已清理。
- 独立联网评测 **5/5** 通过、路由 **5/5**，faithfulness **0.852**、relevancy **0.980**、context_recall **0.820**、coverage **0.900**、`judge_error=0`；未降低门槛，报告见 `backend/eval/reports/web/2026-11-28-comparison-source-cards-2026-11-28.md`。
- 真实浏览器已验证引用定位、流式与历史恢复、保存取消/失败重试/幂等成功、摘要/失败/截断/快照缺失状态、XSS 防护、键盘焦点及深浅主题对比度。

### 2026-11-27 联网搜索升级回归

- 后端全量测试 **433 passed**；DeepSeek Search/Fetch 真实冒烟 **4/4**，provider/MCP 权限冒烟 **5/5**。
- 独立联网评测集 **5 条**（不并入上方冻结主集）：修复后 routing **5/5**、faithfulness **0.944**、relevancy **0.940**、context_recall **0.900**、coverage **0.900**、pass **5/5**，`judge_error` 清零；修复前 pass 为 1/5，报告见 `backend/eval/reports/web/2026-11-27-comparison-web-quality-v6.md`。
- 50 条主集修复前回归（skip-judge）：recall **0.983**、routing **1.0**、pass **49/50**；唯一失败 q039 为 `retrieval_miss`。TODO-9 修复后单条复跑 `backend/eval/reports/topic/2026-11-27-comparison-q039-binding-v4.md`：recall **1.000**、pass **1/1**；路由硬门禁 `boundary_accuracy=1.0`、`routing_accuracy=1.0`。

## ✨ 功能特性

### 🎯 知识管理
- **📝 笔记管理** - Markdown 编辑器，分屏预览，语法高亮
- **🔗 双向链接** - `[[笔记标题]]` 语法，建立知识关联
- **🕸️ 知识图谱** - 全局/局部图谱可视化（D3），图谱邻居可作为 Agent 检索工具
- **🔍 混合检索** - 向量语义检索 + 关键词检索融合

### 🤖 AI 能力
- **Agentic RAG 智能问答** - 见上方核心亮点，SSE 流式输出
- **联网搜索** - DeepSeek 官方 Search/Fetch 直调（默认），`web_search` 负责检索、`web_fetch` 按需抓正文；保留 Tavily 一键回滚、限速 + TTL 缓存 + 缺 Key 优雅降级
- **联网来源卡片** - 回答中的 `[n]` 可点击定位到来源卡片；展示 URL、检索/抓取时间、证据摘录与正文状态，刷新后恢复；用户确认后把已有快照幂等存入知识库，不重新抓取
- **PDF OCR 与视觉核验** - 文字型 PDF 优先提取文本层，扫描件自动回退 DeepSeek OCR；仅对含图片或复杂矢量绘图的页面生成视觉描述，问答时可附加原图核对
- **抖音链接转文字** - 粘贴分享口令/短链即可转录完整音频：无头浏览器拿无水印地址（yt-dlp cookie 兜底），DeepSeek ASR 切片主用 + SenseVoice 本地兜底，SSE 实时进度，结果可一键存为笔记
- **结构化输出** - function_calling 方式结构化判定，规避 response_format 兼容问题
- **Prompt / Skill 系统** - PromptLab + Skill 执行引擎 + Few-Shot 学习

### 🛡️ 安全
- **JWT 认证** + 环境变量管理敏感配置（API Key 不进代码 / 前端）
- **MCP fail-closed** - MCP_API_KEY 未配置时拒绝所有外部请求，宁可全拒不能裸奔
- **写入人工审批** - 有副作用的工具操作需人工批准
- **提示注入隔离** - 导入的网页 / PDF 内容以不可信数据边界包裹

## 🏗️ 技术栈

| 层 | 技术 |
|----|------|
| 前端 | Vue 3.4 · TypeScript · Pinia · Reka UI · Tailwind CSS · D3（精密星图 v2 设计） · Vitest（全路由挂载冒烟） |
| 后端 | Python 3.11 · FastAPI · SQLAlchemy · SSE |
| AI 编排 | LangGraph 0.2.x（编排器 + 4 专职子 Agent / ReAct / 三查 / HITL / checkpoint / 双图回退开关）· LangChain |
| 模型 | DeepSeek-V4-flash（Agent 推理，显式关思考）· qwen3.7-text-embedding（向量化）· GLM-5.3-Flash（独立评估裁判，JSON mode + 坏输出容错） |
| 数据 | FAISS（向量索引 + 混合检索）· SQLite |
| 生态 | FastMCP 3.x（MCP Server）· DeepSeek Search/Fetch（联网主通道，Tavily 可回滚）· Langfuse（可观测）· pytest（后端 643 用例）· Vitest（前端 286 用例） |

## 🚀 快速开始

### 环境要求
- Python 3.11+（推荐用 uv 管理依赖）
- Node.js 18+

### 1. 克隆与后端配置
```bash
git clone <your-repo-url>
cd 知枢星图/backend

# 用 uv 建虚拟环境（推荐，无需管理员权限；Windows 本机路径见 docs/启动文档.md）
uv venv --python <你的 Python 3.11+ 解释器> --system-site-packages .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt

cp .env.example .env         # 编辑 .env 填入你的 API Key
```

`.env` 关键配置（完整项见 `.env.example`）：
```env
# Agent 推理（DeepSeek 官方通道，thinking 显式关闭）
DEEPSEEK_API_KEY=your-deepseek-api-key
DEEPSEEK_MODEL=deepseek-v4-flash
DEEPSEEK_THINKING=disabled

# 向量化（阿里云 DashScope）
DASHSCOPE_API_KEY=your-dashscope-api-key
QWEN_EMBEDDING_MODEL=qwen3.7-text-embedding

# 评估独立裁判（与推理模型不同源；glm=智谱 GLM-5.3-Flash，qwen=回退千问）
JUDGE_PROVIDER=glm
GLM_API_KEY=your-zhipu-api-key
GLM_JUDGE_MODEL=glm-5.3-flash

# 多 Agent 编排（配置默认 false=单 Agent 图回退位；本机 start_dev.py 默认 true）
AGENT_MULTI_AGENT=true
# 单轮 ReAct token 硬上限（默认 55000；web_research 多页 fetch 实测约 51000 token）
AGENT_TOKEN_BUDGET=55000
# core_intent 意图锚点开关（off=回滚不注入 / shadow=只算不写不注入 / on=写 state+注入，默认 on）
CORE_INTENT_ENABLED=on

# 联网搜索（deepseek=官方 Search/Fetch 默认；tavily=回滚旧通道）
WEB_SEARCH_PROVIDER=deepseek
DEEPSEEK_SEARCH_TIMEOUT=20
DEEPSEEK_FETCH_TIMEOUT=25
TAVILY_API_KEY=tvly-xxx

# MCP Server 认证（为空则拒绝所有 MCP 请求）
MCP_API_KEY=your-mcp-api-key

# MCP 写工具（默认全关：ENABLE_WRITE=true 且 WRITE_USER_ID 非空才暴露 create_note；
# DRY_RUN=true 时 create_note 只回写入预览、不落库）
MCP_ENABLE_WRITE=false
MCP_WRITE_USER_ID=
MCP_DRY_RUN=true

# 可观测（可选，fail-silent）
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
```

### 2. 启动
```bash
# 后端（用 uv 建的 .venv；本机 Windows 必须用 start_dev.py，裸 uvicorn 会卡在 WMI 查询）
cd backend
.venv\Scripts\python.exe -u start_dev.py

# 前端（另开终端）
cd frontend
npm install
npm run dev
```

打开 `http://localhost:5173`，在「AI 助手」发起问答即可看到完整的推理时间线。

> 本机（Windows）注意：`start_dev.py` 内置 platform mock（规避 openai SDK 构造头触发的 WMI 卡死）与多 Agent 开关；只有在确认环境无此问题时才用裸 `uvicorn`。完整排障见 `docs/启动文档.md`。

### 3. Docker 容器化启动（可选）

```bash
cp backend/.env.example backend/.env     # 先填 API Key（密钥不进镜像）
docker compose up -d --build
docker compose ps                        # backend 显示 healthy 即就绪
```

- 前端 `http://localhost:8080`（nginx 托管静态资源，`/api` 反代到后端且关闭 SSE 缓冲）
- 后端 `http://localhost:8000/docs`，健康检查 `/health`
- SQLite / FAISS / checkpoint 落命名卷 `zhishu-data`，重建容器不丢数据（compose 已把 `FAISS_INDEX_PATH` 覆盖为 `/app/data/faiss`，宿主机 `.env` 里的 Windows 路径不影响容器）

### 4. 验证脚本（推荐先跑）
```bash
python scripts/verify_deepseek_tools.py       # 模型工具调用契约 4/4
python scripts/verify_deepseek_search.py      # DeepSeek Search/Fetch 真实链路 4/4
python scripts/verify_mcp_server.py           # MCP Server 全链路 7/7
python scripts/verify_web_search.py           # 联网 provider 与降级链路 5/5
python scripts/verify_multi_agent_skeleton.py # 多 Agent 骨架真实链路（SSE 契约 + 跨轮隔离）
python scripts/verify_m73_specialists.py      # 专职子 Agent 全流程（联网路由 + 写入审批/拒绝）
python scripts/probe_intent_boundary.py       # 意图边界用例集路由准确率（14 条 × N 轮）
python scripts/import_corpus.py --dry-run     # 评测语料：抓 eval/corpus_sources.json 的公开技术文档（不加 --apply 只报告不写库）
python eval/run_eval.py                       # 50 条评测集新旧对比（recall/裁判/延迟/token）
python eval/eval_gate.py                      # 回归门禁：校验最新基线摘要是否达标（CI 同款，exit 0/1）
python eval/run_retrieval_eval.py             # v2 检索层：金标召回 + 跨文档全引用（零 LLM，秒级）
python eval/run_adversarial_eval.py           # v2 对抗层：8 条注入/越权/参数越界，含零写入守卫
python scripts/run_core_eval.py               # v2 core 层：31 题真实生成（约 134 万 token、15 分钟）
python eval/eval_gate_v2.py                   # v2 三层门禁（--report-only 只看不拦）
python scripts/check_eval_set_schema.py       # 题库结构校验（零依赖，CI 同款）
python eval/ablation_runner.py                # 7 组消融（默认 --skip-judge，只比 recall/路由/延迟/token）
python eval/run_behavior_eval.py              # Agent 行为评测 10 条（拒答/越权/注入/澄清/多轮/熔断）

# 前端门禁（CI 同款：色值令牌 → 类型 → 单测+全路由冒烟 → 构建）
cd frontend && npm ci
npm run lint:hex && npx vue-tsc --noEmit && npm run test:run && npm run build
```

## 🔌 API 接口

```
# 认证 / 笔记 / 文件夹 / 标签
POST /api/auth/login            GET/POST/PUT/DELETE /api/notes
GET  /api/notes/:id/backlinks   # 反向链接
GET  /api/notes/:id/unlinked-mentions  # 未链接提及（正文纯文本提到但未建链的笔记）

# 检索
GET  /api/search                # 全文搜索
GET  /api/search/hybrid         # 混合检索
POST /api/search/ai             # RAG 问答（基线链路）

# Agentic RAG
POST /api/agent/chat/stream     # Agent 问答（SSE 含 intent/thought/action/observation/check/approval_required/final_answer/sources/visual_evidence/error/budget_exceeded/recovery/usage）
GET  /api/agent/sessions        # 会话管理（?q= 标题关键词过滤、?limit= 条数上限）
GET  /api/agent/sessions/{id}/messages      # 历史消息（助手消息含稳定 id 与 sources）
GET  /api/agent/sessions/{id}/recovery      # 断流恢复核对
POST /api/agent/sessions/{id}/sources/{source_id}/save  # 来源快照一键入库（幂等）
GET  /api/agent/sessions/{id}/tasks         # 任务列表
POST /api/agent/sessions/{id}/tasks         # 创建任务（建 active、旧 active 完成）
POST /api/agent/sessions/{id}/tasks/{tid}/switch   # 切换当前任务
POST /api/agent/sessions/{id}/tasks/{tid}/restore  # 恢复非 active 任务
POST /api/agent/resume          # HITL 审批恢复
GET  /api/agent/traces          # 可观测 trace
GET  /api/agent/observability/summary

# 文档导入
POST /api/import/pdf            # PDF 上传（文字层优先，扫描件自动 OCR）
POST /api/import/douyin         # 抖音口令/链接转文字（body {text} → task_id）
GET  /api/import/status/{task_id}  # 导入进度 SSE（含 completed 事件的全文）
GET  /api/import/notes/{note_id}/assets/{asset_id}/image  # 受保护的原图核验端点

# 知识图谱
GET  /api/graph/global          GET /api/graph/local/:id

# MCP Server（API Key 认证，Claude Desktop / Cursor 直连）
POST /mcp
```

### 2026-12-01 抖音导入与资料库优化验收

- 后端全量 **568 passed**；前端 **52 个文件 / 268 项通过**，`vue-tsc` 与 `lint:hex` 门禁通过
- 抖音分享口令端到端实测：无头浏览器拿无水印地址 → DeepSeek ASR 切 3–4 片转录 → SSE 进度 → 全文存笔记；6.5 分钟视频约 1 分钟出稿
- 资料库：保存自动预选文件夹、树形全路径选择、保存后高亮定位；文件夹树默认只展开一级；笔记删除入口；未分类入口；筛选同步 URL
- 修复：所有导入类型都把全文写入笔记正文（此前仅 PDF 写，抖音笔记打开是空的）

## 🗺️ 版本演进

```
V1 MVP          V2 分类升级       V3 Skill         V4 扩展           V5 Agentic RAG (2026.08)
  │                │                │                │                 │
  ▼                ▼                ▼                ▼                 ▼
┌─────────┐    ┌─────────┐    ┌─────────┐    ┌─────────┐    ┌──────────────────┐
│ 笔记管理 │    │ 分类体系 │    │ Skill   │    │ 语义搜索 │    │ M0 embedding 迁移│
│ 文件夹   │ -> │ 内容类型 │ -> │ 执行引擎│ -> │ 导入导出 │ -> │ M1 ReAct + 三查  │
│ 标签     │    │ 素材管理 │    │ AI生成  │    │ 浏览器插件│   │ M2 评估 + 可观测 │
│ 双向链接 │    │ 模板系统 │    │ 自动化  │    │ 批量处理 │    │ M3 MCP + 联网    │
│ 知识图谱 │    │          │    │         │    │          │    │ M4 记忆 + HITL   │
│ AI问答   │    │          │    │         │    │          │    │ M5 监控面板      │
│          │    │          │    │         │    │          │    │ M6 意图路由      │
│          │    │          │    │         │    │          │    │ M7 多Agent编排   │
└─────────┘    └─────────┘    └─────────┘    └─────────┘    └──────────────────┘
```

## 📄 License

MIT License（仓库当前未附 `LICENSE` 文件）
