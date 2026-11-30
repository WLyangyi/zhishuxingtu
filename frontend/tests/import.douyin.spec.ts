import { describe, it, expect, vi, beforeEach } from 'vitest'

vi.mock('@/api', () => ({
  default: { post: vi.fn(() => Promise.resolve({ data: { data: { task_id: 't1' }, message: 'ok' } })) }
}))

import api from '@/api'
import { importApi } from '@/api/import'

describe('抖音导入 API', () => {
  beforeEach(() => {
    vi.mocked(api.post).mockClear()
  })

  it('粘贴分享口令时提交到 /import/douyin', async () => {
    const shareText = '复制打开抖音 https://v.douyin.com/abc/ 看看'

    const result = await importApi.submitDouyin(shareText)

    expect(api.post).toHaveBeenCalledWith('/import/douyin', { text: shareText })
    expect(result.data.task_id).toBe('t1')
  })
})
