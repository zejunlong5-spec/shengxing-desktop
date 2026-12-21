// Task 5 独立纯逻辑回归：Node assert + 假时钟 + 手动 tick，不等待真实 30 秒。
// 运行：node "E:\OneDrive\文档\Trae-CN\default\.trae\skills\shengxing-build-verify\scripts\briefing-scheduler.test.mjs"

import test from 'node:test'
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'

const modulePath = process.env.BRIEFING_SCHEDULER_MODULE
  || pathToFileURL('D:\\timeplay\\TimePlay\\frontend\\src\\pet\\briefingScheduler.js').href

const {
  BriefingScheduler,
  createBriefingScheduler,
  formatBriefing,
  todayKey,
  DEFAULT_BRIEFING_SETTINGS,
  DEFAULT_BRIEFING_TIME,
  BRIEFING_SETTINGS_KEY,
} = await import(modulePath)

function flushMicrotasks() {
  return new Promise((resolve) => setImmediate(resolve))
}

function makeClock(year = 2026, month = 11, day = 10, hour = 8, minute = 30) {
  let currentTimestamp = new Date(year, month, day, hour, minute, 0, 0).getTime()
  return {
    now: () => new Date(currentTimestamp),
    timestamp: () => currentTimestamp,
    setTimestamp(value) {
      currentTimestamp = value
    },
    setHourMinute(h, m) {
      const d = new Date(currentTimestamp)
      currentTimestamp = new Date(
        d.getFullYear(), d.getMonth(), d.getDate(), h, m, 0, 0,
      ).getTime()
    },
    nextDay() {
      const d = new Date(currentTimestamp)
      currentTimestamp = new Date(
        d.getFullYear(), d.getMonth(), d.getDate() + 1,
        d.getHours(), d.getMinutes(), 0, 0,
      ).getTime()
    },
  }
}

function createFakeTimers(clock) {
  let nextId = 0
  const tasks = new Map()

  return {
    setTimeout(callback, delay) {
      const token = { id: ++nextId }
      tasks.set(token.id, {
        callback,
        token,
        at: clock.timestamp() + Math.max(0, Number(delay) || 0),
      })
      return token
    },
    clearTimeout(token) {
      if (token && typeof token === 'object') tasks.delete(token.id)
    },
    pendingCount() {
      return tasks.size
    },
    async runNext() {
      assert.ok(tasks.size > 0, '应当存在待执行的假定时器')
      const task = [...tasks.values()].sort((a, b) => a.at - b.at)[0]
      tasks.delete(task.token.id)
      clock.setTimestamp(task.at)
      task.callback()
      await flushMicrotasks()
    },
    clearAll() {
      tasks.clear()
    },
  }
}

function createMemoryStorage() {
  const data = new Map()
  const storage = {
    reads: 0,
    writes: 0,
    getItem(key) {
      storage.reads += 1
      return data.has(key) ? data.get(key) : null
    },
    setItem(key, value) {
      storage.writes += 1
      data.set(key, String(value))
    },
    raw(key = BRIEFING_SETTINGS_KEY) {
      const value = data.get(key)
      return value ? JSON.parse(value) : null
    },
  }
  return storage
}

function makeHarness(t, options = {}) {
  const clock = options.clock || makeClock()
  const timers = createFakeTimers(clock)
  const storage = options.storage || createMemoryStorage()
  const spoken = []
  const fetched = []
  const notifications = []
  let busy = options.busy ?? false
  let fetchCount = 0
  let speakCount = 0

  const scheduler = createBriefingScheduler({
    now: clock.now,
    setTimeout: timers.setTimeout,
    clearTimeout: timers.clearTimeout,
    tickMs: options.tickMs ?? 30_000,
    storage,
    initialSettings: {
      enabled: options.enabled ?? true,
      time: options.time ?? DEFAULT_BRIEFING_TIME,
      ...(options.settings || {}),
    },
    isBusy: async () => busy,
    fetchBriefing: async () => {
      fetchCount += 1
      fetched.push({ at: clock.now() })
      if (options.fetchBriefing) return options.fetchBriefing(fetchCount)
      return options.payload === undefined ? { text: '这是今日简报。' } : options.payload
    },
    speak: async (text) => {
      speakCount += 1
      spoken.push(text)
      if (options.speak) return options.speak(text, speakCount)
      return undefined
    },
    notify: async (message, context) => {
      notifications.push({ message, context })
    },
    onStateChange: options.onStateChange,
  })

  t?.after(() => {
    scheduler.stop()
    timers.clearAll()
  })

  return {
    scheduler,
    clock,
    timers,
    storage,
    spoken,
    fetched,
    notifications,
    get fetchCount() { return fetchCount },
    get speakCount() { return speakCount },
    setBusy(value) { busy = value },
  }
}

