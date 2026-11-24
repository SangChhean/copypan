/**
 * 进展卡片：提示行、复制纯文本、语种与纲目 HTML（多篇直接显示）。
 * 折叠预览高度与注解 map_note 对齐（MAP_NOTE_UI.previewMaxHeightPx = 220）。
 */
import { renderAdvanceBodyHtml, renderAdvanceOutlineHtml } from './advanceOutline.js'
import { MAP_NOTE_UI } from './streamState.js'

/** 与注解 map_note 折叠预览同高。 */
export const ADVANCE_PREVIEW_MAX_HEIGHT_PX = MAP_NOTE_UI.previewMaxHeightPx
export const ADVANCE_EXPAND_LABEL = MAP_NOTE_UI.expandLabel
export const ADVANCE_COLLAPSE_LABEL = MAP_NOTE_UI.collapseLabel

export function advanceTipText(data) {
  if (!data) return ''
  return String(data.tip || '').trim()
}

/**
 * 卡片内 tip：有命中篇时不显示（与汇集一致，提示留给 plan.understanding / qa-premise）。
 * 无篇时才显示 tip（零命中提示类）。
 */
export function advanceCardTipText(data) {
  if (advanceItems(data).length) return ''
  return advanceTipText(data)
}

export function advanceItems(data) {
  const items = data && data.items
  return Array.isArray(items) ? items.filter((it) => it && (it.id || it.title)) : []
}

export function advanceMode(data) {
  const m = data && data.mode
  if (m === 'single' || m === 'list' || m === 'none') return m
  const n = advanceItems(data).length
  if (n === 1) return 'single'
  if (n > 1) return 'list'
  return 'none'
}

export function pickAdvanceContent(item, lang) {
  if (!item) return ''
  const l = lang || 'zh'
  if (l === 'zh_tw') {
    const tw = item.content_zh_tw
    if (tw != null && String(tw) !== '') return String(tw)
  }
  return item.content != null ? String(item.content) : ''
}

export function pickAdvanceTitle(item, lang) {
  if (!item) return ''
  const l = lang || 'zh'
  if (l === 'zh_tw') {
    const tw = item.title_zh_tw
    if (tw != null && String(tw).trim()) return String(tw).trim()
  }
  return String(item.title || '').trim()
}

/** 单篇：标题＋纲目 HTML。 */
export function renderAdvanceItemHtml(item, lang) {
  if (!item) return ''
  return renderAdvanceOutlineHtml(pickAdvanceTitle(item, lang), pickAdvanceContent(item, lang))
}

/** 单篇：仅纲目正文 HTML（篇题由卡片外置，便于折叠时始终可见）。 */
export function renderAdvanceItemBodyHtml(item, lang) {
  if (!item) return ''
  return renderAdvanceBodyHtml(pickAdvanceContent(item, lang))
}

/** 多篇依次渲染（篇间分隔由组件 CSS）。 */
export function renderAdvanceItemsHtml(items, lang) {
  return (items || []).map((it) => renderAdvanceItemHtml(it, lang)).filter(Boolean)
}

/**
 * 复制当前卡片全部命中篇：各篇前写篇题，篇与篇之间空一行；content 原文。
 */
export function advancePlainForCopy(data) {
  const items = advanceItems(data)
  if (!items.length) {
    if (data && Object.prototype.hasOwnProperty.call(data, 'content') && data.content != null) {
      return String(data.content)
    }
    return ''
  }
  const parts = []
  for (const it of items) {
    const title = String(it.title || '').trim()
    const content = it.content != null ? String(it.content) : ''
    const block = title ? `${title}\n${content}` : content
    parts.push(block)
  }
  return parts.join('\n\n')
}

export function advanceListPlainForCopy(data) {
  return advancePlainForCopy(data)
}

/** @deprecated 兼容旧单测名：现与 advancePlainForCopy 相同 */
export function pickAdvanceHtml(payload, lang) {
  const items = advanceItems(payload)
  if (items.length) {
    return renderAdvanceItemsHtml(items, lang).join('')
  }
  // 旧单篇 payload：title+content
  if (payload && (payload.content != null || payload.title)) {
    return renderAdvanceOutlineHtml(
      pickAdvanceTitle(payload, lang),
      pickAdvanceContent(payload, lang),
    )
  }
  return ''
}
