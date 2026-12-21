// 每日时事热点：两个独立时点、120 分钟补播、按日期+时点去重。
// 纯逻辑模块：不发网络请求、不操作 DOM，便于假时钟测试。

export const NEWS_GRACE_MINUTES = 120
export const DEFAULT_NEWS_TIMES = Object.freeze(['08:00', '18:00'])
export const DEFAULT_NEWS_TICK_MS = 30_000
export const NEWS_HISTORY_DAYS = 7
export const NEWS_ERROR_MESSAGES = Object.freeze({
  fetch: '时事热点暂时无法获取，请检查网络和新闻服务配置，稍后再试。',
  speak: '时事热点播报失败，请稍后再试。',
  empty: '暂时没有可核查的时事热点，请稍后再试。',
  general: '时事热点暂时不可用，请稍后再试。',
})

const TIME_RE = /^([01]\d|2[0-3]):([0-5]\d)$/
const DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/

function pad2(value) {
  return String(value).padStart(2, '0')
}

export function todayKey(date = new Date()) {
  const d = date instanceof Date ? date : new Date(date)
  if (Number.isNaN(d.getTime())) throw new RangeError('Invalid date')
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`
}

export function parseNewsTime(value) {
  if (typeof value !== 'string') return null
  const match = TIME_RE.exec(value)
  return match ? Number(match[1]) * 60 + Number(match[2]) : null
}

export function normalizeNewsTimes(value) {
  const input = Array.isArray(value) ? value : []
  return [0, 1].map((index) => {
    const candidate = input[index]
    return parseNewsTime(candidate) === null ? DEFAULT_NEWS_TIMES[index] : candidate
  })
}

export function isValidDateKey(value) {
  if (typeof value !== 'string' || !DATE_RE.test(value)) return false
  const [year, month, day] = value.split('-').map(Number)
  const d = new Date(year, month - 1, day)
  return d.getFullYear() === year && d.getMonth() === month - 1 && d.getDate() === day
}

/** 清理损坏/超大的历史记录，只保留最近 7 个合法日期。 */
export function normalizeNewsPlayed(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {}
  const out = {}
  for (const [date, times] of Object.entries(value)) {
    if (!isValidDateKey(date) || !Array.isArray(times)) continue
    const clean = [...new Set(times.filter((time) => parseNewsTime(time) !== null))]
    if (clean.length) out[date] = clean
  }
  return Object.fromEntries(Object.keys(out).sort().slice(-NEWS_HISTORY_DAYS).map((date) => [date, out[date]]))
}

export function normalizeNewsSettings(input = {}) {
  const raw = input && typeof input === 'object' ? input : {}
  return {
    enabled: raw.enabled === true,
    times: normalizeNewsTimes(raw.times ?? raw.newsTimes),
    played: normalizeNewsPlayed(raw.played ?? raw.newsPlayed),
  }
}

export function pruneNewsPlayed(played, today) {
  const clean = normalizeNewsPlayed(played)
  if (!isValidDateKey(today)) return clean
  const out = {}
  for (const [date, times] of Object.entries(clean)) {
    if (date <= today) out[date] = times
  }
  const dates = Object.keys(out).sort().slice(-NEWS_HISTORY_DAYS)
  return Object.fromEntries(dates.map((date) => [date, out[date]]))
}

/**
 * 选择当前应播的一档。
 * - 到点后 [0,120) 分钟内可补；
 * - 后一档一旦到点，前一档立即放弃；
 * - 相同时间只视为一档；已成功的时点不再返回。
 */
export function selectDueNewsSlot(now, settings) {
  const normalized = normalizeNewsSettings(settings)
  if (!normalized.enabled) return null
  const date = todayKey(now)
  const current = now.getHours() * 60 + now.getMinutes()
  const played = new Set(normalized.played[date] || [])
  const slots = [...new Set(normalized.times)]
    .map((time) => ({ time, minutes: parseNewsTime(time) }))
    .sort((a, b) => a.minutes - b.minutes)

  for (let index = 0; index < slots.length; index += 1) {
    const slot = slots[index]
    if (played.has(slot.time)) continue
    if (current < slot.minutes || current >= slot.minutes + NEWS_GRACE_MINUTES) continue
    const later = slots.slice(index + 1).find((candidate) => candidate.minutes > slot.minutes)
    if (later && current >= later.minutes) continue
    return { ...slot, date }
  }
  return null
}

function unwrapPayload(payload) {
  if (payload?.data && typeof payload.data === 'object') return payload.data
  return payload
}

export function formatNews(payload) {
  if (!payload || typeof payload !== 'object') return { text: '', items: [] }
  if (payload.status === 'error' || payload.success === false || payload.ok === false) {
    return { text: '', items: [] }
  }
  const data = unwrapPayload(payload)
  if (!data || typeof data !== 'object' || data.status === 'error') return { text: '', items: [] }
  const text = typeof data.text === 'string' ? data.text.replace(/\s+/g, ' ').trim() : ''
  const items = Array.isArray(data.items) ? data.items.filter((item) => (
    item && typeof item === 'object'
    && typeof item.title === 'string'
    && typeof item.url === 'string'
    && /^https?:\/\//i.test(item.url)
  )).slice(0, 5) : []
  return { text, items }
}

function defaultStorage() {
  try { return globalThis.localStorage || null } catch { return null }
}

function storageGet(storage, key) {
  if (!storage) return undefined
  if (typeof storage.getItem === 'function') return storage.getItem(key)
  if (typeof storage.get === 'function') return storage.get(key)
  return storage[key]
}

function storageSet(storage, key, value) {
  if (!storage) return
  if (typeof storage.setItem === 'function') storage.setItem(key, value)
  else if (typeof storage.set === 'function') storage.set(key, value)
  else storage[key] = value
}

export class NewsScheduler {
  constructor(options = {}) {
    this.options = options
    this.now = typeof options.now === 'function' ? options.now : () => new Date()
    this._setTimeout = options.setTimeout || ((fn, ms) => globalThis.setTimeout(fn, ms))
    this._clearTimeout = options.clearTimeout || ((timer) => globalThis.clearTimeout(timer))
    this.tickMs = options.tickMs || DEFAULT_NEWS_TICK_MS
    this.storage = options.storage === undefined ? defaultStorage() : options.storage
    this.storageKey = options.storageKey || 'shengxing.newsBriefing.v1'
    this.hasGetSettings = typeof options.getSettings === 'function'
    this.hasSaveState = typeof options.saveState === 'function'
    this._timer = null
    this._started = false
    this._generation = 0
    this._inFlight = false
    this._sessionPlayed = new Set()
    this._memorySettings = normalizeNewsSettings(options.initialSettings || {
      enabled: options.enabled,
      times: options.times,
      played: options.played,
    })
    if (!this.hasGetSettings && !options.initialSettings) {
      try {
        const raw = storageGet(this.storage, this.storageKey)
        if (raw) this._memorySettings = normalizeNewsSettings(typeof raw === 'string' ? JSON.parse(raw) : raw)
      } catch { /* 损坏配置使用默认值 */ }
    }
  }

  async _readSettings(today) {
    let settings = this._memorySettings
    if (this.hasGetSettings) settings = normalizeNewsSettings(await this.options.getSettings())
    else if (typeof this.options.loadState === 'function') {
      settings = normalizeNewsSettings(await this.options.loadState())
    }
    settings.played = pruneNewsPlayed(settings.played, today)
    for (const key of this._sessionPlayed) {
      const [date, time] = key.split('|')
      if (date === today && !settings.played[date]?.includes(time)) {
        settings.played[date] = [...(settings.played[date] || []), time]
      }
    }
    this._memorySettings = settings
    return settings
  }

  async _persist(next) {
    this._memorySettings = { ...next, played: { ...next.played } }
    if (this.hasSaveState) await this.options.saveState({ ...next, newsTimes: next.times, newsPlayed: next.played })
    else if (this.storage) storageSet(this.storage, this.storageKey, JSON.stringify(next))
  }

  async updateSettings(patch = {}) {
    const next = normalizeNewsSettings({ ...this._memorySettings, ...patch })
    await this._persist(next)
    return this.getSettings()
  }

  getSettings() {
    return { ...this._memorySettings, times: [...this._memorySettings.times], played: { ...this._memorySettings.played } }
  }

  getState() {
    return { running: this._inFlight, started: this._started, settings: this.getSettings() }
  }

  isRunning() {
    return this._inFlight
  }

  async _isBusy() {
    return typeof this.options.isBusy === 'function' ? Boolean(await this.options.isBusy()) : false
  }

  async _notifyError(stage, error, manual) {
    const message = NEWS_ERROR_MESSAGES[stage] || NEWS_ERROR_MESSAGES.general
    const context = { stage, error, manual, message }
    try {
      if (typeof this.options.speakError === 'function') {
        await this.options.speakError(message, context)
      } else if (typeof this.options.notify === 'function') {
        await this.options.notify(message, context)
      }
    } catch { /* 错误提示不能破坏调度 */ }
  }

  async _markPlayed(settings, slot) {
    let latest = settings
    try { latest = await this._readSettings(slot.date) } catch { /* 使用旧快照，内存去重仍生效 */ }
    const played = { ...latest.played }
    played[slot.date] = [...new Set([...(played[slot.date] || []), slot.time])]
    const next = { ...latest, played: pruneNewsPlayed(played, slot.date) }
    this._sessionPlayed.add(`${slot.date}|${slot.time}`)
    await this._persist(next)
  }

  async _execute(manual) {
    if (this._inFlight) return { status: 'busy' }
    this._inFlight = true
    let stage = 'settings'
    let slot = null
    try {
      const now = this.now()
      const today = todayKey(now)
      const settings = await this._readSettings(today)
      if (!manual) {
        if (!settings.enabled) return { status: 'disabled' }
        slot = selectDueNewsSlot(now, settings)
        if (!slot) return { status: 'waiting' }
      }

      stage = 'busy'
      if (await this._isBusy()) return { status: 'busy', slot }
      if (typeof this.options.onReady === 'function') await this.options.onReady(manual, slot)

      stage = 'fetch'
      if (typeof this.options.fetchNews !== 'function') throw new TypeError('fetchNews is required')
      const payload = await this.options.fetchNews({ manual, slot })
      if (payload?.status === 'error' || payload?.success === false || payload?.ok === false) {
        throw new Error(payload.message || 'news fetch failed')
      }
      const news = formatNews(payload)
      if (!news.text) {
        const error = new Error('empty news')
        error.code = 'EMPTY_NEWS'
        throw error
      }

      // 搜索+LLM 可能耗时几十秒；播报前按当前时间重新选档。
      // 若已超过 120 分钟、跨天或后一档已到，就放弃旧档，不把旧闻当“现在”播报。
      if (!manual && slot) {
        const currentNow = this.now()
        const latestSettings = await this._readSettings(todayKey(currentNow))
        const due = selectDueNewsSlot(currentNow, latestSettings)
        if (!due || due.date !== slot.date || due.time !== slot.time) {
          return { status: 'stale', slot }
        }
        slot = due
      }

      if (await this._isBusy()) return { status: 'busy', slot }
      stage = 'speak'
      if (typeof this.options.speak !== 'function') throw new TypeError('speak is required')
      await this.options.speak(news.text, { manual, slot, items: news.items })

      if (!manual && slot) await this._markPlayed(settings, slot)
      this.options.onStateChange?.({ status: 'played', manual, slot })
      return { status: 'played', slot, items: news.items }
    } catch (error) {
      const cancelled = error?.code === 'BRIEFING_CANCELLED' || error?.name === 'NewsCancelled'
      if (!cancelled) {
        await this._notifyError(stage === 'fetch' && error?.code === 'EMPTY_NEWS' ? 'empty' : stage, error, manual)
      }
      this.options.onStateChange?.({ status: 'error', stage, error, manual, slot })
      return { status: cancelled ? 'cancelled' : 'error', stage, error, slot }
    } finally {
      if (typeof this.options.onEnd === 'function') {
        try { await this.options.onEnd(manual, slot) } catch { /* 释放失败不阻塞下一轮 */ }
      }
      this._inFlight = false
    }
  }

  tick() { return this._execute(false) }
  check() { return this.tick() }
  triggerManual() { return this._execute(true) }

  _scheduleNext(generation) {
    if (!this._started || generation !== this._generation) return
    this._timer = this._setTimeout(() => {
      this._timer = null
      Promise.resolve(this.tick()).catch(() => {}).finally(() => this._scheduleNext(generation))
    }, this.tickMs)
    if (this._timer && typeof this._timer.unref === 'function') this._timer.unref()
  }

  start() {
    if (this._started) return this
    this._started = true
    const generation = ++this._generation
    this._scheduleNext(generation)
    return this
  }

  stop() {
    this._started = false
    this._generation += 1
    if (this._timer !== null) {
      try { this._clearTimeout(this._timer) } catch { /* ignore */ }
      this._timer = null
    }
    return this
  }
}

export function createNewsScheduler(options = {}) {
  return new NewsScheduler(options)
}

export default {
  NewsScheduler,
  createNewsScheduler,
  selectDueNewsSlot,
  normalizeNewsTimes,
  normalizeNewsPlayed,
  normalizeNewsSettings,
  pruneNewsPlayed,
  formatNews,
  todayKey,
  parseNewsTime,
  DEFAULT_NEWS_TIMES,
  NEWS_GRACE_MINUTES,
  NEWS_ERROR_MESSAGES,
}
