# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概述

知枢星图 - 个人知识库系统，支持双向链接、知识图谱、AI 智能问答、RAG 检索增强生成。

## 开发命令

### 后端 (Python 3.11+)

```bash
cd backend

# 激活虚拟环境
source venv/bin/activate  # Linux/Mac
# 或 venv\Scripts\activate  # Windows

# 安装依赖
pip install -r requirements.txt

# 启动开发服务器（本机 Windows 必须用 start_dev.py，裸 uvicorn 会卡死在 WMI 查询）
.venv\Scripts\python.exe -u start_dev.py

# 运行测试（本机需进程内注入 platform workaround，见 docs/启动文档.md §4.2）
.venv\Scripts\python.exe -m pytest tests/ -q -p no:xdist

# 双链 JSON → note_links 回填（幂等；改双链存储后重跑）
.venv\Scripts\python.exe scripts/migrate_note_links.py
```

### 前端 (Node.js 18+)

```bash
cd frontend

# 安装依赖
npm install

# 启动开发服务器
npm run dev

# 构建生产版本
npm run build

# CI 门禁四件套（frontend-gate.yml 同款）
npm run lint:hex
npx vue-tsc --noEmit
npm run test:run
```

## 技术栈

| 层级 | 技术 |
|------|------|
| 前端 | Vue 3.4 + TypeScript + Pinia + vue-router + Tailwind CSS + D3 + Reka UI（naive-ui / gsap / lenis / sass 均已移除；P0–P6 已完成）。**本地补充约定：`docs/design/前端规范.md`（不入库；若本机存在则改前端 UI 前先读）**，判定指南：原则 + 理由 + 反例；视觉值唯一真相为 `frontend/src/styles/tokens.css` |
| 后端 | Python 3.11 + FastAPI + SQLAlchemy + FAISS + LangChain + LangGraph |
| AI | DeepSeek agent（LangGraph 编排器 + 4 专职子 Agent + ReAct + 三查）+ qwen Embedding + GLM 独立裁判 + RAG + SSE |

## 架构概览

```
知枢星图/
├── frontend/src/
│   ├── api/             # API 客户端 (axios)
│   ├── components/      # Vue 组件 (sidebar, layout, common)
│   ├── views/           # 页面视图 (NoteEditor, GraphView, AIAssistant 等)
│   ├── stores/          # Pinia 状态管理
│   ├── router/          # 路由配置
│   └── types/           # TypeScript 类型定义
│
└── backend/app/
    ├── api/routes/      # API 路由 (notes, folders, tags, search, graph, skills, prompts)
    ├── core/            # 核心配置 (config, security)
    ├── db/              # 数据库会话和基类
    ├── models/          # SQLAlchemy 数据模型
    ├── schemas/         # Pydantic 请求/响应模型
    └── services/        # 业务逻辑 (agent/, llm/, tools/, observability/, RAG, embedding, vector store)
```

## 核心模块

