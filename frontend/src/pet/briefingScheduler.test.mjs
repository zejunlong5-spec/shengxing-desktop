import { test } from 'vitest'
import assert from 'node:assert/strict'

import {
  BRIEFING_SETTINGS_KEY,
  DEFAULT_BRIEFING_SETTINGS,
  todayKey,
  parseBriefingTime,
  isValidDateKey,
  isDue,
  isBriefingCommand,
  normalizeBriefingSettings,
  loadBriefingSettings,
  saveBriefingSettings,
  createBriefingScheduler,
} from './briefingScheduler.js'

function makeClock(year = 2026, month = 11, day = 10, hour = 8, minute = 0) {
  let current = new Date(year, month, day, hour, minute, 0, 0)
  return {
    now: () => new Date(current),
    set: (date) => { current = new Date(date) },
    nextDay: () => {
      current = new Date(current.getFullYear(), current.getMonth(), current.getDate() + 1,
        current.getHours(), current.getMinutes(), 0, 0)
    },
  }
}

function makeHarness(options = {}) {
  const clock = options.clock || makeClock()
  const settings = normalizeBriefingSettings({
    enabled: true,
    time: '08:00',
    ...options.settings,
  })
  const saves = []
  const spoken = []
  const calls = { fetch: 0, speak: 0 }
  let busy = options.busy ?? false
  const events = []

  const fetchImpl = options.fetchBriefing || (async () => '今日简报')
  const speakImpl = options.speak || (async () => {})
  const saveState = options.saveState || (async (next) => {
    Object.assign(settings, next)
    saves.push({ ...next })
  })

  const scheduler = createBriefingScheduler({
    now: clock.now,
    getSettings: options.getSettings || (() => settings),
    saveState,
    isBusy: options.isBusy || (() => busy),
    fetchBriefing: async () => {
      calls.fetch += 1
      return fetchImpl()
    },
    speak: async (text) => {
      calls.speak += 1
      spoken.push(text)
      return speakImpl(text)
    },
    onStateChange: (state) => events.push(state),
  })

  return {
    scheduler,
    clock,
    settings,
    saves,
    spoken,
    calls,
    events,
    setBusy: (value) => { busy = value },
  }
}

test('todayKey 使用本地日期并校验日期字符串', () => {
  assert.equal(todayKey(new Date(2026, 11, 9, 23, 59)), '2026-12-09')
  assert.equal(todayKey(new Date(2027, 0, 1, 0, 0)), '2027-01-01')
  assert.equal(todayKey('2026-12-10'), '2026-12-10')
  assert.equal(isValidDateKey('2026-02-29'), false)
  assert.equal(isValidDateKey('2024-02-29'), true)
  assert.throws(() => todayKey('not-a-date'), RangeError)
})

test('isDue 正确处理未到点、恰好到点、跨小时与非法时间', () => {
  assert.equal(isDue(new Date(2026, 11, 10, 7, 59), '08:00'), false)
  assert.equal(isDue(new Date(2026, 11, 10, 8, 0), '08:00'), true)
  assert.equal(isDue(new Date(2026, 11, 10, 9, 15), '08:00'), true)
  assert.equal(isDue('07:05', '07:05'), true)
  assert.equal(isDue('06:59', '07:05'), false)
  assert.equal(isDue(new Date(2026, 11, 10, 9, 0), '24:00'), false)
  assert.equal(parseBriefingTime('8:00'), null)
  assert.equal(parseBriefingTime('12:60'), null)
})

test('默认设置关闭自动播报，非法字段逐项回退', () => {
  assert.deepEqual(DEFAULT_BRIEFING_SETTINGS, {
    enabled: false,
    time: '08:30',
    lastAutoDate: null,
  })
  assert.deepEqual(normalizeBriefingSettings(), DEFAULT_BRIEFING_SETTINGS)
  assert.deepEqual(normalizeBriefingSettings({
    enabled: 'yes',
    time: '9:00',
    lastAutoDate: 'yesterday',
  }), DEFAULT_BRIEFING_SETTINGS)
  assert.deepEqual(normalizeBriefingSettings({
    enabled: true,
    time: '07:30',
    lastAutoDate: '2026-12-09',
  }), { enabled: true, time: '07:30', lastAutoDate: '2026-12-09' })
})

