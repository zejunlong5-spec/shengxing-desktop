const INTENT_LABELS = Object.freeze({
  add: '新增日程',
  query: '查询日程',
  update: '修改日程',
  delete: '删除日程',
  weather: '天气查询',
  train: '火车票查询',
  trip: '行程规划',
  poi: '地点搜索',
  navigate: '路线导航',
  flight: '航班查询',
  remember: '记住信息',
  recall: '回忆信息',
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

/**
 * 规范化统计接口数据。只补字段，不虚构趋势日期或业务数值。
 * 兼容直接传入后端 data，或误传完整 { status, data } 信封。
 */
export function normalizeOverview(raw) {
  let source = asObject(raw)
  if (raw && raw.status !== undefined && raw.data && typeof raw.data === 'object') {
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
      avg_confidence: nonNegative(voice.avg_confidence),
      llm_count: countValue(voice.llm_count),
      rule_count: countValue(voice.rule_count),
      by_intent: byIntent.map((entry) => {
        const item = asObject(entry)
        return {
          intent: textValue(item.intent).trim() || 'unknown',
          count: countValue(item.count),
        }
      }),
      daily: daily.map((entry) => {
        const item = asObject(entry)
        return {
          date: textValue(item.date),
          count: countValue(item.count),
        }
      }),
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

/** 平均耗时：小于 1 秒显示 ms，小于 1 分钟显示秒，其后显示分/秒或小时/分。 */
export function formatDuration(ms) {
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

/** 运行时长：按秒数转换为天/小时/分/秒，零值和异常值均安全。 */
export function formatUptime(sec) {
  let remaining = countValue(sec)
  if (remaining < 60) return `${remaining} 秒`

  const days = Math.floor(remaining / 86400)
  remaining %= 86400
  const hours = Math.floor(remaining / 3600)
  remaining %= 3600
  const minutes = Math.floor(remaining / 60)
  const seconds = remaining % 60

  if (days > 0) return `${days} 天 ${hours} 小时`
  if (hours > 0) return `${hours} 小时 ${minutes} 分`
  return `${minutes} 分 ${seconds} 秒`
}

/** 已知意图显示中文；未知非空 key 原样显示，空 key 归为“未知意图”。 */
export function intentLabel(key) {
  const raw = textValue(key).trim()
  if (!raw) return INTENT_LABELS.unknown
  return INTENT_LABELS[raw.toLowerCase()] || raw
}

/**
 * 意图条形数据。percent 为占全部意图总量的比例，width 为相对最大值的柱宽。
 * 排序和截取均不修改入参。
 */
export function buildIntentBars(byIntent, limit = 8) {
  const rows = Array.isArray(byIntent) ? byIntent : []
  const parsedLimit = finiteNumber(limit, 8)
  const safeLimit = Math.max(0, Math.floor(parsedLimit))
  if (safeLimit === 0) return []

  const normalized = rows.map((entry, index) => {
    const item = asObject(entry)
    return {
      intent: textValue(item.intent).trim() || 'unknown',
      count: countValue(item.count),
      index,
    }
  })
  const total = normalized.reduce((sum, item) => sum + item.count, 0)
  const max = normalized.reduce((largest, item) => Math.max(largest, item.count), 0)

  return normalized
    .sort((a, b) => b.count - a.count || a.index - b.index)
    .slice(0, safeLimit)
    .map(({ index, ...item }) => ({
      ...item,
      label: intentLabel(item.intent),
      percent: total > 0 ? Math.round((item.count / total) * 1000) / 10 : 0,
      width: max > 0 ? clamp(Math.round((item.count / max) * 1000) / 10, 0, 100) : 0,
    }))
}

/** 趋势最大值、总量及柱高；全为 0 时 max=0、height=0，不会产生 NaN/Infinity。 */
export function buildTrend(daily) {
  const source = Array.isArray(daily) ? daily : []
  const items = source.map((entry) => {
    const item = asObject(entry)
    return {
      date: textValue(item.date),
      count: countValue(item.count),
      height: 0,
    }
  })
  const max = items.reduce((largest, item) => Math.max(largest, item.count), 0)
  const total = items.reduce((sum, item) => sum + item.count, 0)

  for (const item of items) {
    item.height = max > 0
      ? clamp(Math.round((item.count / max) * 1000) / 10, 0, 100)
      : 0
  }

  return { max, total, items }
}

/** 后端字段 db_size_kb 的入参单位为 KB，自动转换为 KB/MB/GB/TB。 */
export function formatBytes(kb) {
  let value = nonNegative(kb)
  const units = ['KB', 'MB', 'GB', 'TB']
  let unitIndex = 0

  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024
    unitIndex += 1
  }
  return `${trimFixed(value, 1)} ${units[unitIndex]}`
}

export function formatPercent(value) {
  return `${trimFixed(clamp(nonNegative(value), 0, 100), 1)}%`
}
