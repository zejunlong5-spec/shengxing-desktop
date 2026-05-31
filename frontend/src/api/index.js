import axios from 'axios'
import { ElMessage } from 'element-plus'

const http = axios.create({
  baseURL: '/api',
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

/** 获取全部事件（用于数据库同步） */
export const getAllEvents = () =>
  http.get('/events')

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
export const createEvent = (data, force = false) =>
  http.post('/events', data, { params: force ? { force: true } : {} })

/** 修改事件 */
export const updateEvent = (id, data, force = false) =>
  http.put(`/events/${id}`, data, { params: force ? { force: true } : {} })

/** 删除事件 */
export const deleteEvent = (id) => http.delete(`/events/${id}`)

/** 搜索事件（按关键词，可选附加日期） */
export const searchEvents = (keyword, date) =>
  http.get('/events', { params: { keyword, date } })

/** 获取某月日历富化数据（农历、节气、节假日） */
export const getCalendarEnrichment = (year, month) =>
  http.get(`/events/enrich/${year}/${month}`)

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
    timeout: 30000,
  })
}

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
 */
export const analyzeAgenda = (payload = {}) =>
  http.post('/agenda/analyze', payload, { timeout: 60000 })

/** 火车票实时查询（Day4 增强） */
/** 火车票查询（慢接口：后端需请求 12306，单天 ~4s，多天并发） */
export const queryTrains = (payload = {}) =>
  http.post('/agenda/query-trains', payload, { timeout: 60000 })

/** 获取有火车站的城市列表（供前端下拉框） */
export const getTrainCities = () =>
  http.get('/stations/cities', { params: { type: 'train' } })

/** 获取某城市的所有火车站（供车站下拉框） */
export const getStationsByCity = (city) =>
  http.get(`/stations/by-city/${encodeURIComponent(city)}`, { params: { type: 'train' } })

// ---- 行程分析接口（Day4） ----

/**
 * 一键 AI 日程分析。
 * payload: { start_date?, end_date?, home_city?, sections? }
 * 响应 data = AgendaReport（见后端 schemas）。
 * 超时放宽到 60s：简报走 LLM，跨多天可能较慢；纯离线（无 key）会走模板，很快。
 */
export const analyzeAgenda = (payload = {}) =>
  http.post('/agenda/analyze', payload, { timeout: 60000 })

/** 火车票实时查询（Day4 增强） */
/** 火车票查询（慢接口：后端需请求 12306，单天 ~4s，多天并发） */
export const queryTrains = (payload = {}) =>
  http.post('/agenda/query-trains', payload, { timeout: 60000 })

/** 获取有火车站的城市列表（供前端下拉框） */
export const getTrainCities = () =>
  http.get('/stations/cities', { params: { type: 'train' } })

/** 获取某城市的所有火车站（供车站下拉框） */
export const getStationsByCity = (city) =>
  http.get(`/stations/by-city/${encodeURIComponent(city)}`, { params: { type: 'train' } })
