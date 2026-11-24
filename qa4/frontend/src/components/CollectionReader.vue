<template>
  <div v-if="open" class="collection-reader-mask" @click.self="close">
    <div ref="scrollerEl" class="collection-reader" role="dialog" aria-modal="true">
      <div ref="barEl" class="reader-bar">
        <div class="reader-titles">
          <div class="reader-book">{{ bookTitle }}</div>
          <div class="reader-msg">{{ messageTitle }}</div>
        </div>
        <div class="reader-actions">
          <div class="reader-langs">
            <button
              v-for="opt in langOpts"
              :key="opt.value"
              type="button"
              class="lang-btn"
              :class="{ active: lang === opt.value }"
              @click="lang = opt.value"
            >
              {{ opt.label }}
            </button>
          </div>
          <button type="button" class="close-btn" @click="close">关闭</button>
        </div>
      </div>

      <div v-if="loading" class="reader-status">加载中…</div>
      <div v-else-if="error" class="reader-status error">{{ error }}</div>
      <template v-else>
        <nav v-if="showToc" class="reader-toc">
          <div class="toc-title">小标题目录</div>
          <button
            v-for="(h, i) in headings"
            :key="i"
            type="button"
            class="toc-item"
            :style="{ paddingLeft: 8 + (Number(h.level) || 1) * 10 + 'px' }"
            @click="scrollToHeading(i)"
          >
            {{ tocText(h) }}
          </button>
        </nav>
        <div class="reader-body-wrap">
          <div
            ref="bodyEl"
            class="reader-body direct"
            v-html="html"
          ></div>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { fetchReadingMessage } from '../utils/qa4Api.js'
import {
  collectionShouldShowToc,
  pickCollectionHeadingText,
  pickCollectionHtml,
} from '../utils/collectionUi.js'
import { collectionHeadingScrollTop } from '../utils/collectionScroll.js'

const props = defineProps({
  open: { type: Boolean, default: false },
  messageId: { type: String, default: '' },
})

const emit = defineEmits(['close'])

const langOpts = [
  { value: 'zh', label: '简' },
  { value: 'zh_tw', label: '繁' },
  { value: 'en', label: 'EN' },
]

const lang = ref('zh')
const loading = ref(false)
const error = ref('')
const payload = ref(null)
const bodyEl = ref(null)
const scrollerEl = ref(null)
const barEl = ref(null)

const bookTitle = computed(() => String(payload.value?.book_title || '').trim())
const messageTitle = computed(() => String(payload.value?.message_title || '').trim())
const headings = computed(() =>
  Array.isArray(payload.value?.headings) ? payload.value.headings : [],
)
const showToc = computed(() => collectionShouldShowToc(payload.value))
const html = computed(() => pickCollectionHtml(payload.value, lang.value))

watch(
  () => [props.open, props.messageId],
  async ([open, mid]) => {
    if (!open || !mid) return
    loading.value = true
    error.value = ''
    payload.value = null
    lang.value = 'zh'
    try {
      payload.value = await fetchReadingMessage(mid)
    } catch (e) {
      error.value = (e && e.message) || '加载失败'
    } finally {
      loading.value = false
    }
  },
  { immediate: true },
)

function tocText(h) {
  return pickCollectionHeadingText(h, lang.value)
}

async function scrollToHeading(index) {
  const scroller = scrollerEl.value
  const root = bodyEl.value
  if (!scroller || !root) return
  const nodes = root.querySelectorAll('.outline, .feast-outline')
  const el = nodes[index]
  if (!el) return
  // 去掉 content-visibility 后仍双 rAF，等布局稳定再量几何
  await nextTick()
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
  const sticky = barEl.value ? barEl.value.offsetHeight : 0
  const top = collectionHeadingScrollTop(
    scroller.getBoundingClientRect().top,
    el.getBoundingClientRect().top,
    scroller.scrollTop,
    sticky,
  )
  scroller.scrollTo({ top, behavior: 'smooth' })
}

function close() {
  emit('close')
}
</script>

<style scoped>
.collection-reader-mask {
  position: fixed;
  inset: 0;
  z-index: 1200;
  background: rgba(20, 20, 20, 0.45);
  display: flex;
  align-items: stretch;
  justify-content: center;
  padding: 24px 12px;
}
.collection-reader {
  width: min(920px, 100%);
  max-height: 100%;
  overflow: auto;
  background: #fff;
  border-radius: 8px;
  box-shadow: 0 8px 32px rgba(0, 0, 0, 0.18);
  display: flex;
  flex-direction: column;
}
.reader-bar {
  position: sticky;
  top: 0;
  z-index: 2;
  display: flex;
  gap: 12px;
  justify-content: space-between;
  align-items: flex-start;
  padding: 12px 16px;
  background: #fafafa;
  border-bottom: 1px solid #e8e8e8;
}
.reader-book {
  font-size: 13px;
  color: #666;
}
.reader-msg {
  font-size: 16px;
  font-weight: 600;
  color: #222;
}
.reader-actions {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-shrink: 0;
}
.reader-langs {
  display: flex;
  gap: 4px;
}
.lang-btn,
.close-btn {
  border: 1px solid #ddd;
  background: #fff;
  border-radius: 4px;
  padding: 4px 10px;
  cursor: pointer;
  font-size: 13px;
}
.lang-btn.active {
  border-color: #0b57d0;
  color: #0b57d0;
}
.close-btn:hover {
  border-color: #0b57d0;
  color: #0b57d0;
}
.reader-status {
  padding: 24px 16px;
  color: #666;
}
.reader-status.error {
  color: #a33;
}
.reader-toc {
  padding: 10px 16px;
  border-bottom: 1px solid #eee;
  background: #fcfcfb;
  max-height: none;
  overflow: visible;
}
.toc-title {
  font-size: 12px;
  color: #888;
  margin-bottom: 6px;
}
.toc-item {
  display: block;
  width: 100%;
  border: 0;
  background: transparent;
  text-align: left;
  padding: 3px 4px;
  cursor: pointer;
  font-size: 13px;
  color: #333;
}
.toc-item:hover {
  color: #0b57d0;
}
.reader-body-wrap {
  padding: 12px 16px 28px;
  position: relative;
}

/* 不用 content-visibility：估计高度会导致 scrollIntoView 过冲 */
.reader-body :deep(.life-html),
.reader-body :deep(.feast-html) {
  font-size: 15px;
  line-height: 1.65;
}
.reader-body :deep(.life-title),
.reader-body :deep(.feast-title) {
  text-align: center;
  font-weight: 600;
  margin: 0.6em 0 1em;
}
.reader-body :deep(.outline),
.reader-body :deep(.feast-outline) {
  margin: 0.45em 0;
  font-weight: 600;
}
.reader-body :deep(.level1),
.reader-body :deep(.feast-level1) {
  margin-left: 0;
}
.reader-body :deep(.level2),
.reader-body :deep(.feast-level2) {
  margin-left: 1.2em;
}
.reader-body :deep(.level3),
.reader-body :deep(.feast-level3) {
  margin-left: 2.4em;
}
.reader-body :deep(.level4),
.reader-body :deep(.feast-level4) {
  margin-left: 3.6em;
}
.reader-body :deep(.body) {
  margin: 0.35em 0;
  white-space: pre-wrap;
}
</style>
