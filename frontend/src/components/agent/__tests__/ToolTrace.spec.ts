import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import ToolTrace from '../ToolTrace.vue'

describe('ToolTrace', () => {
  it('渲染事件标签、延迟与正文', () => {
    const wrapper = mount(ToolTrace, {
      props: {
        events: [
          { type: 'action', tool_name: 'search_notes', content: '检索「Agent」', latency_ms: 42, status: 'success' },
          { type: 'observation', content: '命中 3 篇笔记' }
        ]
      }
    })

    expect(wrapper.text()).toContain('调用 search_notes')
    expect(wrapper.text()).toContain('42ms')
    expect(wrapper.text()).toContain('成功')
    expect(wrapper.text()).toContain('命中 3 篇笔记')
  })

  it('空状态给出提示', () => {
    const wrapper = mount(ToolTrace, { props: { events: [], emptyText: '暂无轨迹' } })
    expect(wrapper.text()).toContain('暂无轨迹')
  })
})

describe('ToolTrace 渐进式披露', () => {
  const many = Array.from({ length: 8 }, (_, i) => ({
    type: 'thought' as const,
    content: `思考步骤 ${i + 1}`,
    id: `e${i}`
  }))
  many[7] = { type: 'action', tool_name: 'create_note', content: '写入笔记', id: 'e7' } as never

  it('超过 maxVisible 时，前面的步骤折叠进一个可展开入口', async () => {
    const wrapper = mount(ToolTrace, { props: { events: many, maxVisible: 3 } })
    expect(wrapper.findAll('.trace__card')).toHaveLength(3)
    const toggle = wrapper.find('.trace__more')
    expect(toggle.exists()).toBe(true)
    expect(toggle.text()).toContain('5')
    await toggle.trigger('click')
    await wrapper.vm.$nextTick()
    expect(wrapper.findAll('.trace__card')).toHaveLength(8)
  })

  it('不超过 maxVisible 时全部显示，无折叠入口', () => {
    const wrapper = mount(ToolTrace, {
      props: { events: many.slice(0, 2), maxVisible: 3 }
    })
    expect(wrapper.findAll('.trace__card')).toHaveLength(2)
    expect(wrapper.find('.trace__more').exists()).toBe(false)
  })

  it('折叠区里的失败事件强制浮出并默认展开', () => {
    // 失败项落在前半段（本应被"只显示最近 N 条"折叠掉）
    const events = [
      { type: 'action', content: '失败', status: 'error', id: 'a' },
      { type: 'thought', content: 'y', id: 'b' },
      { type: 'thought', content: 'z', id: 'c' },
      { type: 'action', content: '完成', id: 'd' }
    ] as never[]
    const wrapper = mount(ToolTrace, { props: { events, maxVisible: 2 } })
    expect(wrapper.findAll('.trace__card')).toHaveLength(3)
    const failure = wrapper.findAll('.trace__card')[0]
    expect(failure.text()).toContain('失败')
    expect(failure.attributes('open')).toBeDefined()
  })
})
