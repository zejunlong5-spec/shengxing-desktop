#!/usr/bin/env node
// 实时数据大屏：真实格式化模块的离线回归。
// 运行：node --test stats-format.test.mjs
// 可选：node stats-format.test.mjs --frontend D:\timeplay\TimePlay\frontend

import test from 'node:test'
import assert from 'node:assert/strict'
import path from 'node:path'
import { pathToFileURL } from 'node:url'

function arg(name, fallback) {
  const index = process.argv.indexOf(name)
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback
}

const frontend = path.resolve(arg('--frontend', 'D:\\timeplay\\TimePlay\\frontend'))
const modulePath = path.join(frontend, 'src', 'utils', 'statsFormat.js')
const stats = await import(pathToFileURL(modulePath).href)
const {
  normalizeOverview,
  formatInteger,
  formatPercent,
  formatLatency,
  formatUptime,
  formatConfidence,
  formatDatabaseSize,
  intentLabel,
  asrBackendLabel,
  buildTrend,
  buildIntentBars,
  buildMethodSplit,
} = stats

const fullRaw = Object.freeze({
  generated_at: '2026-12-10 10:00:00',
  events: Object.freeze({ total: 120, today: 4, this_week: 18, this_month: 42 }),
  voice: Object.freeze({
    total: 300,
    success: 270,
    success_rate: 90,
    avg_latency_ms: 1234,
    avg_confidence: 0.91,
    llm_count: 160,
    rule_count: 110,
    by_intent: Object.freeze([
      Object.freeze({ intent: 'add', count: 20 }),
      Object.freeze({ intent: 'query', count: 30 }),
    ]),
    daily: Object.freeze([
      Object.freeze({ date: '12-04', count: 3 }),
      Object.freeze({ date: '12-10', count: 8 }),
    ]),
  }),
  system: Object.freeze({
    stations: 5000,
    db_size_kb: 2048,
    uptime_seconds: 3661,
    llm_configured: true,
    asr_backend: 'vosk',
    asr_configured: true,
  }),
})

test('完整 overview：逐字段映射，KPI、趋势和系统状态不丢失', () => {
  const before = structuredClone(fullRaw)
  const result = normalizeOverview(fullRaw)

  assert.equal(result.generated_at, '2026-12-10 10:00:00')
  assert.deepEqual(result.events, { total: 120, today: 4, this_week: 18, this_month: 42 })
  assert.deepEqual(result.voice, {
    total: 300,
    success: 270,
    success_rate: 90,
    avg_latency_ms: 1234,
    avg_confidence: 0.91,
    llm_count: 160,
    rule_count: 110,
    by_intent: [
      { intent: 'add', count: 20 },
      { intent: 'query', count: 30 },
    ],
    daily: [
      { date: '12-04', count: 3 },
      { date: '12-10', count: 8 },
    ],
  })
  assert.deepEqual(result.system, {
    stations: 5000,
    db_size_kb: 2048,
    uptime_seconds: 3661,
    llm_configured: true,
    asr_backend: 'vosk',
    asr_configured: true,
  })
  assert.deepEqual(fullRaw, before, 'normalizeOverview 不得修改源对象或其嵌套数组')
})

test('兼容 Axios 拦截器的完整 { status, data } 信封', () => {
  const result = normalizeOverview({ status: 'success', message: 'ok', data: fullRaw })
  assert.equal(result.events.total, 120)
  assert.equal(result.voice.total, 300)
  assert.equal(result.system.stations, 5000)
})

