/**
 * qa4 SSE / 事件流状态机（纯函数，便于 vitest）。
 * 事件：step / plan / token / direct / verse_data / topic_notes_data / hymn_data /
 *       collection_data / advance_data / choose / done / error / heartbeat
 *
 * 契约：done 正文在后端字段 `answer`（含引文核对后的〔未核实〕）；
 * 前端兼容 `answer_text` 别名。
 */

export function createStreamState() {
  return {
    steps: [],
    plan: null,
    tokens: [],
    text: '',
    invalidated: false,
    directs: [],
    verseData: null,
    topicNotesData: null,
    hymnData: null,
    collectionData: null,
    advanceData: null,
    choose: null,
    done: null,
    error: null,
    historyLimit: 3,
  }
}

/** 取 done 最终正文：优先 answer_text，其次 answer（orchestrator 实际字段）。 */
export function doneAnswerText(ev) {
  if (!ev || typeof ev !== 'object') return null
  if (ev.answer_text != null) return String(ev.answer_text)
  if (ev.answer != null) return String(ev.answer)
  return null
}

export function applyEvent(state, ev) {
  if (!ev || typeof ev !== 'object') return state
  const type = ev.event || ev.type
  const next = { ...state }
  if (type === 'step') {
    next.steps = [...state.steps, { step: ev.step, subq: ev.subq, note: ev.note, progress: ev.progress }]
  } else if (type === 'plan') {
    next.plan = ev
  } else if (type === 'token') {
    if (!state.invalidated) {
      next.tokens = [...state.tokens, ev.text || '']
      next.text = state.text + (ev.text || '')
    }
  } else if (type === 'direct') {
    next.directs = [...state.directs, ev]
  } else if (type === 'verse_data') {
    // 3.0 同形：单节对象，或 {verses, query_type}
    next.verseData = ev.data !== undefined ? ev.data : ev
  } else if (type === 'topic_notes_data') {
    next.topicNotesData = ev.data !== undefined ? ev.data : ev
  } else if (type === 'hymn_data') {
    next.hymnData = ev.data !== undefined ? ev.data : ev
  } else if (type === 'collection_data') {
    next.collectionData = ev.data !== undefined ? ev.data : ev
  } else if (type === 'advance_data') {
    next.advanceData = ev.data !== undefined ? ev.data : ev
  } else if (type === 'choose') {
    next.choose = ev
  } else if (type === 'error') {
    next.error = ev
    if (ev.invalidate_streamed) {
      next.invalidated = true
      next.text = ''
      next.tokens = []
    }
  } else if (type === 'done') {
    next.done = ev
    const finalText = doneAnswerText(ev)
    // 空/全空白 answer 且已有流式正文时不覆盖（兜底 done.answer:""）；invalidated 不覆盖
    if (!state.invalidated && finalText != null) {
      if (String(finalText).trim() !== '' || !state.text) {
        next.text = finalText
      }
    }
  }
  return next
}

export function truncateHistory(turns, limit = 3) {
  const arr = Array.isArray(turns) ? turns : []
  return arr.slice(-limit)
}

/** 书目标题：去掉篇题尾部重复的「--书名」，书名与篇题互相包含时只留一份。 */
export function formatSourceTitle(bookTitle, messageTitle) {
  const book = String(bookTitle || '').trim()
  let msg = String(messageTitle || '').trim()
  const norm = (s) => String(s || '').replace(/[\s，,、　]/g, '')
  // 倪柝声文集篇题形如「第五篇　标题--一般的信息（卷二）」：尾部「--…」已在书名里则去掉
  const dash = msg.lastIndexOf('--')
  if (dash > 0) {
    const tail = msg.slice(dash + 2).trim()
    if (!tail || norm(book).includes(norm(tail))) msg = msg.slice(0, dash).trim()
  }
  if (!book) return msg
  if (!msg) return book
  const nb = norm(book)
  const nm = norm(msg)
  if (nm.includes(nb)) {
    // 篇题形如「X书名，X」：前缀 X 在后面重复出现时，从书名处截取
    const i = msg.indexOf(book)
    if (i > 0) {
      const rest = msg.slice(i)
      if (norm(rest).includes(norm(msg.slice(0, i)))) return rest
    }
    return msg
  }
  if (nb.includes(nm)) return book
  // 篇题以书名后半（逗号后的书名）开头再接全称的情况：去掉篇题里重复的书名部分
  if (nm.endsWith(nb)) return msg
  return `${book} ${msg}`
}

