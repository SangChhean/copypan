// 运行：node --test front_cn/tests front_qa/tests（两个前端各一份，内容相同）
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { marked } from 'marked'
import {
  OA_TOO_LONG_NOTE,
  TRANSLATE_MAX_CHARS,
  briefOaText,
  oaLineKind,
  parseOaAnswer,
  splitOaSections,
  stripOaMarks,
  styleOaHtml,
  textForEnTranslation,
} from '../src/utils/organicOutline.js'

const article = (title, brief, rest) =>
  `### ${title}\n\n${brief}\n\n<!--OA_MORE-->\n\n${rest}\n\n<!--OA_END-->`
const long = '字'.repeat(TRANSLATE_MAX_CHARS)
const sep = '\n\n---\n\n'

test('没有标记的答案不变', () => {
  for (const f of [stripOaMarks, briefOaText, textForEnTranslation]) {
    assert.equal(f('普通回答'), '普通回答')
    assert.equal(f(long + '多'), long + '多') // 超限照原来由后端拒绝
    assert.equal(f(undefined), '')
  }
})

test('去标记还原全文', () => {
  assert.equal(stripOaMarks(article('甲', '简', '详') + sep + '后半'), '### 甲\n\n简\n\n详' + sep + '后半')
  assert.equal(parseOaAnswer(article('甲', '简', '详') + sep + '后半').tail, sep + '后半')
})

test('对话历史只带简要，其他回答照旧', () => {
  const text = article('甲', '简甲', '详甲') + sep + article('乙', '简乙', '详乙') + sep + '后半'
  assert.equal(briefOaText(text), '### 甲\n\n简甲' + sep + '### 乙\n\n简乙' + sep + '后半')
})

test('英文翻译：没超过限制送全文', () => {
  const text = article('甲', '简', '详') + sep + '后半'
  assert.equal(textForEnTranslation(text), stripOaMarks(text))
  const exact = article('甲', '简', '字'.repeat(TRANSLATE_MAX_CHARS - '### 甲\n\n简\n\n'.length))
  assert.equal(textForEnTranslation(exact).length, TRANSLATE_MAX_CHARS)
})

test('英文翻译：超过限制每篇只送简要并加说明，后半句照送', () => {
  const text = article('甲', '简甲', long) + sep + article('乙', '简乙', '详乙') + sep + '后半'
  assert.equal(
    textForEnTranslation(text),
    `### 甲\n\n简甲\n\n${OA_TOO_LONG_NOTE}${sep}### 乙\n\n简乙\n\n${OA_TOO_LONG_NOTE}${sep}后半`,
  )
  assert.equal(
    OA_TOO_LONG_NOTE,
    'Full content is too long to translate; please refer to the Chinese text.',
  )
})

const STAGE = [
  '壹　倪柝声弟兄职事',
  '贰 李常受弟兄职事第一阶段（1932-1960）',
  '伍　李常受弟兄职事高峰阶段（1991-1997）',
  '貳　李常受弟兄職事第一階段（1932-1960）',
  '叄　李常受弟兄職事第二階段（1961-1973）',
  '陸　相調的職事',
]
const SOURCE = [
  '神的得胜者（1933-1934年，上海）',
  '得胜的生命（1935年9月至11月，上海/福建泉州，倪柝声文集第二辑第四册）',
  '神与亚伯拉罕所立的约（创世记生命读经，第四十五篇）',
  '神在祂的经纶里，有一个计划要完成（恢复本圣经，太九38注1）',
  '建造基督的身体（生命课程，卷二，第二十三课）',
  '召会的定义（1934年7月，地点不详）',
  '神居所的建造（二）帐幕的器物（李常受文集一九五四年第四册，神的建造（上），第八章）',
  '神與亞伯拉罕所立的約（創世記生命讀經，第四十五篇）',
  '建造基督的身體（生命課程，卷二，第二十三課）',
  '主的恢復（地點不詳）',
  '禱告（恢復本聖經，某處）',
  '得勝者（李常受文集第二冊）',
]
const OTHER = [
  '附加的话（一）',
  '补充的话（二）',
  '中心信息的介言（中心的信息）',
  '序言',
  '开头的话',
  '第一篇　我们的经历',
  '第一章　基督与律法相对（诗篇一至二篇）',
  '第三講　神的經綸（1964年）',
  '一　凡与主联合的，便是与主成为一灵（林前六17）',
  '二十三　神的经纶（1964年）',
  '（本次最多输出 3 篇，其余词条请分开提问。）',
]

test('阶段标题、信息出处、其他行的识别（简繁）', () => {
  for (const l of STAGE) assert.equal(oaLineKind(l), 'stage', l)
  for (const l of SOURCE) assert.equal(oaLineKind(l), 'source', l)
  for (const l of OTHER) assert.equal(oaLineKind(l), '', l)
})

test('全部 83 篇：行数正确，渲染只加 class、文字不变', () => {
  const data = JSON.parse(
    readFileSync(new URL('../../back_qa/qa_data/organic_advance.json', import.meta.url), 'utf8'),
  )
  const articles = new Map(data.map((e) => [e.title, e.content]))
  assert.equal(articles.size, 83)
  let stage = 0
  let source = 0
  for (const [title, content] of articles) {
    const lines = content.split('\n').map((l) => l.trimEnd()).filter((l) => l.trim())
    const kinds = lines.map(oaLineKind)
    const a = kinds.filter((k) => k === 'stage').length
    const b = kinds.filter((k) => k === 'source').length
    const html = marked.parse(`### ${title}\n\n${lines.join('\n\n')}`.replace(/~/g, '\\~'))
    const styled = styleOaHtml(html)
    assert.equal(styled.split('<p class="qa-oa-stage">').length - 1, a, title)
    assert.equal(styled.split('<p class="qa-oa-source">').length - 1, b, title)
    assert.equal(styled.replace(/ class="qa-oa-\w+"/g, ''), html, title)
    stage += a
    source += b
  }
  assert.deepEqual([stage, source], [475, 4951])
})

test('没有标记的整篇（手动翻成繁体）：只有纲目那几段算纲目', () => {
  const text =
    '### 【生機關聯的進展】召會\n\n壹　倪柝聲弟兄職事' + sep + '### 【生机关联的进展】信\n\n壹　甲' + sep + '**關於“後半”：**\n\n回答（李常受文集第一冊）'
  assert.deepEqual(splitOaSections(text).map((s) => s.outline), [true, true, false])
  assert.deepEqual(splitOaSections('普通回答' + sep + '后'), [{ outline: false, text: '普通回答' + sep + '后' }])
})
