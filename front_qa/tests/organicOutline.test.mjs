// 运行：node --test front_cn/tests front_qa/tests（两个前端各一份，内容相同）
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  OA_TOO_LONG_NOTE,
  TRANSLATE_MAX_CHARS,
  briefOaText,
  parseOaAnswer,
  stripOaMarks,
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