test('默认配置为关闭自动播报、08:30；关闭时到中午也不取数不播报', async (t) => {
  assert.equal(DEFAULT_BRIEFING_TIME, '08:30')
  assert.deepEqual(DEFAULT_BRIEFING_SETTINGS, {
    enabled: false,
    time: '08:30',
    lastAutoDate: null,
  })

  const h = makeHarness(t, { enabled: false })
  h.clock.setHourMinute(12, 0)
  const result = await h.scheduler.tick()

  assert.deepEqual(result, { status: 'disabled' })
  assert.equal(h.fetchCount, 0)
  assert.equal(h.speakCount, 0)
  assert.equal(h.storage.writes, 0)
})

test('未到设定时间不播；updateSettings 可改时间并启用，关闭后立即不再自动播', async (t) => {
  const h = makeHarness(t, { enabled: false })
  h.clock.setHourMinute(8, 0)

  assert.equal((await h.scheduler.tick()).status, 'disabled')
  await h.scheduler.updateSettings({ enabled: true })
  assert.deepEqual(await h.scheduler.tick(), { status: 'waiting' })
  assert.equal(h.fetchCount, 0)

  await h.scheduler.updateSettings({ time: '08:00' })
  assert.deepEqual(await h.scheduler.tick(), { status: 'played' })
  assert.equal(h.speakCount, 1)

  await h.scheduler.updateSettings({ enabled: false })
  assert.deepEqual(await h.scheduler.tick(), { status: 'disabled' })
  assert.equal(h.fetchCount, 1)
  assert.equal(h.speakCount, 1)
})

test('开启后到点自动播报，成功后持久化当天 lastAutoDate', async (t) => {
  const payload = {
    events: [{ event_date: '2026-12-10', event_time: '09:00', title: '项目例会' }],
  }
  const h = makeHarness(t, { payload })

  const result = await h.scheduler.tick()
  assert.deepEqual(result, { status: 'played' })
  assert.equal(h.fetchCount, 1)
  assert.equal(h.speakCount, 1)
  assert.equal(h.spoken[0], '今天有1项安排：上午9点，项目例会。')
  assert.equal(todayKey(h.clock.now()), '2026-12-10')
  assert.equal(h.storage.raw().lastAutoDate, '2026-12-10')
  assert.equal(h.scheduler.getSettings().lastAutoDate, '2026-12-10')
})

test('isBusy=true 时延后且不标记；空闲后的下一次 tick 再试', async (t) => {
  const h = makeHarness(t, { busy: true })

  assert.deepEqual(await h.scheduler.tick(), { status: 'busy' })
  assert.equal(h.fetchCount, 0)
  assert.equal(h.speakCount, 0)
  assert.equal(h.storage.raw(), null)

  h.setBusy(false)
  assert.deepEqual(await h.scheduler.tick(), { status: 'played' })
  assert.equal(h.fetchCount, 1)
  assert.equal(h.speakCount, 1)
  assert.equal(h.storage.raw().lastAutoDate, '2026-12-10')
})

test('取数结束后若开始忙碌，不播报、不标记，下个 tick 可重试', async (t) => {
  let markBusyDuringFetch = true
  const h = makeHarness(t, {
    fetchBriefing: async () => {
      if (markBusyDuringFetch) h.setBusy(true)
      return { text: '稍后再播。' }
    },
  })

  assert.deepEqual(await h.scheduler.tick(), { status: 'busy' })
  assert.equal(h.fetchCount, 1)
  assert.equal(h.speakCount, 0)
  assert.equal(h.storage.raw(), null)

  h.setBusy(false)
  markBusyDuringFetch = false
  assert.equal((await h.scheduler.tick()).status, 'played')
  assert.equal(h.speakCount, 1)
})

test('成功自动播报后当天去重；新实例从 storage 恢复后仍去重', async (t) => {
  const h = makeHarness(t)
  assert.equal((await h.scheduler.tick()).status, 'played')
  assert.equal((await h.scheduler.tick()).status, 'already')
  assert.equal(h.fetchCount, 1)
  assert.equal(h.speakCount, 1)

  const clock = h.clock
  const timers = createFakeTimers(clock)
  const restored = new BriefingScheduler({
    now: clock.now,
    setTimeout: timers.setTimeout,
    clearTimeout: timers.clearTimeout,
    storage: h.storage,
    fetchBriefing: async () => { throw new Error('去重时不应取数') },
    speak: async () => { throw new Error('去重时不应播报') },
  })
  t.after(() => restored.stop())

  assert.deepEqual(await restored.tick(), { status: 'already' })
})

