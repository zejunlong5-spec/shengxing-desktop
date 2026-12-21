import { describe, test, expect } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import {
  createNewsScheduler,
  normalizeNewsTimes,
  normalizeNewsPlayed,
  selectDueNewsSlot,
  formatNews,
  NEWS_GRACE_MINUTES,
} from './newsScheduler'
import { useSettingsStore } from '../stores/settings'

function at(hour, minute = 0, day = 11) {
  return new Date(2026, 11, day, hour, minute, 0, 0)
}

function settings(overrides = {}) {
  return { enabled: true, times: ['08:00', '18:00'], played: {}, ...overrides }
}

function makeHarness(options = {}) {
  const calls = []
  let busy = options.busy || false
  const scheduler = createNewsScheduler({
    now: () => options.now || at(8, 0),
    initialSettings: settings(options.settings),
    isBusy: async () => busy,
    fetchNews: async (context) => {
      calls.push('fetch')
      if (options.fetchNews) return options.fetchNews(context)
      if (options.fetchError) throw options.fetchError
      return options.payload || { data: { text: '今天的时事热点。第一条，测试。', items: [] } }
    },
    speak: async (text, context) => {
      calls.push('speak')
      if (options.speakError) throw options.speakError
      options.onSpeak?.(text, context)
    },
    onReady: options.onReady,
    onEnd: options.onEnd,
    speakError: async (message, context) => calls.push(['error', message, context.stage]),
    saveState: async (next) => { options.saved = next },
  })
  return {
    scheduler,
    calls,
    setBusy(value) { busy = value },
    get saved() { return options.saved },
  }
}

describe('news settings', () => {
  test('默认双时点、非法值回退且历史记录清洗', () => {
    expect(normalizeNewsTimes(undefined)).toEqual(['08:00', '18:00'])
    expect(normalizeNewsTimes(['7:00', '25:99'])).toEqual(['08:00', '18:00'])
    expect(normalizeNewsTimes(['07:15', '21:40'])).toEqual(['07:15', '21:40'])
    expect(normalizeNewsPlayed({
      '2026-12-11': ['08:00', '08:00', 'bad'],
      'not-a-date': ['18:00'],
    })).toEqual({ '2026-12-11': ['08:00'] })
  })

  test('Pinia 持久化、模式保留、远端同步与非法配置', () => {
    const data = new Map([['sx_settings_v1', JSON.stringify({
      mode: 'care', speechVolume: 42, newsTimes: ['06:30'],
      newsPlayed: { '2026-12-11': ['06:30'] },
    })]])
    globalThis.localStorage = {
      getItem: (key) => data.get(key) ?? null,
      setItem: (key, value) => data.set(key, value),
    }
    setActivePinia(createPinia())
    const store = useSettingsStore()
    expect(store.newsEnabled).toBe(false)
    expect(store.newsTimes).toEqual(['06:30', '18:00'])
    expect(store.newsPlayed['2026-12-11']).toEqual(['06:30'])

    store.setMode('standard')
    expect(store.newsTimes).toEqual(['06:30', '18:00'])
    expect(store.newsPlayed).toEqual({ '2026-12-11': ['06:30'] })
    store.setNews({ enabled: true, times: ['07:00', '20:00'] })
    const persisted = JSON.parse(data.get('sx_settings_v1'))
    expect(persisted.newsEnabled).toBe(true)
    expect(persisted.newsTimes).toEqual(['07:00', '20:00'])

    store.syncFromRemote({
      mode: 'care', newsEnabled: false, newsTimes: ['09:10', '21:20'],
      newsPlayed: { '2026-12-11': ['09:10'] },
    })
    expect(store.newsEnabled).toBe(false)
    expect(store.newsTimes).toEqual(['09:10', '21:20'])
    expect(store.newsPlayed).toEqual({ '2026-12-11': ['09:10'] })
  })
})

describe('selectDueNewsSlot', () => {
  test('未到点、准点、两档独立去重', () => {
    expect(selectDueNewsSlot(at(7, 59), settings())).toBeNull()
    expect(selectDueNewsSlot(at(8, 0), settings())?.time).toBe('08:00')
    expect(selectDueNewsSlot(at(8, 1), settings({ played: { '2026-12-11': ['08:00'] } }))).toBeNull()
    expect(selectDueNewsSlot(at(18, 0), settings({ played: { '2026-12-11': ['08:00'] } }))?.time).toBe('18:00')
  })

  test('120 分钟补播边界与后档覆盖', () => {
    expect(NEWS_GRACE_MINUTES).toBe(120)
    expect(selectDueNewsSlot(at(9, 59), settings())?.time).toBe('08:00')
    expect(selectDueNewsSlot(at(10, 0), settings())).toBeNull()
    expect(selectDueNewsSlot(at(9, 1), settings({ times: ['08:00', '09:00'] }))?.time).toBe('09:00')
    expect(selectDueNewsSlot(at(9, 1), settings({
      times: ['08:00', '09:00'], played: { '2026-12-11': ['09:00'] },
    }))).toBeNull()
  })

  test('相同时间只保留一档，关闭时不触发', () => {
    expect(selectDueNewsSlot(at(8, 0), settings({ times: ['08:00', '08:00'] }))?.time).toBe('08:00')
    expect(selectDueNewsSlot(at(8, 0), settings({ enabled: false }))).toBeNull()
  })
})

