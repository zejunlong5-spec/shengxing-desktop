import { test } from 'vitest'
import assert from 'node:assert/strict'

// I-13：必须覆盖组件实际 import 的 statsFormat.js，而非已分叉的 statsDashboard.js。
import {
  normalizeOverview,
  formatLatency,
  formatUptime,
  intentLabel,
  buildIntentBars,
  buildTrend,
  formatDatabaseSize,
  formatPercent,
  formatConfidence,
  asrBackendLabel,
  buildMethodSplit,
} from './statsFormat.js'

const fullRaw = {
  generated_at: '2026-12-10 10:00:00',
  events: { total: 120, today: 4, this_week: 18, this_month: 42 },
  voice: {
    total: 300,
    success: 270,
    success_rate: 90,
    avg_latency_ms: 1234,
    avg_confidence: 0.91,
    llm_count: 160,
    rule_count: 110,
    by_intent: [{ intent: 'add', count: 20 }],
    daily: [{ date: '12-04', count: 3 }],
  },
  system: {
    stations: 5000,
    db_size_kb: 2048,
    uptime_seconds: 3661,
    llm_configured: true,
    asr_backend: 'vosk',
    asr_configured: true,
  },
}

test('normalizeOverview 保留完整数据和数组结构', () => {
  const result = normalizeOverview(fullRaw)
  assert.equal(result.generated_at, fullRaw.generated_at)
  assert.deepEqual(result.events, fullRaw.events)
  assert.equal(result.voice.success_rate, 90)
  assert.equal(result.voice.avg_confidence, 0.91)
  assert.deepEqual(result.voice.by_intent, fullRaw.voice.by_intent)
  assert.deepEqual(result.voice.daily, fullRaw.voice.daily)
  assert.equal(result.system.stations, 5000)
  assert.equal(result.system.asr_backend, 'vosk')
})

test('normalizeOverview 支持拦截器返回的完整信封', () => {
  const result = normalizeOverview({ status: 'success', data: fullRaw })
  assert.equal(result.events.total, 120)
  assert.equal(result.voice.total, 300)
})

test('normalizeOverview 对 null、数组和缺字段补全安全默认值', () => {
  for (const raw of [null, undefined, [], 'bad', 42]) {
    const result = normalizeOverview(raw)
    assert.equal(result.events.total, 0)
    assert.equal(result.voice.total, 0)
    assert.deepEqual(result.voice.by_intent, [])
    assert.deepEqual(result.voice.daily, [])
    assert.equal(result.system.llm_configured, false)
    assert.equal(result.system.asr_backend, '')
  }
  const result = normalizeOverview({ events: null, voice: { daily: null }, system: [] })
  assert.equal(result.events.today, 0)
  assert.deepEqual(result.voice.daily, [])
  assert.equal(result.system.db_size_kb, 0)
})

test('normalizeOverview 处理 NaN、Infinity、负数和异常字符串', () => {
  const result = normalizeOverview({
    events: { total: '12', today: 'abc', this_week: -5, this_month: Infinity },
    voice: { success_rate: 180, avg_latency_ms: -10, avg_confidence: NaN, total: '8.6' },
    system: { stations: '', db_size_kb: -1, uptime_seconds: '90' },
  })
  assert.equal(result.events.total, 12)
  assert.equal(result.events.today, 0)
  assert.equal(result.events.this_week, 0)
  assert.equal(result.events.this_month, 0)
  assert.equal(result.voice.success_rate, 100)
  assert.equal(result.voice.avg_latency_ms, 0)
  assert.equal(result.voice.avg_confidence, 0)
  assert.equal(result.voice.total, 9)
  assert.equal(result.system.stations, 0)
  assert.equal(result.system.db_size_kb, 0)
  assert.equal(result.system.uptime_seconds, 90)
})

test('normalizeOverview 不编造缺失趋势日期，也不改变已有天数', () => {
  const result = normalizeOverview({
    voice: {
      daily: [null, { date: '12-09', count: '2' }, { count: 4 }],
    },
  })
  assert.equal(result.voice.daily.length, 3)
  assert.deepEqual(result.voice.daily[0], { date: '', count: 0 })
  assert.deepEqual(result.voice.daily[1], { date: '12-09', count: 2 })
  assert.equal(result.voice.daily[2].date, '')
  assert.equal(result.voice.daily[2].count, 4)
})

test('formatDuration 覆盖毫秒、秒、分钟和小时', () => {
  assert.equal(formatLatency(0), '0 ms')
  assert.equal(formatLatency(850), '850 ms')
  assert.equal(formatLatency(1234), '1.23 s')
  assert.equal(formatLatency(12500), '12.5 s')
  assert.equal(formatLatency(65000), '1 分 5 秒')
  assert.equal(formatLatency(3661000), '1 小时 1 分')
  assert.equal(formatLatency(null), '0 ms')
})

