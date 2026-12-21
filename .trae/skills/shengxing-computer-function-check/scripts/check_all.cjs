#!/usr/bin/env node
/**
 * 声行功能验证师 — 全功能巡检
 *
 * 覆盖声行核心能力（不调 LLM，秒级；导航/天气/记忆由 feature_check.py 直接调函数验证）：
 *   Part A 电脑控制：6 应用 + 6 媒体控制 + 截图（--dry-run 跳过 open_app 不弹窗）
 *   Part B 智能助手工具注册：确认导航/日程/火车/机票/天气/记忆 工具全在
 *   Part C 日程：记录（创建）/ 查询 / 修改 / 冲突检测 / 删除 / 日历富化
 *   Part D 火车票：车站解析 / 查票
 *   Part E 飞机票：配置 / 查票 / 航班动态
 *   Part F 语音：ASR 管道状态 / 音色列表
 *   Part G 基础服务：健康 / LLM / 统计 / 本地路由 / 站点 / 会话 / 新闻
 *
 * 失败派单到 role_inbox/角色守护.jsonl（电脑控制）或 后端工程师.jsonl（后端功能）。
 * 汇总写入 %APPDATA%\声行\computer_function_report.md。
 * 守护每 30 轮调用一次；单独跑 `node check_all.cjs --dry-run` 也行。
 */
'use strict'
const path = require('node:path')
const os = require('node:os')
const fs = require('node:fs')
const http = require('node:http')

const APPDATA = path.join(os.homedir(), 'AppData', 'Roaming', '声行')
const REPORT = path.join(APPDATA, 'computer_function_report.md')
const INBOX_DIR = path.join(APPDATA, 'role_inbox')

// ── 定位 computerControl.cjs（dev 仓库和安装目录都要找）─────────────
const candidates = [
  path.join(process.env.DEV_ROOT || 'D:\\timeplay\\TimePlay', 'frontend', 'electron', 'computerControl.cjs'),
  path.join(os.homedir(), 'OneDrive', '文档', 'Trae-CN', 'default', '.trae', 'skills',
            'shengxing-computer-function-check', '..', '..', '..', '..', '..', 'TimePlay',
            'frontend', 'electron', 'computerControl.cjs'),
]
let ccModule = null
let ccPath = ''
for (const p of candidates) {
  try {
    if (fs.existsSync(p) && p.endsWith('.cjs')) {
      ccModule = require(p)
      ccPath = p
      break
    }
  } catch { /* 忽略，找下一个 */ }
}

if (!ccModule) {
  console.error('[computer-function-check] computerControl.cjs 不存在，无法验证。')
  process.exit(0)  // 不是错误，守护下次再来
}

function dispatch(target, severity, msg, payload = {}) {
  try {
    fs.mkdirSync(INBOX_DIR, { recursive: true })
    const rec = JSON.stringify({
      ts: new Date().toISOString().replace('T', ' ').slice(0, 19),
      target, severity, msg, payload,
    }) + '\n'
    fs.appendFileSync(path.join(INBOX_DIR, target + '.jsonl'), rec, 'utf8')
    fs.appendFileSync(path.join(APPDATA, 'team_events.jsonl'), rec, 'utf8')
  } catch { /* ignore */ }
}

// ── executeAction 最小 options（node 非 Electron 环境）────────────────
const options = {
  app: { getPath: () => path.join(APPDATA, 'pictures') },
  startScreenRecord: () => {},
  stopScreenRecord: () => {},
  captureScreenshot: async () => ({
    ok: true,
    image: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+P+/HgAFhAJ/wlseKgAAAABJRU5ErkJggg==',
  }),
}

const DRY_RUN = process.argv.includes('--dry-run') || process.argv.includes('--no-open-app')
const FORCE = process.argv.includes('--force') || process.argv.includes('--real')

// ── 后端 API helper（node 内置 http，零 spawn）─────────────────────────
const BACKEND = 'http://127.0.0.1:8000'

function httpReq(method, pathName, body = null, timeout = 8000) {
  return new Promise((resolve) => {
    const url = new URL(pathName, BACKEND)
    const opts = {
      hostname: url.hostname, port: url.port, path: url.pathname + url.search,
      method, timeout,
      headers: body ? { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body) } : {},
    }
    const req = http.request(opts, (res) => {
      let data = ''
      res.on('data', (c) => data += c)
      res.on('end', () => {
        try {
          const j = JSON.parse(data)
          resolve({ status: res.statusCode, ok: res.statusCode < 400, body: j, raw: data })
        } catch {
          resolve({ status: res.statusCode, ok: res.statusCode < 400, body: null, raw: data.slice(0, 200) })
        }
      })
    })
    req.on('error', (e) => resolve({ status: 0, ok: false, body: null, raw: e.message }))
    req.on('timeout', () => { req.destroy(); resolve({ status: 0, ok: false, body: null, raw: 'timeout' }) })
    if (body) req.write(body)
    req.end()
  })
}

