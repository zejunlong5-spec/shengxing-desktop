// 浏览器预览用的最小 mock 后端（仅本地开发预览，不参与正式运行）。
// 提供渲染层首屏与四个主要页面需要的最小只读数据：
//   日程列表 / 日历富化 / 统计概览 / 助手会话与历史 / 健康检查
// 启动：node preview/mockApiServer.mjs   （默认 127.0.0.1:8000）
import http from 'node:http'

const PORT = Number(process.env.PREVIEW_API_PORT || 8000)
const HOST = process.env.PREVIEW_API_HOST || '127.0.0.1'

// ── 日期工具：全部相对「今天」生成，避免预览数据过期 ──────────
const pad = (n) => String(n).padStart(2, '0')
const fmt = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
const shift = (days) => {
  const d = new Date()
  d.setDate(d.getDate() + days)
  return fmt(d)
}
const nowISO = () => new Date().toISOString()
const TODAY = shift(0)

// ── 演示日程：覆盖今天、明天与本周，便于看日历圆点和列表 ──────
const EVENTS = [
  { id: '1001', title: '晨间用药提醒', description: '降压药一片，饭后服用', event_date: TODAY, event_time: '08:00', category: 'life', reminder: true },
  { id: '1002', title: '社区合唱团排练', description: '带上歌本，文化中心二楼', event_date: TODAY, event_time: '14:30', category: 'life', reminder: true },
  { id: '1003', title: '和女儿视频通话', description: '', event_date: TODAY, event_time: '19:00', category: 'personal', reminder: false },
  { id: '1004', title: '医院复诊', description: '带上上次的检查报告', event_date: shift(1), event_time: '09:30', category: 'life', reminder: true },
  { id: '1005', title: 'G102 次列车去上海', description: '北京南 10:20 开，提前 40 分钟到站', event_date: shift(1), event_time: '10:20', category: 'travel', reminder: true },
  { id: '1006', title: '老年大学书法课', description: '本周主题：楷书基本笔画', event_date: shift(2), event_time: '15:00', category: 'study', reminder: false },
  { id: '1007', title: '交水电费', description: '', event_date: shift(3), event_time: '10:00', category: 'life', reminder: false },
  { id: '1008', title: '社区义诊', description: '免费量血压、测血糖', event_date: shift(-2), event_time: '09:00', category: 'life', reminder: false },
].map((e) => ({
  ...e,
  user_id: 'local',
  reminded: false,
  created_at: nowISO(),
  updated_at: nowISO(),
}))

// ── 演示会话与消息 ───────────────────────────────────────────
const SESSIONS = [
  { id: 's1', title: '订火车票去上海', created_at: nowISO(), updated_at: nowISO(), last_message_at: nowISO() },
  { id: 's2', title: '明天的日程安排', created_at: nowISO(), updated_at: nowISO(), last_message_at: nowISO() },
  { id: 's3', title: '天气与穿衣建议', created_at: nowISO(), updated_at: nowISO(), last_message_at: nowISO() },
]

const MESSAGES = {
  s1: [
    { id: 'm1', role: 'user', text: '帮我看看明天上午去上海的火车票' },
    {
      id: 'm2',
      role: 'assistant',
      text: '明天上午从北京南到上海虹桥有以下车次：\n\n1. G102 次 10:20 出发，14:38 到达，二等座约 553 元\n2. G104 次 11:05 出发，15:22 到达，二等座约 553 元\n3. G106 次 11:35 出发，15:58 到达，二等座约 553 元\n\n需要我帮你打开 12306 的购票页面吗？我不会自动下单，也不会接触支付信息。',
      steps: [],
    },
    { id: 'm3', role: 'user', text: '打开 12306 吧' },
    {
      id: 'm4',
      role: 'assistant',
      text: '好的，已经为你准备好 12306 车票查询页面的入口。点击下方按钮即可打开，车次信息我也可以再念一遍给你听。',
      steps: [],
    },
  ],
  s2: [
    { id: 'm5', role: 'user', text: '明天我都有什么安排？' },
    {
      id: 'm6',
      role: 'assistant',
      text: '明天有 2 条安排：\n\n• 09:30 医院复诊，记得带上上次的检查报告\n• 10:20 G102 次列车去上海，北京南站出发，建议 09:40 前到站\n\n两条时间挨得比较近，需要我提醒你提前出门吗？',
      steps: [],
    },
  ],
  s3: [
    { id: 'm7', role: 'user', text: '今天出门要穿厚一点吗？' },
    {
      id: 'm8',
      role: 'assistant',
      text: '今天北京晴，最高 6℃，最低 -3℃，北风 3 级。早晚比较冷，建议穿羽绒服，出门戴上围巾和帽子。',
      steps: [],
    },
  ],
}