/**
 * 按正文中 [n] 首次出现顺序重编显示编号 1、2、3…；
 * data-n 仍为原始段落号（供点击/悬浮查原文）；书目只含实际引用到的条目。
 */
export function renderCitationsMarkdown(text, citations) {
  const cites = Array.isArray(citations) ? citations : []
  const byOrig = new Map()
  for (const c of cites) {
    const n = Number(c && c.n)
    if (Number.isFinite(n) && !byOrig.has(n)) byOrig.set(n, c)
  }
  const src = String(text || '')
  const order = []
  const seen = new Set()
  const re = /\[(\d+)\]/g
  let m
  while ((m = re.exec(src))) {
    const n = Number(m[1])
    if (!seen.has(n)) {
      seen.add(n)
      order.push(n)
    }
  }
  const origToDisp = new Map(order.map((n, i) => [n, i + 1]))
  const plainBody = src.replace(/\[(\d+)\]/g, (_, nStr) => {
    const orig = Number(nStr)
    const disp = origToDisp.get(orig)
    if (disp == null) return `[${nStr}]`
    return `[${disp}]`
  })
  const body = src.replace(/\[(\d+)\]/g, (_, nStr) => {
    const orig = Number(nStr)
    const disp = origToDisp.get(orig)
    if (disp == null) return `[${nStr}]`
    return `<sup class="cite" data-n="${orig}">[${disp}]</sup>`
  })
  const sourceItems = order.map((orig, i) => {
    const c = byOrig.get(orig) || { n: orig }
    const disp = i + 1
    const loc = (c && c.location) || {}
    const index = (c && c.index) || ''
    // map_note 对齐 3.0：书目用 source_zh（恢复本注释）；空则回退 book+message
    let zhBody = formatSourceTitle(c.book_title, c.message_title)
    if (index === 'map_note') {
      const raw = String(loc.source_zh || '').trim()
      const cleaned = raw.replace(/^[（(]+/, '').replace(/[）)]+$/, '').trim()
      if (cleaned) zhBody = cleaned
    }
    const zh = `[${disp}] ${zhBody}`.trim()
    return {
      n: disp,
      zh,
      en: (c.source_en || loc.source_en || '').trim(),
      source_zh: (loc.source_zh || '').trim(),
      book_title: c.book_title || '',
      message_title: c.message_title || '',
      message_number: loc.message_number != null ? loc.message_number : null,
      index,
    }
  })
  const bibliography = sourceItems.map((s) => s.zh).join('\n')
  return {
    body,
    plainBody,
    bibliography,
    sourceItems,
    origToDisp: Object.fromEntries(origToDisp),
  }
}

function decorateInline(chunk) {
  return String(chunk || '')
    .replace(/〔归纳〕/g, '<em class="induction">〔归纳〕</em>')
    .replace(/【核心要[点點]】|\[(?:Core|Key) Points?\]/g, (m) => `<span class="qa-key-point">${m}</span>`)
    .replace(/「([^」]+)」/g, '<span class="quote">「$1」</span>')
    .replace(/〔未核实〕/g, '<mark class="unverified">〔未核实〕</mark>')
}

/** 对正文做朴素 HTML 标记（非 Markdown）。「## 」「### 」行、整行「**小标题**」转标题；行内「**粗体**」转粗体；
 *  相邻正文行用换行连接，空行转段落间距。半行不报错。 */
export function decorateAnswerHtml(body) {
  return layoutAnswerLines(body, decorateInline)
}

/** 翻译后的回答：正文里的 [n] 照原文样式改成上标，再按一般回答排版。 */
export function decorateTranslatedHtml(text) {
  const withCites = String(text || '').replace(/\[(\d+)\]/g, '\u0000$1\u0001')
  return decorateAnswerHtml(withCites).replace(/\u0000(\d+)\u0001/g, '<sup class="cite" data-n="$1">[$1]</sup>')
}

/** 旧版对话记录里存的 html 仍是“\n 分行”的样子：只做分段与粗体，不再套引文标记。 */
export function relayoutStoredHtml(html) {
  const s = String(html || '')
  if (!s.includes('\n') || s.includes('a-gap') || s.includes('<br>')) return s
  return layoutAnswerLines(s, (x) => x)
}