test('默认 storage 为空时读取默认设置，损坏 JSON 不抛错', () => {
  assert.deepEqual(loadBriefingSettings(new Map()), DEFAULT_BRIEFING_SETTINGS)
  const corrupted = new Map([[BRIEFING_SETTINGS_KEY, '{not-json']])
  assert.deepEqual(loadBriefingSettings(corrupted), DEFAULT_BRIEFING_SETTINGS)
  assert.deepEqual(
    loadBriefingSettings(new Map([[BRIEFING_SETTINGS_KEY, JSON.stringify({
      enabled: true, time: 'bad', lastAutoDate: '2026-12-10',
    })]])),
    { enabled: true, time: '08:30', lastAutoDate: '2026-12-10' },
  )
})

test('Map 与 localStorage 样对象均可保存并读回设置', () => {
  const map = new Map()
  const saved = saveBriefingSettings(map, {
    enabled: true,
    time: '06:45',
    lastAutoDate: '2026-12-09',
  })
  assert.equal(saved.enabled, true)
  assert.equal(map.get(BRIEFING_SETTINGS_KEY), JSON.stringify(saved))
  assert.deepEqual(loadBriefingSettings(map), saved)

  const values = new Map()
  const localStorageLike = {
    getItem: (key) => values.has(key) ? values.get(key) : null,
    setItem: (key, value) => values.set(key, String(value)),
  }
  saveBriefingSettings(localStorageLike, { enabled: true, time: '21:10' })
  assert.deepEqual(loadBriefingSettings(localStorageLike), {
    enabled: true,
    time: '21:10',
    lastAutoDate: null,
  })
})

test('默认关闭时 check 返回 disabled，不取数也不播报', async () => {
  let fetchCalls = 0
  let speakCalls = 0
  const scheduler = createBriefingScheduler({
    now: () => new Date(2026, 11, 10, 12, 0),
    fetchBriefing: async () => { fetchCalls += 1; return '简报' },
    speak: async () => { speakCalls += 1 },
  })
  assert.deepEqual(await scheduler.check(), { status: 'disabled' })
  assert.equal(fetchCalls, 0)
  assert.equal(speakCalls, 0)
})

test('未到设定时间返回 waiting，不抓取、不播报、不写日期', async () => {
  const h = makeHarness({ clock: makeClock(2026, 11, 10, 7, 59) })
  assert.deepEqual(await h.scheduler.check(), { status: 'waiting' })
  assert.equal(h.calls.fetch, 0)
  assert.equal(h.calls.speak, 0)
  assert.equal(h.saves.length, 0)
  assert.equal(h.settings.lastAutoDate, null)
})

test('到点自动播放，成功后保存本地当天日期', async () => {
  const h = makeHarness()
  const result = await h.scheduler.check()
  assert.deepEqual(result, { status: 'played' })
  assert.equal(h.calls.fetch, 1)
  assert.equal(h.calls.speak, 1)
  assert.deepEqual(h.spoken, ['今日简报'])
  assert.equal(h.settings.lastAutoDate, '2026-12-10')
  assert.deepEqual(h.saves[0], {
    enabled: true,
    time: '08:00',
    lastAutoDate: '2026-12-10',
  })
  assert.deepEqual(h.events.at(-1), { status: 'played' })
})

test('busy 时延后且不写日期，空闲后的下一次 check 可播放', async () => {
  const h = makeHarness({ busy: true })
  assert.deepEqual(await h.scheduler.check(), { status: 'busy' })
  assert.equal(h.calls.fetch, 0)
  assert.equal(h.calls.speak, 0)
  assert.equal(h.settings.lastAutoDate, null)
  assert.equal(h.saves.length, 0)

  h.setBusy(false)
  assert.deepEqual(await h.scheduler.check(), { status: 'played' })
  assert.equal(h.settings.lastAutoDate, '2026-12-10')
})

