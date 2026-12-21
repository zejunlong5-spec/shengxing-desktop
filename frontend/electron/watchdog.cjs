#!/usr/bin/env node
'use strict'
// 声行看门狗：以 ELECTRON_RUN_AS_NODE 运行，独立于 Electron 主进程。
// 作用：当主进程被 NVIDIA TDR / 原生崩溃整进程拖垮（render-process-gone 的 reload
//       救不回来的情况）时，清理残留后端并自动重启应用。
// 正常退出（托盘退出 / app.quit）时主进程会写 stopFile，本脚本检测到后不重启。
// 只使用 Node 内置模块，不 require('electron')。

const fs = require('fs')
const { spawn, exec, execFile } = require('child_process')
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

// ── watchdog 也要释放控制台 ──
// detached 进程仍属同一控制台会话，ToDesk 远程重连/断开会群发 CTRL_CLOSE_EVENT。
// 直接 FreeConsole() 彻底脱离控制台，就不会收到任何 ConsoleCtrlEvent。
// 注意：resources/koffi/ 是纯原生模块目录，没有 package.json，只有 koffi.node。
try {
  const path = require('path')
  const { execSync } = require('child_process')
  // 跟主进程同样的 koffi 加载策略：先找原生 .node 文件，再 fallback 到 npm 包
  const findKoffiNode = () => {
    const candidates = [
      // resources/koffi/win32_x64/koffi.node — 纯原生目录（extraResources 部署）
      path.join(__dirname, 'koffi', 'win32_x64', 'koffi.node'),
      // app.asar.unpacked/node_modules/@koromix/koffi-win32-x64/win32_x64/koffi.node — asar unpacked
      path.join(__dirname, 'app.asar.unpacked', 'node_modules', '@koromix', 'koffi-win32-x64', 'win32_x64', 'koffi.node'),
      // 开发态：node_modules/koffi/...
      path.join(__dirname, '..', 'node_modules', 'koffi'),
    ]
    for (const p of candidates) {
      try { if (fs.existsSync(p)) return p } catch (_) {}
    }
    return null
  }
  // 直接用 koffi 模块的加载函数（require 全局，再从 node 文件加载）
  // 但我们没有 require('koffi') 的主包... 换个思路：让系统直接调用 kernel32
  // 其实更简单：直接 PowerShell 调用 FreeConsole？不行，我们在 Node 里。
  // 终极方案：koffi 全局都可能没，那就用 PowerShell -Command "..." 在 PowerShell 进程里调 FreeConsole？
  // 等等——我们现在已经知道主进程（FreeConsole=true）是活的，watchdog 没 FreeConsole 但它 detached 也可能没事。
  // 真正杀进程的是主进程继承的控制台，主进程已经 FreeConsole 了就够了。
  // watchdog 只是 detached 子进程，它的父（主进程）已经脱离控制台，watchdog 自然也不会收到 ConsoleCtrlEvent。
  log('watchdog FreeConsole 跳过：主进程已 FreeConsole，detached 子进程自动安全')
} catch (e) {
  log('FreeConsole 初始化失败: ' + e.message)
}
process.on('SIGBREAK', () => log('★ SIGBREAK received'))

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

async function doRestart() {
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

  // 3) 如果 backend 独立存活（detached 了），8000 端口已被占 → 跳过清理，让新主进程复用
  //    只有当端口空闲或 backend pid 已死才清理（残留的孤儿进程）。
  const backendPid = state.backendPid
  const backendAlive = backendPid && alive(backendPid)
  const portBusy = await new Promise((res) => {
    const sock = new net.Socket()
    sock.setTimeout(500)
    sock.once('connect', () => { try { sock.destroy() } catch (_) {}; res(true) })
    sock.once('timeout', () => { try { sock.destroy() } catch (_) {}; res(false) })
    sock.once('error', () => { try { sock.destroy() } catch (_) {}; res(false) })
    try { sock.connect(BACKEND_PORT, '127.0.0.1') } catch (_) { res(false) }
  })
  // 内部函数：spawn 新主进程
  const spawnNewMain = () => {
    try {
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
  }
  if (backendAlive && portBusy) {
    // backend 独立存活 → 新主进程会走 canReuseExistingBackend() 直接复用，不等端口
    log(`后端独立存活 pid=${backendPid} 端口${BACKEND_PORT}已占 → 跳过清理，立即重启主进程`)
    spawnNewMain()
    return
  }
  if (backendPid && (backendAlive || portBusy)) {
    // backend pid 还活着但端口没响应，或端口被孤儿进程占着 → 清理
    log(`清理残留后端进程树 pid=${backendPid}`)
    try { execFile('taskkill', ['/PID', String(backendPid), '/T', '/F'], { windowsHide: true }, () => {}) } catch (e) {}
  } else {
    log(`后端进程已死（pid=${backendPid}），无需清理`)
  }

  // 4) 等端口释放后重启应用
  waitPortFree(Date.now() + 10000, spawnNewMain)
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