function layoutAnswerLines(body, inline) {
  const lines = String(body || '').split(/\r?\n/)
  const out = []
  let prevText = false
  for (const line of lines) {
    let html = null
    let kind = 'text'
    const m = line.match(/^\s*\*\*([^*]+)\*\*\s*$/)
    if (line.startsWith('### ')) {
      html = `<div class="a-sub">${inline(line.slice(4))}</div>`
      kind = 'head'
    } else if (line.startsWith('## ')) {
      html = `<div class="a-title">${inline(line.slice(3))}</div>`
      kind = 'head'
    } else if (m) {
      html = `<div class="a-sub">${inline(m[1])}</div>`
      kind = 'head'
    } else if (!line.trim()) {
      kind = 'gap'
    } else {
      html = inline(line).replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
    }
    if (kind === 'gap') {
      if (out.length) out.push('<div class="a-gap"></div>')
      prevText = false
      continue
    }
    if (kind === 'text' && prevText) out.push('<br>')
    out.push(html)
    prevText = kind === 'text'
  }
  while (out.length && out[out.length - 1] === '<div class="a-gap"></div>') out.pop()
  return out.join('')
}

export function chooseFollowupQuestion(cand) {
  const series = cand.series || cand.series_zh || 'big'
  const n = cand.hymn_number
  if (series === 'sup' || String(series).includes('补充')) return `补充本第${n}首`
  if (series === 'fu' || String(series).includes('附')) return `诗歌附${n}`
  return `诗歌第${n}首`
}

/** 去掉「第N篇」前缀（话题注解折叠头用）。 */
function stripMessagePrefix(title) {
  return String(title || '')
    .replace(/^第[一二三四五六七八九十百千〇零○\d]+篇[　\s]*/, '')
    .trim()
}

/** direct 块出处标题（meta 内字段）。 */
export function formatDirectTitle(ev, blockIndex = 0) {
  const meta = (ev && (ev.meta || ev)) || {}
  const idx = String(meta.index || '')
  const src = String(meta.source || '')
  // 话题注解：折叠头只写篇题本身（无系列名、无「第N篇」）
  if (idx === 'map_note_html' || src === 'map_note' || src === 'map_note_json') {
    const disp = meta.display_title || stripMessagePrefix(meta.message_title || meta.title || '')
    if (disp) return String(disp)
  }
  const ref = meta.ref || meta.scripture || meta.label
  const book = meta.book_title || meta.name
  const msg = meta.message_title || meta.title
  const msgNo = meta.message_number
  const series = meta.series || meta.series_zh
  const hymnNo = meta.hymn_number
  if (ref && book) return `${book} ${ref}`
  if (ref) return String(ref)
  if (series && hymnNo != null) return `诗歌 ${series} ${hymnNo}`
  if (book && msgNo != null) return `${book} 第${msgNo}篇`
  if (book && msg) return `${book} ${msg}`
  if (book) return String(book)
  if (msg) return String(msg)
  return `块 ${blockIndex + 1}`
}

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
}

/** 从 direct 事件按语言取 HTML（reading_json 三语；缺则回退 html）。 */
export function pickDirectHtml(d, lang = 'zh') {
  if (!d) return ''
  if (lang === 'en' && d.html_en) return d.html_en
  if (lang === 'zh_tw' && d.html_zh_tw) return d.html_zh_tw
  if (d.html_zh) return d.html_zh
  return d.html || ''
}

/** 与 3.0 TTSRequest 文本上限一致（前端置灰用；不改后端上限）。 */
export const TTS_MAX_CHARS = 10000
export const TTS_OVER_LIMIT_TIP = '篇幅过长，暂不支持朗读'

export function directHasReadingJsonHtml(directs) {
  return (directs || []).some((d) => !!(d && (d.html_zh || d.html_en || d.html_zh_tw)))
}

function _directMetaIndex(d) {
  return String((d && d.meta && d.meta.index) || d?.index || '')
}

/** 节期纲目 reading_json direct（不显示朗读）。 */
export function directIsFeastHtml(directs) {
  return (directs || []).some((d) => {
    if (!d) return false
    const idx = _directMetaIndex(d)
    const src = String((d.meta && d.meta.source) || '')
    return (
      idx === 'feast_html' ||
      idx === 'map_note_html' ||
      src === 'outline_feasts' ||
      src === 'outline_feasts_html' ||
      src === 'map_note' ||
      src === 'map_note_json' ||
      (src === 'reading_json' && idx === 'feast_html')
    )
  })
}

