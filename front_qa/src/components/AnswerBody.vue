<template>
  <div ref="rootRef" class="qa-answer-body">
    <template v-for="(fold, i) in parsed.folds" :key="i">
      <div v-html="renderCached(fold.brief)"></div>
      <div v-if="expanded[i]" v-html="renderCached(fold.rest)"></div>
      <button
        type="button"
        class="qa-oa-toggle"
        :data-fold="i"
        :aria-expanded="!!expanded[i]"
        @click="toggle(i)"
      >{{ expanded[i] ? labels.less : labels.more }}</button>
    </template>
    <div v-if="parsed.tail" v-html="renderTail(parsed.tail)"></div>
  </div>
</template>

<script setup>
/**
 * 答案正文。含「生机关联的进展」标记时，每篇先显示简要，可各自展开 / 收起；没有标记时整段显示。
 * 纲目很长，流式追加后半句回答时只重新渲染 tail，纲目部分用缓存的 HTML。
 * front_cn 与 front_qa 各有一份，内容相同，修改时请同步。
 */
import { computed, nextTick, ref } from 'vue'
import { marked } from 'marked'
import { parseOaAnswer, splitOaSections, styleOaHtml } from '../utils/organicOutline'

const props = defineProps({
  text: { type: String, default: '' },
  /** 各篇是否已展开 { [第几篇]: true }；由外层按每条回答保存 */
  expanded: { type: Object, default: () => ({}) },
})
const emit = defineEmits(['toggle'])

const rootRef = ref(null)
const parsed = computed(() => parseOaAnswer(props.text))

const labels = computed(() =>
  parsed.value.head.includes('【生機關聯的進展】')
    ? { more: '……[顯示完整內容]', less: '[收起]' }
    : { more: '……[显示完整内容]', less: '[收起]' },
)

const htmlCache = new Map()
function renderCached(text) {
  let html = htmlCache.get(text)
  if (html === undefined) {
    html = renderAnswer(text, true)
    htmlCache.set(text, html)
  }
  return html
}

/** 折叠部分之后的文字；手动翻成繁体后没有标记，整篇纲目也在这里 */
function renderTail(text) {
  const sections = splitOaSections(text)
  if (!sections.some((s) => s.outline)) return renderAnswer(text)
  return sections.map((s) => renderAnswer(s.text, s.outline)).join('<hr>')
}

async function toggle(i) {
  const collapsing = !!props.expanded[i]
  emit('toggle', i)
  if (!collapsing) return
  // 收起后全文消失，把视线带回这篇的简要末尾
  await nextTick()
  rootRef.value?.querySelector(`[data-fold="${i}"]`)?.scrollIntoView({ block: 'center' })
}

function renderAnswer(text, outline = false) {
  if (!text) return ''
  let body = text
  if (body.includes('【引用书目】')) {
    body = body.split('【引用书目】')[0]
  }
  if (body.includes('[References]')) {
    body = body.split('[References]')[0]
  }
  // 经节范围的「~」（如 22~27、31~40）会被当成删除线，先转义
  // 小标题（单独一行的 **…**）与下文之间补一个空行，否则 Markdown 会把两行并成一段
  body = body.replace(/^([ \t]*\*\*[^*\n]+\*\*[ \t]*)\r?\n(?=[^\r\n])/gm, '$1\n\n')
  let html = marked.parse(body.trim().replace(/~/g, '\\~'))
  if (outline) html = styleOaHtml(html)
  html = html.replace(/【核心要点】/g, '<span class="qa-key-point">【核心要点】</span>')
  // 匹配引用编号：右引号（中英文，含直引号与弯引号 \u201d\u2019）后可跟空白/逗号/句号，再跟 1～2 位数字
  html = html.replace(
    /([」"'"\u201d\u2019\u0022\u0027])([\s.,]*?)(\d{1,2})(?!\d)/g,
    (match, quote, punct, num) => {
      return `${quote}${punct}<sup class="qa-cite-num">${num}</sup>`
    }
  )
  // 句末标点后紧跟数字（无引号）；(?<!\d) 降低 3.14 类小数误匹配
  html = html.replace(/(?<!\d)([.!?。！？])(\d{1,2})(?!\d)/g, (match, punct, num) => {
    return `${punct}<sup class="qa-cite-num">${num}</sup>`
  })
  return html
}
</script>

<style scoped>
/* 纲目层次：整篇标题 > 阶段标题 > 信息出处（只加粗）> 要点 */
.qa-answer-body :deep(.qa-oa-title) {
  font-size: 1.2em;
}
.qa-answer-body :deep(.qa-oa-stage) {
  margin: 20px 0 12px;
  font-size: 1.1em;
  font-weight: 700;
}
.qa-answer-body :deep(.qa-oa-source) {
  font-weight: 700;
}
.qa-oa-toggle {
  display: inline-block;
  min-height: 40px;
  margin: -8px 0 12px;
  padding: 8px 12px 8px 0;
  border: none;
  background: none;
  font: inherit;
  color: var(--color-link);
  cursor: pointer;
}
.qa-oa-toggle:hover {
  color: var(--color-link-hover);
}
</style>
