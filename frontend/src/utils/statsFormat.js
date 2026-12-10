const INTENT_LABELS = Object.freeze({
  add: '新增日程',
  create: '新增日程',
  create_event: '新增日程',
  query: '查询日程',
  list: '查询日程',
  search: '查询日程',
  queryschedule: '查询日程',
  update: '修改日程',
  modify: '修改日程',
  update_event: '修改日程',
  delete: '删除日程',
  remove: '删除日程',
  delete_event: '删除日程',
  weather: '天气查询',
  queryweather: '天气查询',
  train: '火车票查询',
  query_train: '火车票查询',
  trip: '行程规划',
  travel: '行程规划',
  flight: '航班查询',
  query_flight: '航班查询',
  poi: '地点搜索',
  nearby: '地点搜索',
  navigate: '路线导航',
  navigation: '路线导航',
  remember: '记住信息',
  recall: '回忆信息',
  computer_control: '电脑控制',
  control: '电脑控制',
  chat: '智能对话',
  agent: '智能对话',
  unknown: '未知意图',
})

function asObject(value) {
  return value && typeof value === 'object' && !Array.isArray(value) ? value : {}
}

function finiteNumber(value, fallback = 0) {
  if (typeof value === 'string' && value.trim() === '') return fallback
  const number = Number(value)
  return Number.isFinite(number) ? number : fallback
}

function nonNegative(value) {
  return Math.max(0, finiteNumber(value))
}

function countValue(value) {
  return Math.round(nonNegative(value))
}

function textValue(value) {
  if (value === null || value === undefined) return ''
  return typeof value === 'string' ? value : String(value)
}

function booleanValue(value) {
  if (typeof value === 'string') {
    const normalized = value.trim().toLowerCase()
    if (['false', '0', 'no', 'off', ''].includes(normalized)) return false
    if (['true', '1', 'yes', 'on'].includes(normalized)) return true
  }
  return value === true || value === 1
}

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value))
}

function trimFixed(value, digits = 1) {
  return String(Number(value.toFixed(digits)))
}

function normalizeIntent(entry) {
  const item = asObject(entry)
  return {
    intent: textValue(item.intent).trim() || 'unknown',
    count: countValue(item.count),
  }
}

function normalizeDaily(entry) {
  const item = asObject(entry)
  return {
    date: textValue(item.date).trim(),
    count: countValue(item.count),
  }
}

/**
 * 规范化 /api/stats/overview 的 data。
 * 仅补齐缺失字段和清洗异常值；daily 有多少真实记录就保留多少，不虚构日期。
 * 同时兼容误传完整响应信封 { status, data }。
 */
export function normalizeOverview(raw) {
  let source = asObject(raw)
  if (raw && typeof raw === 'object' && raw.data && typeof raw.data === 'object' && !Array.isArray(raw.data)) {
    source = asObject(raw.data)
  }

  const events = asObject(source.events)
  const voice = asObject(source.voice)
  const system = asObject(source.system)
  const byIntent = Array.isArray(voice.by_intent) ? voice.by_intent : []
  const daily = Array.isArray(voice.daily) ? voice.daily : []

  return {
    generated_at: textValue(source.generated_at),
    events: {
      total: countValue(events.total),
      today: countValue(events.today),
      this_week: countValue(events.this_week),
      this_month: countValue(events.this_month),
    },
    voice: {
      total: countValue(voice.total),
      success: countValue(voice.success),
      success_rate: clamp(nonNegative(voice.success_rate), 0, 100),
      avg_latency_ms: countValue(voice.avg_latency_ms),
      avg_confidence: clamp(nonNegative(voice.avg_confidence), 0, 1),
      llm_count: countValue(voice.llm_count),
      rule_count: countValue(voice.rule_count),
      by_intent: byIntent.map(normalizeIntent),
      daily: daily.map(normalizeDaily),
    },
    system: {
      stations: countValue(system.stations),
      db_size_kb: nonNegative(system.db_size_kb),
      uptime_seconds: countValue(system.uptime_seconds),
      llm_configured: booleanValue(system.llm_configured),
      asr_backend: textValue(system.asr_backend).trim(),
      asr_configured: booleanValue(system.asr_configured),
    },
  }
}

export function formatInteger(value) {
  return countValue(value).toLocaleString('zh-CN')
}

/** 成功率、占比统一显示；去掉无意义的 .0，并限制在 0–100%。 */
export function formatPercent(value) {
  return `${trimFixed(clamp(nonNegative(value), 0, 100), 1)}%`
}

