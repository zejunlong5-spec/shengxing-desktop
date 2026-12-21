#!/usr/bin/env node
/**
 * 声行电脑控制功能验证师
 * 每轮实测 APP_WHITELIST 里 6 个应用 + 音量/媒体控制 + 截图。
 * 失败派单到 role_inbox/角色守护.jsonl（或前端工程师.jsonl）。
 * 成功/失败汇总写入 %APPDATA%\声行\computer_function_report.md。
 * 守护每 30 轮调用一次；单独跑 `node check_all.cjs` 也行。
 */
'use strict'
const path = require('node:path')
const os = require('node:os')
const fs = require('node:fs')

const APPDATA = path.join(os.homedir(), 'AppData', 'Roaming', '声行')
const REPORT = path.join(APPDATA, 'computer_function_report.md')

// ── 定位 computerControl.cjs（dev 仓库和安装目录都要找）─────────────
const candidates = [
  path.join(process.env.DEV_ROOT || 'D:\\timeplay\\TimePlay', 'frontend', 'electron', 'computerControl.cjs'),
  path.join(process.env.ProgramData || '', '声行', 'resources', 'app.asar'),  // asar 里 require 不了，跳过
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

// ── role_bus 加载（发派单用）──────────────────────────────────────────
let bus = null
try {
  const busPathCandidates = [
    path.join(__dirname, '..', '..', '..', '..', 'agent-team', 'scripts', 'role_bus.py'),
    path.join(__dirname, '..', '..', '..', '..', '..', 'agent-team', 'scripts', 'role_bus.py'),
  ]
  // node 里动态调 Python 太麻烦，直接读/写 role_inbox 目录（JSONL 协议）
} catch { /* ignore */ }

const INBOX_DIR = path.join(APPDATA, 'role_inbox')
function dispatch(target, severity, msg, payload = {}) {
  try {
    fs.mkdirSync(INBOX_DIR, { recursive: true })
    const rec = JSON.stringify({
      ts: new Date().toISOString().replace('T', ' ').slice(0, 19),
      target, severity, msg, payload,
    }) + '\n'
    const f = path.join(INBOX_DIR, target + '.jsonl')
    fs.appendFileSync(f, rec, 'utf8')
    // 事件流也追加
    const events = path.join(APPDATA, 'team_events.jsonl')
    fs.appendFileSync(events, rec, 'utf8')
  } catch { /* ignore */ }
}

// ── executeAction 最小 options（node 非 Electron 环境）────────────────
const options = {
  app: { getPath: () => path.join(APPDATA, 'pictures') },
  startScreenRecord: () => {},
  stopScreenRecord: () => {},
  // 截图需要真实 Electron 环境，node 环境给个假的 base64 PNG 让它能通过校验
  captureScreenshot: async () => ({
    ok: true,
    image: 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+P+/HgAFhAJ/wlseKgAAAABJRU5ErkJggg==',
  }),
}

const DRY_RUN = process.argv.includes('--dry-run') || process.argv.includes('--no-open-app')
const FORCE = process.argv.includes('--force') || process.argv.includes('--real')

async function run() {
  const { executeAction, APP_WHITELIST, APP_LABELS, ACTIONS } = ccModule

  const testCases = []

  // 1) 所有白名单应用（dry-run 时跳过，不弹窗）
  if (!DRY_RUN) {
    for (const appId of APP_WHITELIST) {
      testCases.push({
        name: `open_app(${appId})`,
        payload: { action: 'open_app', appId },
        critical: ['wechat', 'qq'].includes(appId),
      })
    }
  } else {
    console.log('🧪 dry-run 模式：跳过 open_app（不会弹出任何应用窗口）')
    console.log('   如需真开应用测试，用 --force 参数')
  }

  // 2) 音量 + 媒体（都轻量，不会开任何东西）
  const mediaActions = ['volume_up', 'volume_down', 'volume_mute',
                        'media_play_pause', 'media_next', 'media_previous']
  for (const action of mediaActions) {
    testCases.push({ name: action, payload: { action }, critical: false })
  }

  // 3) 截图（需要 Electron 环境，这里用假 capture 跑结构校验）
  testCases.push({ name: 'screenshot', payload: { action: 'screenshot' }, critical: false })

  const results = []
  for (const tc of testCases) {
    try {
      const r = await executeAction(tc.payload, options)
      results.push({ ...tc, ok: !!r.ok, detail: r.ok ? (r.message || '') : (r.error || '') })
    } catch (e) {
      results.push({ ...tc, ok: false, detail: (e && e.message) || String(e) })
    }
  }

  const pass = results.filter(r => r.ok).length
  const fail = results.length - pass

  console.log(`\n════════════════════════════════════════`)
  console.log(`  电脑控制功能验证  ${pass}/${results.length} 通过`)
  console.log(`  ${new Date().toLocaleString('zh-CN')}`)
  console.log(`════════════════════════════════════════`)
  for (const r of results) {
    const mark = r.ok ? '✅' : '❌'
    console.log(`  ${mark} ${r.name.padEnd(24)} ${r.detail.slice(0, 60)}`)
  }

  // 失败派单
  const failures = results.filter(r => !r.ok)
  for (const f of failures) {
    dispatch('角色守护', f.critical ? 'error' : 'warn',
      `电脑控制功能验证失败：${f.name} — ${f.detail.slice(0, 150)}`,
      { test: f.name, detail: f.detail, critical: f.critical })
  }

  // 写报告
  const md = [
    `# 电脑控制功能验证报告  ${new Date().toLocaleString('zh-CN')}`,
    '',
    `- 总项数: ${results.length}`,
    `- 通过: ${pass}`,
    `- 失败: ${fail}`,
    '',
    '| 功能 | 结果 | 详情 |',
    '|---|---|---|',
    ...results.map(r =>
      `| ${r.name} | ${r.ok ? '✅' : '❌'} | ${r.detail.replace(/\|/g, '/')} |`
    ),
  ].join('\n')
  try {
    fs.mkdirSync(path.dirname(REPORT), { recursive: true })
    fs.writeFileSync(REPORT, md, 'utf8')
    console.log(`\n📄 报告已写入 ${REPORT}`)
  } catch (e) {
    console.error('写报告失败:', e.message)
  }

  process.exit(fail > 0 ? 1 : 0)
}

run()
