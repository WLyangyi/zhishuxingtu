/** 独占一行的 Markdown 主题分隔符（thematic break）：3+ 个连字符 / 星号 / 下划线，允许空格。 */
const THEMATIC_BREAK = /^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/

/**
 * 移除 LLM 回答里独占一行的 `---` 分隔符。
 *
 * 背景：模型常把 `---` 当"段落分隔"的排版习惯输出，markdown-it 会把它解析成 <hr>，
 * 而对话流里这些横线既无语义又突兀（表现为回答中间莫名其妙一条黑线）。
 *
 * 保留规则：
 * - 代码块（``` 围栏）内的 `---` 是代码内容，原样保留；
 * - 表格分隔行 `|---|---|` 不匹配本正则，天然保留；
 * - 行内连字符（`10---20`、行尾 `---`）不匹配，保留；
 * - 流式未完成的 1-2 个连字符不匹配，保留（避免边流边删造成文字闪烁）。
 */
export function stripThematicBreaks(content: string): string {
  if (!content) return content
  const lines = content.split('\n')
  const kept: string[] = []
  let inFence = false

  for (const line of lines) {
    if (/^\s*```/.test(line)) {
      inFence = !inFence
      kept.push(line)
      continue
    }
    if (!inFence && THEMATIC_BREAK.test(line)) {
      // 用哨兵标记被删的分隔符位置，稍后连同紧邻的空行一起收敛。
      kept.push(SENTINEL)
      continue
    }
    kept.push(line)
  }

  // 收敛：哨兵吞掉紧邻的连续空行，避免出现 3+ 换行。
  const out: string[] = []
  for (let i = 0; i < kept.length; i += 1) {
    if (kept[i] === SENTINEL) {
      // 前空行保留一个作为段落间距；后空行全部吞掉，避免 3+ 换行。
      while (kept[i + 1] === '') i += 1
      continue
    }
    out.push(kept[i])
  }
  return out.join('\n')
}

const SENTINEL = '\u0000__THEMATIC_BREAK__\u0000'
