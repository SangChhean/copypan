<template>
  <div class="qa-root">
    <ConvSidebar
      :open="sidebarOpen"
      :items="convs"
      :current-id="currentConvId"
      :loading-list="convsLoading"
      :busy="loading"
      @toggle="toggleSidebar"
      @new="newConversation"
      @open="openConversation"
      @rename="onRenameConv"
      @remove="onRemoveConv"
    />
    <div class="qa-col">
    <header class="qa-header">
      <div class="qa-header-inner">
        <div class="qa-logo">
          <button
            v-if="!sidebarOpen"
            type="button"
            class="qa-side-toggle"
            title="打开对话记录"
            aria-label="打开对话记录"
            @click="toggleSidebar"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><line x1="9" y1="4" x2="9" y2="20"/></svg>
          </button>
          <span class="qa-logo-text">{{ currentConvTitle || '职事信息问答' }}</span>
        </div>
        <div class="qa-header-right">
          <span
            v-if="dailyUsage.limit > 0"
            class="qa-daily-usage"
            :class="usageLevelClass"
          >{{ usageDisplayText }}</span>
          <button type="button" class="qa-new-chat-btn" title="新对话" @click="newConversation">+<span class="qa-new-chat-text"> 新对话</span></button>
          <a-dropdown placement="bottomRight">
            <a-avatar class="qa-user-avatar">{{ avatarText }}</a-avatar>
            <template #overlay>
              <a-menu>
                <a-menu-item disabled>{{ currentUsername || '未登录' }}</a-menu-item>
                <a-menu-divider />
                <a-menu-item @click="goAdmin">管理后台</a-menu-item>
                <a-menu-item class="qa-logout-item" @click="logout">退出登录</a-menu-item>
              </a-menu>
            </template>
          </a-dropdown>
        </div>
      </div>
    </header>

    <main class="qa-main" ref="mainEl">
      <div v-if="messages.length === 0" class="qa-welcome">
        <div class="qa-welcome-title">真理必叫你们得以自由</div>
        <div class="qa-welcome-sub">The truth shall set you free</div>
        <div class="qa-example-list">
          <div
            v-for="ex in examples"
            :key="ex"
            class="qa-example-chip"
            @click="fillExample(ex)"
          >{{ ex }}</div>
        </div>
      </div>

      <div v-else class="qa-chat">
        <div
          v-for="g in messageGroups"
          :key="g.key"
          :class="g.items.length > 1 ? 'qa-compare-pair' : 'qa-msg-group'"
        >
        <div
          v-for="m in g.items"
          :key="m.id"
          class="qa-msg-row"
          :class="m.role === 'user' ? 'qa-msg-row--user' : 'qa-msg-row--assistant'"
          :data-msg-row-id="m.id"
        >
          <div v-if="m.role === 'user'" class="qa-bubble qa-bubble-user">{{ m.content }}</div>
          <div v-else class="qa-bubble qa-bubble-assistant">
            <div v-if="m.compare" class="qa-compare-head">
              <span class="qa-compare-label" :class="'is-' + m.compare.mode">{{ m.compare.label }}</span>
              <span v-if="m.doneMeta" class="qa-compare-stat">
                费时 {{ m.elapsed }}s · 费用 ${{ Number(m.cost || 0).toFixed(4) }}
              </span>
              <div v-if="m.doneMeta" class="qa-compare-route">{{ compareRoute(m) }}</div>
            </div>
            <div v-if="m.loading" class="qa-loading">
              <a-spin size="small" />
              <span class="qa-loading-text">{{ m.stepHint ? (m.stepHint.startsWith('正在') || m.stepHint.startsWith('资料') ? m.stepHint : '进行中… ' + m.stepHint) : '正在检索职事信息…' }}</span>
            </div>
            <div v-if="m.loading && m.outline && m.outline.length" class="qa-outline-preview">
              <div class="qa-outline-title">接下来会讲：</div>
              <ol><li v-for="(h, hi) in m.outline" :key="hi">{{ h }}</li></ol>
            </div>

            <div v-if="m.plan && !m.loading" class="qa-plan">
              <div class="qa-plan-type">
                题型：{{ m.plan.main_type || m.plan.mainType || '—' }}
                <span v-if="m.plan.sensitive" class="tag sens">敏感</span>
                <span v-if="m.plan.complex" class="tag complex">复杂</span>
              </div>
              <div v-if="m.plan.understanding" class="qa-premise">{{ m.plan.understanding }}</div>
              <ul v-if="m.plan.complex && m.subqList && m.subqList.length" class="subq-list">
                <li v-for="(sq, i) in m.subqList" :key="i">
                  <span class="muted">#{{ i }}</span>
                  {{ sq.text || sq.qtype || '子问题' }}
                  <span v-if="sq.synthesis" class="tag">综合</span>
                  <span v-if="m.subqProgress && m.subqProgress[i]" class="muted"> · {{ m.subqProgress[i] }}</span>
                </li>
              </ul>
            </div>

            <BibleMessage
              v-if="m.intent === 'bible' && (m.verse || (m.verses && m.verses.length))"
              :verse="m.verse"
              :verses="m.verses"
              :query-type="m.queryType || 'verse'"
              :lang="m.currentLang || 'gb'"
              :generating="m.bibleGenerating && !(m.bibleDisplay && m.bibleDisplay.hide_ministry)"
              :hide-verse-text="!!(m.bibleDisplay && m.bibleDisplay.hide_verse_text)"
              :hide-biblehub="!!(m.bibleDisplay && m.bibleDisplay.hide_biblehub)"
              :hide-ministry="true"
              :notes-only="!!(m.bibleDisplay && m.bibleDisplay.notes_only)"
              :note-num="m.bibleDisplay && m.bibleDisplay.note_num != null ? m.bibleDisplay.note_num : null"
            />
            <div v-if="m.intent === 'topic_notes' && m.topicNotes" class="topic-notes">
              <div v-if="m.topicNotes.header" class="topic-notes-header">{{ m.topicNotes.header }}</div>
              <div
                v-for="(it, ti) in m.topicNotes.items || []"
                :key="'tn-' + ti"
                class="topic-notes-item"
              >
                <BibleMessage
                  v-if="it.verse"
                  :verse="it.verse"
                  :query-type="it.query_type || 'verse'"
                  :lang="m.currentLang || 'gb'"
                  :hide-verse-text="false"
                  :hide-biblehub="true"
                  :hide-ministry="true"
                  :notes-only="true"
                  :note-num="it.note_num != null ? it.note_num : null"
                />
                <div v-else-if="it.fallback" class="topic-note-fallback">
                  <div class="topic-note-fallback-title">
                    {{ it.fallback.source_zh || [it.fallback.book_title, it.fallback.message_title].filter(Boolean).join(' ') }}
                  </div>
                  <div class="topic-note-fallback-body">{{ it.fallback.text }}</div>
                </div>
              </div>
            </div>
            <HymnMessage
              v-if="m.intent === 'hymn' && m.hymnData"
              :hymn-data="m.hymnData"
              :lang="m.currentLang === 'zh_tw' ? 'zh_tw' : 'zh'"
              :generating="m.hymnGenerating"
              :show-ministry="!!(m.html || m.hymnGenerating)"
            />
            <CollectionMessage
              v-if="m.intent === 'collection' && m.collectionData"
              :data="m.collectionData"
              @open="openCollectionReader"
            />
            <AdvanceMessage
              v-if="m.intent === 'advance' && m.advanceData"
              :data="m.advanceData"
              :lang="m.currentLang === 'zh_tw' ? 'zh_tw' : 'zh'"
            />
            <div
              v-if="m.directHtml && m.intent !== 'bible' && m.intent !== 'hymn' && m.intent !== 'collection' && m.intent !== 'advance'"
              class="direct"
              @click="onDirectClick($event, m)"
              v-html="m.directHtml"
            ></div>
            <div v-if="m.choose" class="choose">
              <div class="choose-title">找到多首相关诗歌，请选择：</div>
              <button
                v-for="(c, i) in m.choose.candidates || []"
                :key="i"
                class="choose-btn"
                @click="pickChoose(c)"
              >
                <span class="choose-main">
                  {{ displaySeries(c) }}第{{ c.hymn_number }}首
                  <span v-if="c.name" class="choose-name">{{ c.name }}</span>
                </span>
                <span v-if="c.unit_label || c.snippet" class="choose-snip">
                  {{ c.unit_label ? c.unit_label + ' · ' : '' }}{{ c.snippet || '' }}
                </span>
              </button>
            </div>

            <div v-if="m.notFoundMsg" class="qa-not-found">
              <span class="qa-not-found-icon">🔍</span>
              {{ m.notFoundMsg }}
            </div>
            <div
              v-if="displayHtml(m) && !m.notFoundMsg && m.intent !== 'hymn' && m.intent !== 'collection' && m.intent !== 'advance'"
              class="qa-answer-body"
              :data-msg-id="m.id"
              :class="{ 'qa-answer-fade': m.currentLang && m.currentLang !== 'zh' }"
              v-html="displayHtml(m)"
            ></div>
            <div
              v-if="displayHtml(m) && !m.notFoundMsg && m.intent === 'hymn'"
              class="qa-answer-body hymn-ministry"
              :data-msg-id="m.id"
              :class="{ 'qa-answer-fade': m.currentLang && m.currentLang !== 'zh' }"
              v-html="displayHtml(m)"
            ></div>

            <div v-if="displayBib(m)" class="qa-sources">
              <div class="qa-sources-title">{{ sourcesTitle(m.currentLang || 'zh') }}</div>
              <pre class="qa-sources-body">{{ displayBib(m) }}</pre>
            </div>

            <div v-if="m.doneMeta && !m.loading" class="qa-meta">
              <span v-if="m.doneMeta.cache_hit" class="qa-meta-badge qa-meta-cache">缓存</span>
              <span v-if="m.doneMeta.degraded" class="qa-meta-badge qa-meta-degraded">已降级</span>
              <span v-if="m.doneMeta.lyrics_status" class="qa-meta-time">歌词：{{ m.doneMeta.lyrics_status }}</span>
              <span v-if="m.elapsed != null && m.elapsed !== ''" class="qa-meta-time">{{ m.elapsed }}s</span>
              <span class="qa-meta-cost">${{ Number(m.cost || 0).toFixed(4) }}</span>
            </div>
            <div v-if="m.error" class="qa-request-fail">
              <div class="qa-request-fail-text">{{ m.error }}</div>
              <button type="button" class="qa-retry-btn" :disabled="loading" @click="retryLast(m)">重试</button>
            </div>

            <div v-if="m.doneMeta && !m.loading" class="qa-actions">
              <div class="qa-actions-row1">
                <button
                  type="button"
                  class="qa-feedback-btn qa-copy-btn"
                  :disabled="m.copied"
                  @click="copyAnswer(m)"
                >
                  <svg
                    v-if="m.copied"
                    xmlns="http://www.w3.org/2000/svg"
                    width="15"
                    height="15"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="2"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                  >
                    <polyline points="20 6 9 17 4 12"></polyline>
                  </svg>
                  <span v-if="m.copied">copied</span>
                  <svg
                    v-if="!m.copied"
                    xmlns="http://www.w3.org/2000/svg"
                    width="15"
                    height="15"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="2"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                  >
                    <rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect>
                    <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path>
                  </svg>
                  <span v-if="!m.copied">copy</span>
                </button>
                <button
                  v-if="!m.notFoundMsg"
                  type="button"
                  class="qa-feedback-btn"
                  :class="{ 'is-selected': m.feedback === 1, 'is-muted': m.feedback === -1 }"
                  :disabled="m.feedback != null || m.feedbackSubmitting"
                  @click="vote(m, 1)"
                >
                  👍
                </button>
                <button
                  v-if="!m.notFoundMsg"
                  type="button"
                  class="qa-feedback-btn"
                  :class="{ 'is-selected': m.feedback === -1, 'is-muted': m.feedback === 1 }"
                  :disabled="m.feedback != null || m.feedbackSubmitting"
                  @click="vote(m, -1)"
                >
                  👎
                </button>
              </div>
              <div v-if="showLangBar(m)" class="qa-action-row2">
                <div class="qa-lang-toggle">
                  <button
                    v-for="opt in langOptionsFor(m)"
                    :key="opt.value"
                    type="button"
                    class="qa-lang-toggle-btn"
                    :class="{ 'is-active': m.currentLang === opt.value }"
                    :disabled="m.translating"
                    @click="switchLang(m, opt.value)"
                  >
                    {{ m.translating && m.currentLang !== opt.value ? '…' : opt.label }}
                  </button>
                </div>
                <button
                  v-if="showTtsBtn(m)"
                  type="button"
                  class="qa-tts-btn qa-tts-btn--minimax"
                  :disabled="ttsState(m) === 'loading' || messageTtsOverLimit(m)"
                  :title="ttsTitle(m)"
                  @click="toggleTTS(m)"
                >
                  <span v-if="ttsState(m) === 'loading'">…</span>
                  <span v-else-if="ttsState(m) === 'playing'">{{ ttsProgress(m) ? `⏸ ${ttsProgress(m)}` : '⏸' }}</span>
                  <span v-else-if="ttsState(m) === 'paused'">{{ ttsProgress(m) ? `▶ ${ttsProgress(m)}` : '▶' }}</span>
                  <span v-else>{{ ttsIdleLabel(m) }}</span>
                </button>
                <span
                  v-if="showTtsBtn(m) && messageTtsOverLimit(m)"
                  class="qa-tts-overlimit-tip"
                >{{ TTS_OVER_LIMIT_TIP }}</span>
              </div>
            </div>

            <div
              v-if="showMinistryDisclaimer(m)"
              class="qa-disclaimer"
            >
              <span v-if="m.currentLang === 'en'">Text in 「」 is quoted verbatim from the ministry messages; the rest is transitional wording.</span>
              <span v-else-if="m.currentLang === 'zh_tw'">「」內為職事信息原文，其餘為銜接語。</span>
              <span v-else>「」内为职事信息原文，其余为衔接语。</span>
            </div>
          </div>
        </div>
        </div>
      </div>
    </main>

    <footer class="qa-footer">
      <div class="qa-input-wrap">
        <button
          type="button"
          class="qa-mic-btn"
          :class="{ active: voiceMode, recording: audioState === 'recording', processing: audioState === 'processing' }"
          :disabled="loading || audioState === 'processing'"
          :title="voiceMode ? '退出语音' : '语音输入'"
          @click="clickMic"
        >
          <svg
            v-if="!voiceMode"
            xmlns="http://www.w3.org/2000/svg"
            width="20"
            height="20"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <path d="M12 1a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"></path>
            <path d="M19 10v1a7 7 0 0 1-14 0v-1"></path>
            <line x1="12" y1="19" x2="12" y2="23"></line>
            <line x1="8" y1="23" x2="16" y2="23"></line>
          </svg>
          <svg
            v-else
            xmlns="http://www.w3.org/2000/svg"
            width="20"
            height="20"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <line x1="18" y1="6" x2="6" y2="18"></line>
            <line x1="6" y1="6" x2="18" y2="18"></line>
          </svg>
        </button>
        <a-textarea
          v-if="!voiceMode"
          v-model:value="input"
          :placeholder="inputPlaceholder"
          :auto-size="{ minRows: 1, maxRows: 5 }"
          :maxlength="500"
          :disabled="loading"
          class="qa-textarea"
          @keydown.enter.exact.prevent="submit"
        />
        <div v-else class="qa-voice-area">
          <div v-if="audioState === 'recording'" class="qa-recording-panel">
            <div class="qa-recording-top">
              <span class="qa-recording-dot"></span>
              <span class="qa-recording-label">录音中...</span>
              <span class="qa-recording-timer">{{ recordingTimeStr }}</span>
            </div>
            <div class="qa-recording-tip">请保持语速平缓，发音正确</div>
            <div class="qa-recording-wave">
              <span
                v-for="(h, i) in waveHeights"
                :key="i"
                class="qa-wave-bar"
                :style="{ height: h + 'px' }"
              ></span>
            </div>
          </div>
          <button
            type="button"
            class="qa-press-btn"
            :class="{
              pressing: audioState === 'recording',
              processing: audioState === 'processing',
            }"
            :disabled="audioState === 'processing'"
            @click="toggleRecording"
          >
            <span v-if="audioState === 'processing'">识别中...</span>
            <span v-else-if="audioState === 'recording'">点击 结束</span>
            <span v-else>点击 说话</span>
          </button>
          <div v-if="asrError" class="qa-asr-error">🎤 识别失败，请重试</div>
        </div>
        <a-button
          type="primary"
          class="qa-submit-btn"
          :loading="loading"
          :disabled="!input.trim()"
          @click="submit"
        >问</a-button>
        <a-button
          class="qa-compare-btn"
          :disabled="loading || !input.trim()"
          title="同一个问题同时用「无 MCP」和「有 MCP」各跑一次，对比费时、费用"
          @click="submitCompare"
        >对比</a-button>
      </div>
    </footer>
    </div>
    <CollectionReader
      :open="!!readerOpen"
      :message-id="readerMessageId"
      @close="closeCollectionReader"
    />
  </div>
