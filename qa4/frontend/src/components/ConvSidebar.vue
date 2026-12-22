<template>
  <aside class="cs-root" :class="{ 'is-open': open }" aria-label="对话记录">
    <div class="cs-top">
      <button type="button" class="cs-icon-btn" title="收起边栏" aria-label="收起边栏" @click="$emit('toggle')">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><line x1="9" y1="4" x2="9" y2="20"/></svg>
      </button>
      <span class="cs-brand">职事信息问答</span>
    </div>
    <button type="button" class="cs-new" :disabled="busy" @click="$emit('new')">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
      新对话
    </button>
    <div class="cs-list" role="list">
      <div v-if="loadingList" class="cs-empty">正在载入……</div>
      <div v-else-if="!items.length" class="cs-empty">还没有对话记录</div>
      <template v-for="g in groups" :key="g.key">
        <div class="cs-group">{{ g.label }}</div>
        <div
          v-for="c in g.items"
          :key="c.id"
          class="cs-item"
          :class="{ 'is-active': c.id === currentId }"
          role="listitem"
        >
          <input
            v-if="editingId === c.id"
            ref="editInput"
            v-model="editText"
            class="cs-edit"
            maxlength="80"
            aria-label="对话名称"
            @keydown.enter.prevent="commitEdit(c)"
            @keydown.esc.prevent="editingId = null"
            @blur="commitEdit(c)"
          />
          <button v-else type="button" class="cs-title" :title="c.title" :disabled="busy" @click="$emit('open', c.id)">{{ c.title || '新对话' }}</button>
          <a-dropdown v-if="editingId !== c.id" trigger="click" placement="bottomRight">
            <button type="button" class="cs-more" aria-label="更多操作" @click.stop>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><circle cx="5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="19" cy="12" r="1.8"/></svg>
            </button>
            <template #overlay>
              <a-menu>
                <a-menu-item @click="startEdit(c)">重新命名</a-menu-item>
                <a-menu-item class="cs-danger" @click="$emit('remove', c)">删除</a-menu-item>
              </a-menu>
            </template>
          </a-dropdown>
        </div>
      </template>
    </div>
  </aside>
  <div v-if="open" class="cs-mask" @click="$emit('toggle')"></div>
</template>

<script setup>
import { computed, nextTick, ref } from 'vue'
import { groupByDate } from '../utils/convApi.js'

const props = defineProps({
  open: { type: Boolean, default: true },
  items: { type: Array, default: () => [] },
  currentId: { type: String, default: '' },
  loadingList: { type: Boolean, default: false },
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['toggle', 'new', 'open', 'rename', 'remove'])

const groups = computed(() => groupByDate(props.items))
const editingId = ref(null)
const editText = ref('')
const editInput = ref(null)

function startEdit(c) {
  editingId.value = c.id
  editText.value = c.title || ''
  nextTick(() => {
    const el = Array.isArray(editInput.value) ? editInput.value[0] : editInput.value
    if (el) { el.focus(); el.select() }
  })
}
function commitEdit(c) {
  if (editingId.value !== c.id) return
  const t = editText.value.trim()
  editingId.value = null
  if (t && t !== c.title) emit('rename', c, t)
}
</script>

<style scoped>
.cs-root {
  width: 268px;
  flex-shrink: 0;
  height: 100vh;
  display: flex;
  flex-direction: column;
  background: var(--color-sidebar, #f3efe8);
  border-right: 1px solid var(--color-border);
  transition: margin-left 0.2s ease;
  margin-left: -268px;
  z-index: 30;
}
.cs-root.is-open { margin-left: 0; }
.cs-top { display: flex; align-items: center; gap: 8px; padding: 14px 14px 8px; }
.cs-brand { font-weight: 600; font-size: 15px; color: var(--color-text); letter-spacing: 0.5px; }
.cs-icon-btn, .cs-more {
  border: none; background: transparent; color: var(--color-text-secondary);
  width: 32px; height: 32px; border-radius: 8px; display: inline-flex; align-items: center; justify-content: center; cursor: pointer;
}
.cs-icon-btn:hover, .cs-more:hover { background: rgba(0, 0, 0, 0.06); color: var(--color-text); }
.cs-new {
  margin: 6px 12px 10px; display: flex; align-items: center; gap: 8px; justify-content: center;
  padding: 9px 12px; border-radius: 10px; border: 1px solid var(--color-border); background: var(--color-surface);
  color: var(--color-text); font-size: 14px; cursor: pointer; box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
}
.cs-new:hover:not(:disabled) { border-color: var(--color-primary); color: var(--color-primary); }
.cs-new:disabled { opacity: 0.55; cursor: not-allowed; }
.cs-list { flex: 1; overflow-y: auto; padding: 0 8px 16px; }
.cs-group { font-size: 12px; color: var(--color-text-secondary); padding: 14px 10px 6px; }
.cs-empty { font-size: 13px; color: var(--color-text-secondary); padding: 16px 10px; }
.cs-item { display: flex; align-items: center; border-radius: 8px; padding-right: 2px; }
.cs-item:hover { background: rgba(0, 0, 0, 0.05); }
.cs-item.is-active { background: rgba(139, 105, 20, 0.12); }
.cs-item .cs-more { opacity: 0; width: 28px; height: 28px; }
.cs-item:hover .cs-more, .cs-item.is-active .cs-more { opacity: 1; }
.cs-title {
  flex: 1; min-width: 0; text-align: left; border: none; background: transparent; cursor: pointer;
  padding: 7px 10px; font-size: 14px; color: var(--color-text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.cs-title:disabled { cursor: not-allowed; }
.cs-edit { flex: 1; min-width: 0; margin: 3px 4px; padding: 4px 8px; font-size: 14px; border: 1px solid var(--color-primary); border-radius: 6px; outline: none; }
.cs-danger { color: #c0392b; }
.cs-mask { display: none; }
@media (max-width: 768px) {
  .cs-root { position: fixed; left: 0; top: 0; bottom: 0; z-index: 210; box-shadow: 4px 0 20px rgba(0, 0, 0, 0.12); }
  .cs-mask { display: block; position: fixed; inset: 0; background: rgba(0, 0, 0, 0.25); z-index: 200; }
}
</style>