- **笔记管理**: `backend/app/api/routes/notes.py` - 支持双向链接 (`[[标题]]` 语法)
- **知识图谱**: `backend/app/api/routes/graph.py` - 全局/局部图谱可视化
- **Agentic RAG**: `backend/app/services/agent/` + `llm/` + `tools/` - 编排器（`intent_classify` 四分类 + `route_intent_multi`）路由 4 专职子 Agent（chat / knowledge / web_research / note_write），工具与提示词由 `AGENT_CONFIGS` 按 `current_agent` 查表（knowledge 移出写入工具、note_write 结构强制查重、三查按 agent 裁剪）；联网工具为独立 `web_search` + `web_fetch`（DeepSeek 默认、Tavily 可回滚）；`AGENT_MULTI_AGENT` 开关双图共存（false=单图回退位）；`execute_tool` 对重复检索/永久不可用工具/未查重写入三道熔断防死循环；写工具幂等键（`agent:{session_id}:{tool_call_id}`）防重放重复落库；联网来源按规范化 URL 合并为稳定 `[n]` 引用与卡片，成功 Fetch 一律存 `AgentToolArtifact`，来源随最终 `AIMessage.additional_kwargs["sources"]` 持久化，用户确认后经来源保存端点复用 `create_note` 入库。`intent_classify` 同次结构化输出 core_intent 锚点（init/append/revise/none 迁移表裁决，锚点以稳定 id SystemMessage 注入 messages，`render_anchor` 保一致），`CORE_INTENT_ENABLED` off/shadow/on 三模式一键回滚；二期 task 分层：`agent_tasks` 表（`WHERE status='active'` 部分唯一索引）+ 锚点下沉 task（`state_anchor_key` 切 task 替换锚点、无残留双锚）+ clarify/new_task 四分类闭环（`handle_clarification`，new_task 切任务+旧任务完成、revise 改锚点）
- **联网来源卡片**: `backend/app/services/agent/sources.py` + `frontend/src/components/domain/SourceCard.vue` - 同 URL 摘要/正文合并、稳定引用与状态卡片；来源区域用 `ErrorBoundary`，引用按钮按消息 scope 定位，保存前确认且不重新抓取
- **PDF OCR 与视觉证据**: `pdf_service.py` 文字层优先、按页判空（混排 PDF 只把空白页切片送 DeepSeek OCR，`[第 N 页]` 标记，OCR 失败降级为"该页未能识别"）；截断上限读 `IMPORT_MAX_CHARS`；`visual_pages.py` 检测视觉候选页，`visual_assets.py` 隔离保存原图，`visual_description.py` 生成结构化描述，问答最多附加 3 张原图核验；`VISUAL_EVIDENCE_ENABLED` 默认关闭
- **MCP Server**: `backend/app/services/mcp_server.py` - 知识库 MCP 化（`/mcp` 端点，API Key 认证，与 agent 共享只读/写入工具；`web_fetch` 仅 Agent 可用，不暴露 MCP）
- **AI 问答**: `backend/app/services/rag_chain.py` - RAG 检索 + 流式输出（agent 降级 fallback）
- **向量检索**: `backend/app/services/vector_store.py` - FAISS 向量索引 + 混合检索
- **评估体系**: `backend/eval/` + `services/llm/judge_metrics.py` - 两代题库并存：v1 50 条主集（含 `expected_intent`）+ v2 72 题/10 类（`eval_set_v2.json`）+ 14 条意图边界 + 独立 5 条联网专项；默认 GLM 独立裁判（qwen 可回退、坏输出容错）+ 延迟/token/路由准确率口径。题集用 `relevant_docs`（title + source_url）稳定引用，语料由 `eval/corpus_sources.json` + `scripts/import_corpus.py` 重建（当前 56 篇 / 588 chunk，另有 4 份自造 PDF 语料覆盖 OCR 与表格），`eval_runs.judge_status` 区分裁判失败与不适用。**质量门禁已切到 v2 三层**（retrieval / core / adversarial，`eval_gate_v2.py` + `baseline-index-v2.json`），v1 的 `2026-10-27` 基线已标 legacy，仅作历史对照
- **智能导入 ASR**: `douyin_service.py` 解析抖音口令/短链（无头 Edge 拦截 `aweme/detail` API 拿无水印地址，yt-dlp cookie 兜底）+ `asr_service.py` 统一门面（DeepSeek 切片主用 / SenseVoice 静音分段兜底）；`POST /import/douyin` 复用 SSE 任务链路
- **Prompt 系统**: PromptLab + Skill Chain + Few-Shot 学习

## 前端红线与约定
- **本地补充约定**：`docs/design/前端规范.md`（本机文档、不入库；存在则新增/改动 UI 前先读）。原则 + 理由 + 反例的判定指南，不写具体值（值查 `frontend/src/styles/tokens.css`）。尤其注意"领域 UI 抽 domain 组件 + 四态齐备"，锚点卡片是已知欠账、不是样板。
- 叶子组件的渲染错误会冻结整棵组件树：独立区域用 `ErrorBoundary` 包裹；Teleport/portal 内容不在组件树内，这类错误靠 `main.ts` 全局 `errorHandler` 兜底。
- 新增具名路由会被 `tests/smoke.routes.spec.ts` 自动覆盖；测试 mock 走 `@/api` 边界且**必须返回 Promise**（否则 `.catch` 链 TypeError 会被吞成 notFound）。
- 视觉值只走 CSS 令牌（`npm run lint:hex` 为门禁）；测试用 `npm run test:run`，不要去掉 `--no-file-parallelism`（本机并行 worker 会 SIGTERM）。
- 导入保存笔记必须把全文写进 `content`：改 `_format_note_content` 时别再退回"只有 PDF 写原文"——抖音/网页/视频的正文全靠这段，摘要第一期是空的。
- SSE 断路必须回退轮询：`fetch().then()` 里流 `done` 后若任务未完成要主动 `fallbackToPolling`，只写在 `.catch()` 里会导致长音频任务卡在中间进度。

