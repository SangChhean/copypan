/**
 * 诗歌展示：节解析、标题、复制纯文本、可用语言。
 * 节解析与后端 hymn.format.parse_hymn_stanzas 口径一致。
 */

const STANZA_START_RE =
  /^\s*([一二三四五六七八九十百千零〇○两廿卅]+|副)\s*　\s*(.*)$/

/** @param {string} text */
export function parseHymnStanzas(text) {
  const raw = String(text || '')
  if (!raw.trim()) return []
  const stanzas = []
  let current = null
  const ensurePlain = () => {
    if (!current) {
      current = { label: '', lines: [] }
      stanzas.push(current)
    }
    return current
  }
  for (const line of raw.split('\n')) {
    const m = line.match(STANZA_START_RE)
    if (m) {
      current = { label: m[1] || '', lines: [m[2] != null ? m[2] : ''] }
      stanzas.push(current)
      continue
    }
    ensurePlain().lines.push(line)
  }
  const out = stanzas.filter((st) => {
    const label = st.label || ''
    const lines = st.lines || []
    if (!label && !lines.some((ln) => String(ln || '').trim())) return false
    return true
  })
  return out.length ? out : [{ label: '', lines: [raw] }]
}

/** @param {object} h @param {'zh'|'zh_tw'} lang */
export function hymnDisplayFields(h, lang = 'zh') {
  const tw = lang === 'zh_tw'
  return {
    name: tw ? h.name_zh_tw || h.name || '' : h.name || '',
    title: tw ? h.title_zh_tw || h.title || '' : h.title || '',
    text: tw ? h.text_zh_tw || h.text || '' : h.text || '',
    reference: tw ? h.reference_zh_tw || h.reference || '' : h.reference || '',
    seriesZh: tw ? h.series_zh_tw || h.series_zh || h.series || '' : h.series_zh || h.series || '',
    stanzas:
      tw && Array.isArray(h.stanzas_zh_tw) && h.stanzas_zh_tw.length
        ? h.stanzas_zh_tw
        : Array.isArray(h.stanzas) && h.stanzas.length
          ? h.stanzas
          : null,
  }
}

/** 标题行（只一次；name 已含「第N首」时直接用）。 */
export function hymnTitleText(h, lang = 'zh') {
  const f = hymnDisplayFields(h, lang)
  const series = f.seriesZh || '大本'
  const num = h.hymn_number != null ? h.hymn_number : ''
  const name = String(f.name || f.title || '').trim()
  const head = num !== '' ? `${series}第${num}首` : series
  if (!name) return head
  if (name.includes(String(num)) && (name.includes('第') || name.includes(series))) {
    return name.replace(/\s*<[^>]+>[\s\S]*$/u, '').trim() || name
  }
  return `${head}　${name}`
}

export function hymnCrossRefLabel(h, lang = 'zh') {
  if (!h) return ''
  const f = hymnDisplayFields(h, lang)
  const raw = String(f.reference || '').trim()
  if (raw) return raw
  const parts = []
  if (h.number_en != null && h.number_en !== '') parts.push(`英 ${h.number_en}`)
  if (h.number_es != null && h.number_es !== '') parts.push(`西 ${h.number_es}`)
  if (!parts.length) return ''
  return `（${parts.join('　')}）`
}

/** 取节列表：优先后端 stanzas，否则本地解析 text。 */
export function hymnStanzasForDisplay(h, lang = 'zh') {
  const f = hymnDisplayFields(h, lang)
  if (Array.isArray(f.stanzas) && f.stanzas.length) return f.stanzas
  return parseHymnStanzas(f.text)
}

export function stanzasToPlain(stanzas) {
  const parts = []
  ;(stanzas || []).forEach((st, i) => {
    const label = st.label || ''
    const lines = st.lines || []
    if (i > 0) parts.push('')
    if (!lines.length) {
      if (label) parts.push(label)
      return
    }
    lines.forEach((ln, j) => {
      if (j === 0 && label) parts.push(`${label}　${ln}`)
      else parts.push(ln)
    })
  })
  return parts.join('\n')
}

/** 复制用：每首标题 + 对照 + 歌词（无重复标题行）。 */
export function hymnPlainForCopy(hymnData, lang = 'zh') {
  const hymns = Array.isArray(hymnData?.hymns)
    ? hymnData.hymns
    : hymnData?.text
      ? [hymnData]
      : []
  const notes = Array.isArray(hymnData?.notes) ? hymnData.notes.filter(Boolean) : []
  const chunks = []
  if (notes.length) chunks.push(notes.join('\n'))
  for (const h of hymns) {
    const title = hymnTitleText(h, lang)
    const xref = hymnCrossRefLabel(h, lang)
    const body = stanzasToPlain(hymnStanzasForDisplay(h, lang))
    const block = [title, xref, body].filter(Boolean).join('\n')
    if (block.trim()) chunks.push(block)
  }
  return chunks.join('\n\n').trim()
}

/**
 * 该回答可用的语言列表（通用；诗歌仅简繁）。
 * @returns {Array<'zh'|'zh_tw'|'en'>}
 */
export function availableAnswerLangs(m, { hasContent } = {}) {
  if (!m) return []
  // tip / choose：无语言栏
  if (m.notFoundMsg) return []
  if (m.tipOnly === true) return []
  if (m.doneMeta && m.doneMeta.tip_only === true) return []
  if (m.choose) return []

  // 诗歌：载荷可带 langs；默认简繁
  if (m.intent === 'hymn') {
    const hymns = m.hymnData?.hymns
    const hasHymn =
      Array.isArray(hymns) && hymns.some((h) => h && String(h.text || h.text_zh_tw || '').trim())
    if (!hasHymn) return []
    const fromPayload = m.hymnData?.langs || hymns[0]?.langs
    if (Array.isArray(fromPayload) && fromPayload.length) {
      return fromPayload.filter((x) => x === 'zh' || x === 'zh_tw' || x === 'en')
    }
    return ['zh', 'zh_tw']
  }

  // 进展：仅简繁（content / content_zh_tw），对齐注解卡底部语言栏位置
  if (m.intent === 'advance' && m.advanceData) {
    const items = m.advanceData.items
    const has =
      Array.isArray(items) && items.some((it) => it && (it.id || it.title))
    return has ? ['zh', 'zh_tw'] : []
  }

  if (typeof hasContent === 'function') {
    if (!hasContent(m)) return []
  } else {
    // 与历史 showAnswerLangBar 内容条件对齐
    const ok =
      !!String(m.plain || '').trim() ||
      (m.intent === 'bible' && !!(m.verse || (m.verses && m.verses.length))) ||
      (m.intent === 'topic_notes' && m.topicNotes && (m.topicNotes.items || []).length) ||
      (Array.isArray(m.directs) &&
        m.directs.some(
          (d) =>
            d &&
            (d.html_zh ||
              d.html_en ||
              d.html_zh_tw ||
              (d.meta && (d.meta.index === 'map_note_html' || d.meta.source === 'reading_json'))),
        ))
    if (!ok) return []
  }
  return ['zh', 'zh_tw', 'en']
}

export const LANG_OPTION_LABELS = {
  zh: '简体',
  zh_tw: '繁體',
  en: 'English',
}

export function langOptionsForMessage(m) {
  return availableAnswerLangs(m).map((value) => ({
    value,
    label: LANG_OPTION_LABELS[value] || value,
  }))
}
