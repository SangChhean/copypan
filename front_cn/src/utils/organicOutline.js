/**
 * 「生机关联的进展」纲目：后端在每篇正文里插入一对看不见的标记，前端据此先显示简要、可展开完整内容。
 *   <!--OA_MORE-->  简要部分之后、展开部分之前
 *   <!--OA_END-->   这篇正文最后
 * front_cn 与 front_qa 各有一份，内容相同，修改时请同步。
 */
const OA_MORE = '<!--OA_MORE-->'
const OA_END = '<!--OA_END-->'

/** 英文翻译的字数上限，与后端 TranslateRequest 一致 */
export const TRANSLATE_MAX_CHARS = 20000
export const OA_TOO_LONG_NOTE =
  'Full content is too long to translate; please refer to the Chinese text.'

/**
 * 拆成可折叠的各篇与其后的正文（混合问题中另一半的回答）。
 * 没有标记时 folds 为空、tail 为全文。
 */
export function parseOaAnswer(text) {
  const src = text || ''
  const folds = []
  let pos = 0
  for (;;) {
    const more = src.indexOf(OA_MORE, pos)
    const end = more === -1 ? -1 : src.indexOf(OA_END, more)
    if (end === -1) break
    folds.push({ brief: src.slice(pos, more), rest: src.slice(more + OA_MORE.length, end) })
    pos = end + OA_END.length
  }
  return { folds, head: src.slice(0, pos), tail: src.slice(pos) }
}

/** 去掉标记，还原完整内容（复制、翻译、朗读、反馈都用这个） */
export function stripOaMarks(text) {
  return (text || '').replace(/\n*<!--OA_(?:MORE|END)-->/g, '')
}

/** 纲目只留简要（OA_MORE 之前），每篇后可加一行 note；其余正文不变 */
export function briefOaText(text, note = '') {
  const { folds, tail } = parseOaAnswer(text)
  const suffix = note ? `\n\n${note}` : ''
  return folds.map((f) => f.brief.trimEnd() + suffix).join('') + tail
}

/** 送去英译的文字：一般送全文；含纲目且超过上限时，纲目只送简要并注明 */
export function textForEnTranslation(text) {
  const full = stripOaMarks(text)
  return full.length > TRANSLATE_MAX_CHARS ? briefOaText(text, OA_TOO_LONG_NOTE) : full
}

// ---------------------------------------------------------------------------
// 显示层次：只在渲染成 HTML 时加 class，不改答案文字（复制、朗读、翻译、历史都不受影响）。
// 正则同时列出简体与繁体写法。
// ---------------------------------------------------------------------------

/** 阶段标题行：「壹　倪柝声弟兄职事」 */
const STAGE_RE = /^[壹贰貳叁叄參肆伍陆陸柒][ \u3000]/
/** 要点行：「一　……」 */
const POINT_RE = /^[一二三四五六七八九十]+[ \u3000]/
/** 篇章目录行：「第一篇　……」 */
const TOC_RE = /^第[一二三四五六七八九十百零〇0-9]+[篇章讲講题題课課周週部卷段]/
/** 信息出处的括号里会出现的字样 */
const SOURCE_RE = /[0-9]|年|地[点點]|文集|[册冊]|生命[读讀][经經]|恢[复復]本|注|註|[课課]程|篇/

/** 行尾最后一对全角括号里的文字；行尾不是括号、或整行都在括号里 → '' */
function trailingParen(line) {
  if (!line.endsWith('）')) return ''
  let depth = 0
  for (let i = line.length - 1; i >= 0; i--) {
    if (line[i] === '）') depth++
    else if (line[i] === '（' && --depth === 0) return i > 0 ? line.slice(i + 1, -1) : ''
  }
  return ''
}

/** 纲目正文一行的类别：'stage' 阶段标题 / 'source' 信息出处 / '' 其他 */
export function oaLineKind(line) {
  const s = line.trimEnd()
  if (STAGE_RE.test(s)) return 'stage'
  if (POINT_RE.test(s) || TOC_RE.test(s)) return ''
  return SOURCE_RE.test(trailingParen(s)) ? 'source' : ''
}

/** 给纲目的 HTML（每行一个 <p>）加上层次 class */
export function styleOaHtml(html) {
  return html
    .replace(/<h3>/g, '<h3 class="qa-oa-title">')
    .replace(/<p>([^\n]*)<\/p>/g, (all, line) => {
      const kind = oaLineKind(line)
      return kind ? `<p class="qa-oa-${kind}">${line}</p>` : all
    })
}

const OA_SEP = '\n\n---\n\n'
const OA_HEAD_RE = /^\s*### 【(?:生机关联的进展|生機關聯的進展)】/

/**
 * 没有折叠标记的文字（手动翻成繁体的整篇、很短的纲目）按分隔线拆段，标出哪些是纲目。
 * 不含纲目时只有一段。
 */
export function splitOaSections(text) {
  const src = text || ''
  if (!src.includes('### 【')) return [{ outline: false, text: src }]
  return src.split(OA_SEP).map((t) => ({ outline: OA_HEAD_RE.test(t), text: t }))
}