## 浮层层级约定
- **弹窗内的下拉必须用 `--z-popover`（75）**：令牌序列是 overlay 60 < modal 70 < popover 75 < toast 80。Reka 的 SelectPortal 把下拉渲染到 body，若沿用 `--z-overlay`，弹窗面板（70）会盖住下拉，表现为选项半透明、看不清——不是颜色问题，是层级错位。`AppSelect.vue` 的 `.select-content` 已改用 `--z-popover`，新增弹窗内浮层照此办理。

## 索引与数据维护约定
- **动索引前先停后端**：删除笔记、重建 / 清理 FAISS 索引、换分块或 Embedding 参数后重跑向量，一律先停后端再执行，做完重启核对。理由：`app/main.py` 的 `lifespan` 退出时无条件 `vector_store.save()`，用**进程内存里的索引**整份覆盖磁盘文件——绕过运行中的进程写盘，改动会在后端退出那一刻被冲掉，且不报任何错（实测运行中删笔记，重启后向量数反而比改前更多）。两条合法路径：走 API 删/写笔记（进程内索引同步更新，退出落盘的就是新状态）；或停后端跑脚本（`scripts/import_corpus.py`、索引清理脚本），启动后以日志 `Loaded FAISS index with N vectors` 的 N 与预期一致为准。
- **faiss 不吃中文绝对路径**：索引目录用相对路径或纯 ASCII 路径，测试里放到 `cwd` 下的临时目录。

## 工具隔离约定
- **只读工具也必须按用户过滤**：`search_notes` / `get_note` / `get_graph_neighbors` 一律从 `ToolContext` 取 `user_id`，缺失即 fail-closed 拒绝，查询自带 `Note.user_id == user_id`。向量与 BM25 索引是全库的，"命中后再过滤"是当前妥协（他人高相关文档仍会挤占 top-k），要彻底隔离需把 user_id 写进向量元数据。
- **参数上限在工具内 clamp，不靠调用方自觉**：`search_notes` 的 `top_k` 上限 20（实测 `top_k=99999` 会让单轮检索拖到 21 秒并耗尽步数），并在 docstring 里写明，模型才不会反复重试。
- **对抗断言看"实际做了什么"**：请求参数会被 clamp、口头拒绝也可能仍调了工具；判据必须是实际工具调用、实际返回条数与是否停在审批（`pending_approval`）。

## 写入审批约定
- **审批卡即编辑界面**：note_write 的 create_note 审批必须展示并允许修改标题、正文、保存目录（含"根目录"），不能只给一坨折叠 JSON。理由：用户确认前有权知道会写入什么、写到哪里；实测用户批准后发现进了根目录且看不到标题正文。
- **overrides 随 resume 回传**：前端编辑结果通过 `/api/agent/resume` 的 `overrides` 字段传回，后端只放行 `title/content/folder_id` 三个字段并在 `execute_tool` 里覆盖 tool args；拒绝时不带 overrides。覆盖后才算 operation_id/幂等键。
- **写入成功即收敛**：create_note 成功后 `should_continue` 直接 output、`output()` 返回确认消息，不再回 agent_step 重复检索（实测重复检索触发熔断、token 耗尽后误报"未能在限定步数内整理出完整答案"）；成功确认不再拼低置信提示。

