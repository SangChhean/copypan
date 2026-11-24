/**
 * 进展纲目：按行类型判别 + 显示用 HTML（不改 content 字符）。
 *
 * 类型：
 * - stage：^[壹贰叁肆伍陆]＋U+3000
 * - numbered：^中文数字＋U+3000
 * - blank：空行（''）
 * - heading：非空、无序号，且紧跟空行/阶段行之后（或文首）的第一行
 * - other：其余（续行、括号子项等），不强行归类
 */

const STAGE_RE = /^[壹贰叁肆伍陆]\u3000/
const NUM_RE = /^[零一二三四五六七八九十百千两廿卅]+\u3000/

export const ADVANCE_LINE_TYPES = Object.freeze([
  'stage',
  'heading',
  'numbered',
  'blank',
  'other',
])

export function isAdvanceStageLine(line) {
  return STAGE_RE.test(String(line ?? ''))
}

export function isAdvanceNumberedLine(line) {
  return NUM_RE.test(String(line ?? ''))
}

/**
 * @param {string} content
 * @returns {{ text: string, type: 'stage'|'heading'|'numbered'|'blank'|'other' }[]}
 */
export function classifyAdvanceLines(content) {
  const lines = String(content ?? '').split('\n')
  const types = []
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    if (line === '') {
      types.push('blank')
      continue
    }
    if (STAGE_RE.test(line)) {
      types.push('stage')
      continue
    }
    if (NUM_RE.test(line)) {
      types.push('numbered')
      continue
    }
    const prev = types.length ? types[types.length - 1] : null
    if (prev === null || prev === 'blank' || prev === 'stage') {
      types.push('heading')
      continue
    }
    types.push('other')
  }
  return lines.map((text, i) => ({ text, type: types[i] }))
}

/** 按行拼回，须与原 content 逐字相同。 */
export function joinAdvanceLines(rows) {
  return (rows || []).map((r) => (r && r.text != null ? String(r.text) : '')).join('\n')
}

function escapeHtml(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

/**
 * 纲目正文 HTML（不含篇题）。空行不输出节点。
 * @param {string} content
 */
export function renderAdvanceBodyHtml(content) {
  const rows = classifyAdvanceLines(content)
  const parts = ['<div class="adv-outline"><div class="adv-body">']
  for (const row of rows) {
    if (row.type === 'blank') continue
    let cls = 'adv-other'
    if (row.type === 'stage') cls = 'adv-stage'
    else if (row.type === 'heading') cls = 'adv-heading'
    else if (row.type === 'numbered') cls = 'adv-num'
    parts.push(`<div class="${cls}">${escapeHtml(row.text)}</div>`)
  }
  parts.push('</div></div>')
  return parts.join('')
}

/**
 * 标题 + 纲目 HTML。空行不输出节点（用段间距代替视觉空白）。
 * @param {string} title
 * @param {string} content
 */
export function renderAdvanceOutlineHtml(title, content) {
  const t = String(title || '').trim()
  const body = renderAdvanceBodyHtml(content)
  if (!t) return body
  // 篇题插在 .adv-outline 内、.adv-body 前（与折叠卡外置篇题结构对应的整页拼接）
  return body.replace(
    '<div class="adv-outline"><div class="adv-body">',
    `<div class="adv-outline"><h3 class="adv-doc-title">${escapeHtml(t)}</h3><div class="adv-body">`,
  )
}