test('跨天后自然重置，可以再次自动播报并更新日期', async (t) => {
  const h = makeHarness(t)
  assert.equal((await h.scheduler.tick()).status, 'played')
  assert.equal(h.storage.raw().lastAutoDate, '2026-12-10')

  h.clock.nextDay()
  assert.equal((await h.scheduler.tick()).status, 'played')
  assert.equal(h.speakCount, 2)
  assert.equal(h.storage.raw().lastAutoDate, '2026-12-11')
})

test('手动 triggerManual 可重复，不受当天自动去重限制，也不写自动日期', async (t) => {
  const h = makeHarness(t)

  // 自动播报前连续手动两次，均应成功且不占用当天自动额度。
  assert.equal((await h.scheduler.triggerManual()).status, 'played')
  assert.equal((await h.scheduler.triggerManual()).status, 'played')
  assert.equal(h.speakCount, 2)
  assert.equal(h.storage.writes, 0)
  assert.equal(h.scheduler.getSettings().lastAutoDate, null)

  // 手动没有标记后，当天自动播报仍可执行一次。
  assert.equal((await h.scheduler.tick()).status, 'played')
  assert.equal((await h.scheduler.tick()).status, 'already')
  assert.equal(h.storage.raw().lastAutoDate, '2026-12-10')
  const writesAfterAuto = h.storage.writes

  // 自动已去重后，手动仍可反复获取并播报。
  assert.equal((await h.scheduler.triggerManual()).status, 'played')
  assert.equal((await h.scheduler.speakManual()).status, 'played')
  assert.equal(h.speakCount, 5)
  assert.equal(h.fetchCount, 5)
  assert.equal(h.storage.writes, writesAfterAuto)
  assert.equal(h.storage.raw().lastAutoDate, '2026-12-10')
})

test('fetch 失败返回 error 并中文 notify，不标记；下一 tick 可成功重试', async (t) => {
  let shouldFail = true
  const failure = new Error('network down')
  const h = makeHarness(t, {
    fetchBriefing: async () => {
      if (shouldFail) throw failure
      return { text: '重试成功。' }
    },
  })

  const first = await h.scheduler.tick()
  assert.equal(first.status, 'error')
  assert.equal(first.stage, 'fetch')
  assert.equal(first.error, failure)
  assert.equal(h.speakCount, 0)
  assert.equal(h.storage.raw(), null)
  assert.equal(h.notifications.length, 1)
  assert.match(h.notifications[0].message, /暂时无法获取/)
  assert.equal(h.notifications[0].context.stage, 'fetch')

  shouldFail = false
  assert.deepEqual(await h.scheduler.tick(), { status: 'played' })
  assert.equal(h.fetchCount, 2)
  assert.equal(h.speakCount, 1)
  assert.equal(h.storage.raw().lastAutoDate, '2026-12-10')
})

test('接口正常返回 error 响应体时不播报后端错误，不标记并给中文提示', async (t) => {
  const h = makeHarness(t, {
    payload: { status: 'error', message: 'Traceback: internal detail' },
  })

  const result = await h.scheduler.triggerManual()
  assert.equal(result.status, 'error')
  assert.equal(result.stage, 'fetch')
  assert.equal(h.speakCount, 0)
  assert.equal(h.notifications.length, 1)
  assert.match(h.notifications[0].message, /暂时无法获取/)
  assert.doesNotMatch(h.notifications[0].message, /Traceback/)
})

test('speak 失败同样不标记，并给出中文提示', async (t) => {
  const h = makeHarness(t, {
    speak: async () => { throw new Error('audio failed') },
  })

  const result = await h.scheduler.tick()
  assert.equal(result.status, 'error')
  assert.equal(result.stage, 'speak')
  assert.equal(h.storage.raw(), null)
  assert.match(h.notifications[0].message, /播报失败/)
})

