/**
 * 经文块 UI 辅助（规格用）。
 * qa4 经文定向不推职事摘要：小标题「相关职事信息」一律不显示。
 */

export const BIBLE_MINISTRY_TITLES = Object.freeze([
  '相关职事信息',
  '相關職事信息',
  'Related Ministry Messages',
])

/** 是否渲染职事小标题。qa4 固定 false。 */
export function showBibleMinistryHeader(_opts = {}) {
  return false
}

/** 经文回答正文（不含职事区）不得包含职事小标题文案。 */
export function bibleAnswerBodyHasMinistryTitle(htmlOrText) {
  const s = String(htmlOrText || '')
  return BIBLE_MINISTRY_TITLES.some((t) => s.includes(t))
}
