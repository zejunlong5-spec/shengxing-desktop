import axios from 'axios'
import { ElMessage } from 'element-plus'

// dev 走 vite 代理（/api → 127.0.0.1:8000）
// Electron（file://）直连本地后端；浏览器/手机/平板访问时走同源 /api，由部署端反向代理到后端
const IS_FILE = typeof window !== 'undefined' && window.location.protocol === 'file:'
export const API_BASE = String(import.meta.env.VITE_API_BASE || '').replace(/\/+$/, '')
  || (import.meta.env.DEV ? '/api' : (IS_FILE ? 'http://127.0.0.1:8000/api' : '/api'))

const http = axios.create({
  baseURL: API_BASE,
  timeout: 10000,
})

// 后端冷启动时多个自动请求可能同时失败；相同的无响应网络错误只提示一次。
const NETWORK_TOAST_DEDUPE_MS = 1500
let lastNetworkToastAt = -Infinity

// 启动期静默窗口：Electron 冷启动后端需 3-5 秒（import MediaPipe 等重依赖），
// 窗口内所有自动请求失败都不弹红色 toast — 10 秒足够后端起来。
// 只有 generic network failure（不是用户主动操作的 4xx/5xx）才静默。
const BOOT_SILENCE_MS = 10_000
const APP_STARTED_AT = Date.now()

