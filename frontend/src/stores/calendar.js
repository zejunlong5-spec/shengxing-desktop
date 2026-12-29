import { defineStore } from 'pinia'
import dayjs from 'dayjs'
import { calendarDB } from '@/db'
import { syncFromBackend, restoreRemoteEvents } from '@/db/sync'
import { useBackend } from '@/composables/useBackend'
import {
  createEvent as apiCreateEvent,
  updateEvent as apiUpdateEvent,
  deleteEvent as apiDeleteEvent,
  getAllEvents as apiGetAllEvents,
  getCalendarEnrichment,
  analyzeAgenda,
  queryTrains,
  getCountries,
  getTrainCities,
  getStationsByCity,
  getAirportCities,
  getAirportsByCity,
  searchFlightsApi,
  queryFlightStatusApi,
} from '@/api'

// 议程请求序号：快速切换日期区间时，只让最后一次请求写入结果，避免旧响应覆盖新选择
let _agendaReqSeq = 0
let _dayReqSeq = 0          // 日日程查询序号：快速切日期时，旧查询不得覆盖最后选择
let _agendaLastRange = ''   // 上次分析范围；范围变化时清掉旧简报，避免显示上一区间内容
let _syncActive = false     // syncDatabase 防重入（含探活触发的上线回调）
let _onlineUnsub = null     // 「后端上线后补同步+回放队列」订阅的取消函数
let _flushInFlight = false  // pendingSync 回放防重入
let _enrichReqSeq = 0       // 富化数据请求序号：快速翻月时旧响应不得覆盖新月份

// ── 旧数据迁移（一次性）─────────────────────────────────────────────
// 旧版设置里的「我的城市」只写 homeCity，不会同步火车/机票的出发城市；
// 升级后 localStorage 里残留的 trainFromCity（如北京）优先级更高，界面看上去"改了没生效"。
// 首次运行新版时以 homeCity 为准覆盖一次，并打上 sxCityMigrated 标记（之后用户手动改出发城市照常记忆）。
export function migrateLegacyCitySelection() {
  try {
    if (typeof localStorage === 'undefined') return false
    if (localStorage.getItem('sxCityMigrated') === '1') return false
    const hc = (localStorage.getItem('homeCity') || '').trim()
    if (hc) {
      localStorage.setItem('trainFromCity', hc)
      localStorage.setItem('airportFromCity', hc)
    }
    localStorage.setItem('sxCityMigrated', '1')
    return true
  } catch { return false }
}
migrateLegacyCitySelection()
let _trainReqSeq = 0        // 查车次序号：旧响应不得覆盖新查询
let _flightReqSeq = 0       // 查航班序号
let _flightStatusReqSeq = 0 // 航班状态序号

// 后端离线/推送失败时积压的写操作必须持久化：只放内存的话重启即丢，
// 且旧代码从不回放——离线增删改的日程永远到不了后端，智能助手查不到也删不掉。
const PENDING_SYNC_KEY = 'shengxing.pendingSync.v1'
function loadPendingSync() {
  try {
    const arr = JSON.parse(localStorage.getItem(PENDING_SYNC_KEY) || '[]')
    if (!Array.isArray(arr)) return []
    return arr.filter(i => i && ['create', 'update', 'delete'].includes(i.op) && i.payload)
  } catch { return [] }
}
function savePendingSync(queue) {
  try { localStorage.setItem(PENDING_SYNC_KEY, JSON.stringify(queue.slice(-100))) } catch { /* 隐私模式忽略 */ }
}
let _restoreAsking = false  // 恢复确认弹窗是否正在显示（防多次同步重复弹）
let _restoreConfirmHandler = null  // 由 App.vue 注册：(count) => Promise<boolean>，true=恢复

/** 注册「发现后端备份，是否恢复」的 UI 确认器（App.vue 用 ElMessageBox 实现） */
function setRestoreConfirmHandler(fn) {
  _restoreConfirmHandler = typeof fn === 'function' ? fn : null
}

// ── 本地事件工厂：统一补齐三个口子字段 ──────────────────────
function nowISO() { return new Date().toISOString() }
function makeLocalEvent(data) {
  const ts = nowISO()
  return {
    id:          (typeof crypto !== 'undefined' && crypto.randomUUID)
                   ? crypto.randomUUID()
                   : `local-${Date.now()}-${Math.random().toString(36).slice(2)}`,
    user_id:     'local',                       // 口子①
    title:       data.title ?? '',
    description: data.description ?? '',
    event_date:  data.event_date,
    event_time:  data.event_time ?? '09:00',
    category:    data.category ?? 'default',
    reminder:    data.reminder ?? true,
    reminded:    false,
    created_at:  ts,
    updated_at:  ts,                            // 口子③
    backend_id:  data.backend_id ?? null,       // 后端 SQLite 自增 id（删除/更新时用）
  }
}

