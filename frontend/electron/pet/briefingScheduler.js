// 每日简报调度纯逻辑：不请求接口、不操作 DOM、不依赖桌宠 main.js。
// 时间使用运行环境的本地时区，日期键统一为 YYYY-MM-DD。

export const BRIEFING_SETTINGS_KEY = 'shengxing.dailyBriefing.v1'
export const BRIEFING_STORAGE_KEY = BRIEFING_SETTINGS_KEY
export const DEFAULT_BRIEFING_TIME = '08:30'
export const DEFAULT_BRIEFING_TICK_MS = 30_000

export const DEFAULT_BRIEFING_SETTINGS = Object.freeze({
  enabled: false,
  time: DEFAULT_BRIEFING_TIME,
  lastAutoDate: null,
})

const DATE_KEY_RE = /^(\d{4})-(\d{2})-(\d{2})$/
const TIME_RE = /^(\d{2}):(\d{2})$/

export const BRIEFING_ERROR_MESSAGES = Object.freeze({
  fetch: '今日简报暂时无法获取，请稍后再试。',
  speak: '今日简报播报失败，请稍后再试。',
  empty: '今日简报暂时没有可用内容，请稍后再试。',
  general: '今日简报暂时不可用，请稍后再试。',
})

const EMPTY_SCHEDULE_TEXT = '今天没有安排，可以轻松安排自己的时间。'
const MAX_EVENT_COUNT = 3
const MAX_SUMMARY_LENGTH = 180

function pad2(value) {
  return String(value).padStart(2, '0')
}

function toDate(value) {
  return value instanceof Date ? value : new Date(value)
}

