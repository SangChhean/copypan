<template>
  <div class="hymn-message">
    <div v-if="notes.length" class="hymn-notes">
      <div v-for="(n, i) in notes" :key="i" class="hymn-note">{{ n }}</div>
    </div>

    <div v-for="(h, hi) in hymns" :key="hi" class="hymn-card">
      <div class="hymn-title-row">
        <span class="hymn-title-text">{{ titleOf(h) }}</span>
        <button
          v-if="needsFold(h)"
          type="button"
          class="fold-btn"
          @click="toggleFold(hi)"
        >
          {{ folded[hi] === false ? '收起全文' : '展开全文' }}
        </button>
      </div>
      <div v-if="crossRefOf(h)" class="hymn-cross-ref">{{ crossRefOf(h) }}</div>
      <div
        class="hymn-body"
        :class="{ folded: needsFold(h) && folded[hi] !== false }"
      >
        <div class="hymn-stanzas">
          <div
            v-for="(st, si) in stanzasOf(h)"
            :key="si"
            class="hymn-stanza"
            :class="{ 'no-label': !st.label }"
          >
            <span v-if="st.label" class="hymn-stanza-num">{{ st.label }}</span>
            <div class="hymn-stanza-body">
              <div
                v-for="(ln, li) in st.lines"
                :key="li"
                class="hymn-stanza-line"
              >{{ ln }}</div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div v-if="showMinistry" class="ministry-header">
      <span class="ministry-title">相关职事信息</span>
      <span v-if="generating" class="ministry-generating">
        <span class="dot-flashing"></span>
        生成中
      </span>
    </div>
  </div>
</template>

<script setup>
import { computed, reactive, watch } from 'vue'
import {
  hymnCrossRefLabel,
  hymnStanzasForDisplay,
  hymnTitleText,
} from '../utils/hymnUi.js'

const props = defineProps({
  hymnData: { type: Object, default: null },
  generating: { type: Boolean, default: false },
  showMinistry: { type: Boolean, default: true },
  /** 'zh' | 'zh_tw'：繁体用后端预转换字段，瞬间切换 */
  lang: { type: String, default: 'zh' },
})

const folded = reactive({})

const hymns = computed(() => {
  const d = props.hymnData
  if (!d) return []
  if (Array.isArray(d.hymns)) return d.hymns
  if (d.text) return [d]
  return []
})

const notes = computed(() => {
  const n = props.hymnData && props.hymnData.notes
  return Array.isArray(n) ? n.filter(Boolean) : []
})

const FOLD_CHARS = 480

function needsFold(h) {
  const tw = props.lang === 'zh_tw'
  const t = String((tw ? h.text_zh_tw || h.text : h.text) || '')
  return t.length > FOLD_CHARS
}

function toggleFold(hi) {
  folded[hi] = folded[hi] === false ? true : false
}

function titleOf(h) {
  return hymnTitleText(h, props.lang)
}

function crossRefOf(h) {
  return hymnCrossRefLabel(h, props.lang)
}

function stanzasOf(h) {
  return hymnStanzasForDisplay(h, props.lang)
}

watch(
  hymns,
  (list) => {
    list.forEach((h, i) => {
      if (needsFold(h) && folded[i] === undefined) folded[i] = true
    })
  },
  { immediate: true },
)
</script>

<style scoped>
.hymn-message {
  margin-top: 4px;
}
.hymn-notes {
  margin-bottom: 10px;
}
.hymn-note {
  padding: 8px 10px;
  background: #fff8f0;
  border-left: 3px solid #c80;
  color: #643;
  font-size: 14px;
  margin-bottom: 6px;
}
.hymn-card {
  margin-bottom: 14px;
}
.hymn-title-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}
.hymn-cross-ref {
  text-align: center;
  font-weight: 600;
  margin: -4px 0 8px;
  color: var(--color-text-secondary, #666);
  font-size: 13px;
}
.hymn-title-text {
  font-size: 1.15em;
  font-weight: 600;
  color: #222;
  line-height: 1.4;
}
.fold-btn {
  flex-shrink: 0;
  background: none;
  border: 1px solid #ccc;
  border-radius: 3px;
  padding: 2px 8px;
  font-size: 12px;
  color: #456;
  cursor: pointer;
}
.fold-btn:hover {
  background: #f5f5f5;
}
.hymn-body.folded {
  max-height: 14em;
  overflow: hidden;
  position: relative;
}
.hymn-body.folded::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 2.5em;
  background: linear-gradient(transparent, #fff);
  pointer-events: none;
}

.hymn-stanzas {
  --hymn-stanza-gap: 0.8em;
  /* 节号列宽（右对齐，保证「一」「六」歌词起点一致） */
  --hymn-num-width: 2em;
  /* 节号与歌词间距（约原 0.4em 的 2.5 倍） */
  --hymn-num-gap: 1em;
  font-family: "PingFang SC", "Microsoft YaHei", "Segoe UI", sans-serif;
  font-size: 15px;
  line-height: 1.75;
  color: #222;
  word-break: break-word;
}
.hymn-stanza {
  display: flex;
  align-items: flex-start;
  gap: var(--hymn-num-gap);
  margin-bottom: var(--hymn-stanza-gap);
}
.hymn-stanza:last-child {
  margin-bottom: 0;
}
.hymn-stanza.no-label {
  display: block;
}
.hymn-stanza-num {
  flex: 0 0 var(--hymn-num-width);
  width: var(--hymn-num-width);
  text-align: right;
  line-height: 1.75;
  user-select: none;
}
.hymn-stanza-body {
  flex: 1;
  min-width: 0;
}
.hymn-stanza-line {
  white-space: pre-wrap;
  min-height: 1.75em;
}

@media (max-width: 768px) {
  .hymn-title-text { font-size: 1.05em; }
  .hymn-stanzas { font-size: 14px; line-height: 1.7; }
  .hymn-stanza-num { line-height: 1.7; }
  .hymn-stanza-line { min-height: 1.7em; }
  .hymn-note { font-size: 13px; }
  .hymn-stanzas {
    --hymn-num-width: 1.75em;
    --hymn-num-gap: 1em;
  }
}
.ministry-header {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 14px;
  padding-top: 10px;
  border-top: 1px solid #eee;
}
.ministry-title {
  font-weight: 600;
  color: #444;
  font-size: 14px;
}
.ministry-generating {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: #888;
  font-size: 13px;
}
.dot-flashing {
  position: relative;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #888;
  animation: flash 1s infinite linear alternate;
}
@keyframes flash {
  0% { opacity: 0.25; }
  100% { opacity: 1; }
}
</style>