// ---- 响应拦截器：统一错误处理 ----
http.interceptors.response.use(
  (res) => {
    // 后端统一返回 { status, message, data }
    if (res.data?.status === 'error') { // 空/非对象响应别在拦截器里抛 TypeError 把成功变失败
      if (!res.config?.silent) ElMessage.error(res.data.message || '操作失败')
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
    const detail = err.response?.data?.detail
    const msg =
      (typeof detail === 'string' && detail) ||
      detail?.message ||
      err.response?.data?.message ||
      '网络异常，请稍后重试'
    const genericNetworkFailure = !err.response && msg === '网络异常，请稍后重试'
    const now = Date.now()

    // 🎯 关键修复：启动期前 10 秒内的 generic network failure 不弹 toast
    if (genericNetworkFailure && now - APP_STARTED_AT < BOOT_SILENCE_MS) {
      return Promise.reject(err)  // 静默 reject，让 useBackend.probe() 的重试机制接管
    }

    if (!genericNetworkFailure || now - lastNetworkToastAt >= NETWORK_TOAST_DEDUPE_MS) {
      ElMessage.error(msg)
      if (genericNetworkFailure) lastNetworkToastAt = now
    }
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

/** 纯 ASR（唤醒/聊天指令）：不跑日程 NLP，空文本也不弹全局错误。 */
export const recognizeAsr = (audioBlob, timeout = 45000) => {
  const form = new FormData()
  form.append('file', audioBlob, 'recording.wav')
  return http.post('/voice/asr', form, { timeout })
}

/** 低延迟 Vosk 转写，仅用于停止口令快速通道；普通提问仍走 Whisper。 */
export const recognizeAsrPartial = (audioBlob) => {
  const form = new FormData()
  form.append('file', audioBlob, 'recording.wav')
  return http.post('/voice/asr-partial', form, {
    params: { detect_stop: 0 },
    timeout: 12000,
  })
}

/**
 * 文本转语音（DashScope qwen3-tts，返回音频 Blob）。
 * voice 为空时使用后端默认音色（Cherry）。
 */
export const synthesizeSpeech = (text, voice, config = {}, opts = {}) => {
  // 朗读语速：设置面板写入 localStorage.tts_rate（如 '+50%'），后端要 float 倍数（0.5–2.0）
  const RATE_MAP = { '-25%': 0.75, '+0%': 1, '+25%': 1.25, '+50%': 1.5, '+75%': 1.75, '+100%': 2 }
  let rate = 1
  try {
    rate = RATE_MAP[localStorage.getItem('tts_rate') || '+0%'] ?? 1
  } catch { /* 非浏览器环境用默认速度 */ }
  // preferLocal：识物/表情/手势这类要「识别到就马上说」的短句，让后端优先本地 SAPI（~0.7s 出声），
  // 不等 edge-tts（实测网络慢时要 7~11 秒，听起来就像没播报）
  const body = voice
    ? { text, voice, rate, ...(opts.preferLocal ? { prefer_local: true } : {}) }
    : { text, rate, ...(opts.preferLocal ? { prefer_local: true } : {}) }
  return http.post('/voice/synthesize', body, {
    responseType: 'blob',
    timeout: 45000,
    ...config,
  })
}

/**
 * 尝试让 NVDA 屏幕阅读器朗读（盲人用户优先用熟悉的 NVDA 语音）。
 * 返回 { status, message, data:{ spoken, nvda_available } }；
 * data.spoken=true 表示已由 NVDA 接管，前端无需再播自有 TTS。
 */
export const tryNvdaSpeak = (text, owner = 'main', requestId = null, config = {}) =>
  http.post('/voice/nvda-speak', {
    text,
    ...(requestId ? { owner, request_id: requestId } : {}),
  }, config)

/** 停止属于指定请求的 NVDA 朗读；旧请求的迟到取消不会停掉新声音。 */
export const cancelNvdaSpeech = (owner = 'main', requestId = null, releaseOnly = false) =>
  http.post('/voice/nvda-cancel', requestId ? { owner, request_id: requestId, release_only: releaseOnly } : null, {
    silent: true,
    timeout: 1500,
  })

/**
 * 行程语音专用识别（Day5）。
 * 使用独立的 /recognize-trip 端点，返回扁平 trip 格式。
 * 响应 data：{ action, from_station, to_station, from_city, to_city, date, time, period, speech, method }
 */
export const recognizeTripVoice = (audioBlob, mode = 'train') => {
  const form = new FormData()
  form.append('file', audioBlob, 'recording.wav')
  return http.post('/voice/recognize-trip', form, {
    params: { mode },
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

/** 联网搜索并由 LLM 汇总今日综合热点；慢请求，失败由调用方在设置区内说明。 */
export const getNewsHotspots = (config = {}) =>
  http.get('/news/hotspots', { timeout: 55000, silent: true, ...config })

/** 火车票实时查询（Day4 增强） */
/** 火车票查询（慢接口：后端需请求 12306，单天 ~4s，多天并发） */
export const queryTrains = (payload = {}) =>
  http.post('/agenda/query-trains', payload, { timeout: 60000 })

/** 获取有车站/机场的国家列表（中国置顶），供「国家」下拉 */
export const getCountries = (type) =>
  http.get('/stations/countries', { params: type ? { type } : {} })

/** 按类型/关键词搜索站点；机场下拉用于未选城市时的全局检索。 */
export const listStations = (params = {}) =>
  http.get('/stations', { params, silent: true })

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

/** 将语音/手工输入解析为标准站点（city/station/ambiguous/not_found） */
export const resolveStation = (name, type = 'train', params = {}) =>
  http.get('/stations/resolve', { params: { name, type, ...params } })

/** 手动刷新全国车站/机场数据（12306 + 民航局） */
export const refreshStationData = () => http.post('/stations/refresh', null, { timeout: 180000 })

/** 机票数据源是否已配置 */
export const getFlightConfig = () => http.get('/flights/config')

/** 查询航班（出发/到达机场三字码 + 日期）。
 *  后端上游单次调用超时 15s、多机场组合更久；前端默认 10s 会先于后端放弃，
 *  把「还在查」误报成查询失败，故与查车次一样放宽到 60s。 */
export const searchFlightsApi = (from, to, date) =>
  http.get('/flights/search', { params: { from, to, date }, timeout: 60000 })

/** 查询航班实时状态（航班号含航司二字码 + 日期，数据源飞常准）。
 *  后端上游超时 25s，前端须等得比它久，否则必然假失败。 */
export const queryFlightStatusApi = (flightNo, date) =>
  http.get('/flights/status', { params: { flightNo, date }, timeout: 35000 })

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

/**
 * SSE 流式对话：逐字推送回复。
 * handlers: { onDelta(piece), onDone(fullResult), onError(errObj) }
 *  - onDelta：每段文本增量（可能是几个字）
 *  - onDone：最终完整结果 { reply, steps, usage, ... }，调用方应用其 reply 回填
 *  - onError：后端 error 帧
 * 正常结束（收到 done）resolve；未收到 done 或连接异常则 reject，由调用方降级。
 */
export const agentChatStream = async (
  message, sessionId = 'default', location = null, confirmGate = true,
  handlers = {}, signal = null,
) => {
  const { onDelta, onDone, onError } = handlers
  const body = {
    message,
    session_id: sessionId,
    confirm_gate: confirmGate,
    ...(location ? { lat: location.lat, lon: location.lon } : {}),
  }
  const resp = await fetch(`${API_BASE}/agent/chat/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    // 传入 AbortSignal：用户点“停止生成”时 abort，前端断开 SSE，
    // 后端 routes/agent.py 的 finally 会 cancel agent 任务并释放会话锁（真停）。
    ...(signal ? { signal } : {}),
  })
  if (!resp.ok || !resp.body) {
    throw new Error(`stream http ${resp.status}`)
  }
  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let evt = ''
  let gotDone = false
  const flush = (frame) => {
    let data = ''
    for (const line of frame.split('\n')) {
      if (line.startsWith('event:')) evt = line.slice(6).trim()
      else if (line.startsWith('data:')) data += line.slice(5).trim()
    }
    if (!evt || !data) return
    try {
      if (evt === 'delta') onDelta?.(JSON.parse(data))
      else if (evt === 'done') { gotDone = true; onDone?.(JSON.parse(data)) }
      else if (evt === 'error') onError?.(JSON.parse(data))
    } catch { /* 单帧解析失败不中断整体流 */ }
  }
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let idx
    while ((idx = buffer.indexOf('\n\n')) !== -1) {
      flush(buffer.slice(0, idx))
      buffer = buffer.slice(idx + 2)
    }
  }
  if (buffer.trim()) flush(buffer)
  if (!gotDone) throw new Error('stream ended without done')
}

/** 清空某个会话的对话历史 */
export const agentReset = (sessionId = 'default') =>
  http.post('/agent/reset', { session_id: sessionId })

/** 只清当前任务槽位/查询结果/待确认写操作，保留聊天历史 */
export const agentClearTask = (sessionId = 'default') =>
  http.post('/agent/clear-task', { session_id: sessionId }, { silent: true })

// ---- 智能助手会话历史（持久化，桌宠/助手共用同一 session_id）----

/** 历史会话列表（按最近消息倒序）。进助手页自动加载，失败静默（UI 保留空列表/旧数据）。 */
export const listAgentSessions = () => http.get('/agent/sessions', { silent: true })

/** 取某会话全部消息（时间正序）。data = [{id,role,text,created_at,...meta}]
 *  启动恢复/后台广播可传 { silent: true }，避免后端冷启动时自动弹全局错误。 */
export const getAgentMessages = (sessionId, config = {}) =>
  http.get(`/agent/sessions/${encodeURIComponent(sessionId)}/messages`, config)

/** 新建空会话。data = {id,title,created_at,...} */
export const createAgentSession = (title, config = {}) =>
  http.post('/agent/sessions', { title: title || '新对话' }, config)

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

/** 把屏幕截图 base64 发给后端视觉接口。mode='summary' 概括说要点；mode='full' 完整读出屏幕文字（不概括）。data = { text } */
export const readScreen = (image, prompt = '', provider = 'zhipu', mode = 'summary') =>
  http.post(
    '/vision/read-screen',
    { image, prompt, provider, ...(mode && mode !== 'summary' ? { mode } : {}) },
    { timeout: mode === 'full' ? 60000 : 45000 },
  )

/** 识屏：说清屏幕上是什么软件/界面/画面/有什么东西（不逐字念文字）。data = { text, source } */
export const recognizeScreen = (image, provider = 'zhipu') =>
  http.post('/vision/recognize-screen', { image, provider }, { timeout: 45000 })

// ---- LLM 模型状态 / 切换 ----

/** 查询当前 LLM 供应商/模型及可用列表。定时轮询，失败静默（避免后端重启时反复弹网络错误）。 */
export const getLlmStatus = () => http.get('/llm/status', { silent: true })

/** 切换 LLM 供应商/模型（即时生效，重启后恢复 .env 默认）。provider ∈ available；model 可选（供应商白名单内，不传回落 .env 默认）。 */
export const switchLlm = (provider, model) =>
  http.post('/llm/switch', model ? { provider, model } : { provider })

// ---- Phase 4: 工作流录制与回放 ----

/** 开始录制 */
export const workflowStart = (name, description = '') =>
  http.post('/workflow/start', { name, description })

/** 停止录制 */
export const workflowStop = () => http.post('/workflow/stop')

/** 录制状态（1 秒轮询，失败静默：否则后端中途挂掉会每两秒弹一次错误 toast 刷屏） */
export const workflowStatus = () => http.get('/workflow/status', { silent: true })

/** 列出所有工作流 */
export const workflowList = (limit = 50) => http.get('/workflow/list', { params: { limit } })

/** 查看详情（含 steps） */
export const workflowGet = (id) => http.get(`/workflow/${id}`)

/** 删除 */
export const workflowDelete = (id) => http.delete(`/workflow/${id}`)

/** 导出 JSON */
export const workflowExport = (id) => http.get(`/workflow/${id}/export`)

/** 导入 JSON */
export const workflowImport = (json, name = null) =>
  http.post('/workflow/import', { json, ...(name ? { name } : {}) })

/** 回放工作流（慢，可能几秒到几分钟） */
export const workflowPlay = (id, speed = 1.0, stopOnError = false) =>
  http.post(`/workflow/${id}/play`, { speed, stop_on_error: stopOnError }, { timeout: 300000 })

/** 录制+执行一步点击 */
export const workflowRecordClick = (params) =>
  http.post('/workflow/record-click', params || {})

// ---- Phase 6: 手语识别 ----

/** 查询手语 MediaPipe 引擎状态。dev 时会主动探测，失败返回 available=false + error。 */
export const getSignStatus = (config = {}) =>
  http.get('/sign/status', { silent: true, ...config })

/** 把一帧图片（base64 jpeg/png）发给后端检测手部 21 关键点。
 *  classify=true 时同时返回启发式静态手势分类结果。
 *  data.hands[] = [{ handedness, landmarks:[{x,y,z}×21] }]
 *  data.gestures[] = [{ label, zh, finger_extended, confidence }]（classify=true 才有） */
export const detectSignFrame = (frameBase64, classify = true, config = {}) =>
  http.post('/sign/detect', { frame_base64: frameBase64, classify }, {
    timeout: 15000,
    silent: true,  // 实时流里单帧失败不弹全局 toast
    ...config,
  })

/** 取"已完成的一段手语"的识别结果（后端 30 帧序列模型，31 类）。
 *  data.new_signs[] = [{ gesture, zh, confidence, frames, duration_ms, source, top3 }]
 *  data.sentence    = 已拼接的中文句子
 *  data.current_sign / data.total_completed
 *  注意：这是"消费型"接口，取走的 sign 不会重复返回。 */
export const getSignSequence = (config = {}) =>
  http.get('/sign/sequence', { timeout: 10000, silent: true, ...config })

/** 清空手语序列缓冲（开始新一段对话时调用）。 */
export const resetSignSequence = (config = {}) =>
  http.post('/sign/sequence/reset', {}, { timeout: 10000, silent: true, ...config })