function isRecord(value) {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function isErrorEnvelope(value) {
  return isRecord(value) && (
    value.status === 'error'
    || value.success === false
    || value.ok === false
  )
}

function cleanText(value) {
  if (typeof value !== 'string') return ''
  return value.replace(/\s+/g, ' ').trim()
}

function ensureSentence(text) {
  const value = cleanText(text)
  if (!value) return ''
  return /[。！？!?；;]$/.test(value) ? value : `${value}。`
}

function shortenText(value, maxLength = MAX_SUMMARY_LENGTH) {
  const text = cleanText(value)
  if (text.length <= maxLength) return text

  const head = text.slice(0, maxLength)
  const punctuation = Math.max(
    head.lastIndexOf('。'),
    head.lastIndexOf('！'),
    head.lastIndexOf('？'),
    head.lastIndexOf('；'),
  )
  if (punctuation >= 60) return head.slice(0, punctuation + 1)

  const comma = Math.max(head.lastIndexOf('，'), head.lastIndexOf(','))
  if (comma >= 60) return `${head.slice(0, comma)}。`
  return `${head.slice(0, maxLength - 1)}。`
}

/** 本地日期键，例如 2026-12-10；也接受合法的 YYYY-MM-DD 字符串。 */
export function todayKey(date = new Date()) {
  if (typeof date === 'string' && DATE_KEY_RE.test(date)) {
    if (!isValidDateKey(date)) throw new RangeError(`Invalid date key: ${date}`)
    return date
  }
  const d = toDate(date)
  if (Number.isNaN(d.getTime())) throw new RangeError('Invalid date for todayKey')
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`
}

/** 将 HH:MM 转为当天分钟数；非法值返回 null。 */
export function parseBriefingTime(value) {
  if (typeof value !== 'string') return null
  const match = /^(\d{2}):(\d{2})$/.exec(value)
  if (!match) return null
  const hour = Number(match[1])
  const minute = Number(match[2])
  if (hour < 0 || hour > 23 || minute < 0 || minute > 59) return null
  return hour * 60 + minute
}

export function isValidDateKey(value) {
  if (typeof value !== 'string') return false
  const match = DATE_KEY_RE.exec(value)
  if (!match) return false
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  if (year < 1000 || year > 9999 || month < 1 || month > 12 || day < 1) return false
  const d = new Date(year, month - 1, day)
  return d.getFullYear() === year && d.getMonth() === month - 1 && d.getDate() === day
}

/**
 * 本地「今日简报」口令识别。只接受短句，避免把「今天的简报里提到的航班怎么改签」
 * 这类追问误判为立即播报；长句和普通日程问题交给通用 agent。
 */
export function isBriefingCommand(text) {
  const t = String(text || '').replace(/[\s，。！？、,.!?]/g, '')
  if (!t || t.length > 16) return false
  return /^(今日|今天).{0,4}(简报|安排摘要|日程摘要)$/.test(t)
    || /^(听|播放|播报|说一下|说说|来一段|打开).{0,4}(简报|今日简报|每日简报)$/.test(t)
    || /^每日简报$/.test(t)
}

export function isDue(now, time) {
  const target = parseBriefingTime(time)
  if (target === null) return false

  let currentMinutes
  if (typeof now === 'string') {
    currentMinutes = parseBriefingTime(now)
    if (currentMinutes === null) return false
  } else {
    const d = toDate(now)
    if (Number.isNaN(d.getTime())) return false
    currentMinutes = d.getHours() * 60 + d.getMinutes()
  }
  return currentMinutes >= target
}

/** 把任意输入整理成完整、安全的设置；损坏或缺失字段回落到默认值。 */
export function normalizeBriefingSettings(input) {
  let raw = input
  if (typeof raw === 'string') {
    try {
      raw = JSON.parse(raw)
    } catch (_) {
      raw = null
    }
  }
  if (!isRecord(raw)) raw = {}

  return {
    enabled: raw.enabled === true,
    time: parseBriefingTime(raw.time) === null ? DEFAULT_BRIEFING_TIME : raw.time,
    lastAutoDate: isValidDateKey(raw.lastAutoDate) ? raw.lastAutoDate : null,
  }
}

function defaultStorage() {
  try {
    return globalThis.localStorage || null
  } catch (_) {
    return null
  }
}

function storageGet(storage, key) {
  if (!storage) return undefined
  if (typeof storage.getItem === 'function') return storage.getItem(key)
  if (typeof storage.get === 'function') return storage.get(key)
  if (typeof storage === 'object' && key in storage) return storage[key]
  return undefined
}

function storageSet(storage, key, value) {
  if (!storage) return undefined
  if (typeof storage.setItem === 'function') return storage.setItem(key, value)
  if (typeof storage.set === 'function') return storage.set(key, value)
  if (typeof storage === 'object') {
    storage[key] = value
    return undefined
  }
  throw new TypeError('Unsupported briefing settings storage')
}

/**
 * 从 localStorage 样对象、Map 或普通对象读取设置。
 * storage 省略时尝试 globalThis.localStorage；不可用时返回默认设置。
 */
export function loadBriefingSettings(storage = defaultStorage(), key = BRIEFING_SETTINGS_KEY) {
  try {
    const value = storageGet(storage, key)
    if (value === null || value === undefined || value === '') {
      return { ...DEFAULT_BRIEFING_SETTINGS }
    }
    if (typeof value === 'string') {
      try {
        return normalizeBriefingSettings(JSON.parse(value))
      } catch (_) {
        return { ...DEFAULT_BRIEFING_SETTINGS }
      }
    }
    return normalizeBriefingSettings(value)
  } catch (_) {
    return { ...DEFAULT_BRIEFING_SETTINGS }
  }
}

/** 写入完整设置，返回规范化后的副本；storage 为 null 时仅返回设置。 */
export function saveBriefingSettings(
  storage = defaultStorage(),
  settings = DEFAULT_BRIEFING_SETTINGS,
  key = BRIEFING_SETTINGS_KEY,
) {
  const next = normalizeBriefingSettings(settings)
  storageSet(storage, key, JSON.stringify(next))
  return { ...next }
}

function normalizeTickMs(value) {
  const number = Number(value)
  return Number.isFinite(number) && number > 0 ? Math.floor(number) : DEFAULT_BRIEFING_TICK_MS
}

function datePart(value) {
  if (value instanceof Date && !Number.isNaN(value.getTime())) {
    return todayKey(value)
  }
  const text = cleanText(value)
  const match = /^(\d{4}-\d{2}-\d{2})/.exec(text)
  return match ? match[1] : ''
}

function timePart(value) {
  if (value instanceof Date && !Number.isNaN(value.getTime())) {
    return `${pad2(value.getHours())}:${pad2(value.getMinutes())}`
  }
  const text = cleanText(value)
  const match = TIME_RE.exec(text)
  return match ? `${match[1]}:${match[2]}` : ''
}

function eventDate(event) {
  return datePart(event.event_date ?? event.date ?? event.day ?? event.start_date)
}

function eventTime(event) {
  return timePart(event.event_time ?? event.time ?? event.start_time ?? event.start)
}

function eventTitle(event) {
  return cleanText(event.title ?? event.name ?? event.summary ?? event.content)
}

function spokenTime(value) {
  const match = /^(\d{2}):(\d{2})$/.exec(value)
  if (!match) return ''
  const hour = Number(match[1])
  const minute = Number(match[2])
  const period = hour < 6 ? '凌晨'
    : hour < 9 ? '早上'
      : hour < 12 ? '上午'
        : hour < 13 ? '中午'
          : hour < 18 ? '下午' : '晚上'
  const displayHour = hour % 12 || 12
  if (minute === 0) return `${period}${displayHour}点`
  if (minute === 30) return `${period}${displayHour}点半`
  return `${period}${displayHour}点${minute < 10 ? `零${minute}` : minute}分`
}

function unwrapPayload(payload) {
  let current = payload
  for (let depth = 0; depth < 3; depth += 1) {
    if (!isRecord(current)) return current
    const hasDirectContent = current.text !== undefined
      || current.events !== undefined
      || current.briefing !== undefined
      || current.daily_briefing !== undefined
      || current.dailyBriefing !== undefined
      || current.briefs !== undefined
      || current.by_day !== undefined
      || current.days !== undefined
      || current.summary !== undefined
    if (hasDirectContent || current.data === undefined) break

    if (Array.isArray(current.data)) return { events: current.data }
    if (isRecord(current.data)) current = current.data
    else break
  }
  return current
}

function resolveFormatDate(value) {
  let explicit = false
  let raw = value
  if (value && typeof value === 'object' && !(value instanceof Date)) {
    raw = value.today ?? value.date
    explicit = raw !== undefined
  } else if (raw !== undefined) {
    explicit = true
  }

  try {
    if (raw === undefined || raw === null) {
      return { today: todayKey(new Date()), explicit: false }
    }
    return { today: todayKey(raw), explicit }
  } catch (_) {
    return { today: '', explicit }
  }
}

function pickDatedEntry(list, today, explicitDate) {
  const entries = list.filter(isRecord)
  if (!entries.length) return null

  const matching = entries.find((entry) => datePart(entry.date ?? entry.event_date) === today)
  if (matching) return matching

  // 没有日期字段的单条简报无法判断归属，按调用方提供的当前简报处理；
  // 若明确带有其它日期，则不能冒充今天。
  if (entries.length === 1 && !datePart(entries[0].date ?? entries[0].event_date)) {
    return entries[0]
  }

  // 直接传入单条简报且未指定今天时，即使样例日期不是今天也按原数据播报。
  if (!explicitDate && entries.length === 1) return entries[0]
  return null
}

function collectEvents(payload, today, filterDirectDates) {
  let list = null
  let fromDayGroup = false

  if (Array.isArray(payload.events)) {
    list = payload.events
  } else if (isRecord(payload.events) && Array.isArray(payload.events.items)) {
    list = payload.events.items
  } else {
    const groups = Array.isArray(payload.by_day) ? payload.by_day
      : Array.isArray(payload.days) ? payload.days
        : Array.isArray(payload.data_analysis?.by_day) ? payload.data_analysis.by_day : null

    if (groups) {
      let group = groups.find((item) => isRecord(item) && datePart(item.date) === today)
      if (!group && groups.length === 1 && isRecord(groups[0])) group = groups[0]
      // data_analysis.by_day 只有 count/first/last，没有真实日程明细；
      // 此时不能把缺失 items 当成空日程，应继续采用 daily_briefing。
      if (group && (Array.isArray(group.items) || Array.isArray(group.events))) {
        list = Array.isArray(group.items) ? group.items : group.events
        fromDayGroup = true
      }
    }
  }

  if (!list && isRecord(payload.briefing) && Array.isArray(payload.briefing.events)) {
    list = payload.briefing.events
  }
  if (!Array.isArray(list)) return null

  const rawCount = list.length
  const events = []
  let hasOtherDate = false

  for (const item of list) {
    if (!isRecord(item)) continue
    const date = eventDate(item)
    if (today && date && date !== today && (filterDirectDates || fromDayGroup)) {
      hasOtherDate = true
      continue
    }
    events.push(item)
  }

  return { events, rawCount, hasOtherDate, fromDayGroup }
}

function formatEventList(eventData) {
  if (!eventData) return ''
  const valid = eventData.events
    .map((event) => ({ event, title: eventTitle(event), time: eventTime(event) }))
    .filter((item) => item.title)

  if (!valid.length) {
    if (eventData.rawCount === 0 && !eventData.hasOtherDate) return EMPTY_SCHEDULE_TEXT
    return ''
  }

  valid.sort((a, b) => {
    if (!a.time && !b.time) return 0
    if (!a.time) return 1
    if (!b.time) return -1
    return a.time.localeCompare(b.time)
  })

  const shown = valid.slice(0, MAX_EVENT_COUNT)
  const parts = shown.map(({ event, title, time }) => {
    const spokenTimeText = spokenTime(time)
    const cleanTitle = shortenText(title, 60)
    return spokenTimeText ? `${spokenTimeText}，${cleanTitle}` : cleanTitle
  })

  let text = `今天有${valid.length}项安排：${parts.join('；')}`
  if (valid.length > shown.length) text += `；还有${valid.length - shown.length}项`
  return ensureSentence(text)
}

function briefingEntryText(entry) {
  if (typeof entry === 'string') return ensureSentence(shortenText(entry))
  if (!isRecord(entry)) return ''

  const summary = cleanText(entry.summary ?? entry.text ?? entry.content ?? entry.message)
  if (!summary) {
    const onlyTip = Array.isArray(entry.tips) ? cleanText(entry.tips[0]) : ''
    return onlyTip ? ensureSentence(shortenText(onlyTip, 100)) : ''
  }

  let text = shortenText(summary)
  const tips = Array.isArray(entry.tips)
    ? entry.tips.map(cleanText).filter(Boolean)
    : []
  if (tips.length && text.length < 150 && !text.includes(tips[0])) {
    text = `${ensureSentence(text)}${shortenText(tips[0], 90)}`
  }
  return ensureSentence(text)
}

function extractBriefingText(payload, today, explicitDate) {
  const candidates = [
    payload.briefing,
    payload.daily_briefing,
    payload.dailyBriefing,
    payload.brief,
    payload.briefs,
  ].filter((value) => value !== undefined && value !== null)

  let sawEmptyList = false

  for (const candidate of candidates) {
    if (typeof candidate === 'string') {
      const text = briefingEntryText(candidate)
      if (text) return { text, explicitEmpty: false }
      continue
    }
    if (Array.isArray(candidate)) {
      if (!candidate.length) {
        sawEmptyList = true
        continue
      }
      const entry = pickDatedEntry(candidate, today, explicitDate)
      const text = briefingEntryText(entry)
      if (text) return { text, explicitEmpty: false }
      continue
    }
    if (!isRecord(candidate)) continue

    if (Array.isArray(candidate.briefs)) {
      if (!candidate.briefs.length) {
        sawEmptyList = true
        continue
      }
      const entry = pickDatedEntry(candidate.briefs, today, explicitDate)
      const text = briefingEntryText(entry)
      if (text) return { text, explicitEmpty: false }
      continue
    }

    if (Array.isArray(candidate.days)) {
      const entry = pickDatedEntry(candidate.days, today, explicitDate)
      const text = briefingEntryText(entry)
      if (text) return { text, explicitEmpty: false }
      continue
    }

    if (candidate.date && today && candidate.date !== today && explicitDate) continue
    const text = briefingEntryText(candidate)
    if (text) return { text, explicitEmpty: false }
  }

  // 兼容直接传入 { summary, tips } / { text } 的报告对象。
  if (payload !== candidates[0]) {
    const topLevel = briefingEntryText(payload)
    if (topLevel && (payload.summary !== undefined || payload.message !== undefined)) {
      return { text: topLevel, explicitEmpty: false }
    }
  }

  return { text: '', explicitEmpty: sawEmptyList }
}

/**
 * 将真实接口数据整理成简短中文口语。
 *
 * 支持：
 *   { text }
 *   { events: [{ event_date, event_time, title }] }
 *   { briefing: '...' }
 *   { briefing: { briefs: [{ date, summary, tips }] } }
 *   { daily_briefing: { briefs } }
 *   /agenda/analyze 的 { data: { daily_briefing } } 或完整报告。
 *
 * 空日程返回固定中文；无法识别的空对象返回空字符串，由调度器按失败处理，
 * 避免把“响应格式异常”误报成“今天没有安排”。
 */
export function formatBriefing(payload, options = {}) {
  if (typeof payload === 'string') return shortenText(payload, 500)
  if (payload === null || payload === undefined) return ''
  if (isErrorEnvelope(payload)) return ''

  const source = unwrapPayload(payload)
  if (isErrorEnvelope(source)) return ''
  if (!isRecord(source)) return ''

  const explicitText = cleanText(source.text)
  if (explicitText) return shortenText(explicitText, 500)

  const { today, explicit } = resolveFormatDate(options)

  // 调用方直接给出 events 时默认信任这是“今日事件”；调度器显式传日期后，
  // 会剔除带其它日期的事件，防止把明天的安排当成今天播报。
  const eventData = collectEvents(source, today, explicit)
  if (eventData?.events.length || (eventData && !eventData.hasOtherDate)) {
    const text = formatEventList(eventData)
    if (text) return text
  }

  const briefing = extractBriefingText(source, today, explicit)
  if (briefing.text) return briefing.text
  if (briefing.explicitEmpty) return EMPTY_SCHEDULE_TEXT

  // events 明确为空时优先使用确定性空日程文案，不采用可能幻觉的 LLM 摘要。
  if (eventData && eventData.rawCount === 0 && !eventData.hasOtherDate) {
    return EMPTY_SCHEDULE_TEXT
  }
  return ''
}

/**
 * 调度器实现。也可直接使用下方 createBriefingScheduler 工厂。
 */
export class BriefingScheduler {
  constructor(options = {}) {
    this.options = options
    this.now = typeof options.now === 'function' ? options.now : () => new Date()
    this._setTimeout = typeof options.setTimeout === 'function'
      ? options.setTimeout
      : (fn, delay) => globalThis.setTimeout(fn, delay)
    this._clearTimeout = typeof options.clearTimeout === 'function'
      ? options.clearTimeout
      : (timer) => globalThis.clearTimeout(timer)

    this.storage = options.storage === undefined ? defaultStorage() : options.storage
    this.hasGetSettings = typeof options.getSettings === 'function'
    this.hasLoadState = typeof options.loadState === 'function'
    this.hasSaveState = typeof options.saveState === 'function'

    this.tickMs = normalizeTickMs(options.tickMs)
    this._timer = null
    this._started = false
    this._generation = 0
    this._inFlight = false
    this._sessionAutoDate = null
    this._lastSettingsObject = null
    this._pendingPatch = null
    this._persistenceError = null

    let stored = {}
    if (!this.hasGetSettings && !this.hasLoadState) {
      stored = loadBriefingSettings(this.storage)
    }

    const directInitial = {}
    for (const key of ['enabled', 'time', 'lastAutoDate']) {
      if (options[key] !== undefined) directInitial[key] = options[key]
    }
    const initial = options.initialSettings ?? options.settings ?? {}
    this._memorySettings = normalizeBriefingSettings({ ...stored, ...initial, ...directInitial })
    if (isRecord(initial)) this._lastSettingsObject = initial

    if (typeof options.onStateChange === 'function') {
      this.onStateChange = options.onStateChange
    } else {
      this.onStateChange = null
    }

    // 方便调用方解构后直接使用。
    for (const name of [
      'start', 'stop', 'tick', 'check', 'checkNow', 'triggerManual',
      'speakManual', 'updateSettings', 'getSettings', 'getState', 'isRunning', 'dispose',
    ]) {
      this[name] = this[name].bind(this)
    }
  }

  async _readSettings(today) {
    let raw
    if (this.hasGetSettings) {
      raw = await this.options.getSettings()
      if (isRecord(raw)) this._lastSettingsObject = raw
    } else if (this.hasLoadState) {
      raw = await this.options.loadState()
    } else {
      raw = this._memorySettings
    }

    const settings = normalizeBriefingSettings(raw)

    if (this._pendingPatch) {
      let matches = true
      for (const [key, value] of Object.entries(this._pendingPatch)) {
        if (settings[key] !== value) {
          matches = false
          break
        }
      }
      if (matches) {
        this._pendingPatch = null
      } else {
        Object.assign(settings, this._pendingPatch)
      }
    }

    // 即使外部 getSettings/saveState 暂时没有回读新值，当天也不会重复自动播。
    if (today && this._sessionAutoDate === today) settings.lastAutoDate = today
    this._memorySettings = { ...settings }
    return settings
  }

  _mirrorSettings(next) {
    for (const target of [this._lastSettingsObject, this.options.settings]) {
      if (!isRecord(target)) continue
      for (const key of ['enabled', 'time', 'lastAutoDate']) {
        try { target[key] = next[key] } catch (_) { /* 只读对象忽略 */ }
      }
    }
  }

  async _persistSettings(next) {
    if (this.hasSaveState) {
      await this.options.saveState({ ...next })
    } else if (this.storage) {
      saveBriefingSettings(this.storage, next)
    }
    this._mirrorSettings(next)
  }

  /**
   * 合并并持久化设置。内存状态同步更新；返回 Promise，等待外部 saveState 完成。
   * 不传参数时只返回当前设置，也可直接传 { enabled, time, lastAutoDate }。
   */
  updateSettings(patch = {}) {
    const input = typeof patch === 'string' ? { time: patch } : patch
    const source = isRecord(input) ? input : {}
    const next = normalizeBriefingSettings({ ...this._memorySettings, ...source })

    const normalizedPatch = {}
    for (const key of ['enabled', 'time', 'lastAutoDate']) {
      if (Object.prototype.hasOwnProperty.call(source, key)) {
        normalizedPatch[key] = next[key]
      }
    }
    this._pendingPatch = { ...(this._pendingPatch || {}), ...normalizedPatch }
    this._memorySettings = { ...next }
    if (normalizedPatch.lastAutoDate !== undefined) {
      this._sessionAutoDate = next.lastAutoDate && next.lastAutoDate === this._sessionAutoDate
        ? this._sessionAutoDate
        : null
    }
    this._mirrorSettings(next)

    const persistence = this._persistSettings(next)
      .then(() => {
        if (!this.hasGetSettings && !this.hasLoadState) this._pendingPatch = null
        return { ...next }
      })
      .catch((error) => {
        this._persistenceError = error
        this._emit({ status: 'warning', stage: 'persist', error })
        return { ...next }
      })
    return persistence
  }

  getSettings() {
    return { ...this._memorySettings }
  }

  getState() {
    return {
      settings: this.getSettings(),
      running: this._inFlight,
      started: this._started,
      tickMs: this.tickMs,
      persistenceError: this._persistenceError,
    }
  }

  isRunning() {
    return this._inFlight
  }

  _emit(result) {
    if (!this.onStateChange) return
    try {
      const pending = this.onStateChange({ ...result })
      if (pending && typeof pending.catch === 'function') pending.catch(() => {})
    } catch (_) {
      // 外部状态回调失败不能影响播报调度。
    }
  }

  async _notifyError(stage, error, manual) {
    const message = BRIEFING_ERROR_MESSAGES[stage] || BRIEFING_ERROR_MESSAGES.general
    const context = { stage, error, manual, message }
    const speakError = this.options.speakError
    const notify = this.options.notify

    if (typeof speakError === 'function') {
      try {
        await speakError(message, context)
        return
      } catch (_) {
        // 错误播报失败时再尝试普通 notify。
      }
    }

    try {
      if (typeof notify === 'function') {
        await notify(message, context)
      } else if (notify && typeof notify.error === 'function') {
        await notify.error(message)
      }
    } catch (_) {
      // 中文提示失败也不能抛到定时器外。
    }
  }

  async _isBusy() {
    const input = this.options.isBusy
    if (typeof input === 'function') return Boolean(await input())
    if (typeof input === 'boolean') return input
    return false
  }

  async _markAutoPlayed(settings, today) {
    let latest = settings
    try {
      // 播报期间用户可能改过开关或时间，持久化前重新读取，避免旧快照覆盖。
      latest = await this._readSettings(today)
    } catch (_) {
      latest = settings
    }

    const next = { ...latest, lastAutoDate: today }
    this._memorySettings = { ...next }
    this._sessionAutoDate = today
    this._lastPlayedAutoDate = today
    if (this._pendingPatch) delete this._pendingPatch.lastAutoDate
    this._mirrorSettings(next)

    try {
      await this._persistSettings(next)
    } catch (error) {
      // speak 已成功，因此内存去重仍立即生效；持久化失败只记录，不把已完成播报判为失败。
      this._persistenceError = error
      this._emit({ status: 'warning', stage: 'persist', error })
    }
    return next
  }

  async _execute(manual) {
    // 同步加锁：fetch、speak、设置读取和持久化期间都不允许第二次播报进入。
    if (this._inFlight) return { status: 'busy' }
    this._inFlight = true

    let today = null
    let settings = null
    let stage = 'settings'
    let nowValue = null

    try {
      try {
        nowValue = this.now()
      } catch (error) {
        if (!manual) throw error
      }

      if (!manual) {
        today = todayKey(nowValue)
        settings = await this._readSettings(today)

        if (!settings.enabled) return { status: 'disabled' }
        if (!isDue(nowValue, settings.time)) return { status: 'waiting' }
        if (settings.lastAutoDate === today || this._sessionAutoDate === today) {
          return { status: 'already' }
        }
      } else {
        try { today = todayKey(nowValue) } catch (_) { today = null }
      }

      stage = 'busy'
      if (await this._isBusy()) return { status: 'busy' }

      // 取数前的「已获得播报资格」回调：桌宠在此持有语音锁，避免取数期间
      // 用户开始录音；第二次忙碌检查需通过同一回调识别自身持锁。
      if (typeof this.options.onReady === 'function') {
        await this.options.onReady(manual)
      }

      stage = 'fetch'
      if (typeof this.options.fetchBriefing !== 'function') {
        throw new TypeError('fetchBriefing is required')
      }
      const payload = await this.options.fetchBriefing()
      if (isErrorEnvelope(payload)) {
        const error = new Error(cleanText(payload.message) || '简报接口返回失败')
        error.code = 'FETCH_BRIEFING_FAILED'
        throw error
      }
      const text = formatBriefing(payload, { today: today || undefined })
      if (!text) {
        const error = new Error('简报没有可播报的真实内容')
        error.code = 'EMPTY_BRIEFING'
        throw error
      }

      // 取数可能耗时；若期间开始录音、阅读或导航，则不强行插入播报。
      stage = 'busy'
      if (await this._isBusy()) return { status: 'busy' }

      stage = 'speak'
      if (typeof this.options.speak !== 'function') {
        throw new TypeError('speak is required')
      }
      await this.options.speak(text)

      if (!manual) await this._markAutoPlayed(settings, today)

      const result = { status: 'played' }
      this._emit(result)
      return result
    } catch (error) {
      const result = { status: 'error', stage, error }
      this._emit(result)
      // 用户主动取消不是故障，不要再播一条错误提示。
      if (error?.code !== 'BRIEFING_CANCELLED'
          && (stage === 'fetch' || stage === 'speak' || stage === 'settings' || stage === 'busy')) {
        await this._notifyError(stage === 'fetch' && error?.code === 'EMPTY_BRIEFING'
          ? 'empty'
          : stage, error, manual)
      }
      return result
    } finally {
      // 先完成资源释放再放开 _inFlight，避免新一次播报在旧 onEnd 尚未跑完时进入。
      if (typeof this.options.onEnd === 'function') {
        try { await this.options.onEnd(manual) } catch (_) { /* 释放钩子失败不影响调度 */ }
      }
      this._inFlight = false
    }
  }

  /** 检查一次自动简报；可手动调用，不依赖真实计时器。 */
  tick() {
    return this._execute(false)
  }

  /** tick 的语义化别名。 */
  check() {
    return this._execute(false)
  }

  /**
   * 兼容旧调用：checkNow() / checkNow({ manual: true }) 为手动；
   * checkNow({ manual: false }) 等价于自动 tick。
   */
  checkNow(runOptions = {}) {
    const manual = runOptions === true
      || !runOptions
      || (isRecord(runOptions) && runOptions.manual !== false)
    return this._execute(manual)
  }

  /** 手动获取并播报；绕过 enabled、到点判断和当天自动去重，但仍遵守忙碌与并发锁。 */
  triggerManual() {
    return this._execute(true)
  }

  speakManual() {
    return this.triggerManual()
  }

  _scheduleNext(generation) {
    if (!this._started || generation !== this._generation) return

    let timer
    try {
      timer = this._setTimeout(() => {
        if (!this._started || generation !== this._generation) return
        this._timer = null
        Promise.resolve(this.tick())
          .catch(() => {})
          .finally(() => {
            if (this._started && generation === this._generation) {
              this._scheduleNext(generation)
            }
          })
      }, this.tickMs)
    } catch (error) {
      this._started = false
      this._emit({ status: 'error', stage: 'timer', error })
      return
    }

    this._timer = timer
    // Node 测试/命令行中不因为调度定时器阻止进程退出；浏览器无 unref。
    if (timer && typeof timer.unref === 'function') timer.unref()
  }

  /** 启动递归 setTimeout；重复 start 不会产生多条定时循环。 */
  start(intervalMs) {
    let nextInterval = intervalMs
    if (isRecord(intervalMs)) nextInterval = intervalMs.tickMs ?? intervalMs.intervalMs
    if (nextInterval !== undefined) this.tickMs = normalizeTickMs(nextInterval)

    if (this._started && intervalMs === undefined) return this
    if (this._timer !== null) {
      try { this._clearTimeout(this._timer) } catch (_) { /* ignore */ }
      this._timer = null
    }

    this._started = true
    const generation = ++this._generation
    this._scheduleNext(generation)
    return this
  }

  stop() {
    this._started = false
    this._generation += 1
    if (this._timer !== null) {
      try { this._clearTimeout(this._timer) } catch (_) { /* ignore */ }
      this._timer = null
    }
    return this
  }

  dispose() {
    return this.stop()
  }
}

export function createBriefingScheduler(options = {}) {
  return new BriefingScheduler(options)
}

export default {
  BriefingScheduler,
  createBriefingScheduler,
  formatBriefing,
  todayKey,
  parseBriefingTime,
  isValidDateKey,
  isDue,
  isBriefingCommand,
  normalizeBriefingSettings,
  loadBriefingSettings,
  saveBriefingSettings,
  BRIEFING_SETTINGS_KEY,
  BRIEFING_STORAGE_KEY,
  DEFAULT_BRIEFING_TIME,
  DEFAULT_BRIEFING_TICK_MS,
  DEFAULT_BRIEFING_SETTINGS,
  BRIEFING_ERROR_MESSAGES,
}
