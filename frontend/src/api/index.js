import axios from 'axios'
import { ElMessage } from 'element-plus'

// dev 走 vite 代理（/api → 127.0.0.1:8000）
// Electron（file://）直连本地后端；浏览器/手机/平板访问时走同源 /api，由部署端反向代理到后端
const IS_FILE = typeof window !== 'undefined' && window.location.protocol === 'file:'
const API_BASE = import.meta.env.DEV ? '/api' : (IS_FILE ? 'http://127.0.0.1:8000/api' : '/api')

const http = axios.create({
  baseURL: API_BASE,
  timeout: 10000,
})

// ---- 响应拦截器：统一错误处理 ----
http.interceptors.response.use(
  (res) => {
    // 后端统一返回 { status, message, data }
    if (res.data.status === 'error') {
      ElMessage.error(res.data.message || '操作失败')
      return Promise.reject(res.data)
    }
    return res.data // 直接返回 { status, message, data }
  },
  (err) => {
    // [Day3] 时段冲突：不弹错误 toast，交给 EventForm 弹确认
    if (err.response?.status === 409) return Promise.reject(err)

    // 静默请求（如「尽力同步后端」）：本地已是真相，失败不弹全局提示，仅交给调用方
    if (err.config?.silent) return Promise.reject(err)

    // 网络错误 / 后端 4xx 5xx（HTTPException detail）
    const msg =
      err.response?.data?.detail?.message ||
      err.response?.data?.message ||
      '网络异常，请稍后重试'
    ElMessage.error(msg)
    return Promise.reject(err)
  },
)

// ---- 事件接口 ----

/** 获取全部事件（用于数据库同步 / 后端探活）。
 *  默认 silent：这是后台自动请求，失败由调用方走本地 IndexedDB 兜底，
 *  不应在后端冷启动/重启时反复弹「网络异常」打扰用户（探活会重试数十次）。 */
export const getAllEvents = (config = {}) =>
  http.get('/events', { silent: true, ...config })

/** 查单个事件 */
export const getEventById = (id) =>
  http.get(`/events/${id}`)

/** 查某天事件 */
export const getEventsByDate = (date) =>
  http.get('/events', { params: { date } })

/** 查某月事件（日历标记用） */
export const getEventsByMonth = (year, month) =>
  http.get('/events', { params: { year, month } })

/** 创建事件 */
export const createEvent = (data, force = false, silent = false) =>
  http.post('/events', data, { params: force ? { force: true } : {}, silent })

/** 修改事件 */
export const updateEvent = (id, data, force = false, silent = false) =>
  http.put(`/events/${id}`, data, { params: force ? { force: true } : {}, silent })

/** 删除事件 */
export const deleteEvent = (id, silent = false) =>
  http.delete(`/events/${id}`, { silent })

/** 搜索事件（按关键词，可选附加日期） */
export const searchEvents = (keyword, date) =>
  http.get('/events', { params: { keyword, date } })

/** 获取某月日历富化数据（农历、节气、节假日）。后台自动加载，失败静默（本地仍可显示日期）。 */
export const getCalendarEnrichment = (year, month) =>
  http.get(`/events/enrich/${year}/${month}`, { silent: true })

// ---- 语音接口（Day3 统一管道） ----

/**
 * 上传音频 → 结构化参数（一次请求完成全链路）
 *
 * 后端自动完成：ASR → LLM 解析（规则兜底）→ 模糊事件匹配
 *
 * 响应 data 字段：
 *   text        string  识别文本
 *   confidence  number  置信度 0–1
 *   intent      string  "add" | "query" | "delete" | "update"
 *   action      string  prefill_create | show_date | confirm_delete |
 *                       disambiguate_delete | confirm_update |
 *                       disambiguate_update | need_time | not_found
 *   params      object  各 action 对应的参数字典
 *   candidates  array   匹配到的候选事件列表
 *   speech      string  可播报/toast 的文案
 *   ambiguity   string? 歧义说明
 *   method      string  "llm" | "rule"
 *
 * 前端按 action 分支处理：
 *   prefill_create      → openForm(params)
 *   show_date           → fetchAndShowCalendar(params.start_date)
 *   confirm_delete      → showDeleteConfirm(candidates[0], speech)
 *   disambiguate_delete → showPickList(candidates)
 *   confirm_update      → showUpdateConfirm(candidates[0], params, speech)
 *   disambiguate_update → showPickList(candidates)
 *   need_time           → showToast(speech)
 *   not_found           → showToast(speech)
 */