</template>

<script setup>
import { ref, nextTick, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { message, Modal } from 'ant-design-vue'
import {
  getToken,
  clearAuth,
  getUsername,
  streamAsk,
  sendFeedback,
  fetchDailyUsage,
  formatDailyUsageText,
  dailyUsageLevelClass,
  translateAnswer,
  fetchTtsMinimax,
  transcribeAudio,
  ApiHttpError,
} from '../utils/qa4Api.js'
import BibleMessage from './BibleMessage.vue'
import HymnMessage from './HymnMessage.vue'
import CollectionMessage from './CollectionMessage.vue'
import CollectionReader from './CollectionReader.vue'
import AdvanceMessage from './AdvanceMessage.vue'
import ConvSidebar from './ConvSidebar.vue'
import {
  listConversations,
  createConversation,
  getConversation,
  appendMessages,
  renameConversation,
  deleteConversation,
  snapshotMessage,
} from '../utils/convApi.js'
import {
  createStreamState,
  applyEvent,
  renderCitationsMarkdown,
  decorateAnswerHtml,
  relayoutStoredHtml,
  decorateTranslatedHtml,
  chooseFollowupQuestion,
  truncateHistory,
  formatNotFoundMessage,
  planSubquestions,
  doneAnswerText,
  renderDirectHtml,
  showAnswerLangBar,
  showTtsButton,
  showMinistryDisclaimer as showMinistryDisclaimerFn,
  directHasReadingJsonHtml,
  directPlainForTts,
  defaultMapNoteExpandedIndices,
  isMapNoteDirect,
  MAP_NOTE_UI,
  bibleVerseAndNotesTtsText,
  topicNotesTtsText,
  messageTtsOverLimit,
  detachTtsAudio,
  TTS_OVER_LIMIT_TIP,
  TTS_MAX_CHARS,
} from '../utils/streamState.js'
import { sourcesTitle, switchMessageLang } from '../utils/langSwitch.js'
import {
  freezeElapsedOnFirstToken,
} from '../utils/answerMeta.js'
import { createTypewriter } from '../utils/typewriter.js'
import {
  computeChatScrollTarget,
  questionOffsetTopInContainer,
  QA_SCROLL_MARGIN_TOP,
} from '../utils/chatScroll.js'
import { hymnPlainForCopy, langOptionsForMessage } from '../utils/hymnUi.js'
import { collectionPlainForCopy } from '../utils/collectionUi.js'
import { advancePlainForCopy } from '../utils/advanceUi.js'

/** 当前问答打字机；新问题 / 卸载时 clear。 */
let activeTypewriter = null

function clearActiveTypewriter() {
  if (activeTypewriter) {
    activeTypewriter.clear()
    activeTypewriter = null
  }
}

function renderTypingHtml(text) {
  // 打字过程中就按首次出现顺序重编号，与完成后的编号一致，避免 [27] 之类跳变
  return decorateAnswerHtml(renderCitationsMarkdown(text, []).body)
}

/** 对齐 3.0：经 messages 里的 Proxy 读写，避免改 push 前的原始对象不触发视图更新。 */
function messageRowById(id) {
  const idx = messages.value.findIndex((m) => m.id === id)
  return idx === -1 ? null : messages.value[idx]
}

function applyFinalAnswer(asst, st, ev) {
  const row = messageRowById(asst.id) || asst
  const finalText = doneAnswerText(ev)
  const text =
    finalText != null && (String(finalText).trim() !== '' || !st.text)
      ? String(finalText)
      : st.text || ''
  const cites = (ev && ev.citations) || []
  if (ev && ev.not_found) {
    row.notFoundMsg = formatNotFoundMessage(ev, st.text)
    row.html = ''
    row.plain = ''
    row.plainDisplay = ''
    row.bibliography = ''
    row.sourceItems = []
  } else {
    const { body, plainBody, bibliography, sourceItems } = renderCitationsMarkdown(text, cites)
    row.html = decorateAnswerHtml(body)
    row.plain = text
    row.plainDisplay = plainBody
    row.bibliography = bibliography
    row.sourceItems = sourceItems || []
  }
}

function displaySeries(c) {
  const zh = c.series_zh || ''
  if (zh.includes('补充')) return '补充本'
  if (zh.includes('附')) return '诗歌附'
  if (zh.includes('儿童')) return '儿童诗歌'
  if (zh === '诗歌' || zh === '大本' || !zh) {
    const s = c.series || ''
    if (s === 'sup' || String(s).includes('补充')) return '补充本'
    if (s === 'fu' || String(s).includes('附')) return '诗歌附'
    return '大本'
  }
  return zh
}

const router = useRouter()
const route = useRoute()
if (!getToken()) router.replace('/login')

const messages = ref([])
const input = ref('')
const loading = ref(false)
const dailyUsage = ref({ used: 0, limit: 0 })
const currentUsername = ref(getUsername())
const mainEl = ref(null)
const readerOpen = ref(false)
const readerMessageId = ref('')
let seq = 1

// ---- 对话记录（存在服务器，按用户分开）----
const convs = ref([])
const convsLoading = ref(false)
const currentConvId = ref('')
const sidebarOpen = ref(readSidebarPref())
const narrowScreen = ref(typeof window !== 'undefined' && window.innerWidth <= 768)
function onWinResize() {
  narrowScreen.value = window.innerWidth <= 768
}
if (typeof window !== 'undefined') window.addEventListener('resize', onWinResize, { passive: true })
onBeforeUnmount(() => {
  if (typeof window !== 'undefined') window.removeEventListener('resize', onWinResize)
})
const inputPlaceholder = computed(() =>
  narrowScreen.value
    ? '请输入问题（简体、繁體、English 皆可）'
    : '请输入问题（支持简体、繁體、English，切换输入法提问，答案语言自动跟随）',
)
const currentConvTitle = computed(() => (convs.value.find((c) => c.id === currentConvId.value) || {}).title || '')

function readSidebarPref() {
  if (typeof window !== 'undefined' && window.innerWidth <= 768) return false
  try {
    const v = localStorage.getItem('qa4_sidebar_open')
    if (v === '0') return false
    if (v === '1') return true
  } catch (_) {
    /* ignore */
  }
  return typeof window === 'undefined' || window.innerWidth > 768
}
function toggleSidebar() {
  sidebarOpen.value = !sidebarOpen.value
  try {
    if (window.innerWidth > 768) localStorage.setItem('qa4_sidebar_open', sidebarOpen.value ? '1' : '0')
  } catch (_) {
    /* ignore */
  }
}
function closeSidebarOnMobile() {
  if (typeof window !== 'undefined' && window.innerWidth <= 768) sidebarOpen.value = false
}
async function loadConvs() {
  convsLoading.value = !convs.value.length
  try {
    convs.value = await listConversations()
  } catch (_) {
    /* 对话记录暂时取不到：不影响问答 */
  } finally {
    convsLoading.value = false
  }
}
function setConvQuery(id) {
  const q = { ...route.query }
  if (id) q.c = id
  else delete q.c
  router.replace({ query: q }).catch(() => {})
}
async function openConversation(id) {
  if (loading.value || !id) return
  if (id === currentConvId.value && messages.value.length) {
    closeSidebarOnMobile()
    return
  }
  clearActiveTypewriter()
  stopTTS()
  try {
    const c = await getConversation(id)
    const rows = []
    for (const it of c.messages || []) {
      if (it.role === 'user') rows.push({ id: seq++, role: 'user', content: it.content })
      else {
        const r = { ...newAssistantMsg(''), ...(it.data || {}), id: seq++, loading: false, translating: false }
        if (r.html) r.html = relayoutStoredHtml(r.html)
        rows.push(r)
      }
    }
    // 对比两栏用 compareGroup 配对：换成新号，免得和本页新问的撞号
    const remap = new Map()
    for (const r of rows) {
      if (r.compareGroup != null) {
        if (!remap.has(r.compareGroup)) remap.set(r.compareGroup, seq++)
        r.compareGroup = remap.get(r.compareGroup)
      }
    }
    messages.value = rows
    currentConvId.value = id
    setConvQuery(id)
    closeSidebarOnMobile()
    nextTick(() => {
      if (mainEl.value) mainEl.value.scrollTop = 0
    })
  } catch (e) {
    message.error(e.message || '打开对话失败')
    if (String(e.message || '').includes('不存在')) {
      setConvQuery('')
      loadConvs()
    }
  }
}
/** 一问一答（或对比两栏）完成后存进当前对话；还没有对话就先建一个，标题用问题截断。 */
async function saveTurn(userMsg, asstMsgs) {
  try {
    let id = currentConvId.value
    if (!id) {
      const c = await createConversation(userMsg.content || '')
      id = c.id
      currentConvId.value = id
      setConvQuery(id)
    }
    const items = [{ role: 'user', content: userMsg.content || '', data: {} }]
    for (const a of asstMsgs) {
      const row = messageRowById(a.id) || a
      items.push({ role: 'assistant', content: row.plain || row.notFoundMsg || '', data: snapshotMessage(row) })
    }
    await appendMessages(id, items)
    loadConvs()
  } catch (_) {
    /* 存记录失败不打断问答 */
  }
}
async function onRenameConv(c, title) {
  try {
    await renameConversation(c.id, title)
    c.title = title
    loadConvs()
  } catch (e) {
    message.error(e.message || '改名失败')
  }
}
function onRemoveConv(c) {
  Modal.confirm({
    title: '删除这个对话？',
    content: `「${c.title || '新对话'}」删除后不能恢复。`,
    okText: '删除',
    okType: 'danger',
    cancelText: '取消',
    async onOk() {
      try {
        await deleteConversation(c.id)
        if (c.id === currentConvId.value) newConversation()
        loadConvs()
      } catch (e) {
        message.error(e.message || '删除失败')
      }
    },
  })
}

function openCollectionReader(item) {
  const mid = item && item.id ? String(item.id) : ''
  if (!mid) return
  readerMessageId.value = mid
  readerOpen.value = true
}

function closeCollectionReader() {
  readerOpen.value = false
  readerMessageId.value = ''
}

const examples = [
  '神的经纶的中心是什么？',
  '生命与性情有何关系？',
  '召会是基督的身体，如何理解？',
  '圣灵的膏抹是什么意思？',
  '创世记生命读经第三十篇的重点是什么？',
]

function langOptionsFor(m) {
  return langOptionsForMessage(m)
}

const avatarText = computed(() => (currentUsername.value || '?').slice(0, 1).toUpperCase())

const voiceMode = ref(false)
const audioState = ref('idle') // idle | recording | processing
const asrError = ref(false)
const recordingSeconds = ref(0)
const waveHeights = ref(Array(12).fill(3))
const recordingTimeStr = computed(() => {
  const s = recordingSeconds.value
  const m = Math.floor(s / 60)
  const r = s % 60
  return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`
})

let mediaRecorder = null
let mediaStream = null
let audioChunks = []
let recordingTimer = null
let audioStopTimer = null
let audioContext = null
let analyserNode = null
let waveAnimFrame = null

const ttsAudio = ref(null)
const ttsMsgId = ref(null)
const ttsPlaying = ref(false)
const ttsPaused = ref(false)
const ttsLoadingId = ref(null)
const ttsTick = ref(0)
let ttsTickTimer = null

const usageDisplayText = computed(() =>
  formatDailyUsageText(dailyUsage.value.used, dailyUsage.value.limit),
)
const usageLevelClass = computed(() =>
  dailyUsageLevelClass(dailyUsage.value.used, dailyUsage.value.limit),
)

async function refreshDailyUsage() {
  try {
    dailyUsage.value = await fetchDailyUsage()
  } catch (_) {
    /* 忽略；鉴权失败由后续请求处理 */
  }
}

function incrementDailyUsageLocal() {
  const { used, limit } = dailyUsage.value
  if (limit <= 0) return
  dailyUsage.value = { used: Math.min(used + 1, limit), limit }
}

onMounted(() => {
  refreshDailyUsage()
  loadConvs()
  const cq = route.query && route.query.c
  if (cq) openConversation(String(cq))
})

onBeforeUnmount(() => {
  clearActiveTypewriter()
  stopRecordingCleanup()
  stopTTS()
})

function logout() {
  clearAuth()
  router.push('/login')
}

function goAdmin() {
  router.push('/admin')
}

function newConversation() {
  if (loading.value) return
  clearActiveTypewriter()
  stopTTS()
  messages.value = []
  currentConvId.value = ''
  input.value = ''
  setConvQuery('')
  closeSidebarOnMobile()
}

function fillExample(ex) {
  input.value = ex
}

function retryLast(m) {
  // 找到该助手消息前一条用户问题
  const idx = messages.value.findIndex((x) => x.id === m.id)
  let q = ''
  for (let i = idx - 1; i >= 0; i--) {
    if (messages.value[i].role === 'user') {
      q = messages.value[i].content || ''
      break
    }
  }
  if (!q.trim()) return
  input.value = q
  submit()
}

/** 新问题发出后：问题气泡顶部对齐可视区顶部附近；流式/完成不跟滚。 */
function scrollToNewQuestion(userMsgId) {
  nextTick(() => {
    const container = mainEl.value
    if (!container) return
    const row = container.querySelector(`[data-msg-row-id="${userMsgId}"]`)
    if (!row) return
    const target = computeChatScrollTarget('new_question', {
      containerScrollTop: container.scrollTop,
      containerClientHeight: container.clientHeight,
      containerScrollHeight: container.scrollHeight,
      questionOffsetTop: questionOffsetTopInContainer(container, row),
      marginTop: QA_SCROLL_MARGIN_TOP,
    })
    if (target) container.scrollTop = target.scrollTop
  })
}

function historyPayload() {
  const turns = []
  for (let i = 0; i < messages.value.length; i++) {
    const m = messages.value[i]
    if (m.role === 'user') {
      const a = messages.value[i + 1]
      if (a && a.role === 'assistant') {
        const answer = a.plain || a.notFoundMsg || a.tipText || ''
        if (!answer) continue
        const mt = a.plan?.main_type || a.plan?.mainType || a.doneMeta?.main_type || ''
        const src = a.doneMeta?.plan_source || a.plan?.source || ''
        turns.push({
          question: m.content,
          answer,
          main_type: mt || undefined,
          plan_source: src || undefined,
        })
      }
    }
  }
  return truncateHistory(turns, 3)
}

function updateSubqProgress(asst, st) {
  const prog = {}
  for (const s of st.steps || []) {
    if (s.subq != null) {
      prog[s.subq] = s.note || `步骤${s.step}`
    }
    if (s.progress && s.progress.done != null) {
      const n = planSubquestions(st.plan).length
      for (let i = 0; i < n; i++) {
        if (!prog[i]) prog[i] = i < s.progress.done ? '完成' : '进行中'
      }
    }
  }
  asst.subqProgress = prog
}

/** 与 3.0 displayAnswer 一致：按 currentLang 从原文 / translatedAnswers 取。 */
function displayHtml(m) {
  if (!m.currentLang || m.currentLang === 'zh') return m.html || ''
  const tr = m.translatedAnswers?.[m.currentLang]
  if (tr?.answer) return decorateTranslatedHtml(tr.answer)
  return m.translatedHtml || m.html || ''
}

function displayBib(m) {
  if (!m.currentLang || m.currentLang === 'zh') return m.bibliography || ''
  const tr = m.translatedAnswers?.[m.currentLang]
  if (tr && Array.isArray(tr.sources)) return tr.sources.join('\n')
  return m.translatedBib != null ? m.translatedBib : m.bibliography || ''
}

function displayPlain(m) {
  // 复制用重编号后的正文，与书目编号一致（m.plain 是后端原始段落号）
  if (!m.currentLang || m.currentLang === 'zh') return m.notFoundMsg || m.plainDisplay || m.plain || ''
  const tr = m.translatedAnswers?.[m.currentLang]
  if (tr?.answer) return tr.answer
  return m.translatedPlain || m.notFoundMsg || m.plain || ''
}

/** 消息分组：对比的两条回答并排成一组，其余每条一组。 */
const messageGroups = computed(() => {
  const groups = []
  for (const m of messages.value) {
    const last = groups[groups.length - 1]
    if (m.compareGroup && last && last.compareGroup === m.compareGroup) {
      last.items.push(m)
    } else {
      groups.push({ key: m.compareGroup ? `cmp-${m.compareGroup}` : `m-${m.id}`, compareGroup: m.compareGroup || null, items: [m] })
    }
  }
  return groups
})

/** 对比：显示这一栏走了哪条路（规则命中 / MCP 选的工具与参数）。 */
function compareRoute(m) {
  const d = m.doneMeta || {}
  if (m.compare?.mode === 'mcp') {
    const info = d.mcp || {}
    const calls = info.calls || []
    const gen = info.general
    // 合并模式里第一轮就调了定向工具：按定向直出显示，不当一般问答
    if (info.unified && calls.length) {
      const parts = calls.map((c) => {
        const args = Object.entries(c.args || {})
          .map(([k, v]) => `${k}=${v}`)
          .join(', ')
        return `${c.tool}(${args})${c.status ? ' → ' + c.status : ''}`
      })
      return `路径：MCP 定向（与查资料合并判断）${parts.join('；')}`
    }
    if (gen && Array.isArray(gen.rounds)) {
      const rs = gen.rounds
        .filter((r) => (r.calls || []).length)
        .map((r) => {
          const cs = (r.calls || []).map((c) => {
            const a = Object.entries(c.args || {})
              .map(([k, v]) => `${k}=${Array.isArray(v) ? v.join('/') : v}`)
              .join(', ')
            return `${c.tool}(${a})` + (c.new_passages != null ? `+${c.new_passages}段` : '')
          })
          return `第${r.round}轮 ${cs.join('；')}`
        })
      const qs = gen.quote_stats || {}
      return (
        `路径：MCP 一般问答（${rs.length} 轮查资料，材料 ${gen.passages || 0} 段，检索原文 ${gen.retrieved_chars || 0} 字，` +
        `查资料 ${gen.research_s || 0} 秒；引文 ${qs.total || 0} 处：逐字 ${qs.exact || 0}、修正 ${qs.fixed || 0}、去掉 ${qs.unmatched || 0}；出处 ${gen.sources || 0} 个）\n` +
        rs.join('\n')
      )
    }
    if (!calls.length) return '路径：未调用工具（按一般问答）'
    const parts = calls.map((c) => {
      const args = Object.entries(c.args || {})
        .map(([k, v]) => `${k}=${v}`)
        .join(', ')
      return `${c.tool}(${args})${c.status ? ' → ' + c.status : ''}`
    })
    return `路径：MCP ${parts.join('；')}`
  }
  const hits = (d.rule_hits || []).map((h) => h.kind).filter(Boolean)
  if (hits.length) return `路径：规则命中 ${hits.join('、')}`
  return `路径：规则未命中，交给大模型（${d.plan_source || '一般问答'}）`
}

async function submit() {
  const q = input.value.trim()
  if (!q || loading.value) return
  clearActiveTypewriter()
  input.value = ''
  asrError.value = false
  const uid = seq++
  const userMsg = { id: uid, role: 'user', content: q }
  messages.value.push(userMsg)
  const asst = newAssistantMsg(q)
  messages.value.push(asst)
  scrollToNewQuestion(uid)
  loading.value = true
  try {
    await streamInto(asst, q, {})
  } finally {
    loading.value = false
  }
  saveTurn(userMsg, [asst])
}

/** 对比：同一问题同时用「无 MCP」(rules) 与「有 MCP」(mcp) 各跑一次，不读缓存，两栏并排。 */
async function submitCompare() {
  const q = input.value.trim()
  if (!q || loading.value) return
  clearActiveTypewriter()
  input.value = ''
  asrError.value = false
  const uid = seq++
  const group = uid
  const userMsg = { id: uid, role: 'user', content: q }
  messages.value.push(userMsg)
  const a = newAssistantMsg(q, { compare: { mode: 'rules', label: '无 MCP（规则）' }, compareGroup: group })
  const b = newAssistantMsg(q, { compare: { mode: 'mcp', label: '有 MCP' }, compareGroup: group })
  messages.value.push(a)
  messages.value.push(b)
  scrollToNewQuestion(uid)
  loading.value = true
  try {
    await Promise.all([
      streamInto(a, q, { mode: 'rules', noCache: true, isolated: true, history: [] }),
      streamInto(b, q, { mode: 'mcp', noCache: true, isolated: true, history: [] }),
    ])
  } finally {
    loading.value = false
  }
  saveTurn(userMsg, [a, b])
}

function newAssistantMsg(q, extra = {}) {
  return {
    id: seq++,
    role: 'assistant',
    loading: true,
    stepHint: '',
    plan: null,
    subqList: [],
    subqProgress: {},
    html: '',
    plain: '',
    plainDisplay: '',
    bibliography: '',
    sourceItems: [],
    directHtml: '',
    directs: [],
    intent: null,
    verse: null,
    verses: null,
    queryType: 'verse',
    topicNotes: null,
    bibleGenerating: false,
    hymnData: null,
    hymnGenerating: false,
    collectionData: null,
    advanceData: null,
    choose: null,
    doneMeta: null,
    tipOnly: false,
    elapsed: '',
    cost: 0,
    notFoundMsg: '',
    error: null,
    feedback: null,
    feedbackSubmitting: false,
    copied: false,
    currentLang: 'zh',
    translating: false,
    translatedPlain: '',
    translatedHtml: '',
    translatedBib: '',
    translatedAnswers: {},
    question: q,
    ...extra,
  }
}

/** 把一次流式问答写进 asst。opts.mode / opts.noCache：对比用；opts.isolated：独立打字机（并排两栏同时打字）。 */
async function streamInto(asst, q, opts = {}) {
  const isolated = !!opts.isolated
  let st = createStreamState()
  const sendTime = Date.now()
  let firstTokenReceived = false
  let usedTypewriter = false
  const tw = createTypewriter({
    // 对齐 3.0 startTypewriter：经 messages.value[idx] 写 answer/html，触发响应式
    // 内容增长不自动滚到底（见 computeChatScrollTarget('content_growth')）
    onChar: (text) => {
      const row = messageRowById(asst.id)
      if (!row) return
      row.plain = text
      row.plainDisplay = text
      row.html = renderTypingHtml(text)
      try {
        if (
          typeof localStorage !== 'undefined' &&
          localStorage.getItem('qa4_debug_stream') === '1' &&
          text.length > 0 &&
          text.length % 50 === 0
        ) {
          const displayed = text.length
          nextTick(() => {
            const el = mainEl.value?.querySelector?.(`.qa-answer-body[data-msg-id="${asst.id}"]`)
            const pageLen = el ? String(el.textContent || '').length : -1
            console.log(`[qa4-typewriter] displayed=${displayed}，页面正文的实际字数=${pageLen}`)
          })
        }
      } catch {
        /* ignore */
      }
    },
  })
  if (!isolated) activeTypewriter = tw
  try {
    await streamAsk(q, opts.history ?? historyPayload(), async (ev) => {
      st = applyEvent(st, ev)
      if (ev.event === 'step') {
        // 写到响应式那一行（asst 是推进列表前的原对象，直接改它页面不会更新）
        const hintRow = messageRowById(asst.id) || asst
        hintRow.stepHint = ev.note
          ? ev.note
          : `步骤 ${ev.step}` + (ev.subq != null ? ` · 子问题 ${ev.subq}` : '')
        updateSubqProgress(asst, st)
      }
      if (ev.event === 'outline') {
        const olRow = messageRowById(asst.id) || asst
        olRow.outline = Array.isArray(ev.items) ? ev.items : []
      }
      if (ev.event === 'plan') {
        asst.plan = ev
        asst.subqList = planSubquestions(ev)
      }
      if (ev.event === 'token') {
        // 时间口径不变：首 token 事件定格
        if (!firstTokenReceived) {
          firstTokenReceived = true
          asst.elapsed = freezeElapsedOnFirstToken(asst.elapsed, sendTime)
        }
        // 对齐 3.0 1586–1626：拆字入队 + startTypewriter；仅有 token 才打字
        usedTypewriter = true
        {
          const row = messageRowById(asst.id)
          if (row) row.loading = false
        }
        tw.push(ev.text || '')
        try {
          if (typeof localStorage !== 'undefined' && localStorage.getItem('qa4_debug_stream') === '1') {
            console.log(
              `[qa4-typewriter] push len=${String(ev.text || '').length} queue=${tw.getQueueLength()} displayed=${tw.getDisplayed().length}`,
            )
          }
        } catch {
          /* ignore */
        }
      }
      if (ev.event === 'direct') {
        asst.directs = st.directs
        if (asst.mapNoteExpanded == null && (st.directs || []).some(isMapNoteDirect)) {
          asst.mapNoteExpanded = defaultMapNoteExpandedIndices(
            st.directs,
            MAP_NOTE_UI.defaultExpandCount,
          )
        }
        asst.directHtml = renderMessageDirectHtml(asst)
        // 原文直出：以首块 direct 定格耗时（数据读取级）
        if (!firstTokenReceived && st.directs.some((d) => d && (d.html_zh || d.html_en || d.html))) {
          firstTokenReceived = true
          asst.elapsed = freezeElapsedOnFirstToken(asst.elapsed, sendTime)
        }
      }
      if (ev.event === 'verse_data') {
        asst.intent = 'bible'
        asst.bibleGenerating = true
        // 经文定向无职事流：以 verse_data 定格耗时
        if (!firstTokenReceived) {
          firstTokenReceived = true
          asst.elapsed = freezeElapsedOnFirstToken(asst.elapsed, sendTime)
        }
        const d = st.verseData
        asst.bibleDisplay = (d && d.display) || null
        if (d && Array.isArray(d.verses)) {
          asst.verses = d.verses
          asst.verse = null
          asst.queryType = d.query_type || 'range'
        } else {
          asst.verse = d
          asst.verses = null
          asst.queryType = 'verse'
        }
      }
      if (ev.event === 'topic_notes_data') {
        asst.intent = 'topic_notes'
        asst.bibleGenerating = false
        if (!firstTokenReceived) {
          firstTokenReceived = true
          asst.elapsed = freezeElapsedOnFirstToken(asst.elapsed, sendTime)
        }
        asst.topicNotes = st.topicNotesData || ev.data || null
      }
      if (ev.event === 'hymn_data') {
        asst.intent = 'hymn'
        asst.hymnGenerating = true
        asst.hymnData = st.hymnData
        // 诗歌卡片出现即定格耗时
        if (!firstTokenReceived) {
          firstTokenReceived = true
          asst.elapsed = freezeElapsedOnFirstToken(asst.elapsed, sendTime)
        }
      }
      if (ev.event === 'collection_data') {
        asst.intent = 'collection'
        asst.collectionData = st.collectionData || ev.data || null
        if (!firstTokenReceived) {
          firstTokenReceived = true
          asst.elapsed = freezeElapsedOnFirstToken(asst.elapsed, sendTime)
        }
      }
      if (ev.event === 'advance_data') {
        asst.intent = 'advance'
        asst.advanceData = st.advanceData || ev.data || null
        if (!firstTokenReceived) {
          firstTokenReceived = true
          asst.elapsed = freezeElapsedOnFirstToken(asst.elapsed, sendTime)
        }
      }
      if (ev.event === 'choose') asst.choose = ev
      if (ev.event === 'error') {
        if (ev.invalidate_streamed) {
          tw.stop()
          asst.html = ''
          asst.plain = ''
          asst.plainDisplay = ''
        }
        asst.error = ev.message || '出错'
      }
      if (ev.event === 'done') {
        // 对齐 3.0 1627–1636：等队列空 → stopTypewriter → 再收尾
        if (usedTypewriter && (isolated || activeTypewriter === tw)) {
          await tw.waitUntilEmpty()
          tw.stop()
        }
        // 费时口径：从问题发出到页面出现内容（浏览器计时）。前面没有内容事件的（提示、未找到、多选），以结束时为准
        if (!firstTokenReceived) {
          asst.elapsed = freezeElapsedOnFirstToken(asst.elapsed, sendTime)
        }
        asst.cost = Number(ev.cost) || 0
        asst.bibleGenerating = false
        asst.hymnGenerating = false
        // 必要差别：最终正文带引用重编号 / 〔未核实〕 / 书目
        // 3.0 若已有 typed answer 则保留；qa4 需用 done.answer 做核对后正文
        applyFinalAnswer(asst, st, ev)
        asst.doneMeta = ev
        asst.tipOnly = !!(ev && ev.tip_only)
        asst.loading = false
        incrementDailyUsageLocal()
      }
      // 流式事件 / 回答完成：不自动滚到底（computeChatScrollTarget('answer_done') => null）
    }, { mode: opts.mode, noCache: opts.noCache })
    refreshDailyUsage()
  } catch (e) {
    if (isolated) tw.stop()
    else clearActiveTypewriter()
    const msg = e.message || String(e)
    asst.error = msg
    if (e instanceof ApiHttpError && e.status === 429) {
      message.warning(msg || '今日问答次数已达上限，请明天再来')
      refreshDailyUsage()
    }
  } finally {
    if (isolated) {
      tw.clear()
    } else if (activeTypewriter === tw) {
      tw.clear()
      activeTypewriter = null
    }
    asst.loading = false
  }
}

function pickChoose(c) {
  input.value = chooseFollowupQuestion(c)
  submit()
}

async function vote(m, v) {
  if (m.feedback != null || m.feedbackSubmitting) return
  const rid = m.doneMeta && m.doneMeta.request_id
  if (!rid) return
  m.feedbackSubmitting = true
  try {
    await sendFeedback(rid, v)
    m.feedback = v
  } catch (e) {
    message.error((e && e.message) || '反馈失败')
  } finally {
    m.feedbackSubmitting = false
  }
}

function renderMessageDirectHtml(m) {
  return renderDirectHtml(m.directs, m.currentLang || 'zh', {
    expandedIndices: m.mapNoteExpanded ?? null,
    previewMaxHeightPx: MAP_NOTE_UI.previewMaxHeightPx,
    defaultExpandCount: MAP_NOTE_UI.defaultExpandCount,
  })
}

function onDirectClick(e, m) {
  const btn = e?.target?.closest?.('.map-note-toggle')
  if (!btn || !m) return
  e.preventDefault()
  const card = btn.closest('.map-note-card')
  const idx = Number(card?.getAttribute('data-map-note-index'))
  if (!Number.isFinite(idx)) return
  const base =
    m.mapNoteExpanded != null
      ? [...m.mapNoteExpanded]
      : defaultMapNoteExpandedIndices(m.directs, MAP_NOTE_UI.defaultExpandCount)
  const set = new Set(base)
  if (set.has(idx)) set.delete(idx)
  else set.add(idx)
  m.mapNoteExpanded = [...set].sort((a, b) => a - b)
  m.directHtml = renderMessageDirectHtml(m)
}

async function writeClipboardText(text) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch (_) {
    try {
      const ta = document.createElement('textarea')
      ta.value = text
      ta.setAttribute('readonly', '')
      ta.style.position = 'fixed'
      ta.style.left = '-9999px'
      document.body.appendChild(ta)
      ta.select()
      const ok = document.execCommand('copy')
      document.body.removeChild(ta)
      return !!ok
    } catch {
      return false
    }
  }
}

async function copyAnswer(m) {
  // 汇集：整份目录清单（不受折叠影响）；零命中/需主题复制 tip
  if (m.intent === 'advance' && m.advanceData) {
    const t = advancePlainForCopy(m.advanceData)
    const ok = await writeClipboardText(t)
    if (!ok) {
      message.error('复制失败')
      return
    }
    m.copied = true
    setTimeout(() => {
      m.copied = false
    }, 1500)
    return
  }
  if (m.intent === 'collection' && m.collectionData) {
    const t = collectionPlainForCopy(m.collectionData)
    const ok = await writeClipboardText(t)
    if (!ok) {
      message.error('复制失败')
      return
    }
    m.copied = true
    setTimeout(() => {
      m.copied = false
    }, 1500)
    return
  }
  let body = displayPlain(m)
  // 话题注解 / reading_json：复制全部篇完整正文（不受折叠影响）
  if (directHasReadingJsonHtml(m.directs) || (m.directs || []).some(isMapNoteDirect)) {
    body = directPlainForTts(m.directs, m.currentLang || 'zh')
  }
  // 诗歌：标题只一次 + 歌词（后端已去重首行）
  if (m.intent === 'hymn' && m.hymnData) {
    const hymnBody = hymnPlainForCopy(m.hymnData, m.currentLang === 'zh_tw' ? 'zh_tw' : 'zh')
    const ministry = displayPlain(m)
    body = [hymnBody, ministry].filter((x) => String(x || '').trim()).join('\n\n')
  }
  const bib = displayBib(m)
  const t = `${body}\n\n${bib}`.trim()
  try {
    await navigator.clipboard.writeText(t)
    m.copied = true
    setTimeout(() => {
      m.copied = false
    }, 1500)
  } catch (_) {
    message.error('复制失败')
  }
}

function showMinistryDisclaimer(m) {
  return showMinistryDisclaimerFn(m)
}

/** 与 3.0 switchLang 对齐：繁/英从原始简体出发；回简体不调接口。 */
async function switchLang(m, lang) {
  try {
    // 诗歌：简繁本地切换（后端已预转），不发翻译请求
    if (m.intent === 'hymn' && m.hymnData) {
      if (lang === m.currentLang) return
      if (lang === 'en') return
      stopTTS()
      m.currentLang = lang
      return
    }
    // 进展：载荷已带简繁 content，本地切换，不发翻译请求
    if (m.intent === 'advance' && m.advanceData) {
      if (lang === m.currentLang) return
      if (lang === 'en') return
      stopTTS()
      m.currentLang = lang
      return
    }
    // reading_json 三语 HTML：本地切换，不请求翻译
    if (directHasReadingJsonHtml(m.directs)) {
      if (lang === m.currentLang) return
      stopTTS()
      m.currentLang = lang
      m.directHtml = renderMessageDirectHtml(m)
      return
    }
    await switchMessageLang(m, lang, {
      translate: translateAnswer,
      decorateHtml: decorateAnswerHtml,
      stopTts: stopTTS,
    })
  } catch (e) {
    message.error((e && e.message) || '翻译失败')
  }
}

/** 经文/注解块：有 verse_data 即可显示语言栏（不必有职事 plain）。 */
function hasBiblePayload(m) {
  return m?.intent === 'bible' && !!(m.verse || (m.verses && m.verses.length))
}

/** 底部语言/朗读栏：经文·注解·一般回答·生命读经/节期 direct 三语。 */
function showLangBar(m) {
  return showAnswerLangBar(m)
}

/** 朗读按钮：节期纲目不显示；生命读经与其它题型显示。 */
function showTtsBtn(m) {
  return showTtsButton(m)
}

function ttsState(m) {
  if (ttsLoadingId.value === m.id) return 'loading'
  if (ttsMsgId.value === m.id && ttsPlaying.value) return 'playing'
  if (ttsMsgId.value === m.id && ttsPaused.value) return 'paused'
  return 'idle'
}

function ttsIdleLabel(m) {
  if (m.currentLang === 'en') return '🔊 Listen'
  if (m.currentLang === 'zh_tw') return '🔊 朗讀'
  return '🔊 朗读'
}

function ttsTitle(m) {
  if (messageTtsOverLimit(m)) return TTS_OVER_LIMIT_TIP
  const s = ttsState(m)
  if (s === 'loading') return '生成中…'
  if (s === 'playing') return m.currentLang === 'en' ? 'Pause' : m.currentLang === 'zh_tw' ? '暫停' : '暂停'
  if (s === 'paused') return m.currentLang === 'en' ? 'Continue' : '继续'
  return m.currentLang === 'en' ? 'Read' : m.currentLang === 'zh_tw' ? '朗讀' : '朗读'
}

function formatAudioTime(sec) {
  if (!Number.isFinite(sec) || sec < 0) return '0:00'
  const s = Math.floor(sec)
  const m = Math.floor(s / 60)
  const r = s % 60
  return `${m}:${String(r).padStart(2, '0')}`
}

function ttsProgress(m) {
  void ttsTick.value
  if (ttsMsgId.value !== m.id || !ttsAudio.value) return ''
  const a = ttsAudio.value
  if (!a.duration || !Number.isFinite(a.duration)) return ''
  return `${formatAudioTime(a.currentTime)} / ${formatAudioTime(a.duration)}`
}

function startTtsTick() {
  if (ttsTickTimer) return
  ttsTickTimer = setInterval(() => {
    ttsTick.value += 1
  }, 250)
}

function stopTtsTick() {
  if (ttsTickTimer) {
    clearInterval(ttsTickTimer)
    ttsTickTimer = null
  }
}

function stopTTS() {
  if (ttsAudio.value) {
    detachTtsAudio(ttsAudio.value)
    ttsAudio.value = null
  }
  ttsMsgId.value = null
  ttsPlaying.value = false
  ttsPaused.value = false
  ttsLoadingId.value = null
  stopTtsTick()
}

async function toggleTTS(m) {
  if (messageTtsOverLimit(m)) return
  if (ttsMsgId.value === m.id && ttsAudio.value) {
    if (ttsPlaying.value) {
      ttsAudio.value.pause()
      ttsPlaying.value = false
      ttsPaused.value = true
      return
    }
    if (ttsPaused.value) {
      await ttsAudio.value.play()
      ttsPlaying.value = true
      ttsPaused.value = false
      startTtsTick()
      return
    }
  }
  // 生命读经：只读「当前语言」那一份 HTML→纯文本（勿拼三语、勿回落 plain）。
  // 一般回答：简/繁读简体原文，英文读译文；注解无 plain 时读「经文原文+注解」。
  const lang = m.currentLang || 'zh'
  let rawText = ''
  if (directHasReadingJsonHtml(m.directs)) {
    rawText = directPlainForTts(m.directs, lang)
  } else {
    rawText =
      lang === 'en'
        ? m.translatedPlain ||
          (m.translatedAnswers && m.translatedAnswers.en && m.translatedAnswers.en.answer) ||
          m.plain ||
          ''
        : m.plain || m.notFoundMsg || ''
    if (!String(rawText).trim() && hasBiblePayload(m)) {
      rawText = bibleVerseAndNotesTtsText(m)
    }
    if (!String(rawText).trim() && m.intent === 'topic_notes' && m.topicNotes) {
      rawText = topicNotesTtsText(m)
    }
  }
  if (!String(rawText).trim()) return
  if (String(rawText).length >= TTS_MAX_CHARS) return
  stopTTS()
  ttsLoadingId.value = m.id
  try {
    const blob = await fetchTtsMinimax(rawText, lang === 'en' ? 'en' : 'zh')
    const url = URL.createObjectURL(blob)
    const audio = new Audio(url)
    ttsAudio.value = audio
    ttsMsgId.value = m.id
    audio.onended = () => {
      ttsPlaying.value = false
      ttsPaused.value = false
      ttsMsgId.value = null
      stopTtsTick()
      URL.revokeObjectURL(url)
    }
    audio.onerror = () => {
      message.error('朗读播放失败')
      stopTTS()
      URL.revokeObjectURL(url)
    }
    await audio.play()
    ttsPlaying.value = true
    ttsPaused.value = false
    startTtsTick()
  } catch (e) {
    message.error((e && e.message) || '朗读失败')
    stopTTS()
  } finally {
    ttsLoadingId.value = null
  }
}

async function clickMic() {
  if (voiceMode.value) {
    if (audioState.value === 'recording') stopRecordingCleanup()
    voiceMode.value = false
    audioState.value = 'idle'
    asrError.value = false
    return
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    message.warning('当前浏览器不支持录音')
    return
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    stream.getTracks().forEach((t) => t.stop())
    voiceMode.value = true
    asrError.value = false
  } catch (err) {
    const name = (err && err.name) || ''
    if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
      message.warning('未检测到麦克风，请连接麦克风后重试')
    } else if (name === 'NotAllowedError' || name === 'PermissionDeniedError') {
      message.warning('请允许麦克风权限后重试')
    } else {
      message.warning('麦克风启动失败，请重试')
    }
  }
}

async function toggleRecording() {
  if (audioState.value === 'processing') return
  if (audioState.value === 'recording') {
    await stopAndTranscribe()
    return
  }
  await startRecording()
}

async function startRecording() {
  asrError.value = false
  if (loading.value || audioState.value !== 'idle') return
  try {
    mediaStream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    })
    audioChunks = []
    const mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
      ? 'audio/webm;codecs=opus'
      : 'audio/webm'
    mediaRecorder = new MediaRecorder(mediaStream, { mimeType: mime, audioBitsPerSecond: 128000 })
    mediaRecorder.ondataavailable = (ev) => {
      if (ev.data && ev.data.size > 0) audioChunks.push(ev.data)
    }
    mediaRecorder.start()
    audioState.value = 'recording'
    recordingSeconds.value = 0
    recordingTimer = setInterval(() => {
      recordingSeconds.value += 1
    }, 1000)
    try {
      audioContext = new AudioContext()
      const source = audioContext.createMediaStreamSource(mediaStream)
      analyserNode = audioContext.createAnalyser()
      analyserNode.fftSize = 64
      source.connect(analyserNode)
      const dataArray = new Uint8Array(analyserNode.frequencyBinCount)
      const updateWave = () => {
        if (audioState.value !== 'recording') return
        analyserNode.getByteFrequencyData(dataArray)
        waveHeights.value = Array.from({ length: 12 }, (_, i) => {
          const idx = Math.floor((i * dataArray.length) / 12)
          const val = dataArray[idx] || 0
          return Math.max(3, Math.round((val / 255) * 32))
        })
        waveAnimFrame = requestAnimationFrame(updateWave)
      }
      updateWave()
    } catch (_) {
      waveHeights.value = Array(12).fill(8)
    }
    audioStopTimer = setTimeout(() => {
      if (mediaRecorder && mediaRecorder.state === 'recording') stopAndTranscribe()
    }, 60000)
  } catch (_) {
    message.warning('请允许麦克风权限后重试')
    stopRecordingCleanup()
  }
}

function stopRecordingCleanup() {
  if (recordingTimer) {
    clearInterval(recordingTimer)
    recordingTimer = null
  }
  if (audioStopTimer) {
    clearTimeout(audioStopTimer)
    audioStopTimer = null
  }
  if (waveAnimFrame) {
    cancelAnimationFrame(waveAnimFrame)
    waveAnimFrame = null
  }
  analyserNode = null
  if (audioContext) {
    try {
      audioContext.close()
    } catch (_) {}
    audioContext = null
  }
  if (mediaRecorder && mediaRecorder.state !== 'inactive') {
    try {
      mediaRecorder.stop()
    } catch (_) {}
  }
  mediaRecorder = null
  if (mediaStream) {
    mediaStream.getTracks().forEach((t) => t.stop())
    mediaStream = null
  }
  audioChunks = []
  recordingSeconds.value = 0
  waveHeights.value = Array(12).fill(3)
}

async function stopAndTranscribe() {
  if (!mediaRecorder || audioState.value !== 'recording') return
  audioState.value = 'processing'
  if (recordingTimer) {
    clearInterval(recordingTimer)
    recordingTimer = null
  }
  if (audioStopTimer) {
    clearTimeout(audioStopTimer)
    audioStopTimer = null
  }
  if (waveAnimFrame) {
    cancelAnimationFrame(waveAnimFrame)
    waveAnimFrame = null
  }
  if (audioContext) {
    try {
      audioContext.close()
    } catch (_) {}
    audioContext = null
  }
  analyserNode = null
  waveHeights.value = Array(12).fill(3)
  const blob = await new Promise((resolve) => {
    const mr = mediaRecorder
    mr.onstop = () => {
      resolve(new Blob(audioChunks, { type: mr.mimeType || 'audio/webm' }))
    }
    try {
      mr.stop()
    } catch (_) {
      resolve(new Blob())
    }
  })
  if (mediaStream) {
    mediaStream.getTracks().forEach((t) => t.stop())
    mediaStream = null
  }
  mediaRecorder = null
  try {
    if (!blob || blob.size < 100) throw new Error('录音过短')
    const text = await transcribeAudio(blob)
    if (!String(text).trim()) throw new Error('未识别到内容')
    input.value = String(text).trim()
    voiceMode.value = false
    audioState.value = 'idle'
    asrError.value = false
    await submit()
  } catch (_) {
    asrError.value = true
    audioState.value = 'idle'
    setTimeout(() => {
      asrError.value = false
    }, 3000)
  }
}
</script>

<style scoped>
.qa-root {
  display: flex;
  flex-direction: row;
  height: 100vh;
  background: var(--color-bg);
  overflow: hidden;
}
.qa-col {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  height: 100vh;
}
.qa-side-toggle {
  border: none;
  background: transparent;
  color: var(--color-text-secondary);
  width: 32px;
  height: 32px;
  border-radius: 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  margin-right: 4px;
}
.qa-side-toggle:hover { background: rgba(0, 0, 0, 0.06); color: var(--color-text); }

.qa-header {
  flex-shrink: 0;
  border-bottom: 1px solid transparent;
  background: var(--color-bg);
}
.qa-header-inner {
  max-width: 100%;
  margin: 0 auto;
  padding: 10px 18px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.qa-header-right {
  display: flex;
  align-items: center;
  gap: 12px;
}
.qa-daily-usage {
  font-size: 13px;
  color: var(--color-text-secondary);
  white-space: nowrap;
  user-select: none;
}
.qa-daily-usage--warn { color: #e6a23c; }
.qa-daily-usage--danger { color: #f5222d; }
.qa-new-chat-btn {
  border: 1px solid var(--color-border);
  background: #fff;
  border-radius: 16px;
  padding: 4px 12px;
  font-size: 13px;
  color: var(--color-text-secondary);
  cursor: pointer;
  line-height: 1.5;
}
.qa-new-chat-btn:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
  background: #fdf8ee;
}
.qa-logo { display: flex; align-items: center; gap: 8px; min-width: 0; }
.qa-logo-text { font-size: 15px; font-weight: 600; color: var(--color-text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 52vw; }
.qa-logo-text {
  font-size: 30px;
  font-weight: 400;
  color: var(--color-primary);
  letter-spacing: 0.05em;
  font-family: 'KaiTi', 'Kaiti SC', 'STKaiti', serif;
}
.qa-user-avatar {
  cursor: pointer;
  background-color: #8b6914;
  user-select: none;
}
:deep(.qa-logout-item) { color: #ff4d4f; }

.qa-main {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 24px;
}

.qa-welcome {
  max-width: 600px;
  margin: 60px auto 0;
  text-align: center;
}
.qa-welcome-title {
  font-size: 28px;
  font-weight: 700;
  color: var(--color-text);
  margin-bottom: 8px;
}
.qa-welcome-sub {
  font-size: 13px;
  color: #a8a39c;
  font-style: italic;
  margin-bottom: 32px;
}
.qa-example-list {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  justify-content: center;
}
.qa-example-chip {
  padding: 8px 16px;
  border: 1px solid var(--color-border);
  border-radius: 20px;
  font-size: 13px;
  color: var(--color-text-secondary);
  cursor: pointer;
  background: var(--color-surface);
  transition: all 0.2s;
}
.qa-example-chip:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
  background: #fdf8ee;
}

.qa-chat {
  max-width: min(800px, 92vw);
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-bottom: 8px;
}
.qa-msg-row { display: flex; width: 100%; }
.qa-msg-group { display: contents; }
.qa-compare-pair {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  align-items: start;
}
.qa-compare-pair .qa-msg-row { min-width: 0; }
.qa-compare-pair .qa-bubble-assistant { max-width: 100%; width: 100%; }
.qa-compare-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  padding-bottom: 8px;
  border-bottom: 1px dashed var(--color-border);
  font-size: 13px;
}
.qa-compare-label {
  font-weight: 600;
  padding: 1px 8px;
  border-radius: 10px;
  background: #eef3fa;
  color: #1f3864;
}
.qa-compare-label.is-mcp { background: #fdf3e2; color: #8a5a00; }
.qa-compare-stat { color: var(--color-text-secondary); }
.qa-compare-route {
  width: 100%;
  color: var(--color-text-secondary);
  font-size: 12px;
  word-break: break-all;
  white-space: pre-line;
}
.qa-compare-btn { margin-left: 6px; }
.qa-outline-preview { margin: 6px 0 4px 26px; font-size: 13px; color: var(--color-text-secondary); }
.qa-outline-preview ol { margin: 2px 0 0; padding-left: 20px; }
.qa-outline-title { font-weight: 600; }
@media (max-width: 768px) {
  .qa-compare-pair { grid-template-columns: 1fr; }
}
.qa-msg-row--user { justify-content: flex-end; }
.qa-msg-row--assistant { justify-content: flex-start; }

.qa-bubble {
  border-radius: 14px;
  padding: 14px 18px;
  line-height: 1.9;
  font-size: 16px;
}
.qa-bubble-user {
  max-width: 78%;
  background: #efe7d8;
  color: var(--color-text);
  border-bottom-right-radius: 4px;
  word-break: break-word;
}
.qa-bubble-assistant {
  max-width: 92%;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  box-shadow: var(--shadow);
  border-bottom-left-radius: 2px;
  word-break: break-word;
}

.qa-loading {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--color-text-secondary);
}
.qa-loading-text { font-size: 14px; }

.qa-not-found {
  color: var(--color-text-secondary);
  font-size: 14px;
}
.qa-not-found-icon { margin-right: 6px; }

.qa-request-fail {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 10px;
  margin-top: 8px;
}
.qa-request-fail-text {
  color: var(--color-text-secondary);
  font-size: 14px;
}
.qa-retry-btn {
  border: 1px solid var(--color-border);
  background: var(--color-surface);
  color: var(--color-primary);
  border-radius: 8px;
  padding: 4px 14px;
  cursor: pointer;
  font-size: 14px;
}
.qa-retry-btn:disabled { opacity: 0.6; cursor: not-allowed; }

.qa-answer-body {
  color: var(--color-text);
  margin-bottom: 12px;
}
.topic-notes-header {
  font-size: 1.05em;
  font-weight: 600;
  margin: 0 0 12px;
  color: var(--color-text);
}
.topic-notes-item + .topic-notes-item {
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px solid #e8e8e8;
}
.topic-note-fallback-title {
  font-weight: 600;
  margin-bottom: 8px;
}
.topic-note-fallback-body {
  white-space: pre-wrap;
  line-height: 1.6;
  color: #444;
}
.qa-answer-body :deep(.a-title) {
  font-size: 1.05em;
  font-weight: 700;
  margin: 0 0 12px 0;
  color: var(--color-text);
  line-height: 1.4;
}
.qa-answer-body :deep(.a-sub) {
  font-size: 1.02em;
  font-weight: 600;
  margin: 0.85em 0 0.35em;
  line-height: 1.4;
  color: var(--color-text);
}
.qa-answer-body :deep(.a-gap) {
  height: 0.75em;
}
.qa-answer-body :deep(strong) {
  font-weight: 600;
}
.qa-answer-body :deep(.quote) {
  background: #fff8e6;
}
.qa-answer-body :deep(.qa-key-point) {
  color: var(--color-primary, #8B6914);
  font-weight: 600;
}
.qa-answer-body :deep(.induction) {
  color: var(--color-text-secondary);
}
.qa-answer-body :deep(.unverified) {
  background: #ffe0e0;
}
.qa-answer-body :deep(sup.cite),
.qa-answer-body :deep(.cite) {
  font-size: 10px;
  vertical-align: super;
  color: var(--color-text-secondary);
  margin-left: 1px;
}
.qa-answer-fade {
  animation: qa-answer-fadein 0.2s ease;
}
@keyframes qa-answer-fadein {
  from { opacity: 0; }
  to { opacity: 1; }
}

.qa-sources {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--color-border);
}
.qa-sources-title {
  font-size: 12px;
  color: var(--color-text-secondary);
  margin-bottom: 6px;
  font-weight: 600;
  letter-spacing: 0.05em;
}
.qa-sources-body {
  margin: 0;
  white-space: pre-wrap;
  font-size: 12px;
  color: var(--color-text-secondary);
  font-family: inherit;
  line-height: 1.6;
}

.qa-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}
.qa-meta-badge {
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 10px;
  font-weight: 600;
}
.qa-meta-cache {
  background: #e6f4ff;
  color: #1677ff;
}
.qa-meta-degraded {
  background: #fff7e6;
  color: #d48806;
}
.qa-meta-time,
.qa-meta-cost {
  font-size: 11px;
  color: var(--color-text-secondary);
}

.qa-plan {
  margin-bottom: 10px;
  padding-bottom: 8px;
  border-bottom: 1px dashed var(--color-border);
}
.qa-plan-type {
  font-size: 13px;
  color: var(--color-text-secondary);
}
.qa-premise {
  margin-top: 6px;
  padding: 8px 10px;
  background: #faf5ea;
  border-left: 3px solid var(--color-primary);
  color: var(--color-text);
  font-size: 14px;
}
.muted { color: var(--color-text-secondary); font-size: 13px; }
.tag {
  display: inline-block;
  margin-left: 6px;
  padding: 0 6px;
  font-size: 12px;
  border: 1px solid var(--color-border);
  border-radius: 3px;
  background: #f5f5f5;
  color: var(--color-text-secondary);
}
.tag.sens { border-color: #c88; background: #fff0f0; }
.tag.complex { border-color: #88a; background: #f0f3ff; }
.subq-list { margin: 8px 0 0; padding-left: 1.2em; font-size: 14px; }

.choose { margin-top: 8px; }
.choose-title { font-weight: 600; margin-bottom: 8px; color: var(--color-text); }
.choose-btn {
  display: block;
  width: 100%;
  text-align: left;
  margin: 6px 0;
  padding: 10px 12px;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  background: #fafafa;
  cursor: pointer;
}
.choose-btn:hover {
  background: #fdf8ee;
  border-color: var(--color-primary);
}
.choose-main { display: block; font-weight: 600; color: var(--color-text); }
.choose-name { font-weight: 400; color: var(--color-text-secondary); margin-left: 6px; }
.choose-snip { display: block; margin-top: 4px; font-size: 13px; color: var(--color-text-secondary); }
.hymn-ministry { margin-top: 8px; }

.qa-actions {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 8px;
}
.qa-actions-row1 {
  display: flex;
  align-items: center;
  gap: 8px;
}
.qa-feedback-btn {
  border: 1px solid var(--color-border);
  background: #fff;
  border-radius: 14px;
  padding: 2px 10px;
  cursor: pointer;
  font-size: 14px;
  line-height: 1.6;
  transition: all 0.2s;
}
.qa-feedback-btn.is-selected {
  border-color: var(--color-primary);
  background: #f5ead2;
  color: #7a5a0f;
}
.qa-feedback-btn.is-muted { opacity: 0.45; }
.qa-feedback-btn:disabled { cursor: not-allowed; }
.qa-copy-btn {
  min-width: 84px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
}
.qa-action-row2 {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  flex-wrap: wrap;
}
.qa-lang-toggle {
  display: flex;
  align-items: center;
  border: 1px solid var(--color-border);
  border-radius: 20px;
  overflow: hidden;
  background: #fff;
}
.qa-lang-toggle-btn {
  border: none;
  background: transparent;
  padding: 6px 18px;
  font-size: 14px;
  color: var(--color-text-secondary);
  cursor: pointer;
  line-height: 1.6;
  min-height: 36px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.qa-lang-toggle-btn:not(:last-child) {
  border-right: 1px solid var(--color-border);
}
.qa-lang-toggle-btn:hover:not(:disabled):not(.is-active) {
  background: #faf5ea;
  color: var(--color-primary);
}
.qa-lang-toggle-btn.is-active {
  background: #f5ead2;
  color: #7a5a0f;
  font-weight: 600;
}
.qa-lang-toggle-btn:disabled { cursor: not-allowed; }
.qa-tts-btn {
  flex-shrink: 0;
  background: none;
  border: 1px solid #d9d9d9;
  border-radius: 16px;
  padding: 2px 10px;
  font-size: 15px;
  cursor: pointer;
  color: #666;
}
.qa-tts-btn--minimax {
  color: var(--color-primary);
  opacity: 0.85;
}
.qa-tts-btn:hover:not(:disabled) { background: #f5f5f5; }
.qa-tts-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.qa-tts-overlimit-tip {
  margin-left: 8px;
  font-size: 12px;
  color: #888;
  align-self: center;
}

.qa-disclaimer {
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--color-border);
  font-size: 12px;
  color: var(--color-disclaimer);
  font-style: italic;
}

/*
 * 生命读经 HTML（v-html）：scoped 不会给注入节点加 data-v-*，
 * 必须用 :deep()，否则 .life-html / .outline 等全部不生效。
 * 样式对齐 back_anshifenliang/data/content_view.html（#insert / .outline / .level* / .hanging-indent / .normal-indent）。
 */
.direct :deep(details) {
  margin: 0.4em 0;
}
.direct :deep(summary) {
  cursor: pointer;
  font-weight: 600;
}
.direct :deep(.life-html) {
  margin-top: 0.5rem;
  text-align: center;
  font-size: 1rem;
  line-height: 1.8;
  padding: 0.25rem 0.25rem 0.75rem;
}
.direct :deep(.life-title) {
  text-align: center;
  font-weight: bold;
  font-size: 1.1rem;
  margin: 0.4em 0 0.8em;
}
.direct :deep(.outline) {
  text-align: center;
  font-weight: bold;
  margin: 0.5em 0;
}
.direct :deep(.level0),
.direct :deep(.level1) {
  font-weight: bold;
  text-indent: 0 !important;
  padding-left: 0 !important;
}
.direct :deep(.level2),
.direct :deep(.level3),
.direct :deep(.level4),
.direct :deep(.level5) {
  text-indent: -2em;
  padding-left: 3em;
}
.direct :deep(.body) {
  text-align: justify;
  text-indent: 2em;
  margin: 0.5em 0;
}
.direct :deep(.hanging-indent) {
  text-align: justify;
  text-indent: -3em;
  padding-left: 3em;
  margin: 0.5em 0;
}
.direct :deep(.hanging-indent .dujing-label) {
  font-weight: bold;
}

/*
 * 节期纲目（独立 feast-*）：参考 front_mic/.../ShowMsg.vue 的 ot1/ot2/ot3
 * ——靠左、悬挂缩进、按层级加深；篇题居中；不复用 .life-html 居中样式。
 */
.direct :deep(.feast-html) {
  margin-top: 0.5rem;
  text-align: left;
  font-size: 1rem;
  line-height: 1.8;
  padding: 0.25rem 0.25rem 0.75rem;
}
.direct :deep(.feast-title) {
  text-align: center;
  font-weight: bold;
  font-size: large;
  color: #1677ff;
  margin: 0.4em 0 1em;
  border-bottom: 1px solid #eee;
  padding-bottom: 10px;
}
/*
 * 层级缩进约定（A3）：每层 +1em，悬挂缩进对齐本层正文。
 * level1 壹/贰/叁  2em  bold+large
 * level2 一/二     3em  normal
 * level3 1/2       4em  normal
 * level4 a/b       5em  normal
 * level5/0 更深    6em  normal
 * 读经行           3em  不加粗
 */
.direct :deep(.feast-outline) {
  text-align: left;
  font-weight: normal;
  margin: 0.35em 0;
}
.direct :deep(.feast-level1) {
  text-indent: -2em;
  padding-left: 2em;
  font-size: large;
  font-weight: bold;
}
.direct :deep(.feast-level2) {
  text-indent: -2em;
  padding-left: 3em;
  font-weight: normal;
}
.direct :deep(.feast-level3) {
  text-indent: -1.5em;
  padding-left: 4em;
  font-weight: normal;
}
.direct :deep(.feast-level4) {
  text-indent: -1.5em;
  padding-left: 5em;
  font-weight: normal;
}
.direct :deep(.feast-level5),
.direct :deep(.feast-level0) {
  text-indent: -1.5em;
  padding-left: 6em;
  font-weight: normal;
}
.direct :deep(.feast-dujing) {
  text-align: left;
  text-indent: -3em;
  padding-left: 3em;
  margin: 0.5em 0 0.8em;
  font-weight: normal;
}
.direct :deep(.reading-en-fallback-note) {
  color: #8a6d3b;
  background: #fcf8e3;
  border: 1px solid #faebcc;
  border-radius: 4px;
  padding: 6px 10px;
  margin: 0 0 10px;
  font-size: 13px;
}
.direct :deep(.feast-dujing-label) {
  font-weight: normal;
}
/* 真理题库篇题纲目：系列副标题（当前 HTML 已不输出系列行，样式保留兼容） */
.direct :deep(.map-note-card) {
  margin: 0.6em 0 1em;
  border-bottom: 1px solid #eee;
  padding-bottom: 0.6em;
}
.direct :deep(.map-note-summary) {
  font-weight: 600;
  margin-bottom: 0.35em;
  cursor: default;
}
.direct :deep(.map-note-card.is-collapsed .map-note-body-clip) {
  max-height: var(--map-note-preview-max-height, 220px);
  overflow: hidden;
  position: relative;
}
.direct :deep(.map-note-card.is-collapsed .map-note-body-clip::after) {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 3em;
  pointer-events: none;
  background: linear-gradient(to bottom, rgba(255, 255, 255, 0), #fff 90%);
}
.direct :deep(.map-note-card.is-expanded .map-note-body-clip) {
  max-height: none;
  overflow: visible;
}
.direct :deep(.map-note-toggle) {
  display: inline-block;
  margin-top: 0.35em;
  padding: 0;
  border: none;
  background: none;
  color: #3769a5;
  cursor: pointer;
  font-size: 0.92em;
}
.direct :deep(.map-note-toggle:hover) {
  text-decoration: underline;
}
.direct :deep(.map-note-series) {
  text-align: center;
  color: #666;
  font-size: 0.92rem;
  margin: 0.2em 0 0.35em;
}

.qa-footer {
  flex-shrink: 0;
  background: linear-gradient(to bottom, rgba(250, 248, 245, 0), var(--color-bg) 30%);
  padding: 8px 24px 18px;
}
.qa-input-wrap {
  max-width: min(800px, 92vw);
  margin: 0 auto;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 16px;
  padding: 8px 10px;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.05);
  display: flex;
  flex-direction: row;
  gap: 8px;
  align-items: center;
}
.qa-textarea {
  flex: 1;
  min-width: 0;
  border-radius: var(--radius) !important;
  font-family: inherit !important;
  font-size: 15px !important;
  resize: none;
  border: none !important;
  box-shadow: none !important;
  background: transparent !important;
}
.qa-submit-btn, .qa-compare-btn { border-radius: 10px !important; }
.qa-submit-btn {
  height: 40px;
  min-width: 80px;
  padding: 0 18px;
  border-radius: var(--radius) !important;
  font-size: 16px;
  font-weight: 600;
  flex-shrink: 0;
  align-self: center;
}
.qa-mic-btn {
  flex-shrink: 0;
  align-self: center;
  background: #fff1f0;
  border: none;
  border-radius: 50%;
  width: 36px;
  height: 36px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  color: #ff4d4f;
}
.qa-mic-btn:hover,
.qa-mic-btn.active { background: #ffd6d6; }
.qa-mic-btn.recording { animation: mic-pulse 1s ease-in-out infinite; }
.qa-mic-btn.processing { color: #bbb; cursor: default; }
.qa-mic-btn:disabled { opacity: 0.6; cursor: not-allowed; }
@keyframes mic-pulse {
  0%, 100% { transform: scale(1); opacity: 1; }
  50% { transform: scale(1.08); opacity: 0.85; }
}
.qa-voice-area {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.qa-asr-error {
  color: #ff4d4f;
  font-size: 13px;
  text-align: center;
}
.qa-press-btn {
  width: 100%;
  height: 40px;
  border-radius: 20px;
  border: 1.5px solid #d9d9d9;
  background: #fafafa;
  font-size: 15px;
  color: #555;
  cursor: pointer;
}
.qa-press-btn.pressing {
  background: #fff1f0;
  border-color: #ff4d4f;
  color: #ff4d4f;
}
.qa-press-btn.processing {
  color: #aaa;
  cursor: default;
}
.qa-press-btn:hover:not(:disabled):not(.pressing) {
  border-color: #aaa;
  background: #f0f0f0;
}
.qa-recording-panel {
  background: #fff;
  border: 1px solid #ffa39e;
  border-radius: 12px;
  padding: 12px 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.qa-recording-top {
  display: flex;
  align-items: center;
  gap: 8px;
}
.qa-recording-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: #ff4d4f;
  animation: mic-pulse 1s ease-in-out infinite;
  flex-shrink: 0;
}
.qa-recording-label {
  font-size: 14px;
  color: #ff4d4f;
  font-weight: 500;
  flex: 1;
}
.qa-recording-timer {
  font-size: 14px;
  color: #888;
  font-variant-numeric: tabular-nums;
}
.qa-recording-tip {
  font-size: 12px;
  color: #888;
}
.qa-recording-wave {
  display: flex;
  align-items: center;
  gap: 3px;
  height: 32px;
}
.qa-wave-bar {
  width: 3px;
  border-radius: 2px;
  background: #ff7875;
  display: inline-block;
}

@media (max-width: 768px) {
  .qa-header {
    position: fixed;
    top: 0;
    left: 0;
    right: 0;
    z-index: 101;
    padding-top: env(safe-area-inset-top, 0px);
  }
  .qa-header-inner {
    padding: 10px 16px;
    min-height: 48px;
    box-sizing: border-box;
  }
  .qa-logo-text {
    font-size: 19px;
    line-height: 1.25;
  }
  .qa-new-chat-text { display: none; }
  .qa-new-chat-btn { white-space: nowrap; padding: 2px 10px; }
  .qa-daily-usage { font-size: 12px; white-space: nowrap; }
  .qa-footer {
    position: fixed;
    bottom: 0;
    left: 0;
    right: 0;
    z-index: 100;
    padding: 12px 16px;
    padding-bottom: calc(12px + env(safe-area-inset-bottom, 0px));
  }
  .qa-main {
    box-sizing: border-box;
    padding-left: 16px;
    padding-right: 16px;
    padding-top: calc(12px + env(safe-area-inset-top, 0px) + 56px);
    padding-bottom: calc(max(140px, 32vh) + env(safe-area-inset-bottom, 0px));
    scroll-padding-top: calc(8px + env(safe-area-inset-top, 0px) + 56px);
    scroll-padding-bottom: calc(max(140px, 32vh) + env(safe-area-inset-bottom, 0px));
  }
  .qa-input-wrap { padding: 6px 8px; gap: 6px; }
  .qa-submit-btn { min-width: 52px; padding: 0 12px; height: 38px; }
  .qa-compare-btn { margin-left: 0; padding: 0 8px; }
  .qa-textarea { font-size: 15px !important; }
  .qa-welcome { margin-top: 24px; }
  .qa-bubble-user { max-width: 92%; }
  .qa-bubble-assistant { max-width: 100%; }
  .qa-lang-toggle-btn { padding: 6px 12px; }
}
</style>