test('formatUptime 覆盖秒、分、小时、天及异常值', () => {
  assert.equal(formatUptime(0), '0 秒')
  assert.equal(formatUptime(45), '45 秒')
  assert.equal(formatUptime(65), '1 分 5 秒')
  assert.equal(formatUptime(3661), '1 小时 1 分')
  assert.equal(formatUptime(90061), '1 天 1 小时')
  assert.equal(formatUptime(-1), '0 秒')
  assert.equal(formatUptime('bad'), '0 秒')
})

test('intentLabel 映射已知意图并保留未知原值', () => {
  const expected = {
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
  }
  for (const [key, label] of Object.entries(expected)) {
    assert.equal(intentLabel(key), label)
    assert.equal(intentLabel(key.toUpperCase()), label)
  }
  assert.equal(intentLabel('custom_intent'), 'custom_intent')
  assert.equal(intentLabel(''), '未知意图')
  assert.equal(intentLabel(null), '未知意图')
})

test('buildIntentBars 降序排序、限制数量并计算占比', () => {
  const input = [
    { intent: 'query', count: 10 },
    { intent: 'add', count: 30 },
    { intent: 'delete', count: 20 },
  ]
  const bars = buildIntentBars(input, 2)
  assert.equal(bars.length, 2)
  assert.deepEqual(bars.map((item) => item.intent), ['add', 'delete'])
  assert.equal(bars[0].label, '新增日程')
  assert.equal(bars[0].width, 100)
  assert.equal(bars[1].width, 66.7)
  assert.equal(bars[0].percent, 50)
  assert.equal(bars[1].percent, 33.3)
  assert.equal(input[0].intent, 'query')
  assert.equal(buildIntentBars(input, 0).length, 0)
  assert.equal(buildIntentBars(null).length, 0)
})

test('buildTrend 返回总量、最大值及安全高度', () => {
  const trend = buildTrend([
    { date: '12-04', count: 0 },
    { date: '12-05', count: 5 },
    { date: '12-06', count: 10 },
  ])
  assert.equal(trend.max, 10)
  assert.equal(trend.total, 15)
  assert.deepEqual(trend.items.map((item) => item.height), [0, 50, 100])
  assert.equal(trend.items[2].date, '12-06')
})

test('buildTrend 全零、空数组和异常字段不会产生 NaN', () => {
  for (const daily of [[], [{ count: 0 }, { count: -2 }], null]) {
    const trend = buildTrend(daily)
    assert.equal(trend.max, 0)
    assert.equal(trend.total, 0)
    for (const item of trend.items) {
      assert.equal(item.height, 0)
      assert.equal(Number.isFinite(item.height), true)
    }
  }
})

test('formatBytes 按 KB/MB/GB/TB 自动换算', () => {
  assert.equal(formatDatabaseSize(0), '0 KB')
  assert.equal(formatDatabaseSize(512), '512 KB')
  assert.equal(formatDatabaseSize(1024), '1 MB')
  assert.equal(formatDatabaseSize(1536), '1.5 MB')
  assert.equal(formatDatabaseSize(1048576), '1 GB')
  assert.equal(formatDatabaseSize(1073741824), '1 TB')
  assert.equal(formatDatabaseSize(null), '0 KB')
})

test('formatPercent 限定在 0 到 100', () => {
  assert.equal(formatPercent(0), '0%')
  assert.equal(formatPercent(90.25), '90.3%')
  assert.equal(formatPercent(120), '100%')
  assert.equal(formatPercent(-1), '0%')
})

// ── 以下函数为真实模块 statsFormat 所特有，确保测试锁定组件实际依赖的实现 ──

test('normalizeOverview 把 avg_confidence 限制在 0–1（真实模块行为）', () => {
  const result = normalizeOverview({ voice: { avg_confidence: 2 } })
  assert.equal(result.voice.avg_confidence, 1)
  const result2 = normalizeOverview({ voice: { avg_confidence: 0.91 } })
  assert.equal(result2.voice.avg_confidence, 0.91)
})

test('formatConfidence 把 0–1 置信度渲染为百分比', () => {
  assert.equal(formatConfidence(0), '0%')
  assert.equal(formatConfidence(0.912), '91.2%')
  assert.equal(formatConfidence(2), '100%')
  assert.equal(formatConfidence(-1), '0%')
})

test('asrBackendLabel 映射已知后端，未知原值，空值归未上报', () => {
  assert.equal(asrBackendLabel('vosk'), 'Vosk 离线识别')
  assert.equal(asrBackendLabel('faster_whisper'), 'Faster-Whisper')
  assert.equal(asrBackendLabel('custom'), 'custom')
  assert.equal(asrBackendLabel(''), '未上报')
})

test('buildMethodSplit 只以 LLM+规则为分母，零值安全', () => {
  const split = buildMethodSplit(160, 40)
  assert.equal(split.total, 200)
  assert.equal(split.llmPercent, 80)
  assert.equal(split.rulePercent, 20)
  const zero = buildMethodSplit(0, 0)
  assert.equal(zero.total, 0)
  assert.equal(zero.llmPercent, 0)
  assert.equal(zero.rulePercent, 0)
})