export const recognizeVoice = (audioBlob) => {
  const form = new FormData()
  form.append('file', audioBlob, 'recording.wav')
  return http.post('/voice/recognize', form, {
    // 本地 medium 首次加载/异常短指令的原音频复核可能较慢；超时后录音器会复位。
    timeout: 45000,
  })
}

/** 纯 ASR（语音唤醒专用）：只返回识别文本，空文本不报错、不弹全局提示 */
export const recognizeAsr = (audioBlob) => {
  const form = new FormData()
  form.append('file', audioBlob, 'wake.wav')
  return http.post('/voice/asr', form, {
    timeout: 15000,
  })
}

/**
 * 文本转语音（DashScope qwen3-tts，返回音频 Blob）。
 * voice 为空时使用后端默认音色（Cherry）。
 */
export const synthesizeSpeech = (text, voice) =>
  http.post('/voice/synthesize', voice ? { text, voice } : { text }, {
    responseType: 'blob',
    timeout: 45000,
  })

/**
 * 尝试让 NVDA 屏幕阅读器朗读（盲人用户优先用熟悉的 NVDA 语音）。
 * 返回 { status, message, data:{ spoken, nvda_available } }；
 * data.spoken=true 表示已由 NVDA 接管，前端无需再播自有 TTS。
 */
export const tryNvdaSpeak = (text) =>
  http.post('/voice/nvda-speak', { text })

/**
 * 行程语音专用识别（Day5）。
 * 使用独立的 /recognize-trip 端点，返回扁平 trip 格式。
 * 响应 data：{ action, from_station, to_station, from_city, to_city, date, time, period, speech, method }
 */
export const recognizeTripVoice = (audioBlob) => {
  const form = new FormData()
  form.append('file', audioBlob, 'recording.wav')
  return http.post('/voice/recognize-trip', form, {
    timeout: 30000,
  })
}

// ---- 行程分析接口（Day4） ----

/**
 * 一键 AI 日程分析。
 * payload: { start_date?, end_date?, home_city?, sections? }
 * 响应 data = AgendaReport（见后端 schemas）。
 * 超时放宽到 60s：简报走 LLM，跨多天可能较慢；纯离线（无 key）会走模板，很快。
 * config: 额外 axios 配置（如 { silent: true } 静默错误提示）。
 */
export const analyzeAgenda = (payload = {}, config = {}) =>
  http.post('/agenda/analyze', payload, { timeout: 60000, ...config })

/** 火车票实时查询（Day4 增强） */
/** 火车票查询（慢接口：后端需请求 12306，单天 ~4s，多天并发） */
export const queryTrains = (payload = {}) =>
  http.post('/agenda/query-trains', payload, { timeout: 60000 })

/** 获取有车站/机场的国家列表（中国置顶），供「国家」下拉 */
export const getCountries = (type) =>
  http.get('/stations/countries', { params: type ? { type } : {} })

/** 获取有火车站的城市列表（可按国家过滤） */
export const getTrainCities = (country = '') =>
  http.get('/stations/cities', { params: { type: 'train', ...(country ? { country } : {}) } })

/** 获取某城市的所有火车站（可按国家过滤，避免跨国同名城市混淆） */
export const getStationsByCity = (city, country = '') =>
  http.get(`/stations/by-city/${encodeURIComponent(city)}`, { params: { type: 'train', ...(country ? { country } : {}) } })

/** 获取有机场的城市列表（可按国家过滤） */
export const getAirportCities = (country = '') =>
  http.get('/stations/cities', { params: { type: 'airport', ...(country ? { country } : {}) } })

