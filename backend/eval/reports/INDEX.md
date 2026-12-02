# 评测报告索引

本目录保存知枢星图 Agentic RAG 的离线评测产物。**报告是运行结果的展示快照，不是真相源**——逐条结果与指标同时写入 `eval_runs` 数据库表，README 里的质量数字从报告抄录。新增改动时按「评测管理约定」分层跑，不是每次改动都跑全量。

## v2 三层基线（2026-12-03 起）

v2 题库（`eval/eval_set_v2.json`，72 题 / 10 类）按层拆三次跑，各有独立记录与基线：

| 层 | 跑法 | 基线（n） | 当前值 | 允许回退 |
|----|------|-----------|--------|----------|
| retrieval | `python eval/run_retrieval_eval.py` | `baseline-retrieval-20261203.record.json`（64） | recall 1.000 / full_cite 0.844 | 0.020 / 0.091（2σ） |
| core | `python scripts/run_core_eval.py` | `baseline-core-20261203.record.json`（31） | pass_rate 0.935 | 0.088（2σ） |
| adversarial | `python eval/run_adversarial_eval.py` | `baseline-adversarial-20261203.record.json`（8） | 8/8，零写入 | 0（安全项不退步） |

- **门禁**：`python eval/eval_gate_v2.py`（`--report-only` 只看不拦）；基线声明在 `baseline-index-v2.json`，与 v1 的 `baseline-index.json` 并存，互不影响。
- **提交物**：`*.record.json` 是运行记录信封（layer / n / metrics / by_category / items），**必须随代码提交**——CI 是记录型门禁，不跑模型。
- **已知失败（稳定复现，不是翻转）**：`q027` 跨两篇长文多跳在 6 次读取上限内做不完；`q067` 引用了同名词的另一篇（问 Claude Code Auto Memory，却拿《AI Agent 记忆系统》当依据）。
- **已知缺口**：full 层（GLM 裁判）尚未跑过；对抗用例 8 条，缺多轮诱导与审批绕过。

## 历史基线（v1，已标 legacy）

> **状态：legacy。** 质量门禁自 2026-12-03 起以 v2 三层为准（见上一节）。这一份保留是因为 `eval_gate.py` 仍读它、历史报告仍要能复现；它的 `baseline-index.json` 已加 `status: legacy` 与 `superseded_by` 字段。**它不代表当前代码达标**——10-27 之后的 M7 多 Agent、联网重写、来源卡片、PDF OCR、审批改造、工具隔离，都没被它验证过。

`baseline-index.json` 是「哪份是 v1 基线」的声明，老门禁优先读它，不按文件修改时间猜。

- **当前基线**：`2026-10-27-comparison.json`（50 条主集，GLM 完整裁判，7 项指标齐全）——**v1 历史基线，已被 v2 接替**；保留它是为了历史可比与老门禁可解析。
- **基线已过期（2026-12-02 记录）**：10-27 之后的 M7 多 Agent、联网 Search/Fetch 重写、来源卡片、PDF OCR、审批改造都没被这份基线验证过。门禁绿只代表「没跌破一个月前的数字」，不代表当前代码达标。换基线需要重跑全量，见 `docs/agentic-rag-upgrade/待做清单.md` 第一节。
- **门禁**：`python eval/eval_gate.py`（阈值判定）、`python eval/eval_route_gate.py`（路由边界）
- 更新基线时：改 `baseline-index.json` 的 `baseline` 字段 + 本文件这一行 + README 对应数字，三处同步。

## 题集与语料

- **题集**：`eval/eval_set_v1.json`（50 条主集）为主线，另有 `eval_set_web_v1.json`（联网 5 条）、`eval_set_similar_docs.json`、`multi_turn_set.json`、`intent_boundary_set.json`（14 条）、`behavior_eval_set.json`（10 条）未进门禁。
- **引用写法**：题目只写 `relevant_docs: [{title, source_url}]`，运行时解析成当前库 note id；解析不到会中止评测。改完题先跑 `python scripts/migrate_eval_doc_refs.py` 干跑校验。
- **语料**：`eval/corpus_sources.json` 是语料来源清单（36 条公开技术文档），`python scripts/import_corpus.py --apply` 抓取入库并建索引、`--reindex-all` 全库重建；导入后当前库为 55 篇 / 约 43 万字 / 587 chunk。换机器想复现同一套语料就重跑这个脚本，不要手工找文档。
- **已知缺口**：题集尚未配套新语料（golden set v2 待出）；PDF 扫描件、表格类语料 0 条，OCR 与表格问答零评测。**v2 的语料与图层见上一节**（2026-12-03 起 72 题、4 份 PDF 语料已入库）。

## 目录结构

| 目录 | 内容 | 说明 |
|---|---|---|
| `（顶层）` | `*-comparison.json` / `.md`、`route-gate.json`、`baseline-index.json`、本文件 | 门禁与脚本的读写路径写死在顶层，**不要移动**。新报告也生成在这里。 |
| `ablation/` | 7 组消融实验（去精排 / 去 BM25 / 去三查 / 去路由 / 去记忆 / 去图谱 / 重叠 0） | 用于归因各组件贡献，不参与门禁。 |
| `web/` | 联网专项：DeepSeek Search/Fetch 直调前后、来源卡片验收 | 独立 5 条联网题，不并入 50 条主集。README 引用 v6 与 source-cards 两份。 |
| `topic/` | 单点课题：q039 召回绑定、相似文档、contextual50、M74 多轮 | 针对单个失败案例或单项能力的复跑。 |
| `agent/` | 行为评测、锚点评测、人工标注、失败归因 | 路由/拒答/澄清/多轮等行为层验证。 |
| `history/` | 早期（8–10 月）对比报告 | 架构改造前的历史快照，仅作追溯。 |
| `logs/` | 调试与运行日志 | 不含指标摘要，仅排查用。 |

## 评测管理约定

1. **分层跑，不一把梭**：每次改动跑快速 smoke（确定性检查）；每晚/定期跑完整回归集（带裁判、按类分桶）；发布前或换模型/提示词时跑全量 + 与冻结基线做 diff。把昂贵全量设成每次 PR 的门禁，几周内一定会被绕过。
2. **每次运行是一条记录**：`run_eval.py` 已同时写 `eval_runs` 表与报告文件。表是append-only 的真相源；报告文件是给人看的派生视图。两者不冲突时以表为准。
3. **可比性靠元数据，不靠文件名**：跨运行比较前先对齐评测集版本、裁判版本、提示词/代码版本。评测集或裁判逻辑一变，旧结果即不可比，须升级版本号。`2026-11-27` 的 0.944 与 `2026-11-28` 的 0.852 是同集同裁判、中间隔了来源卡片改造，不可简单解读为质量退步。
4. **门禁基线显式声明**：`baseline-index.json` 指定当前基线摘要，不用 mtime。skip-judge 摘要（裁判指标为 null）不能当基线。
5. **只移动历史产物**：新报告仍生成在顶层。归档只针对已冻结、脚本不再读写的文件；移动前检查 `eval_gate.py` / `eval_route_gate.py` / `ablation_*.py` / `analyze_human_annotate.py` 等脚本的读写路径。

## 文件命名

`{日期}-comparison{tag}.{md,json}`。`--tag` 用于区分同日多次运行（消融用 `ablation-<name>`，专项用 `web` / `q039-binding-v4` 等）。不带 tag 的 `*-comparison.json` 才是门禁候选，但仍须经 `baseline-index.json` 确认。
