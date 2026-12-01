import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { afterEach, describe, expect, it } from 'vitest'
import ApprovalCard from '../ApprovalCard.vue'

describe('ApprovalCard', () => {
  let wrapper: ReturnType<typeof mount> | null = null

  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('按 Y 批准执行', async () => {
    wrapper = mount(ApprovalCard, {
      props: { title: '写入笔记：Agentic RAG', status: 'pending' }
    })
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'y' }))
    await nextTick()
    expect(wrapper.emitted('approve')).toHaveLength(1)
  })

  it('按 N 拒绝执行', async () => {
    wrapper = mount(ApprovalCard, {
      props: { title: '写入笔记：Agentic RAG', status: 'pending' }
    })
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'n' }))
    await nextTick()
    expect(wrapper.emitted('reject')).toHaveLength(1)
  })

  it('在输入框中按 Y 不触发审批', async () => {
    wrapper = mount(ApprovalCard, {
      props: { title: '写入笔记', status: 'pending' },
      attachTo: document.body
    })
    const input = document.createElement('input')
    document.body.appendChild(input)
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'y', bubbles: true }))
    await nextTick()
    expect(wrapper.emitted('approve')).toBeUndefined()
    input.remove()
  })

  it('已批准后折叠为单行记录', () => {
    wrapper = mount(ApprovalCard, {
      props: { title: '写入笔记', status: 'approved', decidedAt: '23:04' }
    })
    expect(wrapper.text()).toContain('已批准')
    expect(wrapper.text()).toContain('23:04')
    expect(wrapper.text()).not.toContain('批准执行')
  })
})

describe('ApprovalCard 笔记审批编辑', () => {
  let wrapper: ReturnType<typeof mount> | null = null

  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  const noteProps = {
    title: '创建知识库笔记',
    status: 'pending' as const,
    editable: true,
    initialTitle: 'AI 原标题',
    initialContent: 'AI 整理的正文',
    initialFolderId: null,
    folderOptions: [
      { value: '', label: '根目录（未分类）' },
      { value: 'f1', label: '工作 / 项目' }
    ]
  }

  it('展示可编辑的标题与正文，初始值来自 AI 提案', async () => {
    wrapper = mount(ApprovalCard, { props: noteProps })
    expect((wrapper.find('input.approval__title-input').element as HTMLInputElement).value).toBe('AI 原标题')
    expect((wrapper.find('textarea.approval__content-input').element as HTMLTextAreaElement).value).toBe('AI 整理的正文')
  })

  it('批准时 emit 用户修改后的标题/正文/目录', async () => {
    wrapper = mount(ApprovalCard, { props: noteProps })
    await wrapper.find('input.approval__title-input').setValue('我改的标题')
    await wrapper.find('textarea.approval__content-input').setValue('我改的正文')
    await wrapper.find('select.approval__folder-select').setValue('f1')
    await wrapper.find('button.approval__approve').trigger('click')
    const payload = (wrapper.emitted('approve') as unknown as Array<[unknown]>)[0][0]
    expect(payload).toMatchObject({
      title: '我改的标题',
      content: '我改的正文',
      folder_id: 'f1'
    })
  })

  it('拒绝时不附带 overrides', async () => {
    wrapper = mount(ApprovalCard, { props: noteProps })
    await wrapper.find('button.approval__reject').trigger('click')
    expect((wrapper.emitted('reject') as unknown as Array<[unknown]>)[0][0]).toBeUndefined()
  })
})
