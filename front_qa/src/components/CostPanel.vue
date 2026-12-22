<template>
  <div>
    <div class="cost-bar">
      <a-select v-model:value="month" :options="monthOptions" class="cost-month" @change="load" />
      <a-button :loading="loading" @click="load">刷新</a-button>
      <a-button :loading="exporting" :disabled="!data" @click="exportCsv">导出 CSV</a-button>
    </div>
    <div class="cost-note">按 UTC 统计，与 Claude 报表一致；每月从柬埔寨时间 1 号 07:00 开始</div>
    <div class="cost-note">按用量和公开单价计算，可能与账单略有差别</div>
    <div v-if="error" class="cost-error">{{ error }}</div>

    <template v-if="data">
      <div class="cost-title">当月总额</div>
      <div class="cost-table-wrap">
        <table class="cost-table">
          <thead>
            <tr><th>时段</th><th class="num">提问次数</th><th class="num">费用（美元）</th></tr>
          </thead>
          <tbody>
            <tr>
              <td>上线后</td>
              <td class="num">{{ data.questions }}</td>
              <td class="num cost-strong">{{ usd(data.total_usd) }}</td>
            </tr>
            <tr v-if="data.history">
              <td>上线前（不完整）</td>
              <td class="num">{{ data.history.count }}</td>
              <td class="num cost-strong">{{ usd(data.history.cost_usd) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="cost-note">开始统计时间：{{ startAt }}</div>
      <div v-if="data.no_price_calls" class="cost-warn">
        有 {{ data.no_price_calls }} 次调用没有单价，未计入金额（{{ data.no_price_models.join('、') }}）
      </div>
      <div v-if="data.estimated_calls" class="cost-note">有 {{ data.estimated_calls }} 次调用的用量是估算的</div>
      <div v-if="data.no_usage_calls" class="cost-note">
        有 {{ data.no_usage_calls }} 次调用失败、取消或没有返回用量，未计入金额
      </div>

      <div class="cost-title">按用户<span class="cost-sub">（上线后）</span></div>
      <div class="cost-table-wrap">
        <table class="cost-table cost-table--users">
          <thead>
            <tr>
              <th>用户名</th>
              <th v-for="f in features" :key="f.key" class="num">{{ f.label }}</th>
              <th class="num">合计</th>
              <th class="num">占比</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!data.users.length"><td colspan="7" class="cost-empty">这个月还没有记录</td></tr>
            <tr v-for="u in data.users" :key="u.username">
              <td>{{ u.username }}<span v-if="u.deleted" class="cost-deleted">已删除</span></td>
              <td v-for="f in features" :key="f.key" class="num">
                <template v-if="u.features[f.key].count || u.features[f.key].cost_usd">
                  <div v-if="u.features[f.key].cost_usd || !u.features[f.key].no_price">
                    {{ usd(u.features[f.key].cost_usd) }}
                  </div>
                  <div v-if="u.features[f.key].no_price" class="cost-warn">
                    {{ u.features[f.key].no_price }} 次调用无单价
                  </div>
                  <div class="cost-count">{{ u.features[f.key].count }} 次</div>
                </template>
                <span v-else class="cost-count">-</span>
              </td>
              <td class="num cost-strong">{{ usd(u.total_usd) }}</td>
              <td class="num">{{ (u.share * 100).toFixed(1) }}%</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="cost-title">按服务商<span class="cost-sub">（上线后）</span></div>
      <div class="cost-table-wrap">
        <table class="cost-table">
          <thead>
            <tr><th>服务商</th><th class="num">调用次数</th><th class="num">费用（美元）</th></tr>
          </thead>
          <tbody>
            <tr v-if="!data.providers.length"><td colspan="3" class="cost-empty">这个月还没有记录</td></tr>
            <tr v-for="p in data.providers" :key="p.provider">
              <td>{{ providerNames[p.provider] || p.provider }}</td>
              <td class="num">{{ p.calls }}</td>
              <td class="num">{{ usd(p.cost_usd) }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <template v-if="data.history">
        <div class="cost-title">上线前（不完整，未分用户）</div>
        <div class="cost-note">
          共 {{ data.history.count }} 次提问，{{ usd(data.history.cost_usd) }}。来自旧的统计，只含部分提问费用，不含朗读、语音输入和英文翻译。
        </div>
        <div v-if="data.history.users.length" class="cost-table-wrap">
          <table class="cost-table">
            <thead>
              <tr><th>能认出的用户（来自反馈）</th><th class="num">次数</th><th class="num">费用（美元）</th></tr>
            </thead>
            <tbody>
              <tr v-for="u in data.history.users" :key="u.username">
                <td>{{ u.username }}</td>
                <td class="num">{{ u.count }}</td>
                <td class="num">{{ usd(u.cost_usd) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import axios from 'axios'

const props = defineProps({ token: { type: String, default: '' } })

const features = [
  { key: 'qa', label: '提问' },
  { key: 'tts', label: '朗读' },
  { key: 'asr', label: '语音输入' },
  { key: 'translate_en', label: '英文翻译' },
]
const providerNames = {
  claude: 'Claude',
  gemini: 'Gemini',
  openai: 'OpenAI',
  minimax: 'MiniMax',
  elevenlabs: 'ElevenLabs',
  openrouter: 'OpenRouter（向量）',
  jina: 'Jina（重排）',
}

const month = ref(new Date().toISOString().slice(0, 7)) // UTC 本月
const data = ref(null)
const loading = ref(false)
const exporting = ref(false)
const error = ref('')
let loadSeq = 0

const monthOptions = computed(() =>
  (data.value?.months || [month.value]).map((m) => ({ value: m, label: `${m.slice(0, 4)} 年 ${Number(m.slice(5))} 月` })),
)
const startAt = computed(() => {
  const t = data.value?.start_at
  return t ? `${t.replace('T', ' ').replace('Z', '')} UTC` : '尚未开始'
})

function usd(v) {
  const n = Number(v) || 0
  if (n > 0 && n < 0.0001) return '<$0.0001'
  return `$${n.toFixed(n >= 1 ? 2 : 4)}`
}

function options() {
  return { params: { month: month.value }, headers: { 'X-Admin-Token': props.token.trim() } }
}

async function load() {
  const seq = ++loadSeq
  loading.value = true
  error.value = ''
  try {
    const res = await axios.get('/api/qa/usage/monthly', options())
    if (seq === loadSeq) data.value = res.data
  } catch (e) {
    if (seq !== loadSeq) return
    data.value = null
    error.value = `费用加载失败（${e.response?.status || '网络错误'}）`
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

async function exportCsv() {
  exporting.value = true
  error.value = ''
  try {
    const res = await axios.get('/api/qa/usage/monthly.csv', { ...options(), responseType: 'blob' })
    const url = URL.createObjectURL(res.data)
    const a = document.createElement('a')
    a.href = url
    a.download = `qa-usage-${month.value}.csv`
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (e) {
    error.value = `导出失败（${e.response?.status || '网络错误'}）`
  } finally {
    exporting.value = false
  }
}

onMounted(load)
</script>

<style lang="less" scoped>
.cost-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 10px;
}
.cost-month { width: 150px; }
.cost-note {
  font-size: 12px;
  line-height: 1.7;
  color: var(--color-text-secondary);
}
.cost-warn,
.cost-error {
  font-size: 13px;
  line-height: 1.7;
  color: #cf1322;
}
.cost-table .cost-warn { font-size: 12px; }
.cost-title {
  margin: 22px 0 10px;
  font-size: 14px;
  font-weight: 700;
  color: var(--color-text);
}
.cost-sub {
  font-size: 12px;
  font-weight: 400;
  color: var(--color-text-secondary);
}
.cost-table-wrap {
  overflow-x: auto;
  margin-bottom: 8px;
}
.cost-table {
  width: 100%;
  border-collapse: collapse;
  font-variant-numeric: tabular-nums;
  th,
  td {
    border: 1px solid var(--color-border);
    padding: 8px 10px;
    font-size: 12px;
    color: var(--color-text);
    text-align: left;
    white-space: nowrap;
  }
  th {
    background: #fafafa;
    font-weight: 600;
  }
  .num { text-align: right; }
}
.cost-table--users { min-width: 640px; }
.cost-strong { font-weight: 700; }
.cost-count,
.cost-table .cost-empty { color: var(--color-text-secondary); }
.cost-table .cost-empty { text-align: center; }
.cost-deleted {
  margin-left: 6px;
  font-size: 11px;
  color: var(--color-text-secondary);
}
</style>
