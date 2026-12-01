import { mount, flushPromises } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AgentObservability from '../AgentObservability.vue'

const api = vi.hoisted(() => ({
  getTraces: vi.fn(),
  getObservabilitySummary: vi.fn(),
  getTimeline: vi.fn()
}))

vi.mock('@/api/agent', () => ({ agentApi: api }))

function traceRow(id: string, source: 'local' | 'langfuse' = 'langfuse') {
  return {
    id,
    name: `trace-${id}`,
    timestamp: '2026-12-01T05:57:07Z',
    latency_ms: 1200,
    total_cost: 0.001,
    total_tokens: 150,
    tool_calls: 0,
    status: 'success',
    source,
    url: null
  }
}

const summary = {
  sessions: 1,
  tool_calls: 2,
  avg_tool_latency_ms: 100,
  success_rate: 1,
  pending_approvals: 0,
  rejected_calls: 0,
  preferences: 0,
  tool_distribution: [],
  langfuse_configured: true
}

async function mountView() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/observability', component: AgentObservability },
      { path: '/ai', component: { template: '<div>AI</div>' } }
    ]
  })
  await router.push('/observability')
  await router.isReady()
  const wrapper = mount(AgentObservability, { global: { plugins: [router] } })
  await flushPromises()
  return wrapper
}

function findButton(wrapper: ReturnType<typeof mount>, text: string) {
  return wrapper.findAll('button').find((b) => b.text() === text)
}

describe('AgentObservability 分页契约', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.getObservabilitySummary.mockResolvedValue(summary)
    api.getTimeline.mockResolvedValue([])
  })

  it('云端源用 cursor 加载更多并追加 rows', async () => {
    api.getTraces
      .mockResolvedValueOnce({
        source: 'langfuse',
        data: [traceRow('t1')],
        meta: { limit: 20, next_cursor: 'c2', has_more: true }
      })
      .mockResolvedValueOnce({
        source: 'langfuse',
        data: [traceRow('t2')],
        meta: { limit: 20, next_cursor: null, has_more: false }
      })

    const wrapper = await mountView()
    expect(wrapper.text()).toContain('trace-t1')
    const more = findButton(wrapper, '加载更多')
    expect(more).toBeTruthy()

    await more!.trigger('click')
    await flushPromises()

    expect(api.getTraces).toHaveBeenLastCalledWith('langfuse', 1, 20, 'c2')
    expect(wrapper.text()).toContain('trace-t1')
    expect(wrapper.text()).toContain('trace-t2')
    expect(findButton(wrapper, '加载更多')).toBeUndefined()
  })

  it('本地源保留 page 翻页', async () => {
    api.getTraces.mockResolvedValue({
      source: 'local',
      data: [traceRow('l1', 'local')],
      meta: { page: 1, limit: 20, total_items: 40, total_pages: 2 }
    })

    const wrapper = await mountView()
    expect(wrapper.text()).toContain('1 / 2')
    expect(findButton(wrapper, '加载更多')).toBeUndefined()
  })
})