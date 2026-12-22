// 运行：node --test front_cn/tests/*.mjs
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { answerAfterOutline, ttsSourceText } from '../src/utils/ttsText.js'

const sep = '\n\n---\n\n'
const folded = (t) => `### 【生机关联的进展】${t}\n\n纲目简要\n\n<!--OA_MORE-->\n\n纲目其余\n\n<!--OA_END-->`
const short = (t) => `### 【生机关联的进展】${t}\n\n纲目全文`
const note = '\n\n（只显示前几篇）'
const rest = `**关于“问题”：**\n\n第一段${sep}第二段`
const msg = (answer, currentLang = 'zh', en = null) => ({ answer, currentLang, translatedAnswers: { en } })

test('与问答站的 ttsText.js 内容一致', () => {
  const read = (site) => readFileSync(new URL(`../../${site}/src/utils/ttsText.js`, import.meta.url), 'utf8').replace(/\r\n/g, '\n')
  assert.equal(read('front_cn'), read('front_qa'))
})

test('纯纲目：不朗读', () => {
  for (const a of [folded('甲'), short('甲'), folded('甲') + sep + folded('乙'), folded('甲') + sep + short('乙'),
    short('甲') + sep + folded('乙'), folded('甲') + note, short('甲') + note, short('甲').replace('生机关联的进展', '生機關聯的進展')]) {
    assert.equal(answerAfterOutline(a), '')
    for (const lang of ['zh', 'zh_tw', 'en']) assert.equal(ttsSourceText(msg(a, lang, { answer: 'English' })), '')
  }
})

test('混合问题：只读纲目之后的回答', () => {
  for (const head of [folded('甲'), short('甲'), folded('甲') + sep + short('乙'), short('甲') + sep + folded('乙'), folded('甲') + note]) {
    for (const lang of ['zh', 'zh_tw']) assert.equal(ttsSourceText(msg(head + sep + rest, lang)), rest)
    assert.equal(ttsSourceText(msg(head + sep + rest, 'en', { answer: 'English' })), '')
  }
})

test('普通回答照旧', () => {
  const a = `## 标题\n\n第一段${sep}### 【核心】第二段`
  assert.equal(ttsSourceText(msg(a)), a)
  assert.equal(ttsSourceText(msg(a, 'zh_tw')), a)
  assert.equal(ttsSourceText(msg(a, 'en', { answer: 'English' })), 'English')
  assert.equal(ttsSourceText(msg(a, 'en')), a)
  assert.equal(ttsSourceText(null), '')
})