/** 生命读经 reading_json direct（保留朗读）。 */
export function directIsLifeHtml(directs) {
  return (directs || []).some((d) => {
    if (!d) return false
    const idx = _directMetaIndex(d)
    return (
      idx === 'life_html' ||
      idx === 'life' ||
      (d.meta && d.meta.book_no != null && idx !== 'feast_html')
    )
  })
}

/**
 * 提示型回答（仅提示文案、无正文）：不显示三语栏与朗读。
 * 依据：notFoundMsg / done.tip_only / tipOnly / 多选 choose。
 */
export function isTipOnlyAnswer(m) {
  if (!m) return true
  if (m.notFoundMsg) return true
  if (m.tipOnly === true) return true
  if (m.doneMeta && m.doneMeta.tip_only === true) return true
  if (m.choose) return true
  return false
}

/** 汇集结构化结果（含 tip/清单）不走普通答案栏。 */
export function isCollectionIntent(m) {
  return !!(m && m.intent === 'collection' && m.collectionData)
}

/** 进展结构化结果不走普通答案栏。 */
export function isAdvanceIntent(m) {
  return !!(m && m.intent === 'advance' && m.advanceData)
}

/**
 * 答案底部语言栏：由 availableAnswerLangs 决定（诗歌仅简繁等）。
 * 提示型一律不显示。
 */
export function showAnswerLangBar(m) {
  if (!m || isTipOnlyAnswer(m) || isCollectionIntent(m)) return false
  // 延迟 import 避免循环：hymnUi → 不依赖 streamState 的 tip 判断时由调用方传入
  // 这里内联诗歌/内容条件，与 hymnUi.availableAnswerLangs 保持一致
  if (m.intent === 'hymn') {
    const hymns = m.hymnData && m.hymnData.hymns
    return !!(Array.isArray(hymns) && hymns.some((h) => h && String(h.text || h.text_zh_tw || '').trim()))
  }
  // 进展：底部 qa-actions 第二行简繁（与注解 map_note 语言栏同位）；复制在 row1
  if (m.intent === 'advance' && m.advanceData) {
    const items = m.advanceData.items
    return !!(Array.isArray(items) && items.some((it) => it && (it.id || it.title)))
  }
  if (String(m.plain || '').trim()) return true
  if (m.intent === 'bible' && !!(m.verse || (m.verses && m.verses.length))) return true
  if (m.intent === 'topic_notes' && m.topicNotes && (m.topicNotes.items || []).length) return true
  if (directHasReadingJsonHtml(m.directs)) return true
  if ((m.directs || []).some((d) => _directMetaIndex(d) === 'map_note_html')) return true
  return false
}

/**
 * 朗读按钮：诗歌不显示；节期纲目 direct 不显示；生命读经显示；其它随语言栏。
 * 提示型一律不显示。
 */
export function showTtsButton(m) {
  if (!m || isTipOnlyAnswer(m) || isCollectionIntent(m) || isAdvanceIntent(m)) return false
  if (m.intent === 'hymn') return false
  if (directHasReadingJsonHtml(m.directs)) {
    if (directIsFeastHtml(m.directs)) return false
    return true
  }
  return showAnswerLangBar(m)
}

/**
 * 页脚「「」内为职事信息原文…」：仅当回答正文确实含「」职事引用时显示。
 * 经文/注解/生命读经/节期/话题注解/纯诗歌等定向块无衔接语时不显示。
 */
export function showMinistryDisclaimer(m) {
  if (!m || m.loading || m.error) return false
  if (isTipOnlyAnswer(m)) return false
  // 汇集 / 进展卡片不显示职事衔接语说明
  if (isCollectionIntent(m) || isAdvanceIntent(m)) return false
  if (m.bibleDisplay && m.bibleDisplay.hide_ministry && !String(m.plain || '').trim()) return false
  const plain = String(m.plainDisplay || m.plain || '').trim()
  if (!plain) return false
  return plain.includes('「') && plain.includes('」')
}

export function ttsTextOverLimit(text) {
  // MiniMax 要求「少于 10000」：恰好 TTS_MAX_CHARS 也拒，故 ≥ 置灰
  return String(text || '').length >= TTS_MAX_CHARS
}

/**
 * 经文/注解朗读：当前语言的经文原文 + 注解（无 plain 时的回退）。
 * 与 BibleMessage 字段一致：text_gb / text_big5 / text_en；zh / zh_big5 / en。
 */