test('取数结束后若开始忙碌，不播报也不标记成功', async () => {
  const h = makeHarness({
    fetchBriefing: async () => {
      h.setBusy(true)
      return '稍后再说'
    },
  })
  assert.deepEqual(await h.scheduler.check(), { status: 'busy' })
  assert.equal(h.calls.fetch, 1)
  assert.equal(h.calls.speak, 0)
  assert.equal(h.settings.lastAutoDate, null)
})

test('当天已成功自动播放后返回 already，不重复抓取或播报', async () => {
  const h = makeHarness({ settings: { lastAutoDate: '2026-12-10' } })
  assert.deepEqual(await h.scheduler.check(), { status: 'already' })
  assert.equal(h.calls.fetch, 0)
  assert.equal(h.calls.speak, 0)
  assert.equal(h.saves.length, 0)
})

test('跨天后日期比较自然失效，可以再次自动播放', async () => {
  const h = makeHarness()
  assert.equal((await h.scheduler.check()).status, 'played')
  assert.equal((await h.scheduler.check()).status, 'already')
  h.clock.nextDay()
  assert.deepEqual(await h.scheduler.check(), { status: 'played' })
  assert.equal(h.calls.speak, 2)
  assert.equal(h.settings.lastAutoDate, '2026-12-11')
  assert.equal(h.saves.length, 2)
})

test('手动播放绕过 enabled、时间和自动去重，且不写 lastAutoDate', async () => {
  const h = makeHarness({
    clock: makeClock(2026, 11, 10, 6, 0),
    settings: { enabled: false, lastAutoDate: '2026-12-09' },
  })
  const result = await h.scheduler.checkNow({ manual: true })
  assert.deepEqual(result, { status: 'played' })
  assert.equal(h.calls.speak, 1)
  assert.equal(h.settings.lastAutoDate, '2026-12-09')
  assert.equal(h.saves.length, 0)

  // 无参数的 checkNow 也按手动立即播放处理。
  assert.deepEqual(await h.scheduler.checkNow(), { status: 'played' })
  assert.equal(h.calls.speak, 2)
  assert.equal(h.settings.lastAutoDate, '2026-12-09')
})

test('自动播放后的手动播报仍可执行，且不新增自动日期保存', async () => {
  const h = makeHarness()
  assert.equal((await h.scheduler.check()).status, 'played')
  assert.equal(h.saves.length, 1)
  assert.deepEqual(await h.scheduler.speakManual(), { status: 'played' })
  assert.equal(h.calls.speak, 2)
  assert.equal(h.saves.length, 1)
  assert.equal(h.settings.lastAutoDate, '2026-12-10')
})

test('手动遇到 busy 返回 busy，不强行打断且不写日期', async () => {
  const h = makeHarness({ busy: true, settings: { enabled: false } })
  assert.deepEqual(await h.scheduler.speakManual(), { status: 'busy' })
  assert.equal(h.calls.fetch, 0)
  assert.equal(h.calls.speak, 0)
  assert.equal(h.saves.length, 0)
})

test('fetch 失败返回 error，不写日期；下一次 check 可重试成功', async () => {
  let fail = true
  const failure = new Error('network down')
  const h = makeHarness({
    fetchBriefing: async () => {
      if (fail) throw failure
      return '重试后的简报'
    },
  })
  const first = await h.scheduler.check()
  assert.equal(first.status, 'error')
  assert.equal(first.error, failure)
  assert.equal(h.settings.lastAutoDate, null)
  assert.equal(h.saves.length, 0)

  fail = false
  assert.deepEqual(await h.scheduler.check(), { status: 'played' })
  assert.equal(h.calls.fetch, 2)
  assert.equal(h.calls.speak, 1)
  assert.equal(h.settings.lastAutoDate, '2026-12-10')
})

