// 对话记录接口（服务器端，按用户分开）
import { getToken, extractApiError } from './qa4Api.js'

async function call(method, url, body) {
  const r = await fetch(url, {
    method,
    headers: {
      Authorization: `Bearer ${getToken()}`,
      ...(body ? { 'Content-Type': 'application/json' } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  })
  const data = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(extractApiError(data, '对话记录请求失败'))
  return data
}

export const listConversations = (q = '') =>
  call('GET', q ? `/api/conv?q=${encodeURIComponent(q)}` : '/api/conv').then((d) => d.items || [])
export const createConversation = (title = '') => call('POST', '/api/conv', { title })
export const getConversation = (id) => call('GET', `/api/conv/${encodeURIComponent(id)}`)
export const appendMessages = (id, items) => call('POST', `/api/conv/${encodeURIComponent(id)}/messages`, { items })
export const renameConversation = (id, title) => call('PATCH', `/api/conv/${encodeURIComponent(id)}`, { title })
export const deleteConversation = (id) => call('DELETE', `/api/conv/${encodeURIComponent(id)}`)

/** 按「今天、昨天、过去 7 天、过去 30 天、更早」分组 */
export function groupByDate(items) {
  const now = new Date()
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() / 1000
  const day = 86400
  const groups = [
    { key: 'today', label: '今天', items: [] },
    { key: 'yesterday', label: '昨天', items: [] },
    { key: 'week', label: '过去 7 天', items: [] },
    { key: 'month', label: '过去 30 天', items: [] },
    { key: 'older', label: '更早', items: [] },
  ]
  for (const c of items || []) {
    const t = Number(c.updated_at) || 0
    const g = t >= start ? 0 : t >= start - day ? 1 : t >= start - 7 * day ? 2 : t >= start - 30 * day ? 3 : 4
    groups[g].items.push(c)
  }
  return groups.filter((g) => g.items.length)
}

/** 一条前端消息 → 可存的 JSON（去掉临时状态）。 */
const SKIP_KEYS = new Set(['loading', 'translating', 'feedbackSubmitting', 'copied', 'bibleGenerating', 'hymnGenerating', 'stepHint', 'outline'])
export function snapshotMessage(m) {
  const out = {}
  for (const [k, v] of Object.entries(m || {})) {
    if (SKIP_KEYS.has(k) || k.startsWith('_') || typeof v === 'function') continue
    out[k] = v
  }
  try {
    return JSON.parse(JSON.stringify(out))
  } catch (_) {
    return { plain: m?.plain || '', html: m?.html || '' }
  }
}