// ── 统计概览：字段与 /api/stats/overview 对齐 ────────────────
const STATS = {
  generated_at: new Date().toLocaleString('zh-CN', { hour12: false }),
  events: { total: 42, today: 3, this_week: 9, this_month: 18 },
  voice: {
    total: 614,
    success: 608,
    success_rate: 99.0,
    avg_latency_ms: 4309,
    avg_confidence: 0.92,
    llm_count: 190,
    rule_count: 418,
    by_intent: [
      { intent: 'add', count: 186 },
      { intent: 'query', count: 142 },
      { intent: 'update', count: 78 },
      { intent: 'delete', count: 54 },
      { intent: 'train', count: 63 },
      { intent: 'weather', count: 41 },
      { intent: 'chat', count: 32 },
    ],
    daily: [0, 1, 2, 3, 4, 5, 6].map((offset) => ({
      date: shift(offset - 6),
      count: [52, 71, 66, 89, 74, 95, 83][offset],
    })),
  },
  system: {
    stations: 3521,
    db_size_kb: 512,
    uptime_seconds: 5400,
    llm_configured: true,
    asr_backend: 'whisper',
    asr_configured: true,
  },
}

// ── 响应工具 ─────────────────────────────────────────────────
function sendJSON(res, data, status = 200) {
  const body = JSON.stringify({ status: 'success', message: 'ok', data })
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Headers': '*',
    'Access-Control-Allow-Methods': 'GET,POST,PUT,DELETE,OPTIONS',
    'Cache-Control': 'no-store',
  })
  res.end(body)
}

function readBody(req) {
  return new Promise((resolve) => {
    let raw = ''
    req.on('data', (c) => { raw += c })
    req.on('end', () => {
      try { resolve(raw ? JSON.parse(raw) : {}) } catch { resolve({}) }
    })
  })
}

function filterEvents(params) {
  let list = EVENTS
  const date = params.get('date')
  const year = params.get('year')
  const month = params.get('month')
  const keyword = params.get('keyword')
  if (date) list = list.filter((e) => e.event_date === date)
  if (year && month) {
    const prefix = `${year}-${pad(Number(month))}`
    list = list.filter((e) => e.event_date.startsWith(prefix))
  }
  if (keyword) list = list.filter((e) => e.title.includes(keyword))
  return list
}