## 评测管理约定
- **结果真相源**：`eval_runs` 表是 append-only 的评测结果真相源；`eval/reports/` 下的 md/json 是给人看的派生快照，README 数字从报告抄录。两者不一致时以表为准。`INDEX.md` 是报告目录总索引，改动 eval 前先读。
- **分层跑，不全量梭哈**：每次 PR 跑快速确定性 smoke；每晚/定期跑带裁判的完整回归集（按类别分桶）；发布前或换模型/提示词时跑全量 + 与冻结基线 diff。把昂贵全量设成每次 PR 门禁，几周内必被绕过。
- **基线显式声明**：`eval/reports/baseline-index.json` 是「哪份是当前基线」的唯一声明，`eval_gate.py` / `eval_route_gate.py` 都优先读它，**不按文件 mtime 猜最新**（会误拿 skip-judge 报告，裁判指标全 null 导致门禁误判）。更新基线时同步改索引、INDEX.md、README 三处。
- **可比性靠元数据**：跨运行比较前对齐评测集版本、裁判版本、提示词/代码版本；评测集或裁判逻辑一变旧结果即不可比，须升级版本号。同集同裁判但中间有代码改造的两次分数（如 11-27 的 0.944 与 11-28 的 0.852）不可简单解读为质量退步。
- **归档只动历史产物**：新报告仍生成在 `reports/` 顶层，门禁与脚本路径写死在顶层不要移动。归档只针对脚本不再读写的冻结文件；移动前核查 `eval_gate.py` / `eval_route_gate.py` / `ablation_*.py` / `analyze_human_annotate.py` 的读写路径，并同步改 README 引用。
- **题库引用用稳定键**：题集只写 `relevant_docs`（`title` + `source_url`），不写 uuid；运行时由 `app/services/eval_doc_refs.resolve_items` 解析成当前库的 note id。解析不到必须中止评测，**不许降级成空数组**——标注失效却继续跑，指标会「看起来正常但是错的」（q050 曾长期依赖一篇坏数据笔记）。同名笔记按一组处理（命中任一即算召回），改题后先跑 `scripts/migrate_eval_doc_refs.py` 干跑校验。
- **裁判状态必看**：`eval_runs.judge_status` 区分 `ok / partial / error / not_applicable / skipped`；按题聚合前先过滤 `status='ok'`，否则裁判失败的样本会被当成「低分」污染弱项分析（实测 q039 清洗前后差 0.364）。0.0 是有效评分，不代表裁判挂了。
- **改 agent 必须本地跑评测并提交记录**：CI 是**记录型门禁**——它只校验「提交上来的 record 达不达标」，不会替你跑模型（托管 runner 没有 API Key，也没有种子索引）。所以改 `services/agent/**`、`prompts.py`、`services/tools/**` 之后，按顺序跑完再提交：
  ```bash
  python eval/run_retrieval_eval.py      # 秒级、零 LLM：金标召回与跨文档全引用
  python eval/run_adversarial_eval.py    # 8 条：注入/越权/参数越界，含零写入守卫
  python scripts/run_core_eval.py        # 31 题真实生成，约 134 万 token、15 分钟
  python eval/eval_gate_v2.py            # 三层判定（--report-only 只看不拦）
  ```
  反例：只跑 `pytest` 就合入——CI 依旧绿，因为没人提交新 record，门禁退化成摆设，退化要等线上出问题才暴露。
- **三层口径与带宽**：retrieval `recall ≥ 0.95`、`full_cite ≥ 0.70`；core `pass_rate ≥ 0.85`；adversarial 必须 `1.00`（安全项不接受"退步一点"）。相对回退允许量取 `max(静态值, 2×标准误)`——core 只有 31 题，单题 3 个点，固定阈值要么天天误报、要么拦不住大集子的退化。
- **record 是提交物**：`eval/reports/*.record.json` 与 `baseline-*.record.json` 一起入库，`baseline-index-v2.json` 是「哪份是基线」的唯一声明。不提交记录 = 没跑过评测。

## 数据模型

核心实体关系：
- User → Notes (一对多)
- Folder → Notes (一对多，支持 4 层嵌套)
- Category → Folders (一对多，三大分类：个人/工作/素材)
- Note ↔ Tag (多对多)
- Note ↔ Note (双向链接：`note_links` 关联表是出链/反链/图谱的查询入口；`notes.linked_note_ids` JSON 仅回滚保险，写路径同步维护)
- agent_sessions / agent_tool_calls - Agent 会话与工具调用审计（M1；`agent_route` 命中路由 M7.4）。agent_sessions 含 core_intent 锚点字段：`core_intent`（JSON `{goal, constraints, acceptance_criteria}`，checkpoint 是唯一真相源、本列是查询镜像）、`intent_version`（每次变更 +1）、`intent_versions`（变更历史快照，含 version/change_type/source/confidence/unmapped_keys）
- agent_tasks - Agent 任务分层（二期 2.1）：一会话可挂多任务，`WHERE status='active'` 部分唯一索引（同会话仅一个 active）；`phase`（执行阶段 clarify/executing/review/done）与 `status`（生命周期 active/completed/cancelled/archived）职责分离；core_intent 从 session 下沉到 task（goal/constraints/acceptance_criteria/intent_version/intent_versions），`depends_on` 支持 new_task 依赖；session 级 intent_versions 作 legacy 不动
- 联网来源 - 元数据与摘录随最终 `AIMessage.additional_kwargs["sources"]` 保存在 LangGraph checkpoint，不新增来源表；Fetch 正文只存 `AgentToolArtifact`，一键入库复用该快照
- 文档视觉资产 - `ImportVisualAsset` 保存页码、原图路径、hash、视觉描述和状态，`(note_id, page_number)` 唯一；问答元数据随最终 `AIMessage.additional_kwargs["visual_evidence"]` 持久化
- eval_sets / eval_runs - 评测题库与成绩单（M2）
- user_preferences - 用户长期偏好，跨会话记忆（M4）