const tomorrow = () => new Date(Date.now() + 86400000).toISOString().slice(0, 10)

// 关键工具清单（导航 / 日程 / 火车 / 机票 / 天气 / 记忆 / 读网页）
const REQUIRED_TOOLS = [
  'get_current_time', 'create_event', 'query_events', 'update_event', 'delete_event',
  'query_trains', 'query_flights', 'query_flight_status', 'query_weather',
  'get_location', 'search_poi', 'navigate_to', 'set_location',
  'remember', 'recall', 'read_webpage',
]

async function runBackendTests() {
  const results = []
  const add = (section, name, ok, detail, critical = false) =>
    results.push({ section, name, ok: !!ok, detail: String(detail).slice(0, 120), critical })

  // ── Part B: 智能助手工具注册（导航/日程/火车/机票/天气/记忆 全靠它）──
  const toolsRes = await httpReq('GET', '/api/agent/tools')
  const toolList = (toolsRes.body && toolsRes.body.data) || []
  const missing = REQUIRED_TOOLS.filter(t => !toolList.includes(t))
  add('智能助手', '工具注册齐全（16 个关键工具）', toolsRes.ok && missing.length === 0,
      missing.length ? `缺少: ${missing.join(',')}` : `${toolList.length} 个工具`, true)

  // ── Part C: 日程（记录日程）────────────────────────────────────────
  const now = new Date()
  let eid = null, lastEv = null
  for (let attempt = 0; attempt < 3; attempt++) {
    const day = new Date(Date.now() + Math.floor(Math.random() * 7) * 86400000).toISOString().slice(0, 10)
    const hh = String(9 + Math.floor(Math.random() * 13)).padStart(2, '0')
    const mm = Math.random() < 0.5 ? '00' : '30'
    const title = `功能巡检_${Date.now()}_${Math.floor(Math.random() * 900 + 100)}`
    const ev = await httpReq('POST', '/api/events', JSON.stringify({
      title, event_date: day, event_time: `${hh}:${mm}`, description: '功能验证师巡检', category: 'default',
    }))
    lastEv = ev
    eid = ev.body && ev.body.data && ev.body.data.id
    if (eid) break
    const txt = JSON.stringify(ev.body || ev.raw || '')
    if (ev.status === 409 || /conflict|冲突/i.test(txt)) continue
    break
  }
  add('日程', '记录日程（创建事件）', !!eid, eid ? `id=${eid}` : (lastEv && lastEv.raw || '').slice(0, 80), true)

  if (eid) {
    const got = await httpReq('GET', `/api/events/${eid}`)
    add('日程', '查询日程详情', got.ok && got.body && got.body.data && got.body.data.id === eid, `status=${got.status}`, true)

    // 只改标题（不动时间，避免撞上其他已有日程导致 409）
    const upd = await httpReq('PUT', `/api/events/${eid}`, JSON.stringify({ title: `功能巡检_已改_${Date.now()}` }))
    const updOk = upd.ok && upd.body && upd.body.data && String(upd.body.data.title || '').includes('已改')
    add('日程', '修改日程', updOk, `status=${upd.status}`, true)

    // 同日期同时间再建一条 → 必然冲突（原事件仍在）
    const cur = (upd.body && upd.body.data) || (got.body && got.body.data) || {}
    const dup = await httpReq('POST', '/api/events', JSON.stringify({
      title: `功能巡检_冲突_${Date.now()}`, event_date: cur.event_date || '', event_time: cur.event_time || '', category: 'default',
    }))
    const conflict = dup.status === 409 || /conflict|冲突/i.test(JSON.stringify(dup.body || dup.raw || ''))
    add('日程', '冲突检测（同时间返回冲突）', conflict, `status=${dup.status}`)

    const del = await httpReq('DELETE', `/api/events/${eid}`)
    add('日程', '删除日程', del.ok && del.body && del.body.status === 'success', `status=${del.status}`, true)
  }

  const enrich = await httpReq('GET', `/api/events/enrich/${now.getFullYear()}/${now.getMonth() + 1}`)
  add('日程', '日历富化（农历/节气）', enrich.ok && enrich.body && enrich.body.status === 'success', `status=${enrich.status}`)

  // ── Part D: 火车票（预定火车票）────────────────────────────────────
  const st = await httpReq('GET', `/api/stations/resolve?name=${encodeURIComponent('武汉')}&type=train`)
  add('火车票', '车站解析（武汉）', st.ok && st.body && st.body.status === 'success',
      st.body && st.body.data ? `status=${st.body.data.status || 'ok'}` : `status=${st.status}`)

  const tr = await httpReq('POST', '/api/agenda/query-trains', JSON.stringify({
    from_station: '武汉', to_station: '北京', start_date: tomorrow(), end_date: tomorrow(),
  }), 30000)
  const trData = tr.body && tr.body.data
  const trOk = tr.ok && tr.body && tr.body.status === 'success' && trData && Array.isArray(trData.days)
  add('火车票', '查票（武汉→北京 明天）', trOk,
      trData ? `method=${trData.method || '?'} days=${(trData.days || []).length}` : `status=${tr.status}`, true)

  // ── Part E: 飞机票（预定飞机票）────────────────────────────────────
  const fcfg = await httpReq('GET', '/api/flights/config')
  add('飞机票', '机票配置', fcfg.ok && fcfg.body && fcfg.body.status === 'success' && fcfg.body.data && fcfg.body.data.configured === true,
      fcfg.body && fcfg.body.data ? `source=${fcfg.body.data.source} configured=${fcfg.body.data.configured}` : `status=${fcfg.status}`)

  const fsearch = await httpReq('GET', `/api/flights/search?from=${encodeURIComponent('武汉')}&to=${encodeURIComponent('北京')}&date=${tomorrow()}`, null, 25000)
  const fData = fsearch.body && fsearch.body.data
  const fOk = fsearch.ok && fsearch.body && fsearch.body.status === 'success' && fData &&
              (fData.query_status === 'ok' || (fData.flights || []).length > 0)
  add('飞机票', '查票（武汉→北京 明天）', fOk,
      fData ? `count=${fData.count ?? '?'} query=${fData.query_status || '?'}` : `status=${fsearch.status}`, true)

  const fstatus = await httpReq('GET', '/api/flights/status?flightNo=CA1501', null, 15000)
  const fsData = fstatus.body && fstatus.body.data
  add('飞机票', '航班动态接口（飞常准，可选）', fstatus.ok && fstatus.body && fstatus.body.status === 'success',
      fsData ? (fsData.configured === false ? '未配置 key（优雅降级）' : (fsData.error || 'ok')) : `status=${fstatus.status}`)

  // ── Part F: 语音 ────────────────────────────────────────────────────
  const asr = await httpReq('GET', '/api/voice/asr/status')
  add('语音', 'ASR 管道状态', asr.ok && asr.body && (asr.body.status === 'ok' || asr.body.status === 'success'), `status=${asr.status}`, true)

  const voices = await httpReq('GET', '/api/voice/voices')
  const vList = (voices.body && voices.body.data) || []
  add('语音', 'TTS 音色列表', voices.ok && vList.length > 0, `${vList.length} 个音色`)

  // Phase 5: Silero VAD 引擎状态
  const vad = await httpReq('GET', '/api/voice/vad/status')
  const vadData = (vad.body && vad.body.data) || {}
  add('语音', 'Silero VAD 引擎', vad.ok && vadData.available === true,
      `${vadData.engine || 'unavailable'} threshold=${vadData.threshold}`)

  // ── Part G: 基础服务 ───────────────────────────────────────────────
  const health = await httpReq('GET', '/api/health')
  add('基础服务', '后端健康 /health', health.ok && health.body && health.body.status === 'ok',
      health.body && health.body.pid ? `pid=${health.body.pid}` : `status=${health.status}`, true)

  const llm = await httpReq('GET', '/api/llm/status')
  add('基础服务', 'LLM 状态 /llm/status', llm.ok && llm.body && llm.body.status !== 'error', `status=${llm.status}`)

  const stats = await httpReq('GET', '/api/stats/overview')
  add('基础服务', '成果统计 /stats/overview', stats.ok && stats.body && stats.body.status === 'success', `status=${stats.status}`)

  const lr = await httpReq('GET', '/api/stats/local-router/health')
  add('基础服务', '本地路由健康 /stats/local-router/health', lr.ok && lr.body && lr.body.status !== 'error', `status=${lr.status}`)

  const cities = await httpReq('GET', '/api/stations/cities')
  add('基础服务', '站点城市列表 /stations/cities', cities.ok && cities.body && cities.body.status === 'success', `status=${cities.status}`)

  const sess = await httpReq('GET', '/api/agent/sessions')
  add('基础服务', '会话列表 /agent/sessions', sess.ok && sess.body && sess.body.status === 'success', `status=${sess.status}`)

  const news = await httpReq('GET', '/api/news/hotspots', null, 15000)
  add('基础服务', '新闻热点 /news/hotspots', news.ok && news.body && news.body.status === 'success',
      news.status === 503 ? '外部限流 503（非致命）' : `status=${news.status}`)

  return results
}