test('空 / null / 非对象数据：全部为安全零值，数组为空，不虚构 7 天历史', () => {
  for (const raw of [null, undefined, [], 'bad', 42, true]) {
    const result = normalizeOverview(raw)
    assert.deepEqual(result.events, { total: 0, today: 0, this_week: 0, this_month: 0 })
    assert.equal(result.voice.total, 0)
    assert.equal(result.voice.success_rate, 0)
    assert.equal(result.voice.avg_latency_ms, 0)
    assert.equal(result.voice.avg_confidence, 0)
    assert.deepEqual(result.voice.by_intent, [])
    assert.deepEqual(result.voice.daily, [])
    assert.equal(result.system.stations, 0)
    assert.equal(result.system.db_size_kb, 0)
    assert.equal(result.system.uptime_seconds, 0)
    assert.equal(result.system.llm_configured, false)
    assert.equal(result.system.asr_configured, false)
    assert.equal(result.system.asr_backend, '')
    assert.equal(result.generated_at, '')
  }

  const result = normalizeOverview({ events: null, voice: { daily: null }, system: [] })
  assert.equal(result.events.today, 0)
  assert.deepEqual(result.voice.daily, [])
  assert.equal(result.system.db_size_kb, 0)
})

test('异常字段：NaN、Infinity、负数、空字符串和异常数组项均安全降级', () => {
  const result = normalizeOverview({
    events: { total: '12', today: 'abc', this_week: -5, this_month: Infinity },
    voice: {
      total: '8.6',
      success_rate: 180,
      avg_latency_ms: -10,
      avg_confidence: 9,
      llm_count: NaN,
      rule_count: -3,
      by_intent: [null, 7, { intent: ' add ', count: '2' }, { count: 4 }],
      daily: [null, { date: '12-09', count: '2' }, { count: 4 }, 'bad'],
    },
    system: {
      stations: '',
      db_size_kb: -1,
      uptime_seconds: '90',
      llm_configured: 'false',
      asr_configured: 'true',
    },
  })

  assert.equal(result.events.total, 12)
  assert.equal(result.events.today, 0)
  assert.equal(result.events.this_week, 0)
  assert.equal(result.events.this_month, 0)
  assert.equal(result.voice.total, 9)
  assert.equal(result.voice.success_rate, 100)
  assert.equal(result.voice.avg_latency_ms, 0)
  assert.equal(result.voice.avg_confidence, 1)
  assert.equal(result.voice.llm_count, 0)
  assert.equal(result.voice.rule_count, 0)
  assert.deepEqual(result.voice.by_intent[0], { intent: 'unknown', count: 0 })
  assert.deepEqual(result.voice.by_intent[2], { intent: 'add', count: 2 })
  assert.deepEqual(result.voice.by_intent[3], { intent: 'unknown', count: 4 })
  assert.equal(result.voice.daily.length, 4)
  assert.deepEqual(result.voice.daily[0], { date: '', count: 0 })
  assert.deepEqual(result.voice.daily[1], { date: '12-09', count: 2 })
  assert.deepEqual(result.voice.daily[2], { date: '', count: 4 })
  assert.equal(result.system.stations, 0)
  assert.equal(result.system.db_size_kb, 0)
  assert.equal(result.system.uptime_seconds, 90)
  assert.equal(result.system.llm_configured, false)
  assert.equal(result.system.asr_configured, true)
})

test('formatPercent：保留必要小数、去除 .0、限制 0–100，异常输入为 0%', () => {
  assert.equal(formatPercent(0), '0%')
  assert.equal(formatPercent(90), '90%')
  assert.equal(formatPercent(90.25), '90.3%')
  assert.equal(formatPercent('88.84'), '88.8%')
  assert.equal(formatPercent(120), '100%')
  assert.equal(formatPercent(-1), '0%')
  assert.equal(formatPercent(NaN), '0%')
  assert.equal(formatPercent(null), '0%')
})

test('formatLatency：覆盖毫秒、秒、分秒、小时及异常值', () => {
  assert.equal(formatLatency(0), '0 ms')
  assert.equal(formatLatency(850), '850 ms')
  assert.equal(formatLatency(1234), '1.23 s')
  assert.equal(formatLatency(12500), '12.5 s')
  assert.equal(formatLatency(60000), '1 分 0 秒')
  assert.equal(formatLatency(65000), '1 分 5 秒')
  assert.equal(formatLatency(3661000), '1 小时 1 分')
  assert.equal(formatLatency(-5), '0 ms')
  assert.equal(formatLatency('bad'), '0 ms')
  assert.equal(formatLatency(null), '0 ms')
})

