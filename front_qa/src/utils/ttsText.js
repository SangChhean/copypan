/**
 * 朗读用的文字。「生机关联的进展」的纲目不朗读：
 *   纯纲目 → ''（不显示朗读按钮）；混合问题 → 只读纲目之后的那部分回答；其他回答照旧。
 */
import { parseOaAnswer, splitOaSections, stripOaMarks } from './organicOutline.js'

const SEP = '\n\n---\n\n'

/** 去掉纲目，返回其后的回答；没有纲目时返回 null */
export function answerAfterOutline(text) {
  const { folds, tail } = parseOaAnswer(text)
  // 逐段判断：splitOaSections 在整段不含纲目标题时不拆分
  const sections = tail.split(SEP).map((t) => splitOaSections(t)[0])
  let lastOutline = -1
  sections.forEach((s, i) => {
    if (s.outline) lastOutline = i
  })
  if (!folds.length && lastOutline === -1) return null
  // 有折叠标记时，第一段分隔线之前的文字（如「只显示前几篇」的提示）仍属于纲目
  const start = Math.max(folds.length ? 1 : 0, lastOutline + 1)
  return sections.slice(start).map((s) => s.text).join(SEP).trim()
}

/** 这条回答要朗读的原文；'' = 不能朗读，不显示按钮 */
export function ttsSourceText(msg) {
  const answer = msg?.answer || ''
  const rest = answerAfterOutline(answer)
  if (msg?.currentLang === 'en') {
    // 英文译文分不出哪些是纲目
    if (rest !== null) return ''
    return stripOaMarks(msg.translatedAnswers?.en?.answer || answer)
  }
  return rest === null ? answer : rest // 简体和繁体都读原文
}