async function run() {
  const { executeAction, APP_WHITELIST } = ccModule

  // ── Part A: 电脑控制 ──
  const ccResults = []
  const testCases = []
  if (!DRY_RUN) {
    for (const appId of APP_WHITELIST) {
      testCases.push({
        name: `open_app(${appId})`,
        payload: { action: 'open_app', appId },
        critical: ['wechat', 'qq'].includes(appId),
      })
    }
  } else {
    console.log('🧪 dry-run：跳过 open_app（不弹窗）')
  }
  const mediaActions = ['volume_up', 'volume_down', 'volume_mute',
                        'media_play_pause', 'media_next', 'media_previous']
  for (const action of mediaActions) {
    testCases.push({ name: action, payload: { action }, critical: false })
  }
  testCases.push({ name: 'screenshot', payload: { action: 'screenshot' }, critical: false })

  for (const tc of testCases) {
    try {
      const r = await executeAction(tc.payload, options)
      ccResults.push({ section: '电脑控制', name: tc.name, ok: !!r.ok,
                       detail: r.ok ? (r.message || '') : (r.error || ''), critical: tc.critical })
    } catch (e) {
      ccResults.push({ section: '电脑控制', name: tc.name, ok: false,
                       detail: (e && e.message) || String(e), critical: tc.critical })
    }
  }

  // ── Part B-G: 后端全功能 ──
  let backendResults = []
  const probe = await httpReq('GET', '/api/health')
  if (probe.ok) {
    console.log('🖥️  后端 8000 可达，跑全功能 API 测试...')
    backendResults = await runBackendTests()
  } else {
    console.log(`⚠️  后端 8000 不可达，跳过 API 测试 (${String(probe.raw || 'unknown').slice(0, 60)})`)
  }

  const allResults = [...ccResults, ...backendResults]
  const pass = allResults.filter(r => r.ok).length
  const fail = allResults.length - pass
  const ccPass = ccResults.filter(r => r.ok).length
  const bePass = backendResults.filter(r => r.ok).length

  console.log(`\n═════════════════════════════════════════════════════════`)
  console.log(`  功能验证师：${pass}/${allResults.length} 通过  (电脑控制 ${ccPass}/${ccResults.length} + 后端全功能 ${bePass}/${backendResults.length})`)
  console.log(`  ${new Date().toLocaleString('zh-CN')}  ${DRY_RUN ? 'dry-run' : FORCE ? 'force' : 'normal'}`)
  console.log(`═════════════════════════════════════════════════════════`)
  let currentSection = ''
  for (const r of allResults) {
    if (r.section !== currentSection) {
      console.log(`\n  ▸ ${r.section}`)
      currentSection = r.section
    }
    console.log(`    ${r.ok ? '✅' : '❌'} ${r.name.padEnd(36)} ${String(r.detail).slice(0, 50)}`)
  }

  // ── 失败派单 ──
  for (const f of allResults.filter(r => !r.ok)) {
    const target = f.section === '电脑控制' ? '角色守护' : '后端工程师'
    dispatch(target, f.critical ? 'error' : 'warn',
      `功能验证师【${f.section}】失败：${f.name} — ${String(f.detail).slice(0, 150)}`,
      { test: f.name, section: f.section, detail: f.detail, critical: !!f.critical })
  }

  // ── 写报告 ──
  const bySection = {}
  for (const r of allResults) (bySection[r.section] = bySection[r.section] || []).push(r)
  const mdParts = [
    `# 功能验证师报告  ${new Date().toLocaleString('zh-CN')}`,
    '',
    `- 总项数: ${allResults.length}`,
    `- 通过: ${pass}`,
    `- 失败: ${fail}`,
    `- 模式: ${DRY_RUN ? 'dry-run（不弹窗）' : FORCE ? 'force（全开）' : 'normal'}`,
    '',
  ]
  for (const [section, items] of Object.entries(bySection)) {
    mdParts.push(`## ${section}  ${items.filter(r => r.ok).length}/${items.length}`)
    mdParts.push('')
    mdParts.push('| 功能 | 结果 | 详情 |')
    mdParts.push('|---|---|---|')
    for (const r of items) {
      mdParts.push(`| ${r.name} | ${r.ok ? '✅' : '❌'} | ${String(r.detail).replace(/\|/g, '/')} |`)
    }
    mdParts.push('')
  }
  try {
    fs.mkdirSync(path.dirname(REPORT), { recursive: true })
    fs.writeFileSync(REPORT, mdParts.join('\n'), 'utf8')
    console.log(`\n📄 报告已写入 ${REPORT}`)
  } catch (e) {
    console.error('写报告失败:', e.message)
  }

  process.exit(fail > 0 ? 1 : 0)
}

run()
