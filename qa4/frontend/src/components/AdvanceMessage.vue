<template>
  <div class="advance-message">
    <!-- 有命中时 tip 走页级 qa-premise（与汇集一致）；仅无篇时才在卡内显示 tip -->
    <div v-if="tip" class="advance-tip">{{ tip }}</div>

    <div
      v-for="(it, idx) in items"
      :key="it.id || idx"
      class="advance-card"
      :class="isExpanded(idx) ? 'is-expanded' : 'is-collapsed'"
      :style="{ '--advance-preview-max-height': previewMaxHeightPx + 'px' }"
    >
      <h3 v-if="itemTitle(it)" class="adv-doc-title">{{ itemTitle(it) }}</h3>
      <div class="advance-body-clip">
        <div class="advance-body-host" v-html="itemBodyHtml(it)"></div>
      </div>
      <button type="button" class="advance-toggle" @click="toggle(idx)">
        {{ isExpanded(idx) ? collapseLabel : expandLabel }}
      </button>
    </div>
  </div>
</template>

<script setup>
import { computed, reactive } from 'vue'
import {
  ADVANCE_COLLAPSE_LABEL,
  ADVANCE_EXPAND_LABEL,
  ADVANCE_PREVIEW_MAX_HEIGHT_PX,
  advanceCardTipText,
  advanceItems,
  pickAdvanceTitle,
  renderAdvanceItemBodyHtml,
} from '../utils/advanceUi.js'

const props = defineProps({
  data: { type: Object, default: null },
  /** 页级 currentLang：zh | zh_tw（简繁由底部 qa-actions 切换） */
  lang: { type: String, default: 'zh' },
})

const tip = computed(() => advanceCardTipText(props.data))
const items = computed(() => advanceItems(props.data))
const previewMaxHeightPx = ADVANCE_PREVIEW_MAX_HEIGHT_PX
const expandLabel = ADVANCE_EXPAND_LABEL
const collapseLabel = ADVANCE_COLLAPSE_LABEL

/** 一篇一个开关；默认全部折叠（与注解 defaultExpandCount=0 一致） */
const expanded = reactive({})

function isExpanded(idx) {
  return !!expanded[idx]
}

function toggle(idx) {
  expanded[idx] = !expanded[idx]
}

function itemTitle(it) {
  return pickAdvanceTitle(it, props.lang)
}

function itemBodyHtml(it) {
  return renderAdvanceItemBodyHtml(it, props.lang)
}
</script>

<style scoped>
.advance-message {
  font-size: 15px;
  line-height: 1.55;
  color: #1f1f1f;
}
.advance-tip {
  margin-bottom: 8px;
  padding: 8px 12px;
  background: #f7f7f5;
  border-left: 3px solid #c4c0b8;
  color: #444;
}
.advance-card {
  margin: 0.6em 0 1em;
  border-bottom: 1px solid #eee;
  padding-bottom: 0.6em;
}
.advance-card + .advance-card {
  margin-top: 1.25em;
}
.adv-doc-title {
  text-align: center;
  font-weight: bold;
  font-size: large;
  color: #1677ff;
  margin: 0.4em 0 0.35em;
  border-bottom: 1px solid #eee;
  padding-bottom: 10px;
}
/* 对齐注解 map-note-card 折叠：220px + 底部渐隐 */
.advance-card.is-collapsed .advance-body-clip {
  max-height: var(--advance-preview-max-height, 220px);
  overflow: hidden;
  position: relative;
}
.advance-card.is-collapsed .advance-body-clip::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 3em;
  pointer-events: none;
  background: linear-gradient(to bottom, rgba(255, 255, 255, 0), #fff 90%);
}
.advance-card.is-expanded .advance-body-clip {
  max-height: none;
  overflow: visible;
}
.advance-toggle {
  display: inline-block;
  margin-top: 0.35em;
  padding: 0;
  border: none;
  background: none;
  color: #3769a5;
  cursor: pointer;
  font-size: 0.92em;
}
.advance-toggle:hover {
  text-decoration: underline;
}

.advance-body-host :deep(.adv-outline) {
  margin-top: 0.25rem;
}
.advance-body-host :deep(.adv-body) {
  text-align: left;
  font-size: 1rem;
  line-height: 1.8;
}
.advance-body-host :deep(.adv-stage) {
  text-align: left;
  font-weight: bold;
  font-size: 1.05rem;
  margin: 1.15em 0 0.45em;
  line-height: 1.55;
}
.advance-body-host :deep(.adv-stage:first-child) {
  margin-top: 0.35em;
}
/* 小标题：左缩进与编号行正文起点同列（adv-num 的 padding-left: 3.4em）；加粗 */
.advance-body-host :deep(.adv-heading),
.advance-body-host :deep(.adv-other) {
  text-align: left;
  font-weight: bold;
  margin: 0.9em 0 0.35em;
  padding-left: 3.4em;
  line-height: 1.55;
}
.advance-body-host :deep(.adv-other) {
  margin: 0.2em 0;
  line-height: 1.75;
}
.advance-body-host :deep(.adv-num) {
  text-align: left;
  font-weight: normal;
  text-indent: -2.2em;
  padding-left: 3.4em;
  margin: 0.28em 0;
  line-height: 1.75;
}
</style>
