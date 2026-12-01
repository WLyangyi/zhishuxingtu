import { describe, expect, it } from 'vitest'
import { stripThematicBreaks } from '../markdown'

describe('stripThematicBreaks', () => {
  it('移除独占一行的 --- 分隔符', () => {
    const input = '第一段\n\n---\n\n第二段'
    expect(stripThematicBreaks(input)).toBe('第一段\n\n第二段')
  })

  it('移除多个连续分隔符', () => {
    const input = 'A\n---\nB\n***\nC\n___\nD'
    expect(stripThematicBreaks(input)).toBe('A\nB\nC\nD')
  })

  it('保留正文里的连字符与水平线不在行首的情况', () => {
    const input = '价格是 10---20 元\n- 列表项\n行尾 ---'
    expect(stripThematicBreaks(input)).toBe(input)
  })

  it('流式未完成的 --- 前缀（1-2 个连字符）不误删', () => {
    expect(stripThematicBreaks('段落\n--')).toBe('段落\n--')
    expect(stripThematicBreaks('段落\n-')).toBe('段落\n-')
  })

  it('代码块里的 --- 保持原样（不破坏代码语义）', () => {
    const input = '示例：\n```yaml\nkey: value\n---\nother: value\n```\n结束'
    expect(stripThematicBreaks(input)).toBe(input)
  })

  it('表格分隔行 |---|---| 不被误删', () => {
    const input = '| A | B |\n|---|---|\n| 1 | 2 |'
    expect(stripThematicBreaks(input)).toBe(input)
  })
})