test('onReady 后取数期间变忙/取消：第二次检查返回 busy，不播报、不写日期，onEnd 必执行', async () => {
  let releaseFetch
  let markFetchStarted
  const fetchGate = new Promise((resolve) => { releaseFetch = resolve })
  const fetchStarted = new Promise((resolve) => { markFetchStarted = resolve })
  let cancelled = false
  let ended = 0
  const h = makeHarness({
    isBusy: () => cancelled,
    fetchBriefing: async () => {
      markFetchStarted()
      await fetchGate
      return '不应被播报'
    },
  })
  // 用独立调度器以便注入 onReady/onEnd；其余设置复用 harness。
  const scheduler = createBriefingScheduler({
    now: h.clock.now,
    getSettings: () => h.settings,
    saveState: async (next) => Object.assign(h.settings, next),
    isBusy: () => cancelled,
    onReady: async () => {},
    onEnd: async () => { ended += 1 },
    fetchBriefing: async () => {
      h.calls.fetch += 1
      markFetchStarted()
      await fetchGate
      return '不应被播报'
    },
    speak: async () => { h.calls.speak += 1 },
  })

  const pending = scheduler.check()
  await fetchStarted
  cancelled = true
  releaseFetch()
  const result = await pending
  assert.deepEqual(result, { status: 'busy' })
  assert.equal(h.calls.speak, 0)
  assert.equal(h.settings.lastAutoDate, null)
  assert.equal(ended, 1)
})

test('speak 失败不写日期，之后可重试', async () => {
  const failure = new Error('audio rejected')
  let fail = true
  const h = makeHarness({
    speak: async () => {
      if (fail) throw failure
    },
  })
  const first = await h.scheduler.check()
  assert.equal(first.status, 'error')
  assert.equal(first.error, failure)
  assert.equal(h.settings.lastAutoDate, null)
  assert.equal(h.saves.length, 0)

  fail = false
  assert.deepEqual(await h.scheduler.check(), { status: 'played' })
  assert.equal(h.calls.speak, 2)
  assert.equal(h.settings.lastAutoDate, '2026-12-10')
})

test('并发自动 check 共用锁，只取数和播报一次', async () => {
  let releaseSpeak
  let markSpeakStarted
  const gate = new Promise((resolve) => { releaseSpeak = resolve })
  const speakStarted = new Promise((resolve) => { markSpeakStarted = resolve })
  const h = makeHarness({
    speak: async () => {
      markSpeakStarted()
      return gate
    },
  })

  const results = Promise.all([
    h.scheduler.check(),
    h.scheduler.check(),
    h.scheduler.check(),
  ])
  // 等第一轮真正进入播报后再放行，另外两轮应被锁拒绝。
  await speakStarted
  releaseSpeak()
  const values = await results
  assert.equal(values.filter((r) => r.status === 'played').length, 1)
  assert.equal(values.filter((r) => r.status === 'busy').length, 2)
  assert.equal(h.calls.fetch, 1)
  assert.equal(h.calls.speak, 1)
  assert.equal(h.saves.length, 1)
})

test('loadState/saveState 可作为主代理的持久化适配层', async () => {
  let stored = { enabled: true, time: '07:15', lastAutoDate: null }
  const savedSnapshots = []
  const scheduler = createBriefingScheduler({
    now: () => new Date(2026, 11, 10, 7, 15),
    loadState: async () => stored,
    saveState: async (next) => {
      stored = next
      savedSnapshots.push(next)
    },
    fetchBriefing: async () => '持久化简报',
    speak: async () => {},
  })
  assert.deepEqual(await scheduler.check(), { status: 'played' })
  assert.equal(stored.lastAutoDate, '2026-12-10')
  assert.equal(savedSnapshots.length, 1)
})

test('今日简报口令：常见短说法命中，追问/普通日程/长句不误判', () => {
  const positive = [
    '今日简报',
    '今天的简报',
    '听今日简报',
    '播放今日简报',
    '播报一下今日简报',
    '说一下今天的简报',
    '今日日程摘要',
    '今天的安排摘要。',
  ]
  for (const text of positive) {
    assert.equal(isBriefingCommand(text), true, `应命中: ${text}`)
  }

  const negative = [
    '今天有什么安排',
    '帮我查一下明天的火车票',
    '今天的简报里提到的航班怎么改签',
    '我想知道今天简报中第三个安排的具体地点和交通路线应该怎么走',
    '',
    null,
  ]
  for (const text of negative) {
    assert.equal(isBriefingCommand(text), false, `不应命中: ${text}`)
  }
})