/** 获取某城市的机场列表（可按国家过滤） */
export const getAirportsByCity = (city, country = '') =>
  http.get(`/stations/by-city/${encodeURIComponent(city)}`, { params: { type: 'airport', ...(country ? { country } : {}) } })

/** 手动刷新全国车站/机场数据（12306 + 民航局） */
export const refreshStationData = () => http.post('/stations/refresh', null, { timeout: 180000 })

/** 机票数据源是否已配置 */
export const getFlightConfig = () => http.get('/flights/config')

/** 查询航班（出发/到达机场三字码 + 日期） */
export const searchFlightsApi = (from, to, date) =>
  http.get('/flights/search', { params: { from, to, date } })

/** 查询航班实时状态（航班号含航司二字码 + 日期，数据源飞常准） */
export const queryFlightStatusApi = (flightNo, date) =>
  http.get('/flights/status', { params: { flightNo, date } })

// ---- 参赛成果统计 ----

/** 作品介绍页实时指标（日程、语音、系统规模） */
/** 成果统计（作品介绍/实时大屏自动轮询；失败保留旧数据，不弹全局错误） */
export const getStatsOverview = () => http.get('/stats/overview', { silent: true })

// ---- 智能助手（LLM Agent） ----

/** 跟智能助手对话。响应 data = { reply, steps, usage, session_id }
 *  lat/lon 可选：前端定位后带上，供「附近搜索 / 导航」工具使用（盲人友好，全程语音）。 */
export const agentChat = (message, sessionId = 'default', location = null, confirmGate = true) =>
  http.post('/agent/chat', {
    message,
    session_id: sessionId,
    confirm_gate: confirmGate,
    ...(location ? { lat: location.lat, lon: location.lon } : {}),
  }, { timeout: 90000 })

/** 清空某个会话的对话历史 */
export const agentReset = (sessionId = 'default') =>
  http.post('/agent/reset', { session_id: sessionId })

// ---- 智能助手会话历史（持久化，桌宠/助手共用同一 session_id）----

/** 历史会话列表（按最近消息倒序）。进助手页自动加载，失败静默（UI 保留空列表/旧数据）。 */
export const listAgentSessions = () => http.get('/agent/sessions', { silent: true })

/** 取某会话全部消息（时间正序）。data = [{id,role,text,created_at,...meta}] */
export const getAgentMessages = (sessionId) =>
  http.get(`/agent/sessions/${encodeURIComponent(sessionId)}/messages`)

/** 新建空会话。data = {id,title,created_at,...} */
export const createAgentSession = (title) =>
  http.post('/agent/sessions', { title: title || '新对话' })

/** 删除会话及其全部消息 */
export const deleteAgentSession = (sessionId) =>
  http.delete(`/agent/sessions/${encodeURIComponent(sessionId)}`)

/** 重命名会话 */
export const renameAgentSession = (sessionId, title) =>
  http.patch(`/agent/sessions/${encodeURIComponent(sessionId)}`, { title })

/** 把阅读器提取的网页正文提炼成 2~4 个口语要点（关键数据用【】标注），供朗读。 */
export const summarizePage = (text, exclude = '') =>
  http.post('/agent/summarize-page', { text, exclude }, { timeout: 30000 })

// ---- 屏幕读取（截图 → 视觉模型提取关键信息） ----

/** 把屏幕截图 base64 发给后端视觉模型，返回口语化文本。data = { text } */
export const readScreen = (image, prompt = '', provider = 'zhipu') =>
  http.post('/vision/read-screen', { image, prompt, provider }, { timeout: 45000 })

// ---- LLM 模型状态 / 切换 ----

/** 查询当前 LLM 供应商/模型及可用列表。定时轮询，失败静默（避免后端重启时反复弹网络错误）。 */
export const getLlmStatus = () => http.get('/llm/status', { silent: true })

/** 切换 LLM 供应商（即时生效，重启后恢复 .env 默认）。provider ∈ available */
export const switchLlm = (provider) => http.post('/llm/switch', { provider })