// ── 路由 ─────────────────────────────────────────────────────
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, `http://${req.headers.host}`)
  const path = url.pathname
  const method = req.method

  if (method === 'OPTIONS') {
    res.writeHead(204, {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Headers': '*',
      'Access-Control-Allow-Methods': 'GET,POST,PUT,DELETE,OPTIONS',
    })
    return res.end()
  }

  // 健康检查（App.vue 的 waitForBackend 只判断 HTTP 200）
  if (path === '/api/health' || path === '/health') {
    return sendJSON(res, { ok: true, service: 'preview-mock', time: nowISO() })
  }

  if (path === '/api/events' && method === 'GET') {
    return sendJSON(res, filterEvents(url.searchParams))
  }

  if (path.startsWith('/api/events/enrich/') && method === 'GET') {
    const [, , , y, m] = path.split('/')
    const year = Number(y)
    const month = Number(m)
    // 给当月几个日期补农历/节气/节日，验证日历副标题渲染
    const enrich = {}
    enrich[`${year}-${pad(month)}-01`] = { lunar: '冬月初一', term: '', holiday: '', highlight: false, weekend: false }
    enrich[`${year}-${pad(month)}-21`] = { lunar: '冬月廿一', term: '', holiday: '', highlight: false, weekend: false }
    enrich[`${year}-${pad(month)}-25`] = { lunar: '', term: '', holiday: '圣诞节', highlight: true, weekend: false }
    return sendJSON(res, enrich)
  }

  if (path === '/api/stats/overview' && method === 'GET') {
    return sendJSON(res, { ...STATS, generated_at: new Date().toLocaleString('zh-CN', { hour12: false }) })
  }

  if (path === '/api/agent/sessions' && method === 'GET') {
    return sendJSON(res, SESSIONS)
  }

  if (path === '/api/agent/sessions' && method === 'POST') {
    const body = await readBody(req)
    const session = {
      id: `s${Date.now()}`,
      title: body.title || '新对话',
      created_at: nowISO(),
      updated_at: nowISO(),
      last_message_at: nowISO(),
    }
    SESSIONS.unshift(session)
    MESSAGES[session.id] = []
    return sendJSON(res, session)
  }

  const msgMatch = path.match(/^\/api\/agent\/sessions\/([^/]+)\/messages$/)
  if (msgMatch && method === 'GET') {
    const id = decodeURIComponent(msgMatch[1])
    return sendJSON(res, MESSAGES[id] || [])
  }

  if (path === '/api/agent/chat/stream' && method === 'POST') {
    const body = await readBody(req)
    const reply = `这是网页预览的 mock 回复。你刚才说的是：「${body.message || ''}」。真实回答由本地 agent 调用 LLM 生成，预览模式下只验证布局、滚动与消息气泡。`
    res.writeHead(200, {
      'Content-Type': 'text/event-stream; charset=utf-8',
      'Cache-Control': 'no-cache',
      Connection: 'keep-alive',
      'Access-Control-Allow-Origin': '*',
    })
    const pieces = reply.match(/.{1,6}/g) || []
    let i = 0
    const timer = setInterval(() => {
      if (i < pieces.length) {
        res.write(`event: delta\ndata: ${JSON.stringify(pieces[i])}\n\n`)
        i += 1
        return
      }
      clearInterval(timer)
      res.write(`event: done\ndata: ${JSON.stringify({ reply, steps: [] })}\n\n`)
      res.end()
    }, 40)
    req.on('close', () => clearInterval(timer))
    return
  }

  if (path === '/api/agent/chat' && method === 'POST') {
    const body = await readBody(req)
    return sendJSON(res, {
      reply: `这是网页预览的 mock 回复：${body.message || ''}`,
      steps: [],
      session_id: body.session_id || 'default',
    })
  }

  if (path === '/api/agent/reset' && method === 'POST') {
    return sendJSON(res, { ok: true })
  }

  if (path === '/api/llm/status' && method === 'GET') {
    return sendJSON(res, { provider: 'zhipu', model: 'glm-4-flash', configured: true })
  }

  if (path === '/api/news/hotspots' && method === 'GET') {
    return sendJSON(res, {
      updated_at: nowISO(),
      items: [
        { title: '全国多地迎来寒潮，出行注意保暖', source: '示例新闻' },
        { title: '铁路部门加开春运临时旅客列车', source: '示例新闻' },
        { title: '社区适老化改造覆盖更多老旧小区', source: '示例新闻' },
      ],
    })
  }

  if (path === '/api/flights/config' && method === 'GET') {
    return sendJSON(res, { enabled: false, provider: 'mock' })
  }

  if (path === '/api/stations/cities' && method === 'GET') {
    return sendJSON(res, ['北京', '上海', '广州', '深圳', '杭州'])
  }

  if (path.startsWith('/api/stations/by-city/') && method === 'GET') {
    return sendJSON(res, [{ name: '北京南', city: '北京' }, { name: '北京西', city: '北京' }])
  }

  if (path === '/api/stations/countries' && method === 'GET') {
    return sendJSON(res, ['中国'])
  }

  // 其余接口统一返回空成功，避免预览时频繁弹「网络异常」
  return sendJSON(res, {})
})

server.listen(PORT, HOST, () => {
  console.log(`[preview] mock API listening on http://${HOST}:${PORT}`)
  console.log(`[preview] today=${TODAY}, events=${EVENTS.length}, sessions=${SESSIONS.length}`)
})