export const useCalendarStore = defineStore('calendar', {
  state: () => ({
    // ---- 日期状态 ----
    today: dayjs().format('YYYY-MM-DD'),
    selectedDate: dayjs().format('YYYY-MM-DD'), // 当前选中的日期
    viewYear: dayjs().year(), // 日历视图的年
    viewMonth: dayjs().month() + 1, // 日历视图的月（1-12）

    // ---- 事件数据 ----
    dayEvents: [], // 选中日期的事件列表
    monthEvents: [], // 当月所有事件（用于日历上标小圆点）

    // ---- UI 状态 ----
    loading: false,
    voiceState: 'idle', // idle | recording | processing | speaking
    agentPendingMessage: null, // 日程麦克风拆不出时，转交给 AI 对话的文本
    formVisible: false, // 添加/编辑弹窗
    editingEvent: null, // 正在编辑的事件（null 表示新建）
    voicePrefill: null, // 语音预填数据（供 EventForm 读取后清空）

    // ---- 同步状态 ----
    synced: false,
    syncError: null,
    pendingSync: loadPendingSync(),   // 后端离线时积压的写操作 [{op, payload}]，持久化待上线回放

    // ---- 搜索状态 ----
    isSearching: false,       // 是否处于搜索模式
    searchKeyword: '',        // 当前搜索关键词
    searchResults: [],        // 搜索结果列表

    // ---- 日历富化数据 ----
    enrichment: {},           // { "2026-06-01": { lunar, term, holiday, highlight, weekend }, ... }
    enrichmentKey: '',        // 缓存 key，如 "2026-6"，用于判断是否需要重新请求

    // ---- 语音识别确认（Day1 action=confirm_required 时用） ----
    confirmVisible: false,
    pendingRecognition: null, // { text, confidence, warning }

    // ---- 提醒历史（Day3） ----
    reminders: [],          // 最近触发的提醒（最多 20 条，新→旧）

    // ---- 批量确认（Day3 batch_confirm 动作） ----
    batchVisible: false,
    batchAction: null,      // 'delete' | 'update'
    batchCandidates: [],    // 候选事件列表
    batchIndex: 0,          // 当前处理索引
    batchResults: [],       // { id, title, action: 'deleted'|'skipped' }[]

    // ---- [Day4] 行程分析 ----
    homeCity: (typeof localStorage !== 'undefined' && localStorage.getItem('homeCity')) || '北京',
    agendaVisible: false,
    agendaLoading: false,      // 首屏（统计 + 订票计划）加载；本地计算，通常很快
    agendaOffline: false,      // 上次行程分析因后端离线未执行（面板据此给失败提示而非「选择范围」）
    briefingLoading: false,    // 每日简报独立加载（LLM，可能数秒）
    agendaReport: null,

    // ---- [Day4 增强] 火车票查询 ----
    trainFromStation: (typeof localStorage !== 'undefined' && localStorage.getItem('trainFromStation')) || '',
    trainToStation: (typeof localStorage !== 'undefined' && localStorage.getItem('trainToStation')) || '',
    trainFromCity: (typeof localStorage !== 'undefined' && localStorage.getItem('trainFromCity')) || '',
    trainToCity: (typeof localStorage !== 'undefined' && localStorage.getItem('trainToCity')) || '',
    // 机票查询的出发城市（与「我的城市」联动；空时以 homeCity / 列表第一个兜底）
    airportFromCity: (typeof localStorage !== 'undefined' && localStorage.getItem('airportFromCity')) || '',
    // 全局语音 → 已常驻的 AgendaPanel 的显式请求通道；面板按 requestId 防旧响应覆盖。
    tripVoiceRequest: null,
    tripVoiceRequestSeq: 0,
    trainQueryResults: null,
    trainQueryLoading: false,
    // 机票查询
    flightResults: [],
    flightLoading: false,
    flightError: '',
    flightWarning: '',
    flightQueried: false,
    // 航班实时状态（飞常准）
    flightStatus: null,
    flightStatusLoading: false,
    flightStatusError: '',
    flightStatusQueried: false,
    // 下拉框数据
    trainCitiesByCountry: {},        // { 中国: [...], 老挝: [...] } 按国家缓存，出发/目的地互不干扰
    trainCountries: [],              // 有火车站的国家列表（中国置顶）
    trainStationsCache: {},          // { "中国|北京": [{...}, ...] }
    airports: [],                    // 全国机场列表（type=airport）
    airportCitiesByCountry: {},      // { 中国: [...], 日本: [...] }
    airportCountries: [],            // 有机场的国家列表（中国置顶）
    airportStationsCache: {},        // { "日本|Tokyo": [{...}, ...] }
  }),

  getters: {
    /**
     * 计算每个日期有几个事件。
     * 返回: { "2026-06-01": 2, "2026-06-14": 1, ... }
     */
    eventCountMap(state) {
      const map = {}
      for (const e of state.monthEvents) {
        map[e.event_date] = (map[e.event_date] || 0) + 1
      }
      return map
    },

    /** 语音相关操作是否应该禁用 UI */
    isBusy(state) {
      return state.voiceState !== 'idle' || state.confirmVisible
    },

    /** 本地数据库事件总数 */
    localEventCount(state) {
      return state.monthEvents.length // 当月事件数（近似）
    },
  },

  actions: {
    // ─── 数据库同步 ──────────────────────────────────────────

    /** 启动同步：后端在线则合并拉取，离线则直接用本地。
     *  Electron 现在让窗口先显示、后端后台慢启动，因此首次离线时注册一次性
     *  「上线后补同步」，避免后端就绪后仍停留在纯本地状态。 */
    async syncDatabase() {
      if (_syncActive) return { success: false, skipped: true }
      _syncActive = true
      try {
        this.synced = false
        this.syncError = null
        const backend = useBackend()
        // 常驻订阅（不只首次离线时）：运行中掉线再上线也要补同步+回放积压写操作。
        // 本次探活自己触发的上线回调会看到 _syncActive 并跳过，由外层统一收尾。
        if (!_onlineUnsub) {
          _onlineUnsub = backend.onOnline(() => {
            if (!_syncActive) this.syncDatabase()
          })
        }
        await backend.probe()                       // 探活
        if (!backend.online.value) {
          // 离线：直接加载本地，照常用；后端上线后由上面的订阅自动补一次
          await this.fetchDayEvents(this.selectedDate)
          await this.fetchMonthEvents()
          return { success: false, offline: true, count: await calendarDB.count() }
        }
        const result = await syncFromBackend()      // 在线：检查本地/后端状态
        if (result.success) {
          if (result.mode === 'needs-restore-confirm' && Array.isArray(result.remote)) {
            await this._askRestore(result)
          }
          // 回放离线期间积压的增删改（失败保留队列，等下次上线再试，不风暴重试）
          await this.flushPendingSync()
          this.synced = this.pendingSync.length === 0
          await Promise.all([
            this.fetchDayEvents(this.selectedDate),
            this.fetchMonthEvents(),
            this.fetchEnrichment(),
          ])
        } else {
          this.syncError = result.error?.message || '同步失败'
        }
        return result
      } finally {
        _syncActive = false
      }
    },

    /** 本地为空但后端有备份：询问用户是否恢复（App.vue 注册 ElMessageBox）。 */
    async _askRestore(result) {
      if (_restoreAsking) return
      _restoreAsking = true
      try {
        let allow = false
        if (_restoreConfirmHandler) {
          try { allow = await _restoreConfirmHandler(result.remote.length) } catch { allow = false }
        }
        if (allow) {
          const n = await restoreRemoteEvents(result.remote)
          this.synced = true
          this.fetchDayEvents(this.selectedDate)
          this.fetchMonthEvents()
          this.fetchEnrichment()
          return n
        }
        // 用户选择暂不恢复：记录该批备份指纹，避免重复打扰
        try { result.dismiss?.() } catch { /* ignore */ }
        return 0
      } finally {
        _restoreAsking = false
      }
    },

    /** App.vue 启动时注册恢复确认弹窗 */
    registerRestoreConfirm(fn) {
      setRestoreConfirmHandler(fn)
    },

    // ─── 数据加载（从本地 IndexedDB 读取） ──────────────────

    async fetchDayEvents(date) {
      const reqId = ++_dayReqSeq
      this.selectedDate = date
      this.loading = true
      try {
        const events = await calendarDB.getEventsByDate(date)
        // 只允许最后一次日期查询写结果，避免明天的慢查询覆盖今天、导致首页条数/播报串日期。
        if (reqId === _dayReqSeq) this.dayEvents = events
      } catch (err) {
        console.error('[store] 查询日事件失败：', err)
        if (reqId === _dayReqSeq) this.dayEvents = []
      } finally {
        if (reqId === _dayReqSeq) this.loading = false
      }
    },

    async fetchMonthEvents() {
      try {
        this.monthEvents = await calendarDB.getEventsByMonth(
          this.viewYear,
          this.viewMonth
        )
      } catch (err) {
        console.error('[store] 查询月事件失败：', err)
        this.monthEvents = []
      }
    },

    /** 获取当月日历富化数据（农历、节气、节假日）。
     *  策略：先读 localStorage 缓存（0ms 秒出），同时后台请求后端刷新。 */
    async fetchEnrichment() {
      const seq = ++_enrichReqSeq
      const key = `${this.viewYear}-${this.viewMonth}`
      if (this.enrichmentKey === key && Object.keys(this.enrichment).length) return // 已缓存

      // ① 先读 localStorage 缓存（秒显示）
      try {
        const cached = localStorage.getItem(`enrichment:${key}`)
        if (cached) {
          const parsed = JSON.parse(cached)
          if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
            this.enrichment = parsed
            this.enrichmentKey = key
          }
        }
      } catch { /* 隐私模式忽略 */ }

      // ② 后台请求后端刷新（并行，不阻塞）
      const backend = useBackend()
      if (!backend.online.value) return
      try {
        const res = await getCalendarEnrichment(this.viewYear, this.viewMonth)
        if (seq !== _enrichReqSeq) return // 已翻到别的月份，旧响应不覆盖
        const data = (res.data && typeof res.data === 'object' && !Array.isArray(res.data)) ? res.data : {}
        this.enrichment = data
        this.enrichmentKey = key
        try { localStorage.setItem(`enrichment:${key}`, JSON.stringify(data)) } catch {}
      } catch (err) {
        console.error('[store] 获取富化数据失败：', err)
      }
    },

    /** 搜索事件（遍历本地数据库） */
    async searchEvents(keyword, dateStr) {
      this.loading = true
      try {
        return await calendarDB.searchEvents(keyword, dateStr)
      } catch (err) {
        console.error('[store] 搜索事件失败：', err)
        return []
      } finally {
        this.loading = false
      }
    },

    /** 获取所有事件（遍历本地数据库） */
    async getAllEvents() {
      try {
        return await calendarDB.getAllEvents()
      } catch (err) {
        console.error('[store] 获取全部事件失败：', err)
        return []
      }
    },

    /** 按分类筛选事件（遍历本地数据库） */
    async getEventsByCategory(category) {
      try {
        return await calendarDB.getEventsByCategory(category)
      } catch (err) {
        console.error('[store] 按分类查询失败：', err)
        return []
      }
    },

    // ─── 搜索模式 ──────────────────────────────────────────────

    /** 进入搜索模式：执行模糊查询并在列表区展示结果 */
    async enterSearchMode(keyword) {
      if (!keyword.trim()) {
        this.exitSearchMode()
        return
      }
      this.searchKeyword = keyword.trim()
      this.isSearching = true
      this.loading = true
      try {
        this.searchResults = await calendarDB.searchEvents(this.searchKeyword)
      } catch (err) {
        console.error('[store] 搜索失败：', err)
        this.searchResults = []
      } finally {
        this.loading = false
      }
    },

    /** 退出搜索模式：清空搜索状态，恢复当日事件视图 */
    exitSearchMode() {
      this.isSearching = false
      this.searchKeyword = ''
      this.searchResults = []
      this.fetchDayEvents(this.selectedDate)
    },

    // ─── 事件变更（本地为真相，后端尽力同步）─────────────────

    /** 创建：先写本地（立即可见），再尽力推后端 */
    async createEvent(data, opts = {}) {
      const event = makeLocalEvent(data)          // 前端生成 id + 三个口子
      await calendarDB.putEvent(event)            // ① 本地为真相
      this.fetchDayEvents(this.selectedDate)      // ② 立即刷新视图
      this.fetchMonthEvents()

      // ③ 尽力推后端（在线才推；失败不影响本地，入待同步队列上线回放）
      // opts.force：用户已确认时段冲突，推后端时带 force，避免后端 409 后永远同步不上
      this._pushToBackend('create', { ...event, _force: !!opts.force })
      return { data: event }                      // 保持原返回结构（res.data）
    },

    /** 更新：先改本地，再尽力推后端 */
    async updateEvent(id, data, opts = {}) {
      const cur = await calendarDB.getEventById(id)
      if (!cur) return { data: null }
      // 调用方若误带 id/backend_id 不得覆盖本地主键与后端映射
      const { id: _ignoreId, backend_id: _ignoreBid, ...fields } = data || {}
      const event = { ...cur, ...fields, updated_at: nowISO() }  // 刷新 updated_at
      // 改了日期/时间 → 重置 reminded（与后端 Day1 行为一致）
      if (data.event_date !== undefined || data.event_time !== undefined) {
        event.reminded = false
      }
      await calendarDB.putEvent(event)
      this.fetchDayEvents(this.selectedDate)
      this.fetchMonthEvents()
      this._pushToBackend('update', { ...event, _before: cur, _force: !!opts.force })
      return { data: event }
    },

    /** 删除：先删本地，再尽力推后端 */
    async deleteEvent(id) {
      const cur = await calendarDB.getEventById(id)
      await calendarDB.removeEvent(id)
      this.fetchDayEvents(this.selectedDate)
      this.fetchMonthEvents()
      // 用 backend_id 删 SQLite；种子记录的 id 本身就是后端数字 id
      const backendId = cur?.backend_id ?? (/^\d+$/.test(String(cur?.id ?? '')) ? cur.id : null)
      this._pushToBackend('delete', { id, backendId, snapshot: cur })
      return { data: { id } }
    },

    /** 入待同步队列并持久化；同事件同类操作只保留最新一条，避免队列膨胀与旧值覆盖新值。 */
    _queuePending(op, payload) {
      const id = payload?.id
      if (op === 'delete' && payload?.backendId == null && id != null) {
        // 从未同步到后端的事件被删：撤销其排队中的 create/update，无需再通知后端
        const hadCreate = this.pendingSync.some(i => i.op === 'create' && i.payload?.id === id)
        this.pendingSync = this.pendingSync.filter(
          i => !(i.payload?.id === id && (i.op === 'create' || i.op === 'update')))
        if (hadCreate) {
          savePendingSync(this.pendingSync)
          this.synced = this.pendingSync.length === 0
          return
        }
      }
      if (op !== 'delete' && id != null) {
        this.pendingSync = this.pendingSync.filter(i => !(i.op === op && i.payload?.id === id))
      }
      this.pendingSync.push({ op, payload })
      if (this.pendingSync.length > 100) this.pendingSync = this.pendingSync.slice(-100)
      savePendingSync(this.pendingSync)
      this.synced = false
    },

    /**
     * 内部：尽力把写操作推后端。返回 true=后端已确认（或确证无需同步），
     * false=失败已入队（fromQueue 回放时不重复入队，由 flush 保留队首待下次上线）。
     */
    async _pushToBackend(op, payload, opts = {}) {
      const backend = useBackend()
      if (!backend.online.value) {
        if (!opts.fromQueue) this._queuePending(op, payload)
        return false
      }
      try {
        // 本地为真相，后端只是尽力备份：同步失败静默，不弹「网络异常」打扰用户
        if (op === 'create' || op === 'update') {
          // 以本地最新记录为准（排队期间可能又改过）；本地已删则无需同步
          const cur = payload?.id != null ? await calendarDB.getEventById(payload.id) : null
          if (!cur && opts.fromQueue) return true
          const ev = cur || payload
          const fields = {
            title: ev.title,
            description: ev.description,
            event_date: ev.event_date,
            event_time: ev.event_time,
            category: ev.category,
            reminder: ev.reminder,
          }
          let bid = ev.backend_id ?? (/^\d+$/.test(String(ev.id ?? '')) ? Number(ev.id) : null)
          if (op === 'update' && bid == null) bid = await this._resolveBackendId(payload._before || ev)
          if (bid != null) {
            await apiUpdateEvent(bid, fields, !!payload._force, true)
          } else {
            // create，或 update 时后端尚无此记录（离线新建后又改）：按新建推。
            // 回放时先按内容反查，防止上次推送成功但响应丢失造成后端重复记录。
            if (opts.fromQueue) bid = await this._resolveBackendId(ev)
            if (bid != null) {
              if (cur && cur.backend_id !== bid) {
                await calendarDB.putEvent({ ...cur, backend_id: bid })
              }
            } else {
              const res = await apiCreateEvent(fields, !!payload._force, true)
              const newBid = res?.data?.id
              if (newBid != null && ev.id != null) {
                const latest = await calendarDB.getEventById(ev.id)
                if (latest && latest.backend_id !== newBid) {
                  await calendarDB.putEvent({ ...latest, backend_id: newBid })
                }
              }
            }
          }
        } else if (op === 'delete') {
          const bid = payload.backendId ?? await this._resolveBackendId(payload.snapshot)
          if (bid != null) await apiDeleteEvent(bid, true)
        }
        this.synced = this.pendingSync.length === 0
        return true
      } catch (err) {
        // 404：后端已无此记录（可能已被 agent/其他入口删掉），无需重试
        if (err?.response?.status === 404) return true
        // 无响应=后端可能中途挂了：触发探活，让横幅/在线状态及时更新（而不是一直假装在线）
        if (!err?.response) backend.probe()
        if (!opts.fromQueue) this._queuePending(op, payload)
        this.synced = false
        return false
      }
    },

    /** 后端上线后顺序回放积压写操作；任一条失败即停（保序），等下次上线再试。 */
    async flushPendingSync() {
      const backend = useBackend()
      if (!backend.online.value || _flushInFlight || !this.pendingSync.length) return 0
      _flushInFlight = true
      let done = 0
      try {
        while (this.pendingSync.length && backend.online.value) {
          const item = this.pendingSync[0]
          const ok = await this._pushToBackend(item.op, item.payload, { fromQueue: true })
          if (!ok) break
          this.pendingSync.shift()
          savePendingSync(this.pendingSync)
          done += 1
        }
      } finally {
        _flushInFlight = false
        this.synced = this.pendingSync.length === 0
      }
      return done
    },

    /** 解析某条本地事件对应的后端整数 id；老记录无 backend_id 时按内容反查并回填。 */
    async _resolveBackendId(ev) {
      if (!ev) return null
      if (ev.backend_id != null) return ev.backend_id
      if (/^\d+$/.test(String(ev.id ?? ''))) return Number(ev.id)
      try {
        const res = await apiGetAllEvents()
        const rows = res?.data || []
        const t = String(ev.event_time || '').slice(0, 5)
        const hit = rows.find(r =>
          r.title === ev.title &&
          r.event_date === ev.event_date &&
          String(r.event_time || '').slice(0, 5) === t
        )
        if (hit?.id != null && ev.id != null) {
          const cur = await calendarDB.getEventById(ev.id)
          if (cur && cur.backend_id == null) {
            await calendarDB.putEvent({ ...cur, backend_id: hit.id })
          }
          return hit.id
        }
      } catch { /* 后端不可用/查询失败 → 当作无映射，不阻塞本地 */ }
      return null
    },

    // ─── 视图导航 ────────────────────────────────────────────

    goToPrevMonth() {
      if (this.viewMonth === 1) {
        this.viewMonth = 12
        this.viewYear--
      } else {
        this.viewMonth--
      }
      this.fetchMonthEvents()
      this.fetchEnrichment()
    },

    goToNextMonth() {
      if (this.viewMonth === 12) {
        this.viewMonth = 1
        this.viewYear++
      } else {
        this.viewMonth++
      }
      this.fetchMonthEvents()
      this.fetchEnrichment()
    },

    goToToday() {
      const now = dayjs()
      this.today = now.format('YYYY-MM-DD')
      this.viewYear = now.year()
      this.viewMonth = now.month() + 1
      this.fetchDayEvents(this.today)
      this.fetchMonthEvents()
      this.fetchEnrichment()
    },

    /**
     * 跨午夜/系统休眠恢复后的统一日期刷新。
     * 只有仍停留在“旧今天”时才自动切到新今天；用户主动查看的其它日期保持不变。
     */
    refreshCalendarDay(nextToday = dayjs().format('YYYY-MM-DD')) {
      const previousToday = this.today
      if (!nextToday || nextToday === previousToday) return false
      const wasFollowingToday = this.selectedDate === previousToday
      const previous = dayjs(previousToday)
      this.today = nextToday
      if (wasFollowingToday) this.selectedDate = nextToday
      const next = dayjs(nextToday)
      // 月份视图跟随跨月/跨年；同月不重复请求。
      if (this.viewYear !== next.year() || this.viewMonth !== next.month() + 1) {
        this.viewYear = next.year()
        this.viewMonth = next.month() + 1
        this.fetchMonthEvents()
        this.fetchEnrichment()
      }
      if (wasFollowingToday) this.fetchDayEvents(nextToday)
      // 即使选中的是未来日期，也刷新月事件，保证“今天”圆点/提醒数据不陈旧。
      if (!wasFollowingToday && previous.format('YYYY-MM') !== next.format('YYYY-MM')) {
        this.fetchMonthEvents()
      }
      return true
    },

    // ─── 弹窗控制 ────────────────────────────────────────────

    openCreateForm(date = null) {
      this.editingEvent = null
      this.voicePrefill = null
      this.formVisible = true
      if (date) this.selectedDate = date
    },

    openEditForm(event) {
      this.editingEvent = { ...event } // 浅拷贝，避免修改时污染列表
      this.voicePrefill = null
      this.formVisible = true
    },

    /** 语音添加：用解析得到的字段预填 EventForm */
    openVoiceForm(prefill) {
      this.editingEvent = null
      this.voicePrefill = prefill
      this.selectedDate = prefill.event_date
      this.formVisible = true
    },

    /** 语音修改：以编辑模式打开 EventForm，并预填新值 */
    openVoiceUpdateForm(event, newFields) {
      this.editingEvent = { ...event, ...newFields }
      this.voicePrefill = null
      this.formVisible = true
    },

    closeForm() {
      this.formVisible = false
      this.editingEvent = null
      this.voicePrefill = null
    },

    // ─── 语音状态 ────────────────────────────────────────────

    setVoiceState(state) {
      this.voiceState = state
    },

    // 日程区麦克风：解析拆不出时，把原文转交给 AI 对话抽屉理解
    openAgentWithMessage(text) {
      this.agentPendingMessage = text || ''
    },
    clearAgentPendingMessage() {
      this.agentPendingMessage = null
    },

    /** 弹出识别文本确认框（action=confirm_required） */
    openRecognitionConfirm(recognition) {
      this.pendingRecognition = recognition
      this.confirmVisible = true
    },

    closeRecognitionConfirm() {
      this.confirmVisible = false
      this.pendingRecognition = null
    },

    /** 记入提醒历史（封顶 20 条）。reminded 由本地扫描置位，见 useReminder */
    pushReminder(ev) {
      this.reminders.unshift({ ...ev, shownAt: Date.now() })
      if (this.reminders.length > 20) this.reminders.length = 20
    },

    // ─── 批量确认（batch_confirm_delete / batch_confirm_update） ──

    /** 开启批量确认弹窗 */
    startBatchConfirm(candidates, action) {
      this.batchCandidates = candidates
      this.batchAction = action
      this.batchIndex = 0
      this.batchResults = []
      this.batchVisible = true
      // 跳转到关联日期以刷新事件列表
      const date = candidates[0]?.event_date
      if (date) {
        this.selectedDate = date
        this.fetchDayEvents(date)
        const [y, m] = date.split('-')
        this.viewYear = parseInt(y)
        this.viewMonth = parseInt(m)
        this.fetchMonthEvents()
      }
    },

    /** 前进到下一个候选 */
    advanceBatch(result) {
      const current = this.batchCandidates[this.batchIndex]
      if (current) {
        this.batchResults.push({
          id: current.id,
          title: current.title,
          action: result,
        })
      }
      this.batchIndex++
    },

    /** 完成批量处理，关闭弹窗并刷新视图 */
    finishBatch() {
      this.batchVisible = false
      this.batchAction = null
      this.batchCandidates = []
      this.batchIndex = 0
      // 刷新视图
      if (this.selectedDate) {
        this.fetchDayEvents(this.selectedDate)
        this.fetchMonthEvents()
      }
    },

    /** 取消批量处理 */
    cancelBatch() {
      this.batchVisible = false
      this.batchAction = null
      this.batchCandidates = []
      this.batchIndex = 0
      this.batchResults = []
    },

    // ─── [Day4] 行程分析 ───────────────────────────────────────

    setHomeCity(city) {
      const v = (city || '').trim() || '北京'
      this.homeCity = v
      try { localStorage.setItem('homeCity', v) } catch { /* 隐私模式忽略 */ }
      // 「我的城市」= 默认出发地：火车票查询、机票查询的出发城市一起同步，
      // 否则用户在设置里改完，车次/机票面板还按旧城市（默认北京）算。
      this.trainFromCity = v
      try { localStorage.setItem('trainFromCity', v) } catch { /* 隐私模式忽略 */ }
      this.airportFromCity = v
      try { localStorage.setItem('airportFromCity', v) } catch { /* 隐私模式忽略 */ }
      try { localStorage.setItem('sxCityMigrated', '1') } catch { /* 已在用新逻辑，旧数据迁移别再覆盖 */ }
    },

    /** 机票出发城市单独修改时也记住（用户在机场 tab 手动换城市）。 */
    setAirportFromCity(city) {
      const v = (city || '').trim()
      this.airportFromCity = v
      try { localStorage.setItem('airportFromCity', v) } catch { /* 隐私模式忽略 */ }
      try { localStorage.setItem('sxCityMigrated', '1') } catch { /* 同上 */ }
    },

    openAgenda() { this.agendaVisible = true },
    closeAgenda() { this.agendaVisible = false },

    /** 提交全局语音行程参数；AgendaPanel watch 后统一解析、回填并查询。 */
    requestTripVoice(params, speech = '', action = '') {
      const requestId = ++this.tripVoiceRequestSeq
      this.agendaVisible = true
      this.tripVoiceRequest = { requestId, params: { ...params }, speech, action }
      return requestId
    },

    clearTripVoiceRequest(requestId) {
      if (!requestId || this.tripVoiceRequest?.requestId === requestId) {
        this.tripVoiceRequest = null
      }
    },

    /** 拉取一份报告；范围由调用方（面板）算好传入。后端离线则静默跳过。
     *  拆成两个并行请求：
     *   ① analysis+booking：纯本地计算，秒回，先出统计与订票计划（agendaLoading）
     *   ② briefing：LLM 生成，可能数秒，独立 loading，不再拖住整个面板
     *  简报失败不弹全局 toast（silent），保留上一次简报；序号防止旧响应覆盖新范围。 */
    async runAgenda({ start_date, end_date } = {}) {
      const backend = useBackend()
      if (!backend.online.value) { this.agendaReport = null; this.agendaOffline = true; return }
      this.agendaOffline = false
      const s = start_date || dayjs().format('YYYY-MM-DD')
      const e = end_date || s
      const seq = ++_agendaReqSeq

      // 日历唯一真相源是 IndexedDB：把区间内事件随请求传给后端，
      // 避免后端 SQLite 残留副本（如已删除/仅 agent 写过的事件）污染统计与简报。
      let events = []
      try {
        events = (await calendarDB.getAllEvents())
          .filter(ev => ev && ev.event_date >= s && ev.event_date <= e)
      } catch (err) {
        console.error('[store] 读取本地事件用于日程分析失败：', err)
      }

      const base = { start_date: s, end_date: e, home_city: this.homeCity, events }

      // 日期范围变了：旧简报属于上一区间，先移除并进入独立 loading；
      // 同范围刷新则保留旧简报，等新结果回来再替换（避免闪烁）。
      const rangeKey = `${s}~${e}`
      if (rangeKey !== _agendaLastRange && this.agendaReport) {
        this.agendaReport = { ...this.agendaReport, daily_briefing: null }
      }
      _agendaLastRange = rangeKey

      // ① 首屏：统计 + 订票计划（快）
      this.agendaLoading = true
      analyzeAgenda({ ...base, sections: ['analysis', 'booking'] })
        .then((res) => {
          if (seq !== _agendaReqSeq) return
          // 保留已有 briefing（可能是上一范围的），等新简报到达后替换
          this.agendaReport = {
            ...(this.agendaReport || {}),
            ...(res.data || {}),
            daily_briefing: this.agendaReport?.daily_briefing || null,
          }
        })
        .catch(() => { /* 拦截器已 toast；保留上一次报告 */ })
        .finally(() => { if (seq === _agendaReqSeq) this.agendaLoading = false })

      // ② 简报：独立请求、独立 loading、静默错误
      this.briefingLoading = true
      analyzeAgenda({ ...base, sections: ['briefing'] }, { silent: true })
        .then((res) => {
          if (seq !== _agendaReqSeq) return
          const briefing = res.data?.daily_briefing
          if (!briefing) return
          this.agendaReport = {
            ...(this.agendaReport || {}),
            ...(res.data || {}),
          }
        })
        .catch(() => { /* 静默：保留旧简报，不打扰用户 */ })
        .finally(() => { if (seq === _agendaReqSeq) this.briefingLoading = false })
    },

    /** 从 IndexedDB 重新加载当前选中日/当月（agent 回写或跨窗口变更后调用） */
    async reloadEvents() {
      await this.fetchDayEvents(this.selectedDate)
      await this.fetchMonthEvents()
    },

    // ─── [Day4 增强] 火车票查询 ───────────────────────────────

    /** 加载有火车站的国家列表（中国置顶）。后端离线则跳过。
     *  force=true 时强制刷新；国家集合变化（站点数据刷新后）则清空城市/车站缓存，避免残留失效国家。 */
    async fetchTrainCountries(force = false) {
      const backend = useBackend()
      if (!backend.online.value) return
      if (this.trainCountries.length && !force) return
      try {
        const res = await getCountries('train')
        const list = Array.isArray(res.data) ? res.data : []
        const before = this.trainCountries.map((c) => c.name).join(',')
        const after = list.map((c) => c.name).join(',')
        if (before !== after) {
          this.trainCitiesByCountry = {}
          this.trainStationsCache = {}
        }
        this.trainCountries = list
      } catch { /* 拦截器已 toast */ }
    },

    /** 加载指定国家下有火车站的城市列表（按国家缓存）。后端离线则跳过。 */
    async fetchTrainCities(country = '中国') {
      const backend = useBackend()
      if (!backend.online.value) return
      if (this.trainCitiesByCountry[country]?.length) return
      try {
        const res = await getTrainCities(country)
        this.trainCitiesByCountry = { ...this.trainCitiesByCountry, [country]: Array.isArray(res.data) ? res.data : [] }
      } catch { /* 拦截器已 toast */ }
    },

    /** 加载某城市的火车站列表（选城市时调用，按「国家|城市」缓存）。后端离线则返回空。 */
    async fetchStationsForCity(city, country = '中国') {
      const backend = useBackend()
      if (!backend.online.value) return []
      if (!city) return []
      const key = `${country}|${city}`
      if (this.trainStationsCache[key]) return this.trainStationsCache[key]
      try {
        const res = await getStationsByCity(city, country)
        const stations = Array.isArray(res.data) ? res.data : []
        this.trainStationsCache[key] = stations
        return stations
      } catch {
        return []
      }
    },

    /** 加载有机场的国家列表（中国置顶）。后端离线则跳过。
     *  force=true 时强制刷新；国家集合变化则清空机场城市/站点缓存。 */
    async fetchAirportCountries(force = false) {
      const backend = useBackend()
      if (!backend.online.value) return
      if (this.airportCountries.length && !force) return
      try {
        const res = await getCountries('airport')
        const list = Array.isArray(res.data) ? res.data : []
        const before = this.airportCountries.map((c) => c.name).join(',')
        const after = list.map((c) => c.name).join(',')
        if (before !== after) {
          this.airportCitiesByCountry = {}
          this.airportStationsCache = {}
        }
        this.airportCountries = list
      } catch { /* 拦截器已 toast */ }
    },

    /** 加载指定国家下有机场的城市列表（切换到机场模式/换国家时调用，按国家缓存）。 */
    async fetchAirportCities(country = '中国') {
      const backend = useBackend()
      if (!backend.online.value) return
      if (this.airportCitiesByCountry[country]?.length) return
      try {
        const res = await getAirportCities(country)
        this.airportCitiesByCountry = { ...this.airportCitiesByCountry, [country]: Array.isArray(res.data) ? res.data : [] }
      } catch { /* 拦截器已 toast */ }
    },

    /** 加载某城市的机场列表（选城市时调用，按「国家|城市」缓存）。 */
    async fetchAirportsForCity(city, country = '中国') {
      const backend = useBackend()
      if (!backend.online.value) return []
      if (!city) return []
      const key = `${country}|${city}`
      if (this.airportStationsCache[key]) return this.airportStationsCache[key]
      try {
        const res = await getAirportsByCity(city, country)
        const list = Array.isArray(res.data) ? res.data : []
        this.airportStationsCache[key] = list
        return list
      } catch {
        return []
      }
    },

    setTrainStations(from, to) {
      this.trainFromStation = from
      this.trainToStation = to
      try { localStorage.setItem('trainFromStation', from) } catch {}
      try { localStorage.setItem('trainToStation', to) } catch {}
    },

    setTrainCities(fromCity, toCity) {
      this.trainFromCity = fromCity
      this.trainToCity = toCity
      try { localStorage.setItem('trainFromCity', fromCity) } catch {}
      try { localStorage.setItem('trainToCity', toCity) } catch {}
      try { localStorage.setItem('sxCityMigrated', '1') } catch { /* 已在用新逻辑，旧数据迁移别再覆盖 */ }
    },

    async runTrainQuery({ from_station, to_station, start_date, end_date } = {}) {
      if (!from_station || !to_station) return
      const backend = useBackend()
      const seq = ++_trainReqSeq
      if (!backend.online.value) {
        // 离线点查询不能毫无反应，也不能留着上次结果冒充这次的
        this.trainQueryResults = {
          query_status: 'query_failed',
          hint: '连不上本地服务，暂时查不了车次；请确认声行已完整启动后重试',
          days: [],
        }
        return
      }
      this.trainQueryLoading = true
      // from_station/to_station 是接口查询值（城市名或电报码），不一定是下拉框的
      // 车站选择值。不能在这里覆盖 trainFromStation，否则“全市各站”会被写成城市名，
      // 下次面板恢复时又可能静默落到某个具体车站。
      try {
        const res = await queryTrains({ from_station, to_station, start_date, end_date })
        if (seq !== _trainReqSeq) return
        this.trainQueryResults = res.data
      } catch {
        if (seq !== _trainReqSeq) return
        // 失败必须替换旧结果并明说未确认，不能让上次车次看起来像这次查到的
        this.trainQueryResults = {
          query_status: 'query_failed',
          hint: '车次查询失败，未能确认是否有车次；请稍后重试',
          days: [],
        }
      } finally {
        if (seq === _trainReqSeq) this.trainQueryLoading = false
      }
    },

    /** 查询航班（第三方机票 API，按机场三字码 + 日期） */
    async searchFlights(fromCode, toCode, date) {
      const backend = useBackend()
      const seq = ++_flightReqSeq
      if (!backend.online.value) {
        this.flightResults = []
        this.flightWarning = ''
        this.flightQueried = true
        this.flightError = '连不上本地服务，暂时查不了航班；请确认声行已完整启动后重试'
        return
      }
      this.flightLoading = true
      this.flightError = ''
      this.flightWarning = ''
      this.flightResults = []
      this.flightQueried = true
      try {
        const res = await searchFlightsApi(fromCode, toCode, date)
        if (seq !== _flightReqSeq) return
        const d = res.data || {}
        this.flightResults = Array.isArray(d.flights) ? d.flights : []
        if (d.query_status === 'partial_failure') {
          this.flightWarning = d.hint || '部分机场航线查询失败，以下仅覆盖成功返回的组合'
          this.flightError = ''
        } else if (d.query_status === 'query_failed' || d.error) {
          this.flightError = d.error || d.hint || '航班查询失败，未能确认是否有航班'
        } else if (d.hint && this.flightResults.length) {
          this.flightWarning = d.hint
          this.flightError = ''
        } else {
          this.flightError = ''
          this.flightWarning = ''
        }
      } catch {
        if (seq === _flightReqSeq) this.flightError = '机票查询失败，未能确认是否有航班；请稍后重试'
      } finally {
        if (seq === _flightReqSeq) this.flightLoading = false
      }
    },

    /** 查询航班实时状态（航班号含航司二字码 + 日期，飞常准） */
    async queryFlightStatus(flightNo, date) {
      const backend = useBackend()
      const seq = ++_flightStatusReqSeq
      if (!backend.online.value) {
        this.flightStatus = null
        this.flightStatusQueried = true
        this.flightStatusError = '连不上本地服务，暂时查不了航班状态；请确认声行已完整启动后重试'
        return
      }
      this.flightStatusLoading = true
      this.flightStatusError = ''
      this.flightStatus = null
      this.flightStatusQueried = true
      try {
        const res = await queryFlightStatusApi(flightNo, date)
        if (seq !== _flightStatusReqSeq) return
        const d = res.data || {}
        if (d.error) {
          this.flightStatusError = d.error
        } else if (d.hint && !d.detail) {
          // 未配置 key 等友好提示
          this.flightStatusError = d.hint
        } else {
          this.flightStatus = d
        }
      } catch {
        if (seq === _flightStatusReqSeq) this.flightStatusError = '航班状态查询失败，未能确认航班动态；请稍后重试'
      } finally {
        if (seq === _flightStatusReqSeq) this.flightStatusLoading = false
      }
    },
  },
})