test('formatUptime：覆盖秒、分、小时、天及异常值', () => {
  assert.equal(formatUptime(0), '0 秒')
  assert.equal(formatUptime(45), '45 秒')
  assert.equal(formatUptime(65), '1 分 5 秒')
  assert.equal(formatUptime(3599), '59 分 59 秒')
  assert.equal(formatUptime(3661), '1 小时 1 分')
  assert.equal(formatUptime(90061), '1 天 1 小时')
  assert.equal(formatUptime(-1), '0 秒')
  assert.equal(formatUptime(Infinity), '0 秒')
  assert.equal(formatUptime('bad'), '0 秒')
})

test('intentLabel：已知意图中文映射，大小写/分隔符兼容，未知值原样保留', () => {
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
  assert.equal(intentLabel('QuerySchedule'), '查询日程')
  assert.equal(intentLabel('computer-control'), '电脑控制')
  assert.equal(intentLabel('custom_intent'), 'custom_intent')
  assert.equal(intentLabel(''), '未知意图')
  assert.equal(intentLabel(null), '未知意图')
})

test('其余展示格式化：整数、置信度、数据库大小、ASR 名称', () => {
  assert.equal(formatInteger(12345), '12,345')
  assert.equal(formatConfidence(0.912), '91.2%')
  assert.equal(formatConfidence(1.4), '100%')
  assert.equal(formatDatabaseSize(0), '0 KB')
  assert.equal(formatDatabaseSize(1024), '1 MB')
  assert.equal(formatDatabaseSize(1536), '1.5 MB')
  assert.equal(asrBackendLabel('vosk'), 'Vosk 离线识别')
  assert.equal(asrBackendLabel('aliyun'), '阿里云语音识别')
  assert.equal(asrBackendLabel('custom'), 'custom')
  assert.equal(asrBackendLabel(''), '未上报')
})

test('buildTrend：真实记录计算总量、最大值和柱高；全零不产生 NaN', () => {
  const source = [
    { date: '12-04', count: 0 },
    { date: '12-05', count: 5 },
    { date: '12-06', count: 10 },
  ]
  const before = structuredClone(source)
  const trend = buildTrend(source)
  assert.equal(trend.total, 15)
  assert.equal(trend.max, 10)
  assert.deepEqual(trend.items.map((item) => item.height), [0, 50, 100])
  assert.deepEqual(source, before)

  for (const daily of [[], [{ count: 0 }, { count: -2 }], null, 'bad']) {
    const empty = buildTrend(daily)
    assert.equal(empty.total, 0)
    assert.equal(empty.max, 0)
    for (const item of empty.items) {
      assert.equal(item.height, 0)
      assert.equal(Number.isFinite(item.height), true)
    }
  }
})

test('buildIntentBars：稳定降序、限制数量、计算占比且不修改原数组', () => {
  const input = Object.freeze([
    Object.freeze({ intent: 'query', count: 10 }),
    Object.freeze({ intent: 'add', count: 30 }),
    Object.freeze({ intent: 'delete', count: 20 }),
  ])
  const bars = buildIntentBars(input, 2)
  assert.deepEqual(bars.map((item) => item.intent), ['add', 'delete'])
  assert.equal(bars[0].label, '新增日程')
  assert.equal(bars[0].width, 100)
  assert.equal(bars[1].width, 66.7)
  assert.equal(bars[0].percent, 50)
  assert.equal(bars[1].percent, 33.3)
  assert.equal(buildIntentBars(input, 0).length, 0)
  assert.deepEqual(buildIntentBars(null), [])

  const allZero = buildIntentBars([{ intent: 'unknown', count: 0 }])
  assert.equal(allZero[0].percent, 0)
  assert.equal(allZero[0].width, 0)
})

test('buildMethodSplit：只以 llm + rule 为分母，零总量安全', () => {
  assert.deepEqual(buildMethodSplit(75, 25), {
    llm: 75,
    rule: 25,
    total: 100,
    llmPercent: 75,
    rulePercent: 25,
  })
  const empty = buildMethodSplit(null, -1)
  assert.equal(empty.total, 0)
  assert.equal(empty.llmPercent, 0)
  assert.equal(empty.rulePercent, 0)
})
