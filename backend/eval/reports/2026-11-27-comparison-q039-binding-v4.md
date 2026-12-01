# Agentic RAG 对比报告(agent-q039-binding-v4)

生成时间:2026-11-27 13:00  评测条数:1
裁判口径:glm / glm-5.3-flash

## 总体指标

| 指标 | 旧基线 baseline | 新 agent |
|---|---|---|
| recall@k | 0.000 | 1.000 |
| faithfulness | — | 0.900 |
| answer_relevancy | — | 1.000 |
| context_recall | — | 1.000 |
| answer_coverage | — | 1.000 |
| pass 率 | — | 1/1 = 100.0% |

> context_recall / answer_coverage 为 Phase 3 新增指标,仅对 agent 侧计算(基线侧不参与消融对比,故留空)。

## 按分类分桶

| 分类 | 条数 | recall(b/a) | faithful(b/a) | relevancy(b/a) | ctx_recall(a) | coverage(a) |
|---|---|---|---|---|---|---|
| comparison | 1 | 0.000/1.000 | —/0.900 | —/1.000 | 1.000 | 1.000 |

## Agent 意图分布与成本

- 意图分布: {'knowledge': 1}
- agent 平均工具调用次数: 5.00
- agent 平均 token 消耗: 15485
- agent 平均成本(估算): ¥0.0310/条

## 失败归因分布

| 归因 | 条数 |
|---|---|
| pass | 1 |

## 延迟(M7.2 口径,graph.stream 端到端)

| 链路 | 均值 ms | P95 ms |
|---|---|---|
| baseline | — | — |
| agent | 13899 | 13899 |

- 路由准确率(vs expected_intent): 1/1 = 100.0%


## 逐条明细

| id | 分类 | recall(b/a) | faithful(b/a) | relevancy(b/a) | ctx_recall(a) | coverage(a) | 判定 | 失败归因 | 问题 |
|---|---|---|---|---|---|---|---|---|---|
| q039 | comparison | 0.000/1.000 | —/0.900 | —/1.000 | 1.000 | 1.000 | 通过 | — | 豆包API接入与Think关键字分别解决什么问题？ |