test('手动与自动共用 inFlight 锁，播报期间并发触发只执行一次', async (t) => {
  let releaseSpeak
  let markSpeakStarted
  const gate = new Promise((resolve) => { releaseSpeak = resolve })
  const speakStarted = new Promise((resolve) => { markSpeakStarted = resolve })

  const h = makeHarness(t, {
    speak: async () => {
      markSpeakStarted()
      return gate
    },
  })

  const first = h.scheduler.triggerManual()
  await speakStarted

  const manualAgain = h.scheduler.triggerManual()
  const autoTick = h.scheduler.tick()
  assert.deepEqual(await manualAgain, { status: 'busy' })
  assert.deepEqual(await autoTick, { status: 'busy' })
  assert.equal(h.fetchCount, 1)
  assert.equal(h.speakCount, 1)

  releaseSpeak()
  assert.deepEqual(await first, { status: 'played' })
  assert.equal(h.fetchCount, 1)
  assert.equal(h.speakCount, 1)
})

test('start/stop 使用注入的 setTimeout，递归调度且可停止，不等待真实间隔', async (t) => {
  const clock = makeClock(2026, 11, 10, 8, 29)
  const h = makeHarness(t, { clock, tickMs: 30_000 })

  h.scheduler.start(60_000)
  assert.equal(h.timers.pendingCount(), 1)

  await h.timers.runNext()
  assert.equal(h.speakCount, 1)
  assert.equal(h.storage.raw().lastAutoDate, '2026-12-10')
  assert.equal(h.timers.pendingCount(), 1, '本轮结束后才安排下一次 tick')

  h.scheduler.stop()
  assert.equal(h.timers.pendingCount(), 0)
  await h.scheduler.tick()
  assert.equal(h.speakCount, 1, 'stop 只停定时器，不阻止显式测试 tick；此处自动已去重')
})

test('formatBriefing 空日程使用确定性中文，有日程只播报真实标题和时间', () => {
  const empty = formatBriefing({ events: [] }, { today: '2026-12-10' })
  assert.equal(empty, '今天没有安排，可以轻松安排自己的时间。')

  const text = formatBriefing({
    events: [
      { event_date: '2026-12-10', event_time: '14:30', title: '牙医复诊' },
      { event_date: '2026-12-10', event_time: '09:00', title: '项目例会' },
    ],
  }, { today: '2026-12-10' })

  assert.equal(text, '今天有2项安排：上午9点，项目例会；下午2点半，牙医复诊。')
  assert.doesNotMatch(text, /北京|出差|虚构/)
})

test('formatBriefing 支持 text、agenda/analyze 报告与按日期选择简报', () => {
  assert.equal(formatBriefing({ text: '接口返回的原文' }), '接口返回的原文')

  const report = {
    data: {
      daily_briefing: {
        briefs: [
          { date: '2026-12-09', summary: '昨天的旧简报', tips: [] },
          { date: '2026-12-10', summary: '今天要提交方案', tips: ['记得带电脑'] },
        ],
      },
    },
  }
  const text = formatBriefing(report, { today: '2026-12-10' })
  assert.match(text, /今天要提交方案/)
  assert.match(text, /记得带电脑/)
  assert.doesNotMatch(text, /昨天的旧简报/)

  const otherDay = formatBriefing({
    events: [{ event_date: '2026-12-11', event_time: '10:00', title: '明天的会议' }],
  }, { today: '2026-12-10' })
  assert.equal(otherDay, '')
  assert.equal(formatBriefing({}, { today: '2026-12-10' }), '')
})

test('真实 agenda/analyze 的统计 by_day 不会被误判为空日程，优先播报当日简报', () => {
  const report = {
    data: {
      data_analysis: {
        total_events: 2,
        by_day: [{ date: '2026-12-10', count: 2, first: '09:00', last: '14:00' }],
      },
      daily_briefing: {
        briefs: [{
          date: '2026-12-10',
          weekday: '周四',
          summary: '今天共有两项安排，上午先开项目会。',
          tips: ['下午出门前记得确认资料。'],
        }],
        method: 'fallback',
      },
    },
  }

  const text = formatBriefing(report, { today: '2026-12-10' })
  assert.match(text, /今天共有两项安排/)
  assert.match(text, /下午出门前记得确认资料/)
  assert.doesNotMatch(text, /没有日程安排/)

  const noEventsReport = {
    data_analysis: {
      total_events: 0,
      by_day: [{ date: '2026-12-10', count: 0, first: null, last: null }],
    },
    daily_briefing: {
      briefs: [{ date: '2026-12-10', summary: '当天没有安排，可以好好休息。', tips: [] }],
      method: 'empty',
    },
  }
  assert.match(
    formatBriefing(noEventsReport, { today: '2026-12-10' }),
    /没有安排/,
  )
})