/** 平均耗时：毫秒、秒、分秒、时分，适配大屏和窄栏。 */
export function formatLatency(ms) {
  const value = countValue(ms)
  if (value < 1000) return `${value} ms`
  if (value < 60000) {
    const digits = value < 10000 ? 2 : 1
    return `${trimFixed(value / 1000, digits)} s`
  }

  const totalSeconds = Math.round(value / 1000)
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  if (minutes < 60) return `${minutes} 分 ${seconds} 秒`

  const hours = Math.floor(minutes / 60)
  return `${hours} 小时 ${minutes % 60} 分`
}

/** 系统已运行时长；不足一分钟显示秒，超过一天只保留天和小时。 */
export function formatUptime(seconds) {
  let remaining = countValue(seconds)
  if (remaining < 60) return `${remaining} 秒`

  const days = Math.floor(remaining / 86400)
  remaining %= 86400
  const hours = Math.floor(remaining / 3600)
  remaining %= 3600
  const minutes = Math.floor(remaining / 60)
  const secs = remaining % 60

  if (days > 0) return `${days} 天 ${hours} 小时`
  if (hours > 0) return `${hours} 小时 ${minutes} 分`
  return `${minutes} 分 ${secs} 秒`
}

/** 平均置信度：后端为 0–1；异常值经 normalizeOverview 后已被限制。 */
export function formatConfidence(value) {
  return formatPercent(clamp(nonNegative(value), 0, 1) * 100)
}

export function formatDatabaseSize(kb) {
  let value = nonNegative(kb)
  const units = ['KB', 'MB', 'GB', 'TB']
  let unitIndex = 0
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024
    unitIndex += 1
  }
  return `${trimFixed(value, 1)} ${units[unitIndex]}`
}

export function intentLabel(key) {
  const raw = textValue(key).trim()
  if (!raw) return INTENT_LABELS.unknown
  const lookup = raw.toLowerCase().replace(/[\s-]+/g, '_')
  return INTENT_LABELS[lookup] || INTENT_LABELS[lookup.replace(/_/g, '')] || raw
}

export function asrBackendLabel(key) {
  const raw = textValue(key).trim()
  if (!raw) return '未上报'
  const labels = {
    vosk: 'Vosk 离线识别',
    whisper: 'Whisper 语音识别',
    'faster-whisper': 'Faster-Whisper',
    faster_whisper: 'Faster-Whisper',
    aliyun: '阿里云语音识别',
  }
  return labels[raw.toLowerCase()] || raw
}

/** 趋势柱高以区间最大值为基准；全零时高度为 0，不产生 NaN/Infinity。 */
export function buildTrend(daily) {
  const items = (Array.isArray(daily) ? daily : []).map((entry) => {
    const item = normalizeDaily(entry)
    return { ...item, height: 0 }
  })
  const max = items.reduce((largest, item) => Math.max(largest, item.count), 0)
  const total = items.reduce((sum, item) => sum + item.count, 0)

  for (const item of items) {
    item.height = max > 0 ? Math.round((item.count / max) * 1000) / 10 : 0
  }
  return { items, max, total }
}

/** 意图分布：按次数降序稳定排序，percent 占全部意图，width 用于相对最大项的柱长。 */
export function buildIntentBars(byIntent, limit = 7) {
  const parsedLimit = finiteNumber(limit, 7)
  const safeLimit = Math.max(0, Math.floor(parsedLimit))
  if (safeLimit === 0) return []

  const rows = (Array.isArray(byIntent) ? byIntent : []).map((entry, index) => ({
    ...normalizeIntent(entry),
    index,
  }))
  const total = rows.reduce((sum, item) => sum + item.count, 0)
  const max = rows.reduce((largest, item) => Math.max(largest, item.count), 0)

  return rows
    .sort((a, b) => b.count - a.count || a.index - b.index)
    .slice(0, safeLimit)
    .map(({ index, ...item }) => ({
      ...item,
      label: intentLabel(item.intent),
      percent: total > 0 ? Math.round((item.count / total) * 1000) / 10 : 0,
      width: max > 0 ? Math.round((item.count / max) * 1000) / 10 : 0,
    }))
}

/** LLM / 规则路径占比只以这两类已标记成功请求为分母，避免把未知方法算入。 */
export function buildMethodSplit(llmCount, ruleCount) {
  const llm = countValue(llmCount)
  const rule = countValue(ruleCount)
  const total = llm + rule
  return {
    llm,
    rule,
    total,
    llmPercent: total > 0 ? (llm / total) * 100 : 0,
    rulePercent: total > 0 ? (rule / total) * 100 : 0,
  }
}
