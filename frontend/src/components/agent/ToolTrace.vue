<template>
  <div class="trace">
    <p v-if="!events.length" class="trace__empty">{{ emptyText }}</p>

    <button
      v-if="collapsedCount > 0"
      type="button"
      class="trace__more"
      :aria-expanded="showAll"
      @click="showAll = !showAll"
    >
      <ChevronDown :size="11" :stroke-width="1.8" :class="['trace__more-chevron', showAll && 'trace__more-chevron--open']" />
      {{ showAll ? '收起过程' : `展开前 ${collapsedCount} 步过程` }}
    </button>

    <details
      v-for="(event, index) in visibleEvents"
      :key="event.id || `${event.type}-${index}`"
      :class="['trace__card', `trace__card--${event.type}`]"
      :open="shouldOpen(event, index)"
    >
      <summary class="trace__head">
        <component :is="iconOf(event.type)" :size="12" :stroke-width="1.8" class="trace__icon" />
        <span class="trace__label">{{ labelOf(event) }}</span>
        <span v-if="event.latency_ms !== undefined" class="num trace__latency">{{ event.latency_ms }}ms</span>
        <span v-if="event.status" :class="['trace__status', `trace__status--${event.status}`]">
          {{ statusOf(event.status) }}
        </span>
        <ChevronDown :size="12" :stroke-width="1.8" class="trace__chevron" />
      </summary>
      <pre class="trace__body">{{ textOf(event) }}</pre>
    </details>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Brain, ChevronDown, Compass, Eye, ShieldCheck, Wrench } from 'lucide-vue-next'
import type { TimelineEvent } from '@/api/agent'

const props = withDefaults(
  defineProps<{
    events: TimelineEvent[]
    emptyText?: string
    /** 默认显示最近 N 步，更早的步骤折叠进入口；0=全部显示。 */
    maxVisible?: number
  }>(),
  {
    emptyText: 'Agent 运行后，这里会显示思考、工具调用与检查过程。',
    maxVisible: 0
  }
)

const showAll = ref(false)

/** 失败/被拒的步骤即使落在折叠区也必须浮出——异常不能被"收起过程"吃掉。 */
function isFailure(event: TimelineEvent): boolean {
  return event.status === 'error' || event.status === 'rejected'
}

const visibleEvents = computed(() => {
  if (props.maxVisible <= 0 || showAll.value) return props.events
  const tail = props.events.slice(-props.maxVisible)
  const forced = props.events.filter(isFailure)
  const keep = new Set([...tail, ...forced])
  return props.events.filter((event) => keep.has(event))
})
const collapsedCount = computed(() =>
  showAll.value ? 0 : Math.max(0, props.events.length - visibleEvents.value.length)
)

/** 失败项默认展开（错误不能被折叠吃掉）；否则最后一条 action 默认展开。 */
function shouldOpen(event: TimelineEvent, index: number): boolean {
  if (event.status === 'error' || event.status === 'rejected') return true
  return index === visibleEvents.value.length - 1 && event.type === 'action'
}

const LABELS: Record<string, string> = {
  thought: '思考',
  action: '工具调用',
  observation: '观察',
  check: '质量检查',
  intent: '意图识别',
  tool: '工具'
}

const STATUS: Record<string, string> = {
  success: '成功',
  pending: '待审批',
  rejected: '已拒绝',
  error: '失败'
}

function iconOf(type: TimelineEvent['type']) {
  if (type === 'thought') return Brain
  if (type === 'observation') return Eye
  if (type === 'check') return ShieldCheck
  if (type === 'intent') return Compass
  return Wrench
}

function labelOf(event: TimelineEvent) {
  if (event.type === 'tool' && event.tool_name) return event.tool_name
  if (event.type === 'action' && event.tool_name) return `调用 ${event.tool_name}`
  return LABELS[event.type] ?? event.type
}

function textOf(event: TimelineEvent) {
  if (event.content) return event.content
  const parts: string[] = []
  if (event.args) parts.push(`参数：${JSON.stringify(event.args, null, 2)}`)
  if (event.result) {
    const result = typeof event.result === 'string' ? event.result : JSON.stringify(event.result, null, 2)
    parts.push(`结果：${result}`)
  }
  return parts.join('\n\n') || '处理中…'
}

function statusOf(status: string) {
  return STATUS[status] ?? status
}
</script>

<style scoped>
.trace {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.trace__empty {
  padding: 10px 4px;
  font-size: 11px;
  line-height: 1.7;
  color: var(--t3);
}

.trace__more {
  display: inline-flex;
  align-items: center;
  align-self: flex-start;
  gap: 4px;
  padding: 3px 2px;
  border: 0;
  background: none;
  font-family: var(--font-mono);
  font-size: 9.5px;
  letter-spacing: 0.02em;
  color: var(--t3);
  cursor: pointer;
}

.trace__more:hover {
  color: var(--gold);
}

.trace__more-chevron {
  transition: transform var(--d-fast) var(--ease-out);
}

.trace__more-chevron--open {
  transform: rotate(180deg);
}

.trace__card {
  flex: 0 0 auto;
  min-height: 28px;
  border: 1px solid var(--line);
  border-left: 2px solid var(--line-strong);
  border-radius: var(--r-sm);
  background: color-mix(in srgb, var(--panel) 35%, transparent);
  overflow: hidden;
}

.trace__card--action {
  border-left-color: var(--gold);
}

.trace__card--check {
  border-left-color: var(--sage);
}

.trace__card--intent {
  border-left-color: var(--steel);
}

.trace__head {
  display: flex;
  align-items: center;
  gap: 7px;
  min-height: 28px;
  padding: 0 8px;
  cursor: pointer;
  list-style: none;
}

.trace__head::-webkit-details-marker {
  display: none;
}

.trace__icon {
  color: var(--t3);
}

.trace__card--action .trace__icon {
  color: var(--gold);
}

.trace__label {
  flex: 1;
  min-width: 0;
  font-family: var(--font-mono);
  font-size: 9.5px;
  letter-spacing: 0.03em;
  color: var(--t2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.trace__latency {
  font-size: 8.5px;
  color: var(--t3);
}

.trace__status {
  font-family: var(--font-mono);
  font-size: 8px;
  letter-spacing: 0.04em;
  color: var(--t3);
}

.trace__status--success {
  color: var(--success);
}

.trace__status--error,
.trace__status--rejected {
  color: var(--danger);
}

.trace__status--pending {
  color: var(--gold);
}

.trace__chevron {
  color: var(--t3);
  transition: transform var(--d-fast) var(--ease-out);
}

.trace__card[open] .trace__chevron {
  transform: rotate(180deg);
}

.trace__body {
  max-height: 220px;
  margin: 0;
  padding: 8px 10px 10px;
  border-top: 1px solid var(--line);
  overflow: auto;
  font-family: var(--font-mono);
  font-size: 10px;
  line-height: 1.7;
  color: var(--t3);
  white-space: pre-wrap;
  word-break: break-word;
}
</style>
