import { defineStore } from 'pinia'
import dayjs from 'dayjs'
import { calendarDB } from '@/db'
import { syncFromBackend } from '@/db/sync'
import { useBackend } from '@/composables/useBackend'
import {
  createEvent as apiCreateEvent,
  updateEvent as apiUpdateEvent,
  deleteEvent as apiDeleteEvent,
  getCalendarEnrichment,
  analyzeAgenda,
  queryTrains,
  getTrainCities,
  getStationsByCity,
} from '@/api'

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
    formVisible: false, // 添加/编辑弹窗
    editingEvent: null, // 正在编辑的事件（null 表示新建）
    voicePrefill: null, // 语音预填数据（供 EventForm 读取后清空）

    // ---- 同步状态 ----
    synced: false,
    syncError: null,
    pendingSync: [],   // 后端离线时积压的写操作 [{op, payload}]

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
    agendaLoading: false,
    agendaReport: null,

    // ---- [Day4 增强] 火车票查询 ----
    trainFromStation: (typeof localStorage !== 'undefined' && localStorage.getItem('trainFromStation')) || '',
    trainToStation: (typeof localStorage !== 'undefined' && localStorage.getItem('trainToStation')) || '',
    trainFromCity: (typeof localStorage !== 'undefined' && localStorage.getItem('trainFromCity')) || '',
    trainToCity: (typeof localStorage !== 'undefined' && localStorage.getItem('trainToCity')) || '',
    trainQueryResults: null,
    trainQueryLoading: false,
    // 下拉框数据
    trainCities: [],                 // 全部有火车站的城市列表
    trainStationsCache: {},          // { "北京": [{station_name, station_code}, ...] }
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
    localEventCount() {
      return state.monthEvents.length // 当月事件数（近似）
    },
  },

  actions: {
    // ─── 数据库同步 ──────────────────────────────────────────

    /** 启动同步：后端在线则合并拉取，离线则直接用本地 */
    async syncDatabase() {
      this.synced = false
      this.syncError = null
      const backend = useBackend()
      await backend.probe()                       // 探活
      if (!backend.online.value) {
        // 离线：直接加载本地，照常用
        await this.fetchDayEvents(this.selectedDate)
        await this.fetchMonthEvents()
        return { success: false, offline: true, count: await calendarDB.count() }
      }
      const result = await syncFromBackend()      // 在线：按 updated_at 合并
      if (result.success) {
        this.synced = true
        this.fetchDayEvents(this.selectedDate)
        this.fetchMonthEvents()
        this.fetchEnrichment()
      } else {
        this.syncError = result.error?.message || '同步失败'
      }
      return result
    },

    // ─── 数据加载（从本地 IndexedDB 读取） ──────────────────

    async fetchDayEvents(date) {
      this.selectedDate = date
      this.loading = true
      try {
        this.dayEvents = await calendarDB.getEventsByDate(date)
      } catch (err) {
        console.error('[store] 查询日事件失败：', err)
        this.dayEvents = []
      } finally {
        this.loading = false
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

    /** 获取当月日历富化数据（农历、节气、节假日），带缓存。后端离线则跳过。 */
    async fetchEnrichment() {
      const backend = useBackend()
      if (!backend.online.value) { this.enrichment = {}; return }
      const key = `${this.viewYear}-${this.viewMonth}`
      if (this.enrichmentKey === key) return // 已缓存
      try {
        const res = await getCalendarEnrichment(this.viewYear, this.viewMonth)
        this.enrichment = res.data || {}
        this.enrichmentKey = key
      } catch (err) {
        console.error('[store] 获取富化数据失败：', err)
        this.enrichment = {}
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
    async createEvent(data) {
      const event = makeLocalEvent(data)          // 前端生成 id + 三个口子
      await calendarDB.putEvent(event)            // ① 本地为真相
      this.fetchDayEvents(this.selectedDate)      // ② 立即刷新视图
      this.fetchMonthEvents()

      // ③ 尽力推后端（在线才推；失败不影响本地，入待同步队列）
      this._pushToBackend('create', event)
      return { data: event }                      // 保持原返回结构（res.data）
    },

    /** 更新：先改本地，再尽力推后端 */
    async updateEvent(id, data) {
      const cur = await calendarDB.getEventById(id)
      if (!cur) return { data: null }
      const event = { ...cur, ...data, updated_at: nowISO() }  // 刷新 updated_at
      // 改了日期/时间 → 重置 reminded（与后端 Day1 行为一致）
      if (data.event_date !== undefined || data.event_time !== undefined) {
        event.reminded = false
      }
      await calendarDB.putEvent(event)
      this.fetchDayEvents(this.selectedDate)
      this.fetchMonthEvents()
      this._pushToBackend('update', event)
      return { data: event }
    },

    /** 删除：先删本地，再尽力推后端 */
    async deleteEvent(id) {
      await calendarDB.removeEvent(id)
      this.fetchDayEvents(this.selectedDate)
      this.fetchMonthEvents()
      this._pushToBackend('delete', { id })
      return { data: { id } }
    },

    /** 内部：尽力把写操作推后端；后端离线则入待同步队列，吞掉错误 */
    async _pushToBackend(op, payload) {
      const backend = useBackend()
      if (!backend.online.value) {
        this.pendingSync.push({ op, payload })
        this.synced = false
        return
      }
      try {
        if (op === 'create') await apiCreateEvent(payload)
        else if (op === 'update') await apiUpdateEvent(payload.id, payload)
        else if (op === 'delete') await apiDeleteEvent(payload.id)
        this.synced = true
      } catch (err) {
        this.pendingSync.push({ op, payload })   // 推失败也不影响本地
        this.synced = false
      }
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
      this.viewYear = now.year()
      this.viewMonth = now.month() + 1
      this.fetchDayEvents(now.format('YYYY-MM-DD'))
      this.fetchMonthEvents()
      this.fetchEnrichment()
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
      this.homeCity = (city || '').trim() || '北京'
      try { localStorage.setItem('homeCity', this.homeCity) } catch { /* 隐私模式忽略 */ }
    },

    openAgenda() { this.agendaVisible = true },
    closeAgenda() { this.agendaVisible = false },

    /** 拉取一份报告；范围由调用方（面板）算好传入。后端离线则静默跳过。 */
    async runAgenda({ start_date, end_date } = {}) {
      const backend = useBackend()
      if (!backend.online.value) { this.agendaReport = null; return }
      this.agendaLoading = true
      try {
        const res = await analyzeAgenda({ start_date, end_date, home_city: this.homeCity })
        this.agendaReport = res.data
      } catch {
        // 拦截器已 toast；保留上一次报告，避免面板闪空
      } finally {
        this.agendaLoading = false
      }
    },

    // ─── [Day4 增强] 火车票查询 ───────────────────────────────

    /** 加载有火车站的城市列表（打开面板时调用一次）。后端离线则跳过。 */
    async fetchTrainCities() {
      const backend = useBackend()
      if (!backend.online.value) return
      if (this.trainCities.length) return  // 已加载
      try {
        const res = await getTrainCities()
        this.trainCities = res.data || []
      } catch { /* 拦截器已 toast */ }
    },

    /** 加载某城市的火车站列表（选城市时调用，带缓存）。后端离线则返回空。 */
    async fetchStationsForCity(city) {
      const backend = useBackend()
      if (!backend.online.value) return []
      if (!city) return []
      if (this.trainStationsCache[city]) return this.trainStationsCache[city]
      try {
        const res = await getStationsByCity(city)
        const stations = res.data || []
        this.trainStationsCache[city] = stations
        return stations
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
    },

    async runTrainQuery({ from_station, to_station, start_date, end_date } = {}) {
      const backend = useBackend()
      if (!backend.online.value || !from_station || !to_station) return
      this.trainQueryLoading = true
      this.setTrainStations(from_station, to_station)
      try {
        const res = await queryTrains({ from_station, to_station, start_date, end_date })
        this.trainQueryResults = res.data
      } catch {
        // 拦截器已 toast
      } finally {
        this.trainQueryLoading = false
      }
    },
  },
})
