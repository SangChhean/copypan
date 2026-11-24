<template>
  <div class="collection-message">
    <div v-if="tipText" class="collection-tip">{{ tipText }}</div>
    <template v-else>
      <div v-if="topicMarks" class="collection-header">
        汇集{{ topicMarks }}· 共 {{ total }} 篇
      </div>
      <div
        v-for="g in groups"
        :key="g.group"
        class="collection-group"
      >
        <button
          type="button"
          class="collection-group-title"
          :aria-expanded="isGroupOpen(g.group) ? 'true' : 'false'"
          @click="toggleGroup(g.group)"
        >
          <span class="caret">{{ isGroupOpen(g.group) ? '▾' : '▸' }}</span>
          <span>{{ g.label }}（{{ g.count }}）</span>
        </button>
        <!-- 阶段展开后一次列出全部书节点；书默认折叠，篇目展开前不渲染 -->
        <ul v-if="isGroupOpen(g.group)" class="collection-books">
          <li
            v-for="book in booksOf(g)"
            :key="book.key"
            class="collection-book"
          >
            <button
              type="button"
              class="collection-book-title"
              :aria-expanded="isBookOpen(g.group, book.key) ? 'true' : 'false'"
              @click="toggleBook(g.group, book.key)"
            >
              <span class="caret">{{ isBookOpen(g.group, book.key) ? '▾' : '▸' }}</span>
              <span>{{ bookLabel(book) }}</span>
            </button>
            <ul v-if="isBookOpen(g.group, book.key)" class="collection-msgs">
              <li
                v-for="(it, idx) in book.items"
                :key="it.id || idx"
                class="collection-item"
              >
                <button type="button" class="collection-item-btn" @click="$emit('open', it)">
                  {{ msgLabel(it) }}
                </button>
              </li>
            </ul>
          </li>
        </ul>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed, reactive } from 'vue'
import {
  collectionBookLabel,
  collectionTopicMarks,
  groupItemsByBook,
  messageCatalogLabel,
} from '../utils/collectionUi.js'

const props = defineProps({
  data: { type: Object, default: null },
})

defineEmits(['open'])

const openGroups = reactive({})
/** groupId -> bookKey -> open */
const openBooks = reactive({})
/** groupId -> cached book list */
const booksCache = reactive({})

const tipText = computed(() => {
  const d = props.data
  if (!d) return ''
  const tip = String(d.tip || '').trim()
  if (!tip) return ''
  if (d.need_topic || Number(d.total) === 0) return tip
  return ''
})

const topicMarks = computed(() => collectionTopicMarks(props.data))
const total = computed(() => Number(props.data?.total) || 0)
const groups = computed(() => {
  const gs = props.data?.groups
  return Array.isArray(gs) ? gs.filter((g) => g && Number(g.count) > 0) : []
})

function booksOf(g) {
  const gid = g.group
  if (!booksCache[gid]) {
    booksCache[gid] = groupItemsByBook(g.items)
  }
  return booksCache[gid]
}

function isGroupOpen(group) {
  return !!openGroups[group]
}

function toggleGroup(group) {
  openGroups[group] = !openGroups[group]
}

function isBookOpen(group, bookKey) {
  const set = openBooks[group]
  return !!(set && set[bookKey])
}

function toggleBook(group, bookKey) {
  if (!openBooks[group]) openBooks[group] = {}
  openBooks[group][bookKey] = !openBooks[group][bookKey]
}

function bookLabel(book) {
  return collectionBookLabel(book)
}

function msgLabel(it) {
  return messageCatalogLabel(it)
}
</script>

<style scoped>
.collection-message {
  font-size: 15px;
  line-height: 1.55;
  color: #1f1f1f;
}
.collection-tip {
  padding: 10px 12px;
  background: #f7f7f5;
  border-left: 3px solid #c4c0b8;
  color: #444;
}
.collection-header {
  margin-bottom: 10px;
  font-weight: 600;
  color: #333;
}
.collection-group {
  margin-bottom: 6px;
  border-bottom: 1px solid #eee;
}
.collection-group-title,
.collection-book-title {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 8px 2px;
  border: 0;
  background: transparent;
  text-align: left;
  cursor: pointer;
  font-size: 15px;
  font-weight: 600;
  color: #222;
}
.collection-book-title {
  font-size: 14px;
  font-weight: 500;
  padding: 5px 2px;
}
.collection-group-title:hover,
.collection-book-title:hover {
  color: #0b57d0;
}
.caret {
  width: 1em;
  color: #888;
  font-weight: 400;
  flex-shrink: 0;
}
.collection-books {
  list-style: none;
  margin: 0 0 8px;
  padding: 0 0 0 0.6em;
}
.collection-book {
  margin: 0;
  padding: 0;
}
.collection-msgs {
  list-style: none;
  margin: 0 0 6px;
  padding: 0 0 0 1.2em;
}
.collection-item {
  margin: 0;
  padding: 0;
}
.collection-item-btn {
  display: block;
  width: 100%;
  padding: 4px 4px;
  border: 0;
  background: transparent;
  text-align: left;
  cursor: pointer;
  color: #1a1a1a;
  font-size: 13px;
  line-height: 1.45;
}
.collection-item-btn:hover {
  color: #0b57d0;
  text-decoration: underline;
}
</style>