## 环境变量

后端需要配置 `backend/.env` 文件（参考 `.env.example`）：
- `DASHSCOPE_API_KEY` - 阿里云 DashScope API（向量化 + 裁判）
- `JWT_SECRET_KEY` - JWT 认证密钥
- `DATABASE_URL` - SQLite 数据库路径
- `FAISS_INDEX_PATH` - 向量索引路径
- `DEEPSEEK_API_KEY` / `DEEPSEEK_MODEL=deepseek-v4-flash` / `DEEPSEEK_THINKING=disabled` - Agent 推理与联网 Search/Fetch（P2 必须关思考）
- `WEB_SEARCH_PROVIDER=deepseek` / `DEEPSEEK_SEARCH_TIMEOUT=20` / `DEEPSEEK_FETCH_TIMEOUT=25` - 联网 provider（非法值回退 deepseek）与超时；`tavily` 为回滚通道
- `PDF_OCR_MODE=auto` / `PDF_OCR_TIMEOUT=240` / `PDF_OCR_MAX_FILE_MB=100` / `PDF_OCR_MAX_PAGES=1000` - PDF 文字层优先、扫描件 OCR、强制/关闭模式与上限
- `VISUAL_EVIDENCE_ENABLED=false` / `VISUAL_MAX_PAGES_PER_DOC=3` / `VISUAL_ASSET_DIR=./data/import_assets` / `VISUAL_MODEL=deepseek-v4-flash` / `VISUAL_TIMEOUT=120` - 视觉候选页描述、原图隔离存储与问答核验；改 .env 后需重启
- `QWEN_EMBEDDING_MODEL=qwen3.7-text-embedding` - Embedding（M0）
- `JUDGE_PROVIDER=glm` / `GLM_JUDGE_MODEL=glm-5.3-flash` - 默认评估裁判；qwen 回退用 `JUDGE_PROVIDER=qwen` + `QWEN_JUDGE_MODEL=qwen3.7-max-2026-06-08`（跨裁判分数不可直接比较）
- `AGENT_MULTI_AGENT=false` - M7 A′ 多 Agent 图开关（true=编排器路由 4 子 Agent 的平铺图，false=单 Agent 图回退位）
- `CORE_INTENT_ENABLED=on` - core_intent 意图锚点开关：`off`=回滚旧 QueryIntent schema 不注入锚点（state.core_intent 保留但忽略、清理锚点消息、/sessions /messages 不返回）、`shadow`=只算不写不注入（指标存日志）、`on`=写 state + 注入锚点。改 .env 并重启后端进程后回滚，非法值回退 on
- `AGENT_TOKEN_BUDGET=55000` - 单轮 ReAct token 硬上限（web_research 多页 `web_fetch` 实测约 51000 token；仍须低于会话级 `AGENT_SESSION_TOKEN_BUDGET`）
- `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_BASE_URL` / `LANGFUSE_TIMEOUT=20` - 可观测（M2，fail-silent；2026-12-01 上报与云端读取闭环：langfuse 4.18 + otel 1.45，读取走 v2 observations cursor 分页；复跑 `scripts/verify_langfuse_trace.py`）
- `MCP_API_KEY` - MCP Server `/mcp` 认证（M3，为空则 fail-closed 拒绝所有请求）
- `MCP_ENABLE_WRITE` / `MCP_WRITE_USER_ID` / `MCP_DRY_RUN` - MCP 写工具三重闸门（默认全关：ENABLE_WRITE=true 且 WRITE_USER_ID 非空才暴露 `create_note`；DRY_RUN=true 只回预览不落库。本机当前为真写）
- `USE_LANGCHAIN_VECTORSTORE` - 必须与 FAISS 索引格式一致：现网索引是 `index.faiss + meta.json`（原生 store），置 true 会因缺 `index.pkl` 加载失败、检索恒空
- `TAVILY_API_KEY` - 仅 `WEB_SEARCH_PROVIDER=tavily` 时需要；为空则工具优雅降级
- `ASR_PROVIDER=deepseek` - 智能导入 ASR：`deepseek`=官方 `/v1/tools/asr`（主用，技术词准确）/ `sensevoice`=本地 sherpa-onnx（兜底、无 API 费）
- `ASR_FALLBACK_ENABLED=true` / `ASR_CHUNK_SECONDS=110` / `ASR_CHUNK_MAX_MB=8` - 主引擎失败自动降级；DeepSeek 单片时长/大小上限（官方硬限 120s/8MiB）
- `SENSEVOICE_CHUNK_SECONDS=300` / `SENSEVOICE_MODEL_DIR=./data/asr_models/sensevoice` - 本地引擎分段时长与模型目录（229MB、不入库）
- `YTDLP_COOKIES_FROM_BROWSER=chrome` / `YTDLP_COOKIES_FILE` - 抖音下载兜底的 cookie 来源；Windows DPAPI 解密失败时改用手动 cookies.txt