describe('NewsScheduler execution', () => {
  test('成功后按日期+时点记录，第二档仍可播', async () => {
    let now = at(8, 0)
    const h = makeHarness({ get now() { return now } })
    expect((await h.scheduler.tick()).status).toBe('played')
    expect((await h.scheduler.tick()).status).toBe('waiting')
    expect(h.scheduler.getSettings().played['2026-12-11']).toEqual(['08:00'])

    now = at(18, 0)
    expect((await h.scheduler.tick()).status).toBe('played')
    expect(h.scheduler.getSettings().played['2026-12-11']).toEqual(['08:00', '18:00'])
    expect(h.calls.filter((x) => x === 'fetch')).toHaveLength(2)
  })

  test('忙碌、失败、取消均不标记成功，之后可重试', async () => {
    const h = makeHarness({ busy: true })
    expect((await h.scheduler.tick()).status).toBe('busy')
    expect(h.scheduler.getSettings().played).toEqual({})
    h.setBusy(false)
    expect((await h.scheduler.tick()).status).toBe('played')

    const fail = makeHarness({ fetchError: new Error('network') })
    expect((await fail.scheduler.tick()).status).toBe('error')
    expect(fail.scheduler.getSettings().played).toEqual({})

    const cancelError = Object.assign(new Error('cancelled'), { code: 'BRIEFING_CANCELLED' })
    const cancelled = makeHarness({ speakError: cancelError })
    const result = await cancelled.scheduler.tick()
    expect(result.status).toBe('cancelled')
    expect(cancelled.scheduler.getSettings().played).toEqual({})
    expect(cancelled.calls.some((x) => Array.isArray(x))).toBe(false)
  })

  test('跨天重新允许，手动播报绕过开关和去重', async () => {
    let now = at(8, 0)
    const h = makeHarness({ get now() { return now }, settings: { enabled: false } })
    expect((await h.scheduler.tick()).status).toBe('disabled')
    expect((await h.scheduler.triggerManual()).status).toBe('played')
    expect(h.scheduler.getSettings().played).toEqual({})

    await h.scheduler.updateSettings({ enabled: true })
    expect((await h.scheduler.tick()).status).toBe('played')
    now = at(8, 0, 12)
    expect((await h.scheduler.tick()).status).toBe('played')
    expect(h.scheduler.getSettings().played['2026-12-12']).toEqual(['08:00'])
  })

  test('并发手动/自动共用执行锁，失败后下一轮可重试', async () => {
    let release
    let fetchStarted
    const started = new Promise((resolve) => { fetchStarted = resolve })
    let fetches = 0
    const h = makeHarness({
      fetchNews: async () => {
        fetches += 1
        if (fetches === 1) {
          fetchStarted()
          return new Promise((resolve) => { release = resolve })
        }
        return { data: { text: '今天的时事热点。第二条。', items: [] } }
      },
    })
    const first = h.scheduler.triggerManual()
    await started
    const second = await h.scheduler.triggerManual()
    expect(second.status).toBe('busy')
    release({ data: { text: '今天的时事热点。第一条。', items: [] } })
    expect((await first).status).toBe('played')
    expect((await h.scheduler.triggerManual()).status).toBe('played')
    expect(fetches).toBe(2)
  })

  test('存储中的成功记录可恢复，未成功的另一档仍可补播', async () => {
    const h = makeHarness({
      settings: { played: { '2026-12-11': ['08:00'] } },
    })
    expect((await h.scheduler.tick()).status).toBe('waiting')
    h.scheduler.stop()

    const now = at(18, 0)
    const restored = createNewsScheduler({
      now: () => now,
      initialSettings: { enabled: true, times: ['08:00', '18:00'], played: h.scheduler.getSettings().played },
      fetchNews: async () => ({ data: { text: '晚间新闻', items: [] } }),
      speak: async () => {},
      saveState: async () => {},
    })
    expect((await restored.tick()).status).toBe('played')
    expect(restored.getSettings().played['2026-12-11']).toEqual(['08:00', '18:00'])
  })

  test('取数后超过补播窗口则不播旧档、不标记成功', async () => {
    let now = at(9, 59)
    const h = makeHarness({
      get now() { return now },
      fetchNews: async () => {
        now = at(10, 0)
        return { data: { text: '过时新闻', items: [] } }
      },
    })
    const result = await h.scheduler.tick()
    expect(result.status).toBe('stale')
    expect(h.calls).toEqual(['fetch'])
    expect(h.scheduler.getSettings().played).toEqual({})
  })

  test('formatNews 接受统一响应但拒绝错误和空文本', () => {
    expect(formatNews({ data: { text: '热点', items: [] } }).text).toBe('热点')
    expect(formatNews({ status: 'error', message: 'no' }).text).toBe('')
    expect(formatNews({ data: { items: [] } }).text).toBe('')
  })
})
