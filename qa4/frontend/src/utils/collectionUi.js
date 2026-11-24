/**
 * 汇集结果 UI 辅助（纯函数，供 Vitest）。
 */

/** 小标题目录门槛：标题数或块数。 */
export const COLLECTION_TOC_MIN_HEADINGS = 3
export const COLLECTION_TOC_MIN_BLOCKS = 40

export function collectionItemLabel(item) {
  if (!item || typeof item !== 'object') return ''
  const book = String(item.book_title || '').trim()
  const title = String(item.message_title || '').trim()
  if (book && title) return `${book} · ${title}`
  return book || title || String(item.id || '')
}

/** 书识别键：kind + book_title。 */
export function collectionBookKey(item) {
  if (!item || typeof item !== 'object') return '\0'
  return `${String(item.kind || '')}\0${String(item.book_title || '')}`
}

/**
 * 组内篇目按书合并。书顺序=首次出现顺序（即组内已有排序的第一篇）；
 * 书内按 message_number，再按 id。
 */
export function groupItemsByBook(items) {
  const list = Array.isArray(items) ? items : []
  const order = []
  const map = new Map()
  for (const it of list) {
    if (!it || typeof it !== 'object') continue
    const k = collectionBookKey(it)
    if (!map.has(k)) {
      map.set(k, {
        key: k,
        kind: String(it.kind || ''),
        book_title: String(it.book_title || ''),
        items: [],
      })
      order.push(k)
    }
    map.get(k).items.push(it)
  }
  return order.map((k) => {
    const book = map.get(k)
    book.items = [...book.items].sort((a, b) => {
      const na = Number(a.message_number)
      const nb = Number(b.message_number)
      const aNum = Number.isFinite(na) ? na : 0
      const bNum = Number.isFinite(nb) ? nb : 0
      if (aNum !== bNum) return aNum - bNum
      return String(a.id || '').localeCompare(String(b.id || ''))
    })
    book.count = book.items.length
    return book
  })
}

export function collectionBookLabel(book) {
  if (!book || typeof book !== 'object') return ''
  const name = String(book.book_title || '').trim() || '（无书名）'
  const n = Number(book.count) || (Array.isArray(book.items) ? book.items.length : 0)
  return `${name}（${n}篇）`
}

/** 书内目录行：仅篇题原样；无篇题 →「（无篇题）」。排序仍用 message_number。 */
export function messageCatalogLabel(item) {
  if (!item || typeof item !== 'object') return '（无篇题）'
  const title = String(item.message_title || '').trim()
  return title || '（无篇题）'
}

/** 汇集标题中的「主题」标记：多主题 → 「A」「B」。 */
export function collectionTopicMarks(data) {
  if (!data || typeof data !== 'object') return ''
  const topics = Array.isArray(data.topics)
    ? data.topics.map((t) => String(t || '').trim()).filter(Boolean)
    : []
  if (topics.length) return topics.map((t) => `「${t}」`).join('')
  const topic = String(data.topic || '').trim()
  if (!topic) return ''
  return `「${topic}」`
}

/**
 * 汇集卡片 Copy 纯文本（不管折叠；零命中/需主题时只复制 tip）。
 * 格式：首行汇集标题；各阶段【标签】（N篇）；书名（N篇）；缩进篇题；阶段间空一行。
 */
export function collectionPlainForCopy(data) {
  if (!data || typeof data !== 'object') return ''
  if (collectionTipOnly(data)) {
    return String(data.tip || '').trim()
  }
  const marks = collectionTopicMarks(data)
  const total = Number(data.total) || 0
  const header = marks ? `汇集${marks}· 共${total}篇` : `汇集· 共${total}篇`
  const groups = Array.isArray(data.groups)
    ? data.groups.filter((g) => g && Number(g.count) > 0)
    : []
  const blocks = []
  for (const g of groups) {
    const label = String(g.label || '').trim() || `组${g.group || ''}`
    const count = Number(g.count) || 0
    const lines = [`【${label}】（${count}篇）`]
    for (const book of groupItemsByBook(g.items)) {
      lines.push(collectionBookLabel(book))
      for (const it of book.items) {
        lines.push(`　${messageCatalogLabel(it)}`)
      }
    }
    blocks.push(lines.join('\n'))
  }
  if (!blocks.length) return header
  return `${header}\n${blocks.join('\n\n')}`
}

export function collectionShouldShowToc(payload) {
  if (!payload || typeof payload !== 'object') return false
  const heads = Array.isArray(payload.headings) ? payload.headings.length : 0
  const blocks = Number(payload.block_count) || 0
  return heads >= COLLECTION_TOC_MIN_HEADINGS || blocks >= COLLECTION_TOC_MIN_BLOCKS
}

export function pickCollectionHtml(payload, lang = 'zh') {
  if (!payload || typeof payload !== 'object') return ''
  if (lang === 'en') return String(payload.html_en || payload.html || '')
  if (lang === 'zh_tw') return String(payload.html_zh_tw || payload.html_zh || payload.html || '')
  return String(payload.html_zh || payload.html || '')
}

/**
 * 小标题目录取字：与正文同一语言状态。
 * zh → zh；zh_tw → zh_tw（缺则回落 zh）；en → en（缺则回落 zh，与正文缺英文一致）。
 */
export function pickCollectionHeadingText(heading, lang = 'zh') {
  if (!heading || typeof heading !== 'object') return ''
  if (lang === 'en') {
    const en = String(heading.en || '').trim()
    if (en) return en
    return String(heading.zh || '')
  }
  if (lang === 'zh_tw') {
    return String(heading.zh_tw || heading.zh || '')
  }
  return String(heading.zh || '')
}

export function collectionTipOnly(data) {
  if (!data || typeof data !== 'object') return false
  const tip = String(data.tip || '').trim()
  if (!tip) return false
  if (data.need_topic) return true
  return Number(data.total) === 0
}

/** 各组书本数（与 CLI SUMMARY_BOOKS 同口径）。 */
export function countBooksByGroup(groups) {
  const out = {}
  for (let i = 1; i <= 7; i++) out[i] = 0
  let total = 0
  for (const g of Array.isArray(groups) ? groups : []) {
    if (!g) continue
    const gi = Number(g.group) || 0
    const n = groupItemsByBook(g.items).length
    if (gi >= 1 && gi <= 7) out[gi] = n
    total += n
  }
  return { ...out, total }
}
