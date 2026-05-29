import { defineStore } from 'pinia'
import dayjs from 'dayjs'
import { calendarDB } from '@/db'
import { syncFromBackend } from '@/db/sync'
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
     * 计算每个日期有几个事件，用于日历格子上标圆点。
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

    /** 从后端全量同步到本地 IndexedDB */
    async syncDatabase() {
      this.synced = false
      this.syncError = null
      const result = await syncFromBackend()
      if (result.success) {
        this.synced = true
        // 同步后刷新当前视图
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

    /** 获取当月日历富化数据（农历、节气、节假日），带缓存 */
    async fetchEnrichment() {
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

    // ─── 事件变更（API + 本地 DB 双写） ─────────────────────

    /** 创建事件：先写后端，成功后同步到本地 DB 并刷新视图 */
    async createEvent(data) {
      const res = await apiCreateEvent(data)
      const newEvent = res.data
      if (newEvent) {
        // 写入本地数据库
        await calendarDB.putEvent(newEvent)
        // 刷新视图
        this.fetchDayEvents(this.selectedDate)
        this.fetchMonthEvents()
      }
      return res
    },

    /** 更新事件：先写后端，成功后同步到本地 DB 并刷新视图 */
    async updateEvent(id, data) {
      const res = await apiUpdateEvent(id, data)
      const updatedEvent = res.data
      if (updatedEvent) {
        // 写入本地数据库
        await calendarDB.putEvent(updatedEvent)
        // 刷新视图
        this.fetchDayEvents(this.selectedDate)
        this.fetchMonthEvents()
      }
      return res
    },

    /** 删除事件：先删后端，成功后删本地 DB 并刷新视图 */
    async deleteEvent(id) {
      const res = await apiDeleteEvent(id)
      // 从本地数据库删除
      await calendarDB.removeEvent(id)
      // 刷新视图
      this.fetchDayEvents(this.selectedDate)
      this.fetchMonthEvents()
      return res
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

    /** [Day3] 收到 SSE 提醒时记入历史（去重靠 id+时间，简单封顶 20 条） */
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

    /** 拉取一份报告；范围由调用方（面板）算好传入，缺省时后端按未来7天兜底 */
    async runAgenda({ start_date, end_date } = {}) {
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

    /** 加载有火车站的城市列表（打开面板时调用一次） */
    async fetchTrainCities() {
      if (this.trainCities.length) return  // 已加载
      try {
        const res = await getTrainCities()
        this.trainCities = res.data || []
      } catch { /* 拦截器已 toast */ }
    },

    /** 加载某城市的火车站列表（选城市时调用，带缓存） */
    async fetchStationsForCity(city) {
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
      if (!from_station || !to_station) return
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