export function bibleVerseAndNotesTtsText(m) {
  if (!m) return ''
  const lang = m.currentLang || 'zh'
  const textKey = lang === 'en' ? 'text_en' : lang === 'zh_tw' ? 'text_big5' : 'text_gb'
  const fnKey = lang === 'en' ? 'en' : lang === 'zh_tw' ? 'zh_big5' : 'zh'
  const rows = m.verse ? [m.verse] : m.verses || []
  const parts = []
  for (const v of rows) {
    if (!v) continue
    const vt = String(v[textKey] || v.text_gb || '').trim()
    if (vt) parts.push(vt)
    for (const fn of v.footnotes || []) {
      const t = String(fn?.[fnKey] || fn?.zh || '').trim()
      if (!t) continue
      if (lang === 'en') parts.push(t)
      else parts.push(`注${fn.num != null ? fn.num : ''} ${t}`.trim())
    }
  }
  return parts.join('\n')
}

/** 当前消息拟送朗读的纯文字（与 Qa4Page.toggleTTS 取文一致）。 */
export function ttsPlainForMessage(m) {
  if (!m) return ''
  const lang = m.currentLang || 'zh'
  if (directHasReadingJsonHtml(m.directs)) {
    return directPlainForTts(m.directs, lang)
  }
  let raw = ''
  if (lang === 'en') {
    raw =
      m.translatedPlain ||
      (m.translatedAnswers && m.translatedAnswers.en && m.translatedAnswers.en.answer) ||
      m.plain ||
      ''
  } else {
    raw = m.plain || m.notFoundMsg || ''
  }
  if (
    !String(raw).trim() &&
    m.intent === 'bible' &&
    !!(m.verse || (m.verses && m.verses.length))
  ) {
    return bibleVerseAndNotesTtsText(m)
  }
  if (!String(raw).trim() && m.intent === 'topic_notes' && m.topicNotes) {
    return topicNotesTtsText(m)
  }
  return raw
}

/** 话题注解朗读：header + 各条经文/注解或 fallback 中文摘录。 */
export function topicNotesTtsText(m) {
  const tn = m?.topicNotes
  if (!tn) return ''
  const parts = []
  if (tn.header) parts.push(String(tn.header))
  for (const it of tn.items || []) {
    if (it?.verse) {
      parts.push(
        bibleVerseAndNotesTtsText({
          currentLang: m.currentLang,
          verse: it.verse,
        }),
      )
    } else if (it?.fallback) {
      const fb = it.fallback
      const head = [fb.source_zh, fb.book_title, fb.message_title].filter(Boolean).join(' ')
      if (head) parts.push(head)
      if (fb.text) parts.push(String(fb.text))
    }
  }
  return parts.filter(Boolean).join('\n')
}

export function messageTtsOverLimit(m) {
  return ttsTextOverLimit(ttsPlainForMessage(m))
}

/**
 * 静默拆除 Audio：清 onerror/onended 后再 pause/清空 src，
 * 避免切换语言等主动中断被当成「播放失败」。
 */
export function detachTtsAudio(audio) {
  if (!audio) return
  try {
    audio.onerror = null
    audio.onended = null
    audio.pause()
    audio.removeAttribute('src')
    audio.src = ''
    if (typeof audio.load === 'function') audio.load()
  } catch (_) {
    /* ignore */
  }
}

