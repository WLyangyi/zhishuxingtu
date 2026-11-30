import { describe, it, expect } from 'vitest'
import type { FolderTree } from '@/types/folder'
import { folderFullPath, foldersForSelect, visibleFolders } from '@/lib/library'

const tree: FolderTree[] = [
  {
    id: 'root1', name: '学习', parent_id: null, level: 0, category_id: 'c1',
    note_count: 3, created_at: '',
    children: [
      { id: 'child1', name: 'Java', parent_id: 'root1', level: 1, category_id: 'c1', note_count: 2, created_at: '', children: [] },
      { id: 'child2', name: 'Python', parent_id: 'root1', level: 1, category_id: 'c1', note_count: 1, created_at: '', children: [] }
    ]
  },
  {
    id: 'root2', name: '游戏', parent_id: null, level: 0, category_id: 'c1',
    note_count: 0, created_at: '', children: []
  }
]

describe('文件夹树工具', () => {
  it('生成全路径，用于下拉框区分同名文件夹', () => {
    expect(folderFullPath('child1', tree)).toBe('学习 / Java')
    expect(folderFullPath('root2', tree)).toBe('游戏')
  })

  it('下拉框选项包含子文件夹及全路径', () => {
    const options = foldersForSelect(tree)
    expect(options.map((o) => o.label)).toEqual(['学习', '学习 / Java', '学习 / Python', '游戏'])
  })

  it('默认只展开一级：只显示顶层，展开后显示其子级', () => {
    expect(visibleFolders(tree, new Set()).map((f) => f.id)).toEqual(['root1', 'root2'])
    expect(visibleFolders(tree, new Set(['root1'])).map((f) => f.id)).toEqual(['root1', 'child1', 'child2', 'root2'])
  })
})

describe('根目录笔记筛选', () => {
  const notes = [
    { id: 'n1', folder_id: null, title: '根目录笔记' },
    { id: 'n2', folder_id: 'child1', title: '文件夹笔记' }
  ] as any

  it('选中未分类时只显示根目录笔记', async () => {
    const { filterLibraryNotes } = await import('@/lib/library')
    const result = filterLibraryNotes(notes, {
      categoryId: null, folderId: '__unfiled__', tagId: null, keyword: ''
    }, tree)
    expect(result.map((n: any) => n.id)).toEqual(['n1'])
  })
})