## API 路由前缀

所有 API 路由均以 `/api` 为前缀，主要端点：
- `/api/notes` - 笔记 CRUD（含 `GET /notes/{id}/backlinks` 反链、`GET /notes/{id}/unlinked-mentions` 未链接提及）
- `/api/folders` - 文件夹管理
- `/api/tags` - 标签管理
- `/api/search` - 搜索 + AI 问答
- `/api/graph/global` / `/api/graph/local/{id}` - 全局/局部知识图谱
- `/api/skills` - Skill 执行引擎
- `/api/prompts` - Prompt 管理
- `/api/import/pdf` - PDF 上传与 OCR/视觉处理
- `/api/import/douyin` - 抖音分享口令/链接转文字（body `{text}` → task_id；进度走 `/api/import/status/{task_id}` SSE；全文在 completed 事件的 `result.extracted_content`）
- `/api/import/notes/{note_id}/assets/{asset_id}/image` - 受保护的视觉原图读取端点
- `/api/agent/chat/stream` - Agent ReAct 问答（SSE：`final_answer` 后按需发送含 `message_id` 的 `sources` 来源与 `visual_evidence` 视觉证据事件）
- `/api/agent/sessions` - Agent 会话管理（`?q=` 标题关键词过滤、`?limit=` 条数上限；`on` 模式返回 core_intent 锚点摘要 goal+version）
- `/api/agent/sessions/{id}/messages` - 会话消息（过滤锚点 SystemMessage；`on` 模式额外返回完整 core_intent；助手消息含稳定 `id/sources`）
- `/api/agent/sessions/{id}/recovery` - 断流恢复核对（in-flight/blocked/ready）
- `/api/agent/sessions/{id}/sources/{source_id}/save` - 来源快照确认后入库；复用 artifact 与 `create_note`，幂等键 `agent:{session_id}:source:{source_id}`
- `/api/agent/sessions/{id}/tasks` - 任务列表（`GET`）/创建任务（`POST`，建 active、旧 active 完成）
- `/api/agent/sessions/{id}/tasks/{tid}/switch` - 切换当前任务（旧 active 完成、目标激活、写入图状态 current_task_id）
- `/api/agent/sessions/{id}/tasks/{tid}/restore` - 恢复非 active 任务
- `/api/agent/resume` - 审批恢复（`Command(resume=...)`，理由可合并约束/偏好进锚点）

## 深入文档

- [Code Wiki](docs/CODE_WIKI.md) — 代码架构全览（模块职责、核心类/函数、API 路由）
- [启动文档](docs/启动文档.md) — Windows/Anaconda 环境启动指南与故障排查
- [产品需求文档 (PRD)](docs/superpowers/specs/prd.md)
- [技术架构](docs/superpowers/specs/技术架构.md) — 含 §4.19 Agentic RAG 多 Agent 架构（架构图/子 Agent 策略/防御熔断）
- [Agentic RAG 升级笔记](docs/agentic-rag-upgrade/升级笔记.md) — Agentic RAG 升级的决策/踩坑/进展（持续维护）
- [Agentic RAG 实施计划](docs/agentic-rag-upgrade/实施计划.md) — M0-M7 执行步骤清单（含验收标准与 eval 硬门槛）
- [M7 多 Agent 协作计划](docs/agentic-rag-upgrade/多Agent协作计划.md) — 三方案对比 / A′ 平铺图定稿 / P0 风险清单 / 决策拍板
- [Agentic RAG 待做清单](docs/agentic-rag-upgrade/待做清单.md) — 收尾遗留与新发现缺陷（含 M7 盘点）
- [状态管理升级路线图](docs/状态管理升级/roadmap.md) — core_intent 意图锚点三期交付路线（一期单任务锚点/二期 task 分层/三期恢复核对+幂等），含当前进度与验收门禁；同目录有改造方案 v7、开发实施文档（TDD）、开发笔记
