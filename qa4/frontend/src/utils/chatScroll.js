/**
 * qa4 聊天区滚动目标（纯函数，便于 vitest）。
 *
 * 规则（相对 3.0）：
 * - 新问题：把问题气泡顶部对齐到可视区顶部附近（保留 margin）
 * - 内容增长 / 回答完成：不滚到底、不强行跟随（返回 null）
 */

/** 问题气泡相对可视区顶部的留白（px） */
export const QA_SCROLL_MARGIN_TOP = 8

/**
 * @typedef {'new_question' | 'content_growth' | 'answer_done'} ChatScrollReason
 */

/**
 * 计算聊天容器应设置的 scrollTop；返回 null 表示不要改滚动位置。
 *
 * @param {ChatScrollReason} reason
 * @param {{
 *   containerScrollTop?: number,
 *   containerClientHeight: number,
 *   containerScrollHeight: number,
 *   questionOffsetTop?: number,
 *   marginTop?: number,
 * }} layout
 * @returns {{ scrollTop: number } | null}
 */
export function computeChatScrollTarget(reason, layout = {}) {
  if (reason === 'content_growth' || reason === 'answer_done') {
    return null
  }
  if (reason !== 'new_question') {
    return null
  }
  const clientHeight = Number(layout.containerClientHeight) || 0
  const scrollHeight = Number(layout.containerScrollHeight) || 0
  const questionTop = Number(layout.questionOffsetTop) || 0
  const margin =
    layout.marginTop != null ? Number(layout.marginTop) : QA_SCROLL_MARGIN_TOP
  const maxScroll = Math.max(0, scrollHeight - clientHeight)
  const scrollTop = Math.min(Math.max(0, questionTop - margin), maxScroll)
  return { scrollTop }
}

/**
 * 问题行在滚动内容中的顶部偏移（相对 container 内容坐标系）。
 * @param {HTMLElement} container
 * @param {HTMLElement} questionEl
 */
export function questionOffsetTopInContainer(container, questionEl) {
  if (!container || !questionEl) return 0
  const cRect = container.getBoundingClientRect()
  const qRect = questionEl.getBoundingClientRect()
  return qRect.top - cRect.top + (container.scrollTop || 0)
}
