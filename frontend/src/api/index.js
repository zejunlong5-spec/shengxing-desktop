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
export const createEvent = (data) => http.post('/events', data)

/** 修改事件 */
export const updateEvent = (id, data) => http.put(`/events/${id}`, data)

/** 删除事件 */
export const deleteEvent = (id) => http.delete(`/events/${id}`)

/** 搜索事件（按关键词，可选附加日期） */
export const searchEvents = (keyword, date) =>
  http.get('/events', { params: { keyword, date } })

/** 获取某月日历富化数据（农历、节气、节假日） */
export const getCalendarEnrichment = (year, month) =>
  http.get(`/events/enrich/${year}/${month}`)

// ---- 语音接口（下午用） ----

/**
 * 上传音频 → 识别文字
 *
 * 响应 data 字段（Day1 RecognizeResponse）：
 *   text          string  识别文本（可能为空字符串）
 *   confidence    number  置信度 0–1
 *   model_used    string  small / base / tiny / none
 *   fallback_used boolean 是否触发了模型降级
 *   warning       string? 需展示给用户的提示（如"置信度偏低"）
 *   action        string  proceed | confirm_required | manual_input
 *   intent        string? 仅 action=proceed 时有值（粗判意图）
 */
export const recognizeVoice = (audioBlob) => {
  const form = new FormData()
  form.append('file', audioBlob, 'recording.wav')
  // 不手动设 Content-Type，让浏览器自动加 boundary 参数
  return http.post('/voice/recognize', form, {
    timeout: 30000, // Whisper 识别可能比较慢
  })
}

/**
 * 文字 → 结构化意图
 *
 * 响应 data 字段（Day1 ParseResult）：
 *   intent     "add" | "query" | "delete" | "update"
 *   add        { date, time, title, description }     仅 intent=add 时非空
 *   query      { start_date, end_date, keyword }      仅 intent=query 时非空
 *   delete     { date, keyword }                       仅 intent=delete 时非空
 *   update     { search_date, keyword, new_date, new_time, new_title }
 *   confidence number  0–1
 *   ambiguity  string? 歧义说明（如"未指定具体年份"）
 *   method     "llm" | "fallback"
 *
 * 注意：后端嵌套结构，前端要根据 intent 取对应子对象。
 */
export const parseVoiceText = (text) =>
  http.post('/voice/parse', { text })
