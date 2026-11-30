import { mount, flushPromises } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { saveAsNoteMock, suggestCategoryMock } = vi.hoisted(() => ({
  saveAsNoteMock: vi.fn(),
  suggestCategoryMock: vi.fn()
}))

vi.mock('@/api/import', () => ({
  importApi: {
    saveAsNote: saveAsNoteMock,
    suggestCategory: suggestCategoryMock,
    regenerate: vi.fn()
  }
}))

const { foldersListMock } = vi.hoisted(() => ({
  foldersListMock: vi.fn()
}))
vi.mock('@/api/folders', () => ({
  foldersApi: { list: foldersListMock }
}))

vi.mock('@/stores/notification', () => ({
  useNotificationStore: () => ({ success: vi.fn(), error: vi.fn() })
}))

import ImportResult from '../ImportResult.vue'
import { useImportStore } from '@/stores/import'

describe('导入结果保存', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    foldersListMock.mockResolvedValue({
      data: [{ id: 'folder-1', name: '研发', parent_id: null, level: 0, category_id: 'c1', note_count: 0, created_at: '', children: [] }]
    } as any)
    suggestCategoryMock.mockResolvedValue({ data: { recommended_folder_id: null } } as any)
    saveAsNoteMock.mockResolvedValue({ data: { note_id: 'new-note' } } as any)
  })

  it('保存成功后跳转到 /library 并带上新笔记和文件夹定位参数', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/library', name: 'Library', component: { template: '<div />' } },
        { path: '/', component: { template: '<div />' } }
      ]
    })
    await router.push('/')
    await router.isReady()

    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useImportStore()
    store.currentTask = {
      task_id: 't1', source_type: 'douyin', status: 'completed', progress: 100,
      progress_message: '', result: {
        title: '标题', summary: '', key_points: [], tags: [], extracted_content: '全文'
      },
      created_at: '', updated_at: ''
    } as any
    store.showResultModal = true

    const wrapper = mount(ImportResult, {
      global: { plugins: [router, pinia] },
      attachTo: document.body
    })
    await flushPromises()

    // 选一个文件夹
    const select = wrapper.find('.folder-selector')
    if (select.exists()) {
      await select.setValue('folder-1')
    }

    // AppModal 用 Teleport，按钮在 document.body 而非 wrapper 内
    const buttons = Array.from(document.querySelectorAll('button'))
    const saveBtn = buttons.find((b) => b.textContent?.includes('保存为笔记'))
    expect(saveBtn).toBeDefined()
    saveBtn!.click()
    await flushPromises()

    expect(router.currentRoute.value.path).toBe('/library')
    expect(router.currentRoute.value.query.note).toBe('new-note')

    wrapper.unmount()
    document.body.innerHTML = ''
  })


  it('打开弹窗时自动预选推荐文件夹，且显示推荐理由', async () => {
    suggestCategoryMock.mockResolvedValue({
      data: {
        recommended_folder_id: 'folder-1',
        recommended_folder_path: '工作 / 研发',
        confidence_score: 0.9,
        reasoning: '测试推荐'
      }
    } as any)
    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useImportStore()
    store.currentTask = {
      task_id: 't1', source_type: 'douyin', status: 'completed', progress: 100,
      progress_message: '', result: {
        title: '标题', summary: '', key_points: [], tags: [], extracted_content: '全文'
      },
      created_at: '', updated_at: ''
    } as any
    store.showResultModal = false

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/', component: { template: '<div />' } }]
    })
    await router.push('/')
    await router.isReady()

    const wrapper = mount(ImportResult, {
      global: { plugins: [router, pinia] },
      attachTo: document.body
    })
    store.showResultModal = true
    await flushPromises()

    expect(suggestCategoryMock).toHaveBeenCalledWith('t1')
    // Teleport 内容在 document.body
    expect(document.querySelector('.folder-selector')).not.toBeNull()
    expect(document.body.textContent).toContain('已推荐：工作 / 研发')

    wrapper.unmount()
    document.body.innerHTML = ''
  })
})
