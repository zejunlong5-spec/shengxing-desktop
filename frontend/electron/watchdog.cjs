#!/usr/bin/env node
'use strict'
// 声行看门狗：以 ELECTRON_RUN_AS_NODE 运行，独立于 Electron 主进程。
// 作用：当主进程被 NVIDIA TDR / 原生崩溃整进程拖垮（render-process-gone 的 reload
//       救不回来的情况）时，清理残留后端并自动重启应用。
// 正常退出（托盘退出 / app.quit）时主进程会写 stopFile，本脚本检测到后不重启。
// 只使用 Node 内置模块，不 require('electron')。

const fs = require('fs')
const { spawn, exec } = require('child_process')
const net = require('net')

function arg(name) {
  const i = process.argv.indexOf(name)
  return i >= 0 ? process.argv[i + 1] : null
}

const stateFile = arg('--state')
if (!stateFile) process.exit(0)

let state
try {
  state = JSON.parse(fs.readFileSync(stateFile, 'utf8'))
} catch (e) {
  process.exit(0)
}

const parentPid = state.parentPid
const stopFile = state.stopFile
const logFile = state.logFile
const appExe = state.appExe
const historyFile = state.historyFile || (stateFile + '.restarts.json')
const BACKEND_PORT = state.backendPort || 8000

function log(msg) {
  const line = `[${new Date().toISOString()}] [watchdog] ${msg}\n`
  try { if (logFile) fs.appendFileSync(logFile, line) } catch (e) { /* ignore */ }
}

function alive(pid) {
  if (!pid) return false
  try {
    process.kill(pid, 0)
    return true
  } catch (e) {
    return e.code === 'EPERM'   // 权限不足说明进程仍在
  }
}

function readHistory() {
  try {
    const a = JSON.parse(fs.readFileSync(historyFile, 'utf8'))
    return Array.isArray(a) ? a : []
  } catch (e) { return [] }
}

function writeHistory(a) {
  try { fs.writeFileSync(historyFile, JSON.stringify(a), 'utf8') } catch (e) { /* ignore */ }
}

function portIsFree(cb) {
  const sock = new net.Socket()
  let done = false
  const finish = (free) => {
    if (done) return
    done = true
    try { sock.destroy() } catch (e) {}
    cb(free)
  }
  sock.setTimeout(800)
  sock.once('connect', () => finish(false))
  sock.once('timeout', () => finish(true))
  sock.once('error', () => finish(true))
  try { sock.connect(BACKEND_PORT, '127.0.0.1') } catch (e) { finish(true) }
}

function waitPortFree(deadline, cb) {
  portIsFree((free) => {
    if (free) return cb()
    if (Date.now() > deadline) {
      log('等待 8000 端口释放超时，仍尝试重启')
      return cb()
    }
    setTimeout(() => waitPortFree(deadline, cb), 700)
  })
}

function doRestart() {
  // 1) 正常退出标记：主进程 before-quit 时写入
  try {
    if (stopFile && fs.existsSync(stopFile)) {
      log('检测到正常退出标记，不重启，看门狗退出')
      process.exit(0)
    }
  } catch (e) {}

  // 2) 防崩溃-重启死循环：60s 内最多 5 次
  const now = Date.now()
  const WINDOW_MS = 60000
  const MAX_RESTARTS = 5
  const recent = readHistory().filter((t) => typeof t === 'number' && now - t < WINDOW_MS)
  if (recent.length >= MAX_RESTARTS) {
    log(`60s 内已重启 ${recent.length} 次，达到上限 ${MAX_RESTARTS}，停止自动重启（防死循环）`)
    process.exit(0)
  }
  recent.push(now)
  writeHistory(recent)

  // 3) 清理主进程崩溃后残留的后端 python（否则它占着 8000，新实例起不来）
  const backendPid = state.backendPid
  if (backendPid && alive(backendPid)) {
    log(`清理残留后端进程树 pid=${backendPid}`)
    try { exec(`taskkill /PID ${backendPid} /T /F`, () => {}) } catch (e) {}
  }

  // 4) 等端口释放后重启应用
  waitPortFree(Date.now() + 10000, () => {
    try {
      // 关键：不能继承 ELECTRON_RUN_AS_NODE，否则新"应用"会以纯 Node 模式运行
      const env = { ...process.env }
      delete env.ELECTRON_RUN_AS_NODE
      delete env.ELECTRON_NO_ATTACH_CONSOLE
      const child = spawn(appExe, Array.isArray(state.appArgs) ? state.appArgs : [], {
        detached: true,
        stdio: 'ignore',
        env,
        windowsHide: false,
      })
      child.unref()
      log(`已重启应用 pid=${child.pid} exe=${appExe}`)
    } catch (e) {
      log('重启应用失败: ' + e)
    }
    setTimeout(() => process.exit(0), 1500)
  })
}

process.on('uncaughtException', (e) => log('uncaughtException: ' + (e && e.stack ? e.stack : e)))
process.on('unhandledRejection', (e) => log('unhandledRejection: ' + e))

log(`watchdog 启动 parentPid=${parentPid} port=${BACKEND_PORT} pid=${process.pid}`)

let handled = false
let ticks = 0
const timer = setInterval(() => {
  if (handled) return
  ticks++
  const a = alive(parentPid)
  if (ticks % 5 === 0) log(`心跳#${ticks} parentAlive=${a}`)
  if (a) return
  handled = true
  clearInterval(timer)
  log('检测到主进程消失，2.5s 后判定是正常退出还是崩溃…')
  setTimeout(doRestart, 2500)
}, 2000)

// 兜底：看门狗最多存活 24h，避免意外常驻
setTimeout(() => {
  try { clearInterval(timer) } catch (e) {}
  process.exit(0)
}, 24 * 3600 * 1000).unref()