/** HTML → 朗读用纯文本（去标签，保留换行；不引入新 TTS 机制）。 */
export function htmlToPlainText(html) {
  let s = String(html || '')
  s = s.replace(/<script[\s\S]*?<\/script>/gi, '')
  s = s.replace(/<style[\s\S]*?<\/style>/gi, '')
  s = s.replace(/<br\s*\/?>/gi, '\n')
  s = s.replace(/<\/(p|div|h[1-6]|li|tr|details|summary|blockquote)>/gi, '\n')
  s = s.replace(/<[^>]+>/g, '')
  s = s
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
  return s
    .replace(/[ \t]+\n/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
}

/** 从 direct 三语 HTML 取「当前语言」纯文本（供朗读；不拼其它语言）。 */
export function directPlainForTts(directs, lang = 'zh') {
  const parts = []
  for (const d of directs || []) {
    if (!d) continue
    const html = pickDirectHtml(d, lang)
    const t = htmlToPlainText(html)
    if (t) parts.push(t)
  }
  return parts.join('\n\n').trim()
}

/** 话题注解预览折叠（前端配置）。 */
export const MAP_NOTE_UI = {
  /** 折叠时正文可视高度（约 10 行） */
  previewMaxHeightPx: 220,
  /** 默认展开前几篇（按匹配度；0=全部默认折叠，仅预览） */
  defaultExpandCount: 0,
  expandLabel: '展开全文',
  collapseLabel: '收起',
}

export function isMapNoteDirect(d) {
  if (!d) return false
  const idx = _directMetaIndex(d)
  const src = String((d.meta && d.meta.source) || d.source || '')
  return idx === 'map_note_html' || src === 'map_note' || src === 'map_note_json'
}

export function defaultMapNoteExpandedIndices(directs, expandCount = MAP_NOTE_UI.defaultExpandCount) {
  const n = Math.min(Math.max(0, Number(expandCount) || 0), (directs || []).length)
  return Array.from({ length: n }, (_, i) => i)
}

/**
 * 渲染 direct 折叠块。
 * 含 html（生命读经白名单 HTML）时整块放入，默认展开；否则 <pre> 纯文本。
 * 话题注解 map_note：高度预览 + 展开/收起；全文始终在 DOM，三语切换只换 HTML。
 * @param {string} [lang='zh'] 简体/繁體/English
 * @param {{ expandedIndices?: number[]|null, previewMaxHeightPx?: number, defaultExpandCount?: number }} [opts]
 */
export function renderDirectHtml(directs, lang = 'zh', opts = {}) {
  const expandCount =
    opts.defaultExpandCount != null ? opts.defaultExpandCount : MAP_NOTE_UI.defaultExpandCount
  const previewH =
    opts.previewMaxHeightPx != null ? opts.previewMaxHeightPx : MAP_NOTE_UI.previewMaxHeightPx
  const expanded =
    opts.expandedIndices != null
      ? new Set(opts.expandedIndices)
      : new Set(defaultMapNoteExpandedIndices(directs, expandCount))
  return (directs || [])
    .map((d, i) => {
      const title = formatDirectTitle(d, i)
      const html = pickDirectHtml(d, lang)
      const isHtml =
        !!html ||
        (d && d.meta && (d.meta.content_type === 'html' || d.meta.source === 'html' || d.meta.source === 'reading_json'))
      const isMapNote = isMapNoteDirect(d)
      const isFeast = directIsFeastHtml([d])
      const bodyInner = html
        ? `<div class="${isFeast || isMapNote ? 'feast-html' : 'life-html'}">${html}</div>`
        : `<pre>${escapeHtml((d && (d.text || d.content)) || '')}</pre>`
      if (isMapNote && isHtml) {
        const open = expanded.has(i)
        const cls = open ? 'map-note-card is-expanded' : 'map-note-card is-collapsed'
        const label = open ? MAP_NOTE_UI.collapseLabel : MAP_NOTE_UI.expandLabel
        return (
          `<div class="${cls}" data-map-note-index="${i}" style="--map-note-preview-max-height:${previewH}px">` +
          `<div class="map-note-summary">${escapeHtml(title)}</div>` +
          `<div class="map-note-body-clip">${bodyInner}</div>` +
          `<button type="button" class="map-note-toggle">${escapeHtml(label)}</button>` +
          `</div>`
        )
      }
      const open = isHtml || i === 0 ? 'open' : ''
      return `<details ${open}><summary>${escapeHtml(title)}</summary>${bodyInner}</details>`
    })
    .join('')
}

export function formatNotFoundMessage(done, plainText = '') {
  const raw = String(plainText || doneAnswerText(done) || '').trim()
  const premise = (done && done.premise_note) || ''
  let detail = raw
  if (!detail || detail === 'not_found' || detail === 'not_supported') {
    detail = ''
  }
  const lines = ['没有找到相关内容']
  if (detail) lines.push(detail)
  else if (premise) lines.push(String(premise))
  return lines.join('：')
}

export function hasUnverifiedMark(text) {
  return String(text || '').includes('〔未核实〕')
}

export function planIsComplex(plan) {
  return !!(plan && plan.complex)
}

export function planIsSensitive(plan) {
  return !!(plan && plan.sensitive)
}

export function planSubquestions(plan) {
  return (plan && Array.isArray(plan.subquestions) ? plan.subquestions : []) || []
}
