/**
 * Markdown 渲染（markdown-it）：
 * - html: false —— 不渲染原始 HTML，防 XSS（SECURITY.md 精神）
 * - linkify + 表格 + 代码块
 * - 引用标记 [n] → 可点击引用按钮（排除代码块/行内代码内的文本）
 */
import MarkdownIt from 'markdown-it'

export const md = new MarkdownIt({
  html: false,
  linkify: true,
  breaks: true,
  typographer: false,
})

// 链接统一新窗口打开
const defaultLinkOpen =
  md.renderer.rules.link_open ??
  ((tokens, idx, options, _env, self) => self.renderToken(tokens, idx, options))

md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  tokens[idx].attrSet('target', '_blank')
  tokens[idx].attrSet('rel', 'noopener noreferrer')
  return defaultLinkOpen(tokens, idx, options, env, self)
}

/**
 * 渲染 markdown，并把正文中的 [1]/[2] 引用标记替换为 <button class="cite">，
 * 供上层点击展开并定位到引用来源。
 */
export function renderMarkdownWithCitations(text: string): string {
  const html = md.render(text)
  // 按代码块/行内代码切分，只处理代码之外的部分
  const parts = html.split(/(<pre[\s\S]*?<\/pre>|<code[\s\S]*?<\/code>)/g)
  for (let i = 0; i < parts.length; i += 2) {
    parts[i] = parts[i].replace(/\[(\d{1,2})\]/g, (_m, n: string) => {
      return `<button class="cite" data-cite="${n}" type="button">[${n}]</button>`
    })
  }
  return parts.join('')
}
