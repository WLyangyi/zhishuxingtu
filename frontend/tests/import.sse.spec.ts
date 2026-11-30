import { describe, it, expect, vi, beforeEach } from 'vitest'

const { getTaskMock, submitDouyinMock, postMock } = vi.hoisted(() => ({
  getTaskMock: vi.fn(),
  submitDouyinMock: vi.fn(),
  postMock: vi.fn()
}))

vi.mock('@/api/import', () => ({
  importApi: {
    submitDouyin: submitDouyinMock,
    getTask: getTaskMock
  }
}))

vi.mock('@/api', () => ({
  default: { post: postMock }
}))

vi.mock('@/stores/notification', () => ({
  useNotificationStore: () => ({ success: vi.fn(), error: vi.fn() })
}))

import { setActivePinia, createPinia } from 'pinia'
import { useImportStore } from '@/stores/import'

describe('导入 SSE 断路恢复', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    getTaskMock.mockReset()
    submitDouyinMock.mockReset()
    submitDouyinMock.mockResolvedValue({ data: { task_id: 't1', text: '口令' } } as any)
    getTaskMock.mockResolvedValue({
      data: {
        task_id: 't1', source_type: 'douyin', status: 'completed', progress: 100,
        progress_message: '处理完成', result: null, extracted_content: '全文',
        created_at: '', updated_at: ''
      }
    } as any)
  })

  it('SSE 完成消息里的全文写入 currentTask，结果页可见', async () => {
    const encoder = new TextEncoder()
    const stream = new ReadableStream({
      start(controller) {
        const msg = JSON.stringify({
          type: 'completed', progress: 100,
          result: {
            title: '测试标题', summary: '', key_points: [], tags: [],
            extracted_content: '这是转写的全文，前端必须能看到', source_info: null
          }
        })
        controller.enqueue(encoder.encode(`data: ${msg}\n\n`))
        controller.close()
      }
    })
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve({ ok: true, body: stream })))

    const store = useImportStore()
    await store.submitDouyin('https://v.douyin.com/abc/')
    await new Promise((r) => setTimeout(r, 50))

    expect(store.currentTask?.extracted_content).toBe('这是转写的全文，前端必须能看到')
    expect(store.showResultModal).toBe(true)
  })

  it('SSE 正常结束但任务未完成时，回退轮询拿最终结果', async () => {
    const encoder = new TextEncoder()
    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(encoder.encode('data: {"type":"progress","progress":34,"message":"转录中"}\n\n'))
        controller.close()
      }
    })

    const fetchMock = vi.fn(() => Promise.resolve({ ok: true, body: stream }))
    vi.stubGlobal('fetch', fetchMock)

    const store = useImportStore()
    await store.submitDouyin('https://v.douyin.com/abc/')
    await new Promise((r) => setTimeout(r, 1800))

    expect(fetchMock).toHaveBeenCalled()
    expect(getTaskMock).toHaveBeenCalledWith('t1')
    expect(store.currentTask?.status).toBe('completed')
    expect(store.currentTask?.progress).toBe(100)
  })
})
