// 声行 Electron 主进程
// 职责：启动本地后端（FastAPI + 本地 Vosk ASR），创建桌面窗口，关窗即停服。
// 本机专用：后端通过项目内的 .venv Python 运行（不重新 PyInstaller 打包）。
const { app, BrowserWindow, shell, ipcMain, session, screen, Tray, Menu, nativeImage, globalShortcut, desktopCapturer, clipboard, crashReporter } = require('electron')
const path = require('path')
const fs = require('fs')
const { spawn, exec, execFileSync } = require('child_process')
const http = require('http')
const { toClipboardText, extractHttpUrl } = require('./clipboardText.cjs')
const { registerComputerControlIpc } = require('./computerIpc.cjs')
const { executeAction } = require('./computerControl.cjs')
const { loadUserBackendEnv, resolveBackendDir, resolveBackendDbPath, resolveBackendPort } = require('./userEnv.cjs')
const { createBackendSupervisor } = require('./backendSupervisor.cjs')
const { createSpeechArbiter } = require('./speechArbiter.cjs')
const { parseBackendResponse, observeSessionList, canCreateFirstSession } = require('./sessionBootstrap.cjs')
const { normalizeAirlineBooking, buildAirlineFillScript } = require('./airlineBooking.cjs')

// 必须在任何 userData 路径读取之前设置。Electron 首次解析该目录后会缓存位置；
// 若先写 crash.log 再 setName('声行')，升级用户会被静默切到英文包名目录，
// 表现为历史会话和用户 .env 全部“消失”。
app.setName('声行')
app.setAppUserModelId('com.shengxing.desktop')

// ── 崩溃诊断：定位静默退出 ────────────────────────────────────────
function resolveCrashLogPath() {
  try { return path.join(app.getPath('userData'), 'crash.log') }
  catch (_) { return path.join(require('os').tmpdir(), 'shengxing-crash.log') }
}
const crashLogPath = resolveCrashLogPath()
let crashLog = null
try {
  crashLog = fs.createWriteStream(crashLogPath, { flags: 'a' })
  crashLog.on('error', () => { try { crashLog.destroy() } catch (_) {} crashLog = null })
} catch (e) {}
function diag(s) { try { if (crashLog) crashLog.write(`[${new Date().toISOString()}] ${s}\n`) } catch (e) {} }
// 桌宠拖动诊断节流：实测拖 2 秒能往 crash.log 写 400+ 行（clamp / pet:move / mouse-through
// 每帧都记），真正的崩溃线索被淹掉（巡警按行数窗口读日志时尤其致命）。
// 同一类最多每 500ms 记一条；异常（DWM 钳位）放宽到 2s，但仍然每次异常都留痕。
const _diagLast = new Map()
function diagThrottled(key, s, minIntervalMs = 500) {
  const now = Date.now()
  if (now - (_diagLast.get(key) || 0) < minIntervalMs) return
  _diagLast.set(key, now)
  diag(s)
}
diag('==== main 启动 ====')
diag('argv: ' + JSON.stringify(process.argv.slice(1)))
diag('cwd: ' + process.cwd() + ' pid=' + process.pid + ' ppid=' + process.ppid + ' arch=' + process.arch + ' platform=' + process.platform)
diag('electron: ' + (process.versions && process.versions.electron || '?') + ' node: ' + process.version)
// 退出原因诊断（保留，用于未来排查真实崩溃场景）
process.on('uncaughtException', (e) => diag('uncaughtException: ' + (e && e.stack ? e.stack : e)))
process.on('unhandledRejection', (e) => diag('unhandledRejection: ' + (e && e.stack ? e.stack : e)))
process.on('SIGINT', () => { diag('SIGINT received'); process.exit(130) })
process.on('SIGTERM', () => { diag('SIGTERM received'); process.exit(143) })
process.on('SIGHUP', () => { diag('SIGHUP received'); process.exit(129) })
process.on('beforeExit', (code) => diag('beforeExit code=' + code))
process.on('exit', (code) => diag('process exit code=' + code))
app.on('before-quit', (e) => diag('app before-quit'))
// 开发终端关闭/管道断开时，stdout 写入会异步抛 EPIPE；它与渲染崩溃无关，
// 但未处理时会在日志里形成异常刷屏。文件日志 diag() 不受影响。
for (const s of [process.stdout, process.stderr]) {
  if (s && typeof s.on === 'function') {
    s.on('error', (e) => {
      if (e && e.code === 'EPIPE') { try { s.destroy() } catch (_) {} }
      else diag('stdio error: ' + (e && e.stack ? e.stack : e))
    })
  }
}
app.on('render-process-gone', (_e, wc, details) => {
  let url = '', pid = 0
  try { url = wc && wc.getURL ? wc.getURL() : ''; pid = wc && wc.getProcessId ? wc.getProcessId() : 0 } catch (_) {}
  diag(`render-process-gone: ${JSON.stringify(details)} pid=${pid} url=${url}`)
})
app.on('child-process-gone', (_e, details) => diag('child-process-gone: ' + JSON.stringify(details)))
app.on('will-quit', () => { try { globalShortcut.unregisterAll() } catch (e) {} if (_clipWatchTimer) { clearInterval(_clipWatchTimer); _clipWatchTimer = null } diag('app will-quit') })
app.on('window-all-closed', () => diag('app window-all-closed'))

// AppUserModelID 已在首次读取 userData 前设置，保证配置目录稳定为 %APPDATA%\声行。

// 本地原生崩溃转储：只存 %APPDATA%\声行\Crashpad，不上传任何服务器。
// 以前只有 render-process-gone 的 exitCode=-1，无法判断是 GPU、音频还是前端模块；
// 有了 minidump，下次可直接用 cdb/WinDbg 分析崩溃模块。必须在 ready 和创建窗口前启动。
try {
  crashReporter.start({
    productName: '声行',
    uploadToServer: false,
    compress: true,
    globalExtra: {
      appVersion: app.getVersion(),
      electronVersion: process.versions.electron || '',
      platform: `${process.platform}-${process.arch}`,
      gpuMode: 'disable-hardware-acceleration+disable-gpu',
    },
  })
  diag('crashReporter 已启动（仅本地，不上传） dumps=' + app.getPath('crashDumps'))
} catch (e) { diag('crashReporter 启动失败: ' + e) }

// 禁用硬件加速：本机 NVIDIA 驱动（nvlddmkm）频发 TDR 超时重置（事件查看器 Id=153），
// 会拖垮 Electron 的 GPU 进程，引发 renderer/network/audio 连锁崩溃、整个进程树
// 以 exitCode -1 被杀，导致页面白屏。禁用 GPU 走软件渲染可彻底规避（不影响日历/语音功能）。
app.disableHardwareAcceleration()
// 注：曾尝试追加 disable-gpu-compositing，但桌宠是 transparent 透明窗口，在 Windows
// 上依赖 DWM/合成器，禁用合成会导致主进程启动后秒崩且无任何崩溃日志，已回退。
// 也试过 disable-features=AudioServiceOutOfProcess（音频进程内运行），但音频一旦崩会直接
// 拖垮主进程（比进程外崩渲染更糟），也回退。仅保留 disable-gpu 绕开 D3D 设备；
// 渲染进程崩溃由下面的 attachCrashRecovery 自动 reload 兜底。
app.commandLine.appendSwitch('disable-gpu')
// 音频/视频崩溃连锁带崩整个进程树：AudioService → VideoCapture → render → GPU → Network
// 让音频进程内运行（虽主进程崩代价高，但比进程外连锁崩全集群好）
app.commandLine.appendSwitch('disable-features', 'AudioServiceOutOfProcess,MediaServiceSeparation')
// --no-sandbox：某些音频驱动（ToDesk Virtual Audio / Senary Audio）在沙箱内创建进程时会崩
app.commandLine.appendSwitch('no-sandbox')
// 崩溃自动恢复：TDR/音频服务崩溃导致渲染进程 exitCode -1 时，窗口会白屏但主进程仍在，
// 自动 reload 让页面复活（带冷却防崩溃-重载死循环）。主进程若也被 TDR 拖垮则由外部重启兜底。
const _reloadCooldown = {}
function attachCrashRecovery(win, name) {
  // 兜底：reload 带冷却，防止崩溃-重载死循环。崩溃/冻住都走同一套。
  const _tryReload = (reason) => {
    if (!win || win.isDestroyed()) return
    const now = Date.now()
    const last = _reloadCooldown[name] || 0
    if (now - last > 8000) {
      _reloadCooldown[name] = now
      diag(`${name} 渲染进程${reason}，8s 冷却内首次 → 自动 reload 恢复`)
      try { win.webContents.reload() } catch (e) { diag(`${name} reload 失败: ${e}`) }
    } else {
      diag(`${name} 渲染进程${reason}过于频繁（距上次 < 8s），跳过 reload 防死循环`)
    }
  }

  win.webContents.on('render-process-gone', (_e, details) => {
    let url = '', pid = 0
    try { url = win.webContents.getURL(); pid = win.webContents.getProcessId() } catch (_) {}
    diag(`${name} wc render-gone: ` + JSON.stringify(details) + ` pid=${pid} url=${url}`)
    if (details && details.reason === 'crashed' && win && !win.isDestroyed()) {
      _tryReload('崩溃')
    }
  })

  // 冻住自愈：AudioContext / getUserMedia 在某些机器上会让渲染线程卡主不崩，
  // Windows 上 disable-gpu 已开但还是偶发。卡主超过 5s 自动 reload。
  let freezeTimer = null
  win.webContents.on('unresponsive', () => {
    diag(`${name} wc unresponsive（冻结），5s 后自动 reload`)
    if (freezeTimer) clearTimeout(freezeTimer)
    freezeTimer = setTimeout(() => {
      // 确认还没 responsive 回来才 reload
      if (win && !win.isDestroyed()) {
        _tryReload('冻结')
      }
    }, 5000)
  })
  win.webContents.on('responsive', () => {
    diag(`${name} wc responsive（恢复）`)
    if (freezeTimer) { clearTimeout(freezeTimer); freezeTimer = null }
  })
}

const isDev = !app.isPackaged || !!process.env.ELECTRON_DEV

// ── 后端位置（可被环境变量覆盖）──────────────────────────────────────
// 主进程位于 frontend/electron/，项目根 = 上两级；不硬编码盘符，项目整体搬迁后自动适配
const PROJECT_ROOT = path.join(__dirname, '..', '..')

// ── Phase 6 fix: 顶层预加载 .env（resolveBackendDir/Port 在模块顶层立即执行，
//    而 applyUserBackendEnv 要到 app.whenReady() 之后才调，所以 .env 必须提前读）──
try { loadUserBackendEnv(process.env, path.join(app.getPath('userData'), '.env')) } catch (_) {}

const BACKEND_DIR = resolveBackendDir({
  packaged: app.isPackaged,
  resourcesPath: process.resourcesPath,
  projectRoot: PROJECT_ROOT,
  env: process.env,
})
const BACKEND_PORT = resolveBackendPort(process.env)
const BACKEND_HOST = '127.0.0.1'

let mainWindow = null
let petWindow = null
const speechArbiter = createSpeechArbiter()
let backendProc = null
let backendStartPromise = null
let backendStartGeneration = 0
let backendLogStream = null
let registeredHotkey = ''   // 实际注册成功的全局快捷键（切换桌宠），供托盘菜单/提示展示
let tray = null            // 系统托盘：关主窗口后驻留入口
let isQuitting = false     // true 时 close 事件不再拦截，真正退出
let backendStopping = false
let backendRestartCount = 0
let backendLastExitCode = null
const backendSupervisor = createBackendSupervisor()
async function ensureBackendReady() {
  return backendSupervisor.ensure(startBackend, async () => {
    const health = await checkBackendHealth()
    return !!(health && health.status === 'ok')
  })
}

// ── 外部看门狗：主进程被 TDR/原生崩溃整进程拖垮时自动重启 ──────────────
// 原理：以 ELECTRON_RUN_AS_NODE 启动独立 watchdog.cjs，父 pid 传当前进程；
// 主进程消失后 watchdog 检查「正常退出标记」，无标记则清后端、等端口释放、重启 exe。
let watchdogStateFile = null
let watchdogStopFile = null
function watchdogDir() {
  try {
    const dir = path.join(app.getPath('userData'), 'watchdog')
    fs.mkdirSync(dir, { recursive: true })
    return dir
  } catch (e) {
    return require('os').tmpdir()
  }
}
function writeWatchdogState() {
  if (!watchdogStateFile) return
  try {
    fs.writeFileSync(watchdogStateFile, JSON.stringify({
      parentPid: process.pid,
      stopFile: watchdogStopFile,
      logFile: crashLogPath,
      appExe: process.execPath,
      // Preserve explicit profile/debug arguments across watchdog restarts.
      // Otherwise an isolated test (or a user-launched custom profile) would
      // silently reopen the default userData after a crash.
      appArgs: (() => {
        const args = process.argv.slice(1)
        const kept = []
        for (let i = 0; i < args.length; i++) {
          const arg = args[i]
          if (/^--(?:user-data-dir|remote-debugging-port)=/.test(arg)) {
            kept.push(arg)
          } else if (/^--(?:user-data-dir|remote-debugging-port)$/.test(arg) && i + 1 < args.length) {
            kept.push(arg, args[++i])
          }
        }
        return kept.concat(app.isPackaged ? [] : [path.join(__dirname, '..')])
      })(),
      backendPid: backendProc ? backendProc.pid : null,
      backendPort: BACKEND_PORT,
    }), 'utf8')
  } catch (e) { diag('watchdog 状态写入失败: ' + e) }
}
function startWatchdog() {
  try {
    const dir = watchdogDir()
    watchdogStateFile = path.join(dir, 'state.json')
    watchdogStopFile = path.join(dir, 'normal-stop.flag')
    try { fs.unlinkSync(watchdogStopFile) } catch (e) {}   // 新一次运行：清掉上次的正常退出标记
    writeWatchdogState()
    // 打包后脚本在 resources/watchdog.cjs（extraResources，真实文件）；开发态在 electron/ 下
    const candidates = app.isPackaged
      ? [path.join(process.resourcesPath, 'watchdog.cjs'), path.join(__dirname, 'watchdog.cjs')]
      : [path.join(__dirname, 'watchdog.cjs')]
    const script = candidates.find((p) => { try { return fs.existsSync(p) } catch (e) { return false } })
    if (!script) { diag('watchdog 脚本不存在: ' + candidates.join(' | ')); return }
    const env = { ...process.env, ELECTRON_RUN_AS_NODE: '1' }
    const child = spawn(process.execPath, [script, '--state', watchdogStateFile], {
      detached: true,
      stdio: 'ignore',
      env,
      windowsHide: true,
    })
    child.unref()
    diag(`watchdog 已启动 pid=${child.pid}`)
  } catch (e) { diag('watchdog 启动失败: ' + e) }
}
function markNormalStop() {
  try {
    if (watchdogStopFile) fs.writeFileSync(watchdogStopFile, String(Date.now()), 'utf8')
  } catch (e) {}
}

// ── 智能助手会话跨窗口同步：主进程持有「当前活跃会话 id」真相，桌宠/助手共用 ──
let activeSessionId = null
let _ensuringSession = null

// 活跃会话 id 持久化：重启后恢复用户「上次正在聊」的会话，而不是跳到最近被触碰过的会话。
// 修复「刷新后活跃会话消失」：原先 activeSessionId 只在内存，冷启动永远取 sessions[0]（最近活跃），
// 一旦有别的会话（如桌宠/探测）更新过，用户原来的会话就被替换掉了。
function activeSessionFilePath() {
  try { return path.join(app.getPath('userData'), 'active_session.json') } catch { return null }
}
function loadPersistedActiveSession() {
  const f = activeSessionFilePath()
  if (!f) return null
  try {
    const raw = fs.readFileSync(f, 'utf-8').replace(/^\uFEFF/, '')   // 容忍外部编辑器写入的 BOM
    const obj = JSON.parse(raw)
    const id = obj && typeof obj.id === 'string' && obj.id ? obj.id : null
    return id
  } catch { return null }
}
function persistActiveSession(id) {
  const f = activeSessionFilePath()
  if (!f || !id) return
  try { fs.writeFileSync(f, JSON.stringify({ id, ts: Date.now() })) } catch (e) {}
}

/** 主进程内调用本地后端 JSON 接口（启动时取最近会话用）。 */
function backendRequest(method, urlPath, body) {
  return new Promise((resolve, reject) => {
    const data = body ? JSON.stringify(body) : null
    const req = http.request(
      {
        host: BACKEND_HOST,
        port: BACKEND_PORT,
        method,
        path: '/api' + urlPath,
        headers: data
          ? { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(data) }
          : {},
      },
      (res) => {
        let buf = ''
        res.on('data', (c) => (buf += c))
        res.on('end', () => {
          try { resolve(parseBackendResponse(res.statusCode, buf)) }
          catch (e) { reject(e) }
        })
      }
    )
    req.on('error', reject)
    if (data) req.write(data)
    req.end()
  })
}

/** 取当前活跃会话 id：已有则直接返回；否则从后端取最近会话，没有就新建默认。带并发守卫。 */
function ensureActiveSession() {
  if (activeSessionId) return Promise.resolve(activeSessionId)
  if (_ensuringSession) return _ensuringSession
  _ensuringSession = (async () => {
    const listState = { listConfirmed: false, sessions: [] }
    try {
      // 后端可能尚未就绪（冷启动 / 崩后重启）：重试拉取会话列表，避免过早返回 null 让渲染端误选最新会话。
      for (let attempt = 0; attempt < 5; attempt++) {
        try {
          const list = await backendRequest('GET', '/agent/sessions')
          if (observeSessionList(listState, list) && listState.sessions.length) break
        } catch (e) {}
        if (attempt < 4) await new Promise((r) => setTimeout(r, 350))
      }
      const sessions = listState.sessions
      // 优先恢复上次活跃的会话（若仍存在）；否则取最近活跃的。避免重启后跳到别的被触碰过的会话。
      const persisted = loadPersistedActiveSession()
      if (persisted && sessions.some((s) => s.id === persisted)) {
        activeSessionId = persisted
      } else if (sessions.length) {
        activeSessionId = sessions[0].id   // 后端已按最近活跃倒序
      }
      if (activeSessionId) {
        persistActiveSession(activeSessionId)
        // 广播权威活跃会话给所有窗口：纠正渲染端因后端未就绪而提前误选的 sessions[0]，并同步桌宠。
        try { broadcastAll('chat:active-session-changed', activeSessionId) } catch (e) {}
        return activeSessionId
      }
      // 只有至少一次成功确认列表为空，才允许创建；503/网络失败不能触发新建。
      if (!canCreateFirstSession(listState, activeSessionId)) return activeSessionId
      const created = await backendRequest('POST', '/agent/sessions', { title: '新对话' })
      activeSessionId = created && created.data && created.data.id
      if (activeSessionId) { persistActiveSession(activeSessionId); try { broadcastAll('chat:active-session-changed', activeSessionId) } catch (e) {} }
    } catch (e) {}
    return activeSessionId
  })()
  _ensuringSession.finally(() => { _ensuringSession = null })
  return _ensuringSession
}

/** 把事件广播给除发送者外的其它窗口（主窗口 / 桌宠窗口）。 */
function broadcastToOthers(sender, channel, payload) {
  for (const win of [mainWindow, petWindow]) {
    if (win && !win.isDestroyed() && win.webContents !== sender) {
      try { win.webContents.send(channel, payload) } catch (e) {}
    }
  }
}
/** 广播给所有窗口。 */
function broadcastAll(channel, payload) {
  for (const win of [mainWindow, petWindow]) {
    if (win && !win.isDestroyed()) {
      try { win.webContents.send(channel, payload) } catch (e) {}
    }
  }
}

// ── 网页阅读器：用户说「读一下XX网页」时，在应用内打开页面、提取正文、读给盲人听 ──
let readerWindow = null    // 阅读器窗口（可见，显示网页）
let readerState = null     // { url, title, segments: string[], index } 当前朗读进度

// ── 视觉识别独立窗口：手语识别 / 表情识别（独立 BrowserWindow，不挡主界面）──
let visionWindow = null    // { tab: 'sign' | 'face' } 由 vision.html + VisionApp.vue 渲染
let captionsWindow = null  // 听障实时字幕独立窗口（captions.html + CaptionsApp.vue）

// ── ffmpeg 目录（pydub 依赖）────────────────────────────────────────
function getFfmpegDir() {
  const candidates = [
    'C:\\Users\\Loen\\AppData\\Local\\Microsoft\\WinGet\\Packages\\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\\ffmpeg-9.1-full_build\\bin',
    'C:\\Program Files\\ffmpeg\\bin',
    'C:\\ffmpeg\\bin',
  ]
  for (const dir of candidates) {
    if (fs.existsSync(path.join(dir, 'ffmpeg.exe'))) return dir
  }
  // 退而求其次：从 PATH 里找
  const p = process.env.PATH || ''
  for (const seg of p.split(';')) {
    if (seg && fs.existsSync(path.join(seg, 'ffmpeg.exe'))) return seg
  }
  return null
}

function applyUserBackendEnv(env) {
  // Installed packages never include the developer's .env. Users can supply
  // their own keys in userData; explicit process/DB_PATH values win.
  const envPath = path.join(app.getPath('userData'), '.env')
  loadUserBackendEnv(env, envPath, (_loadedPath, loadedKeys) => {
    diag('已加载用户后端配置（不记录值）: ' + envPath + ' keys=' + loadedKeys.join(','))
  })
}

function buildBackendEnv() {
  const env = { ...process.env }
  applyUserBackendEnv(env)
  const ffmpegDir = getFfmpegDir()
  if (ffmpegDir) env.PATH = ffmpegDir + ';' + (env.PATH || '')
  env.PYTHONIOENCODING = 'utf-8'
  env.PYTHONUTF8 = '1'
  // 所有 Python 依赖已通过 pip 装进生产 python-runtime/site-packages
  // （重装声行时 site-packages 会被覆盖，以下流程可快速恢复：
  //   D:\timeplay\ShengXing\resources\calendar_backend\python-runtime\python.exe
  //     -m pip install --break-system-packages -r dev-requirements.txt
  //   先用 venv: python -m pip freeze > dev-requirements.txt 导出）
  // PYTHONPATH 不再需要注入开发 venv site-packages
  // const devSitePkgs = 'D:/timeplay/TimePlay/calendar_backend/.venv/Lib/site-packages'
  // try {
  //   if (fs.existsSync(devSitePkgs)) {
  //     const existing = env.PYTHONPATH || ''
  //     env.PYTHONPATH = devSitePkgs + (existing ? ';' + existing : '')
  //   }
  // } catch (e) { /* ignore */ }
  // 数据库默认持久化到 userData；显式 DB_PATH（进程环境或用户 .env）优先。
  // 只有默认 userData 库才执行首次迁移，绝不能覆盖外部测试/自定义库。
  try {
    const userDataDir = app.getPath('userData')
    const explicitDb = String(env.DB_PATH || '').trim()
    const userDb = resolveBackendDbPath(env, userDataDir)
    if (!explicitDb && !fs.existsSync(userDb)) {
      const srcDb = path.join(BACKEND_DIR, 'calendar.db')
      if (fs.existsSync(srcDb)) {
        try { fs.copyFileSync(srcDb, userDb); diag('首次迁移 calendar.db → userData: ' + userDb) } catch (e) { diag('迁移 calendar.db 失败: ' + e) }
      }
    }
    env.DB_PATH = userDb
  } catch (e) { diag('设置 DB_PATH 失败: ' + e) }
  return env
}

function openBackendLog() {
  try {
    const logDir = app.getPath('userData')
    if (!fs.existsSync(logDir)) fs.mkdirSync(logDir, { recursive: true })
    const file = path.join(logDir, 'backend.log')
    backendLogStream = fs.createWriteStream(file, { flags: 'a' })
  } catch (e) {
    /* ignore */
  }
}

function logBackend(chunk) {
  const text = chunk.toString()
  if (isDev && process.stdout && !process.stdout.destroyed) {
    try { process.stdout.write('[backend] ' + text) } catch (e) { if (e && e.code !== 'EPIPE') diag('backend stdout write err: ' + e) }
  }
  if (backendLogStream) {
    try { backendLogStream.write(text) } catch (e) {}
  }
}

// ── 探测后端端口是否已通 ────────────────────────────────────────────
function isPortOpen(port) {
  return new Promise((resolve) => {
    const req = http.get({ host: BACKEND_HOST, port, path: '/', timeout: 800 }, (res) => {
      res.resume()
      resolve(true)
    })
    req.on('error', () => resolve(false))
    req.on('timeout', () => { req.destroy(); resolve(false) })
  })
}

// ── 探测端口是否完全空闲（既不 LISTENING 也不 TIME_WAIT）──────────────
// 比 isPortOpen 更准确：TIME_WAIT 状态下 connect 会立即返回 ECONNREFUSED → 视为 free。
// LISTENING 状态下 connect 成功 → 视为 occupied。
function portIsFree(port) {
  const net = require('net')
  return new Promise((resolve) => {
    const sock = new net.Socket()
    let done = false
    const finish = (free) => {
      if (done) return
      done = true
      try { sock.destroy() } catch (e) {}
      resolve(free)
    }
    sock.setTimeout(800)
    sock.once('connect', () => finish(false))   // LISTENING → 已被占
    sock.once('timeout', () => finish(true))    // 超时 → 视为 free
    sock.once('error', (err) => {
      // ECONNREFUSED / EHOSTDOWN → TIME_WAIT / 无监听 → free
      finish(true)
    })
    try { sock.connect(port, BACKEND_HOST) } catch (e) { finish(true) }
  })
}

// 查询已在监听的后端实例健康信息（主要是它实际使用的 db_path）。
// 返回 null 表示不是声行后端 / 版本过旧无此接口 / 请求失败。
function checkBackendHealth() {
  return new Promise((resolve) => {
    const req = http.get({ host: BACKEND_HOST, port: BACKEND_PORT, path: '/api/health', timeout: 1500 }, (res) => {
      let body = ''
      res.on('data', (c) => { body += c })
      res.on('end', () => {
        try { resolve(JSON.parse(body)) } catch (e) { resolve(null) }
      })
    })
    req.on('error', () => resolve(null))
    req.on('timeout', () => { req.destroy(); resolve(null) })
  })
}

// 期望的用户库路径（与 buildBackendEnv 保持一致）
function expectedUserDb() {
  try {
    const env = { ...process.env }
    applyUserBackendEnv(env)
    return resolveBackendDbPath(env, app.getPath('userData'))
  } catch (e) { return null }
}

// 复用 8000 上已有后端前，确认它连的是当前用户库。
// 旧逻辑只探测端口能连就复用，孤儿后端若未带 DB_PATH 会连到项目目录空库，
// 导致日程/统计全部归零。返回 true=可安全复用。
async function canReuseExistingBackend() {
  const health = await checkBackendHealth()
  if (!health || health.status !== 'ok' || !health.db_path) {
    // 旧版后端没有 /api/health：不强行杀（可能是用户手动起的开发后端），按原行为复用
    logBackend('现有后端无 /api/health 响应（可能为旧版本或非声行服务），按兼容模式复用\n')
    return true
  }
  const expected = expectedUserDb()
  const norm = (p) => path.resolve(String(p)).toLowerCase()
  if (expected && norm(health.db_path) === norm(expected)) {
    logBackend(`复用现有后端（DB 校验通过：${health.db_path}，pid=${health.pid}）\n`)
    return true
  }
  logBackend(`⚠️ 现有后端 DB 不匹配，拒绝复用：现有=${health.db_path}，期望=${expected}，pid=${health.pid}\n`)
  return false
}

// 结束指定 PID 的进程树（用于清理连错库的孤儿后端）
function killPidTree(pid) {
  return new Promise((resolve) => {
    if (!pid) return resolve()
    // exec() 在 Windows 会拉 cmd.exe 弹黑窗 → 改用 execFile 直接跑 taskkill.exe
    const { execFile } = require('child_process')
    execFile('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true }, () => resolve())
  })
}

async function waitBackend(timeoutMs = 90000) {
  const start = Date.now()
  while (Date.now() - start < timeoutMs) {
    if (await isPortOpen(BACKEND_PORT)) return true
    await new Promise((r) => setTimeout(r, 500))
  }
  return false
}

// 在 PATH + 常见安装目录里查找可执行文件。
// 注意：uv.exe 常装在 %USERPROFILE%\.local\bin，但该目录不一定在 PATH 上，必须显式检查。
function findExecutable(name) {
  const dirs = []
  if (process.env.PATH) {
    for (const seg of process.env.PATH.split(path.delimiter)) {
      if (seg) dirs.push(seg)
    }
  }
  const home = process.env.USERPROFILE || (process.env.HOMEDRIVE + process.env.HOMEPATH)
  if (home) dirs.push(path.join(home, '.local', 'bin'))
  if (process.env.LOCALAPPDATA) dirs.push(path.join(process.env.LOCALAPPDATA, 'Microsoft', 'WindowsApps'))
  const names = process.platform === 'win32' ? [name + '.exe', name] : [name]
  for (const dir of dirs) {
    for (const n of names) {
      const candidate = path.join(dir, n)
      try { if (fs.existsSync(candidate)) return candidate } catch (e) {}
    }
  }
  return null
}

// 解析后端启动器，逐级兜底：
//   1. VOICE_CALENDAR_PYTHON 环境变量（原有覆盖行为，最高优先级）
//   2. 打包 python-runtime\python.exe（基础解释器 + 同目录 Lib\site-packages）
//   3. 打包/项目内 .venv\Scripts\python.exe
//   4. uv run：开发环境自愈；正式包不依赖它
//   5. 系统 python / py（最后兜底，已知本机可能缺依赖，仅作尽力而为）
// 返回 { cmd, args, label }；全部不可用返回 null。
// 背景：electron-builder 重打包时可能未把 resources/calendar_backend/.venv 拷进去，
// 原先只检查 .venv，缺失就直接报「未找到 Python 解释器」并放弃启动后端。
function resolveBackendLauncher(backendDir) {
  if (process.env.VOICE_CALENDAR_PYTHON) {
    const p = process.env.VOICE_CALENDAR_PYTHON
    if (fs.existsSync(p)) return { cmd: p, args: [], label: 'env VOICE_CALENDAR_PYTHON=' + p }
  }
  // 优先选 pythonw.exe（无控制台，不弹黑窗口）
  const runtimePyw = path.join(backendDir, 'python-runtime', 'pythonw.exe')
  if (fs.existsSync(runtimePyw)) return { cmd: runtimePyw, args: [], label: 'packaged python-runtime pythonw.exe ' + runtimePyw }
  const runtimePy = path.join(backendDir, 'python-runtime', 'python.exe')
  if (fs.existsSync(runtimePy)) return { cmd: runtimePy, args: [], label: 'packaged python-runtime python.exe ' + runtimePy }
  const venvPyw = path.join(backendDir, '.venv', 'Scripts', 'pythonw.exe')
  if (fs.existsSync(venvPyw)) return { cmd: venvPyw, args: [], label: 'venv pythonw.exe ' + venvPyw }
  const venvPy = path.join(backendDir, '.venv', 'Scripts', 'python.exe')
  if (fs.existsSync(venvPy)) return { cmd: venvPy, args: [], label: 'venv python.exe ' + venvPy }
  const uv = findExecutable('uv')
  if (uv) {
    const reqFile = path.join(backendDir, 'requirements.txt')
    const args = ['run', '--quiet']
    if (fs.existsSync(reqFile)) args.push('--with-requirements', reqFile)
    args.push('python')
    return { cmd: uv, args, label: 'uv run (自愈建环境)' }
  }
  for (const name of ['pythonw', 'python', 'py']) {
    const exe = findExecutable(name)
    if (exe) return { cmd: exe, args: [], label: 'system ' + name + ' (' + exe + ')' }
  }
  return null
}

// ── 启动后端 ────────────────────────────────────────────────────────
function startBackend() {
  // 探活/清理/spawn 互斥；进程异常退出时会使旧等待立即失效，允许定时重启。
  if (backendStartPromise) return backendStartPromise
  const generation = ++backendStartGeneration
  const promise = startBackendOnce(generation)
  backendStartPromise = promise
  promise.finally(() => {
    if (backendStartGeneration === generation && backendStartPromise === promise) {
      backendStartPromise = null
    }
  }).catch(() => { /* startBackendOnce 返回 false；防止 finally 链产生未处理拒绝 */ })
  return promise
}

function invalidateBackendStart(generation) {
  if (generation !== backendStartGeneration) return
  backendStartGeneration += 1
  backendStartPromise = null
}

async function startBackendOnce(generation) {
  // 进程句柄存在不等于健康；无响应时给它一次恢复窗口，不能立即向 UI 报告成功。
  if (backendProc) return waitBackend(5000)
  openBackendLog()
  if (await isPortOpen(BACKEND_PORT)) {
    if (await canReuseExistingBackend()) {
      return true
    }
    // 现有实例连错库（多为崩溃后残留的孤儿后端）：结束它，腾出端口后由本进程重新拉起。
    const health = await checkBackendHealth()
    logBackend(`清理连错库的残留后端 pid=${health && health.pid}\n`)
    await killPidTree(health && health.pid)
    // ── 关键修复：Windows TIME_WAIT 陷阱 ──────────────────────
    // Windows 上杀进程后端口会进入 TIME_WAIT 状态 120s，uvicorn 此时 bind 会报 Errno 10048。
    // 先等 3s 让操作系统开始回收，再用 portIsFree 探测（比 isPortOpen 更准 — TIME_WAIT 会返回 true）。
    // 最多等 60s，等不到就强制 spawn（让 uvicorn 报 bind 失败，supervisor 下轮重启会再等）。
    await new Promise((r) => setTimeout(r, 3000))
    let waited = 0
    for (let i = 0; i < 120; i++) {
      const free = await portIsFree(BACKEND_PORT)
      if (free) {
        logBackend(`端口 ${BACKEND_PORT} 已释放（等待 ${waited}ms）\n`)
        break
      }
      waited += 500
      await new Promise((r) => setTimeout(r, 500))
    }
    if (await portIsFree(BACKEND_PORT) === false && await isPortOpen(BACKEND_PORT) === false) {
      logBackend(`端口 ${BACKEND_PORT} 处于 TIME_WAIT 状态（等待 ${waited}ms），强制拉起 uvicorn…\n`)
      // 不 return false — 让 spawn 继续；uvicorn 可能在 TIME_WAIT 下 bind 成功（取决于 Windows 版本）
    }
  }
  if (!fs.existsSync(path.join(BACKEND_DIR, 'main.py'))) {
    logBackend(`后端目录无效：找不到 main.py（BACKEND_DIR=${BACKEND_DIR}）\n`)
    return false
  }
  const launcher = resolveBackendLauncher(BACKEND_DIR)
  if (!launcher) {
    logBackend(
      '未找到任何可用的 Python 启动器：已尝试 VOICE_CALENDAR_PYTHON / 打包 .venv / uv run / 系统 python(py)。\n' +
      `BACKEND_DIR=${BACKEND_DIR}\n` +
      '请检查 resources/calendar_backend 是否完整，或安装 uv（https://docs.astral.sh/uv/）。\n'
    )
    return false
  }
  const pyArgs = ['-m', 'uvicorn', 'main:app', '--host', BACKEND_HOST, '--port', String(BACKEND_PORT)]
  const args = [...launcher.args, ...pyArgs]
  logBackend(`启动后端 [${launcher.label}]：${launcher.cmd} ${args.join(' ')}\n`)
  logBackend(`  cwd=${BACKEND_DIR}  main.py_exists=${fs.existsSync(path.join(BACKEND_DIR,'main.py'))}  sign_seq_exists=${fs.existsSync(path.join(BACKEND_DIR,'sign_sequence.py'))}\n`)
  backendProc = spawn(launcher.cmd, args, {
    cwd: BACKEND_DIR,
    env: buildBackendEnv(),
    windowsHide: true,
    detached: true,         // backend 独立于 Electron 主进程：GPU crash/主进程崩时 backend 继续活
  })
  backendProc.unref()        // 让 backend 不在 Node 事件循环里保持活跃；主进程崩后不受牵连
  backendProc.stdout.on('data', logBackend)
  backendProc.stderr.on('data', logBackend)
  writeWatchdogState()   // 把后端 pid 同步给 watchdog，主进程崩后好清理残留
  // Node ChildProcess 有两条独立失败路径：exit（进程已退）和 error（spawn 失败 / IPC 管道异常）。
  // error 如果不监听，Node.js 默认当 uncaughtException 处理 → 直接带崩主进程。
  backendProc.on('error', (err) => {
    diag(`backendProc error: ${err && err.message || err}`)
    logBackend(`后端进程 error: ${err && err.message || err}\n`)
    // 模拟 exit handler 路径：nullify + schedule restart，但不要重复 scheduleRestart
    if (backendProc) { backendProc = null }
    if (backendStopping || isQuitting) return
    backendSupervisor.invalidateStarting()
    backendRestartCount += 1
    const scheduled = backendSupervisor.scheduleRestart(800, async () => {
      if (backendStopping || isQuitting) return false
      const ok = await startBackend()
      if (ok) { backendRestartCount = 0; backendSupervisor.resetFailures() }
      return ok
    })
    if (!scheduled) logBackend('后端 error 后重启已达频率上限\n')
  })
  backendProc.on('exit', (code) => {
    logBackend(`后端进程退出，code=${code}\n`)
    backendProc = null
    backendLastExitCode = code
    // 即使 waitBackend 的 90 秒探测尚未结束，也不能让旧 Promise 挡住重启。
    if (!backendStopping && !isQuitting) {
      invalidateBackendStart(generation)
      backendSupervisor.invalidateStarting()
    }
    writeWatchdogState()
    if (backendStopping || isQuitting) return
    backendRestartCount += 1
    const scheduled = backendSupervisor.scheduleRestart(1200, async () => {
      if (backendStopping || isQuitting) return false
      const ok = await startBackend()
      if (ok) {
        backendRestartCount = 0
        backendSupervisor.resetFailures()
      }
      return ok
    })
    if (!scheduled) logBackend('后端重启已达频率上限或已有待执行重启，等待下一次对话前恢复\n')
  })
  // uv 首次运行需下载解释器 + 安装依赖，给更长超时；其它走默认 90s
  return waitBackend(launcher.label.startsWith('uv') ? 150000 : 90000)
}

// ── 关闭后端（杀进程树）────────────────────────────────────────────
function killBackend() {
  backendStopping = true
  backendSupervisor.resetFailures()
  if (backendProc) {
    const pid = backendProc.pid
    try { backendProc.kill() } catch (e) {}
    if (pid) {
      // exec() 拉 cmd.exe 弹黑窗 → 改用 execFile
      const { execFile } = require('child_process')
      execFile('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true }, () => {})
    }
    backendProc = null
  }
  if (backendLogStream) {
    try { backendLogStream.end() } catch (e) {}
    backendLogStream = null
  }
}

// ── 手势常驻监听：隐藏窗口后台盯摄像头，张开手掌停留 1s 唤醒，手势触发电脑动作 ──
// 两段式（与语音唤醒词同思路）：待命 2fps 低功耗（320px 小帧送后端 sign/detect）
// → 手掌停留 1s → 激活 10fps 完整识别 → 新出现的手势触发动作（媒体键/音量）
// → 3s 无手回待命。必须用隐藏 BrowserWindow 而不是主窗口后台 tab：
// 主窗口最小化后 rAF 会被 Electron 节流停帧，这里 backgroundThrottling:false 保活。
let gestureWatchWin = null
// 2026-12-29：默认关闭。此前默认 true，每次启动声行都会建隐藏窗口开摄像头，
// 插着手机当 USB 摄像头时手机端会一直亮起（用户明确反馈很烦）。改为用户自己在托盘开启，
// 且开关状态记到文件，下次启动沿用（没设置过就是关）。
let gestureWatchEnabled = false
const gesturePrefFile = () => {
  try { return path.join(app.getPath('userData'), 'gesture_watch.json') } catch { return null }
}
function loadGesturePref() {
  try {
    const p = gesturePrefFile()
    if (!p || !fs.existsSync(p)) return false      // 从未设置 → 关
    return !!JSON.parse(fs.readFileSync(p, 'utf8')).enabled
  } catch { return false }
}
function saveGesturePref(enabled) {
  try {
    const p = gesturePrefFile()
    if (p) fs.writeFileSync(p, JSON.stringify({ enabled: !!enabled }), 'utf8')
  } catch {}
}
const gestureLastFire = {}       // label → ts（主进程侧二次冷却，防页面重复上报）
const GESTURE_ACTION_MAP = {
  fist: 'media_play_pause',     // 👊 播放/暂停
  peace: 'media_next',          // ✌️ 下一首
  victory: 'media_next',
  ok: 'media_previous',         // 👌 上一首
  thumbs_up: 'volume_up',       // 👍 音量+
  thumbs_down: 'volume_down',   // 👎 音量-
}
function createGestureWatcher() {
  if (gestureWatchWin && !gestureWatchWin.isDestroyed()) return
  try {
    gestureWatchWin = new BrowserWindow({
      show: false,
      width: 320,
      height: 240,
      title: '声行手势监听',
      webPreferences: {
        preload: path.join(__dirname, 'gestureWatchPreload.cjs'),
        backgroundThrottling: false,   // 隐藏窗口仍跑定时器/截帧循环
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: false,
      },
    })
    const q = 'host=' + encodeURIComponent(BACKEND_HOST) + '&port=' + encodeURIComponent(BACKEND_PORT)
    gestureWatchWin.loadFile(path.join(__dirname, 'gestureWatch.html'), { search: q })
    gestureWatchWin.on('closed', () => { gestureWatchWin = null })
    diag('手势监听窗口已创建 port=' + BACKEND_PORT)
  } catch (e) {
    diag('手势监听窗口创建失败: ' + e)
    gestureWatchWin = null
  }
}
function destroyGestureWatcher() {
  try { if (gestureWatchWin && !gestureWatchWin.isDestroyed()) gestureWatchWin.close() } catch (e) {}
  gestureWatchWin = null
}
function setGestureWatch(enabled) {
  gestureWatchEnabled = !!enabled
  saveGesturePref(gestureWatchEnabled)
  diag('手势监听开关: ' + (gestureWatchEnabled ? '开' : '关'))
  if (gestureWatchEnabled) {
    // 等后端就绪再开（后端挂了页面自己会轮询重探，这里只是避免无谓的摄像头空开）
    ensureBackendReady().then(() => createGestureWatcher()).catch(() => createGestureWatcher())
  } else {
    destroyGestureWatcher()
  }
  try { if (tray) tray.setContextMenu(buildTrayMenu()) } catch (e) {}
}
function notifyGestureUi(type, payload) {
  for (const w of [mainWindow, petWindow]) {
    try { if (w && !w.isDestroyed()) w.webContents.send('gesture:action', Object.assign({ type }, payload || {})) } catch (e) {}
  }
}
ipcMain.on('gesture-watch:diag', (_e, msg) => diag('[手势监听] ' + String(msg || '').slice(0, 300)))
ipcMain.on('gesture-watch:event', (_e, evt) => {
  if (!evt || typeof evt !== 'object') return
  const type = String(evt.type || '')
  if (type === 'camera-ok') diag('[手势监听] 摄像头已连接 ' + (evt.device || ''))
  else if (type === 'camera-error') diag('[手势监听] 摄像头异常: ' + (evt.message || '?'))
  else if (type === 'wake') { diag('[手势监听] 手掌停留 1s → 识别模式'); notifyGestureUi('wake', { zh: '🖐️ 手势监听已唤醒' }) }
  else if (type === 'sleep') diag('[手势监听] 手离开 → 待命')
  else if (type === 'state') { /* 轻量状态心跳，不落日志 */ }
  else if (type === 'gesture') {
    const label = String(evt.label || '')
    const action = GESTURE_ACTION_MAP[label]
    if (!action) return
    const now = Date.now()
    if (now - (gestureLastFire[label] || 0) < 2500) return
    gestureLastFire[label] = now
    diag('[手势监听] 动作 ' + label + ' → ' + action)
    Promise.resolve(executeAction({ action })).then((r) => {
      diag('[手势监听] 动作结果 ' + label + ': ' + (r && r.ok ? 'ok ' + (r.message || '') : 'fail ' + ((r && r.message) || '')))
      notifyGestureUi('action', { label: label, zh: evt.zh || label, action, ok: !!(r && r.ok), message: (r && r.message) || '' })
    }).catch((e) => diag('[手势监听] 动作执行异常: ' + e))
  }
})

// ── 系统托盘：关主窗口后驻留托盘，小伴保留桌面，托盘可唤回/退出 ──────
function resolveTrayIcon() {
  // 候选：开发态 electron/ 目录、打包后 asar 内、项目根 assets
  const candidates = [
    path.join(__dirname, 'app-icon.ico'),
    path.join(__dirname, '..', '..', 'assets', 'app-icon.ico'),
  ]
  for (const p of candidates) {
    try {
      if (fs.existsSync(p)) {
        const img = nativeImage.createFromPath(p)
        if (img && !img.isEmpty()) return img
      }
    } catch (e) {}
  }
  return nativeImage.createEmpty()
}
function buildTrayMenu() {
  return Menu.buildFromTemplate([
    { label: '打开主窗口', click: () => showMain() },
    { label: '显示/隐藏桌宠' + (registeredHotkey ? `（${registeredHotkey}）` : ''), click: () => togglePet() },
    { type: 'separator' },
    { label: '手势常驻监听（摄像头）', type: 'checkbox', checked: gestureWatchEnabled, click: (item) => setGestureWatch(item.checked) },
    { type: 'separator' },
    { label: '退出声行', click: () => quitApp() },
  ])
}
function createTray() {
  if (tray) return tray
  try {
    tray = new Tray(resolveTrayIcon())
    tray.setToolTip('声行')
    tray.setContextMenu(buildTrayMenu())
    tray.on('click', () => {
      if (mainWindow && !mainWindow.isDestroyed()) {
        if (mainWindow.isVisible() && !mainWindow.isMinimized()) mainWindow.hide()
        else showMain()
      } else {
        createWindow()
      }
    })
    diag('tray created')
  } catch (e) { diag('createTray err: ' + e) }
  return tray
}
function showMain() {
  if (!mainWindow || mainWindow.isDestroyed()) { createWindow(); return }
  if (mainWindow.isMinimized()) mainWindow.restore()
  mainWindow.show()
  mainWindow.focus()
}
/** 显示/隐藏桌宠（右键菜单 / 托盘 / 全局快捷键共用）。隐藏时暂停唤醒，显示时恢复。 */
function togglePet() {
  if (!petWindow || petWindow.isDestroyed()) { createPetWindow(); return }
  if (petWindow.isVisible()) {
    hidePetWindow('托盘/快捷键')
  } else {
    showPetWindow('托盘/快捷键')
  }
}
function quitApp() {
  isQuitting = true
  diag('quitApp: 退出应用，关闭主窗口与桌宠')
  try { if (visionWindow && !visionWindow.isDestroyed()) visionWindow.close() } catch (e) {}
  try { if (captionsWindow && !captionsWindow.isDestroyed()) captionsWindow.close() } catch (e) {}
  try { if (petWindow && !petWindow.isDestroyed()) petWindow.close() } catch (e) {}
  try { if (mainWindow && !mainWindow.isDestroyed()) mainWindow.close() } catch (e) {}
  // 注：用户显式退出时 killBackend() 是合理的（clean shutdown），
  // 但 backend 由 backend_guard 守护的话会自动重拉。如果希望完全退出不重启 backend，
  // 可以让 backend_guard 检测到 normal-stop.flag 时跳过 spawn。
  killBackend()
  app.quit()
}

// ── 创建窗口 ────────────────────────────────────────────────────────
function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1100,
    height: 760,
    minWidth: 900,
    minHeight: 600,
    title: '声行：面向视障者与老年人的语音日程与出行辅助系统',
    icon: path.join(__dirname, 'app-icon.ico'),
    backgroundColor: '#f5f7fa',
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      preload: path.join(__dirname, 'preload.cjs'),
      // 允许提醒播报等无用户手势场景直接播放音频
      autoplayPolicy: 'no-user-gesture-required',
      // 关键：盲人切到浏览器（12306/携程/高德）时主窗口退到后台，
      // 若被节流，唤醒词监听的音频处理会停掉 → 喊「小伴」无反应。关闭后台节流，唤醒零阻碍。
      backgroundThrottling: false,
    },
  })

  // 诊断：主窗口渲染进程 console 转发到 crash.log（排查唤醒/语音）
  mainWindow.webContents.on('console-message', (_e, level, message) => {
    diag(`main-wc[${level}] ${message}`)
  })

  if (process.env.ELECTRON_DEV) {
    mainWindow.loadURL(process.env.ELECTRON_RENDERER_URL || 'http://127.0.0.1:5173')
    mainWindow.webContents.openDevTools({ mode: 'detach' })
  } else {
    mainWindow.loadFile(path.join(__dirname, '..', 'dist', 'index.html'))
  }

  // 关主窗口 = 隐藏到托盘（不销毁、不退出），小伴继续在桌面；仅 isQuitting 时真正关闭
  mainWindow.on('close', (e) => {
    if (!isQuitting) {
      e.preventDefault()
      mainWindow.hide()
      if (!tray) createTray()
    }
  })
  mainWindow.on('closed', () => { speechArbiter.releaseOwner('main'); mainWindow = null })
  attachCrashRecovery(mainWindow, 'main')
  mainWindow.webContents.on('unresponsive', () => {
    let url = ''
    try { url = mainWindow.webContents.getURL() } catch (_) {}
    diag('main wc unresponsive url=' + url)
  })
  mainWindow.webContents.on('responsive', () => diag('main wc responsive'))
  mainWindow.webContents.on('did-fail-load', (_e, errorCode, errorDescription, validatedURL, isMainFrame) => {
    if (isMainFrame) diag(`main did-fail-load code=${errorCode} desc=${errorDescription} url=${validatedURL}`)
  })
  mainWindow.webContents.on('crashed', (_e, killed) => diag('main wc crashed killed=' + killed))
  mainWindow.on('closed', () => diag('mainWindow closed'))

  // 外链交给默认浏览器，不在应用内打开
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) {
      shell.openExternal(url)
      notifyPageEntered(url, false)   // 主窗口点开的链接：桌宠静默进入页面模式，不重复问候
      return { action: 'deny' }
    }
    return { action: 'allow' }
  })
}

// ── 给桌宠窗口加 WS_EX_TOOLWINDOW：从任务栏 / Dock / Alt-Tab 的窗口枚举里隐藏 ──
// Electron 的 skipTaskbar 只去掉任务栏按钮；Lume Dock 等第三方 Dock 直接枚举系统可见窗口，
// 仍会把小伴当成普通窗口，在悬停预览里显示成一块"网页"。加 WS_EX_TOOLWINDOW(0x80) 后，
// 标准任务栏、Alt-Tab 以及大多数 Dock 都会按惯例过滤掉它。
let applyToolWindow = () => {}
// 显式断言/自愈 WS_EX_TOPMOST：GPU 驱动 TDR 重置、资源管理器重启、第三方窗口管理工具
// 干预，或 Electron 对 focusable:false 透明窗口的处理，都可能让 alwaysOnTop 在运行中丢失，
// 小伴随之被普通窗口压住。仅在检测到 TOPMOST 位缺失时才用 HWND_TOPMOST 恢复。
let assertPetTopmost = () => {}
// 取鼠标左键 / Esc 状态原始值（GetAsyncKeyState；koffi 加载失败时为 null，菜单外部关闭自动降级，不影响窗口内关闭）
let getLButtonState = null
let getEscState = null
let koffiLoadedFrom = ''
function loadKoffiForMainProcess() {
  const platform = `${process.platform}_${process.arch}`
  const candidates = [
    // electron-builder.yml 的 extraResources 会把原生模块放到这里（asar 外）。
    path.join(process.resourcesPath || '', 'koffi', platform, 'koffi.node'),
    // asarUnpack 的常见位置；直接 require .node，绕开 asar 内可选依赖解析。
    path.join(process.resourcesPath || '', 'app.asar.unpacked', 'node_modules', '@koromix', `koffi-${process.platform}-${process.arch}`, 'index.js'),
    // 开发环境 / 未走 extraResources 的目录式构建。
    path.join(__dirname, '..', 'node_modules', '@koromix', `koffi-${process.platform}-${process.arch}`, 'index.js'),
  ]
  for (const candidate of candidates) {
    if (!candidate || !fs.existsSync(candidate)) continue
    try {
      const native = require(candidate)
      koffiLoadedFrom = candidate
      return native
    } catch (e) {
      diag('koffi candidate failed: ' + candidate + ' ' + e)
    }
  }
  koffiLoadedFrom = 'require(koffi)'
  return require('koffi')
}
try {
  const koffi = loadKoffiForMainProcess()
  diag('koffi loaded: ' + koffiLoadedFrom)
  // ── 立即释放控制台，彻底免疫 ConsoleCtrlEvent ──
  // ToDesk 远程桌面重连/断开会给控制台群发 CTRL_CLOSE_EVENT/CTRL_LOGOFF_EVENT，
  // Node.js 默认不处理 → TerminateProcess 整个进程树。FreeConsole() 后脱离控制台，
  // 就不会再收到这些事件了。Electron GUI 不受影响，console.log 也已被 stdout EPIPE 保护。
  {
    const kernel32 = koffi.load('kernel32.dll')
    const FreeConsole = kernel32.func('bool __stdcall FreeConsole()')
    const ok = FreeConsole()
    diag('FreeConsole 释放控制台 result=' + ok + ' (之后控制台事件不会再杀进程)')
  }
  // ── 额外：SIGBREAK（Windows Ctrl+Break 或控制台 Ctrl+Break）──
  process.on('SIGBREAK', () => diag('★ SIGBREAK received (Windows Ctrl+Break)'))

  const user32 = koffi.load('user32.dll')
  const GetWindowLongPtrW = user32.func('GetWindowLongPtrW', 'int64', ['intptr', 'int'])
  const SetWindowLongPtrW = user32.func('SetWindowLongPtrW', 'int64', ['intptr', 'int', 'int64'])
  const SetWindowPos = user32.func('SetWindowPos', 'int', ['intptr', 'intptr', 'int', 'int', 'int', 'int', 'uint'])
  const GetAsyncKeyState = user32.func('GetAsyncKeyState', 'short', ['int'])
  const VK_LBUTTON = 0x01
  const VK_ESCAPE = 0x1B
  getLButtonState = () => { try { return GetAsyncKeyState(VK_LBUTTON) } catch { return 0 } }
  // 高位=当前按下；低位=自上次调用以来按过（覆盖极快的一次点按）
  getEscState = () => { try { return GetAsyncKeyState(VK_ESCAPE) } catch { return 0 } }
  const GWL_EXSTYLE = -20
  const WS_EX_TOOLWINDOW = 0x80n
  applyToolWindow = (win) => {
    try {
      if (!win || win.isDestroyed()) return
      const hwnd = win.getNativeWindowHandle().readBigUInt64LE(0)
      const ex = BigInt(GetWindowLongPtrW(hwnd, GWL_EXSTYLE))
      if (!(ex & WS_EX_TOOLWINDOW)) {
        SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_TOOLWINDOW)
        // 刷新帧使样式立即生效：NOMOVE|NOSIZE|NOZORDER|NOACTIVATE|FRAMECHANGED
        SetWindowPos(hwnd, 0n, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)
        diag('pet: applied WS_EX_TOOLWINDOW, ex=0x' + GetWindowLongPtrW(hwnd, GWL_EXSTYLE).toString(16))
      }
    } catch (e) { diag('applyToolWindow err: ' + e) }
  }
  const WS_EX_TOPMOST = 0x8n
  const HWND_TOPMOST = -1n
  // NOSIZE(0x1)|NOMOVE(0x2)|NOACTIVATE(0x10)：只改 z-order，不动位置/尺寸/不抢焦点
  const SWP_TOPMOST_FLAGS = 0x0001 | 0x0002 | 0x0010
  assertPetTopmost = (win) => {
    try {
      if (!win || win.isDestroyed() || !win.isVisible()) return
      const hwnd = win.getNativeWindowHandle().readBigUInt64LE(0)
      const ex = BigInt(GetWindowLongPtrW(hwnd, GWL_EXSTYLE))
      if (!(ex & WS_EX_TOPMOST)) {
        const ok = SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_TOPMOST_FLAGS)
        diag('pet: TOPMOST missing -> restored ok=' + ok + ' ex=0x' + GetWindowLongPtrW(hwnd, GWL_EXSTYLE).toString(16))
      }
    } catch (e) { diag('assertPetTopmost err: ' + e) }
  }
} catch (e) { diag('koffi init failed: ' + e) }

// ── 右键菜单「点窗口外自动关闭」监视 ───────────────────────────────
// 桌宠窗口 focusable:false（不抢用户正在输入的窗口焦点），右键不会让它成为前台窗口，
// 因此不能用 GetForegroundWindow / window.blur 判断「是否点了别处」。
// 改用：菜单打开期间，鼠标移出窗口矩形 且 检测到左键点击 → 通知渲染层关菜单。
// 点击判定 = 当前按下(0x8000) 或 自上次轮询以来按过(0x0001 低位)，覆盖快速点击；
// 鼠标只是移出窗口但没点击不会关，避免误关。仅菜单打开时运行，关闭即停。
let menuCloseTimer = null
function stopMenuCloseWatch() {
  if (menuCloseTimer) { clearInterval(menuCloseTimer); menuCloseTimer = null }
}
function startMenuCloseWatch() {
  stopMenuCloseWatch()
  if (!getLButtonState || !petWindow || petWindow.isDestroyed()) {
    diag(`menu-watch: 未启动（koffi=${!!getLButtonState}, petWindow=${!!petWindow}）；窗口外点击将无法关闭菜单`)
    return
  }
  diag('menu-watch: 已启动（全局鼠标/Esc 监视）')
  getLButtonState()  // 清掉「自上次调用以来按过」的低位
  if (getEscState) getEscState()   // 同上，清掉 Esc 历史位，避免菜单刚打开就被旧按键关掉
  let prevDown = false
  menuCloseTimer = setInterval(() => {
    try {
      if (!petWindow || petWindow.isDestroyed()) { stopMenuCloseWatch(); return }
      // Esc 关闭菜单：桌宠 focusable:false 永远拿不到键盘焦点，渲染层 keydown 不会触发，
      // 因此在菜单打开期间用 GetAsyncKeyState 检测（菜单关闭即停，不做全局键盘钩子）。
      if (getEscState) {
        const esc = getEscState()
        if ((esc & 0x8000) !== 0 || (esc & 0x0001) !== 0) {
          petWindow.webContents.send('pet:hide-menu')
          stopMenuCloseWatch()
          return
        }
      }
      const cursor = screen.getCursorScreenPoint()
      const b = petWindow.getBounds()
      const inWindow = cursor.x >= b.x && cursor.x < b.x + b.width &&
                       cursor.y >= b.y && cursor.y < b.y + b.height
      // 每轮只读取一次：低位「自上次调用以来按过」会被读取清除，
      // 同一轮重复调用可能把一次短点击的历史位丢掉。
      const st = getLButtonState()
      const down = (st & 0x8000) !== 0          // 当前按下
      const pressedSince = (st & 0x0001) !== 0  // 自上次轮询以来按过（覆盖极快点击）
      if (down || pressedSince) {
        diag(`menu-watch: lbutton=${st} down=${down} pressedSince=${pressedSince} inWindow=${inWindow} cursor=${cursor.x},${cursor.y} bounds=${b.x},${b.y},${b.width},${b.height}`)
      }
      if (!inWindow && (down || pressedSince || (!prevDown && down))) {
        diag('menu-watch: 外部左键 → 发送 pet:hide-menu')
        petWindow.webContents.send('pet:hide-menu')
        stopMenuCloseWatch()
        return
      }
      prevDown = down
    } catch (e) { diag('menu watch err: ' + e) }
  }, 40)
}

// ── 桌宠「小伴」：透明置顶无边框小窗口，应用后台运行时也在桌面 ──────
// 鼠标穿透：transparent 窗口的透明矩形仍会拦截 OS 鼠标事件（挡住控制中心/任务栏等系统 UI），
// 默认整窗穿透到桌面，仅当鼠标落在小伴头像/气泡/右键菜单上时才切回接收鼠标事件。
// 命中判定放在【主进程】：用全局鼠标位置轮询 + 渲染层上报的交互区矩形做 hit-test。
// 不能只依赖渲染层 mousemove——setIgnoreMouseEvents({forward:true}) 转发的事件在控制中心/任务栏
// 等系统浮层出现后会停摆，导致 petMouseOver 卡死、拖不动小伴；主进程轮询不依赖转发，可自愈。
let petMouseOver = false
let petMenuOpen = false
let petDragging = false
let petHitRects = []            // 渲染层上报的交互区矩形（CSS px，相对窗口客户区）：头像/气泡/菜单
let petHitPoll = null           // 主进程命中轮询定时器
let lastPetIgnore = null        // 去重：状态没变就不重复调 setIgnoreMouseEvents，避免抖动
function applyPetClickThrough() {
  if (!petWindow || petWindow.isDestroyed()) return
  // 拖动中 / 菜单打开 → 必须接收鼠标；否则按命中判定
  const passthrough = !petDragging && !petMenuOpen && !petMouseOver
  if (passthrough === lastPetIgnore) return
  lastPetIgnore = passthrough
  try {
    petWindow.setIgnoreMouseEvents(passthrough, { forward: true })
    diagThrottled('pet-through', `pet mouse-through=${passthrough} dragging=${petDragging} menu=${petMenuOpen} over=${petMouseOver}`)
  } catch (e) { diag('pet setIgnoreMouseEvents err ' + e) }
}
function updatePetHitTest() {
  if (!petWindow || petWindow.isDestroyed() || !petWindow.isVisible() || petDragging) return
  try {
    const cursor = screen.getCursorScreenPoint()
    const [wx, wy] = petWindow.getPosition()
    const hit = petHitRects.some(r => Number.isFinite(r.x) && Number.isFinite(r.y) &&
      Number.isFinite(r.width) && Number.isFinite(r.height) &&
      cursor.x >= wx + r.x && cursor.x < wx + r.x + r.width &&
      cursor.y >= wy + r.y && cursor.y < wy + r.y + r.height)
    if (hit !== petMouseOver) {
      petMouseOver = hit
      applyPetClickThrough()
    }
  } catch (e) { diag('pet hit-test err ' + e) }
}
function resetPetInteractionState() {
  petMouseOver = false
  petMenuOpen = false
  petDragging = false
  lastPetIgnore = null
  stopMenuCloseWatch()
}
function hidePetWindow(source = 'hide') {
  if (!petWindow || petWindow.isDestroyed()) return
  petWindow.hide()
  stopPetHitPoll()
  resetPetInteractionState()
  applyPetClickThrough()
  try { petWindow.webContents.send('pet:wake-pause') } catch (e) {}
  try { petWindow.webContents.send('pet:interaction-reset') } catch (e) {}
  diag(`桌宠已隐藏（${source}）`)
}
function showPetWindow(source = 'show') {
  if (!petWindow || petWindow.isDestroyed()) { createPetWindow(); return }
  resetPetInteractionState()
  applyPetClickThrough()
  petWindow.show()
  try { petWindow.setAlwaysOnTop(true, 'floating') } catch (e) {}
  assertPetTopmost(petWindow)
  startPetHitPoll()
  updatePetHitTest()
  try { petWindow.webContents.send('pet:wake-resume') } catch (e) {}
  try { petWindow.webContents.send('pet:shown') } catch (e) {}
  // Windows 的 hide/show 可能让穿透样式或命中位置滞后；显示后多次复核，
  // 即使鼠标停在头像上完全不动，也能恢复接收事件。
  setTimeout(updatePetHitTest, 120)
  setTimeout(updatePetHitTest, 450)
  diag(`桌宠已显示（${source}）`)
}
function startPetHitPoll() {
  stopPetHitPoll()
  petHitPoll = setInterval(() => {
    if (!petWindow || petWindow.isDestroyed() || !petWindow.isVisible() || petDragging) return
    try {
      const cursor = screen.getCursorScreenPoint()       // 全局鼠标位置（DIP）
      const [wx, wy] = petWindow.getPosition()           // 窗口左上（DIP，无边框=客户区原点）
      let hit = false
      for (const r of petHitRects) {
        if (cursor.x >= wx + r.x && cursor.x < wx + r.x + r.width &&
            cursor.y >= wy + r.y && cursor.y < wy + r.y + r.height) { hit = true; break }
      }
      if (hit !== petMouseOver) { petMouseOver = hit; applyPetClickThrough() }
    } catch (e) { /* ignore */ }
  }, 50)
}
function stopPetHitPoll() {
  if (petHitPoll) { clearInterval(petHitPoll); petHitPoll = null }
}
// 置顶自愈：每 5s 只读一次 EXSTYLE，仅在 TOPMOST 丢失时才 SetWindowPos 恢复，平时零干扰。
let petTopmostPoll = null
function startPetTopmostWatch() {
  if (petTopmostPoll) return
  petTopmostPoll = setInterval(() => {
    if (!petWindow || petWindow.isDestroyed()) { stopPetTopmostWatch(); return }
    assertPetTopmost(petWindow)
  }, 5000)
}
function stopPetTopmostWatch() {
  if (petTopmostPoll) { clearInterval(petTopmostPoll); petTopmostPoll = null }
}
function createPetWindow() {
  const DIST = path.join(__dirname, '..', 'dist')
  petWindow = new BrowserWindow({
    width: PET_W,
    height: PET_NORMAL_H,
    frame: false,
    transparent: true,
    backgroundColor: '#00000000',  // 透明窗口必须显式设全透明背景，否则 Electron 默认灰色不透明
    alwaysOnTop: true,
    skipTaskbar: true,
    // 桌面宠物不抢焦点：点小伴/右键菜单时不抢走用户正在输入的窗口焦点；
    // 鼠标事件（点击/拖拽/右键）不受 focusable 影响，桌宠全程无键盘输入需求。
    focusable: false,
    resizable: false,
    movable: true,
    hasShadow: false,
    show: false,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      preload: path.join(__dirname, 'preload.cjs'),
      autoplayPolicy: 'no-user-gesture-required',
      // 桌宠始终在桌面：后台节流会让它的续听定时器/音频处理变慢，关闭以保证响应即时
      backgroundThrottling: false,
    },
  })

  // 默认位置：屏幕右下角偏上；启动即显式锁定尺寸，防止高 DPI 漂移从一开始累积
  try {
    const { width: sw, height: sh } = screen.getPrimaryDisplay().workAreaSize
    petCurH = PET_NORMAL_H
    petWindow.setBounds({ width: PET_W, height: PET_NORMAL_H })
    const [px, py] = clampPetToScreen(sw - PET_W - 10, sh - PET_NORMAL_H - 10)
    petWindow.setPosition(px, py)
    diag(`pet init pos=(${px},${py}) size locked ${PET_W}x${PET_NORMAL_H} wa=${sw}x${sh}`)
  } catch (e) { /* ignore */ }

  // 诊断：桌宠渲染进程 console 转发到 crash.log（排查唤醒/语音）
  petWindow.webContents.on('console-message', (_e, level, message) => {
    diag(`pet-wc[${level}] ${message}`)
  })

  if (process.env.ELECTRON_DEV) {
    petWindow.loadURL((process.env.ELECTRON_RENDERER_URL || 'http://127.0.0.1:5173') + '/pet.html')
  } else {
    petWindow.loadFile(path.join(DIST, 'pet.html'))
  }

  petWindow.once('ready-to-show', () => {
    diag('pet ready-to-show')
    petWindow.show()
    // 显示后再显式剔一次任务栏：确保连任务栏悬停预览的缩略图（peek）里也不出现小伴
    petWindow.setSkipTaskbar(true)
    // 加 WS_EX_TOOLWINDOW：让 Lume Dock 等第三方 Dock 也不再枚举到小伴窗口
    applyToolWindow(petWindow)
    // 显式断言置顶：构造参数 alwaysOnTop 在 focusable:false 的透明窗口上可能未落到 Win32
    try { petWindow.setAlwaysOnTop(true, 'floating') } catch (e) {}
    assertPetTopmost(petWindow)
    // 默认鼠标穿透：透明区不挡控制中心/任务栏；主进程命中轮询会按实际悬停切回接收
    applyPetClickThrough()
    startPetHitPoll()
    startPetTopmostWatch()
    // 测试自举：VOICE_CALENDAR_SELFTEST=1 时打开桌宠 DevTools 并通知渲染进程跑项3/项2 自检。
    // 主进程非沙箱能可靠读 env，再经 IPC 下发，绕开沙箱 preload 拿不到 process.env 的问题。
    if (process.env.VOICE_CALENDAR_SELFTEST) {
      diag('self-test: env detected, open pet devtools + schedule pet:run-selftest')
      try { petWindow.webContents.openDevTools({ mode: 'detach' }) } catch (_) {}
      setTimeout(() => {
        if (petWindow && !petWindow.isDestroyed()) petWindow.webContents.send('pet:run-selftest')
      }, 6000)
    }
  })
  attachCrashRecovery(petWindow, 'pet')
  petWindow.webContents.on('unresponsive', () => diag('pet wc unresponsive'))
  petWindow.webContents.on('responsive', () => diag('pet wc responsive'))
  petWindow.webContents.on('did-fail-load', (_e, errorCode, errorDescription, validatedURL, isMainFrame) => {
    if (isMainFrame) diag(`pet did-fail-load code=${errorCode} desc=${errorDescription} url=${validatedURL}`)
  })
  petWindow.webContents.on('crashed', (_e, killed) => diag('pet wc crashed killed=' + killed))
  petWindow.on('closed', () => { speechArbiter.releaseOwner('pet'); diag('petWindow closed'); stopPetHitPoll(); stopPetTopmostWatch(); petWindow = null })
}

// ── 进入服务页自动问候 + 导航态：12306 / 携程 / 飞猪 / 去哪儿 / 高德 ──
// 盲人进入这些页面后自己操作不了，一进来就让桌宠主动问一句并进入"页面模式"持续听指令。
// 防抖：同一类页面 30s 内只问候一次，避免连开多个链接反复播报。
const lastPageGreetAt = {}
const PAGE_GREET_COOLDOWN = 30000
const PAGE_GREETINGS = {
  navigation: '你好，目的地已经设好，正在为你导航。需要我做什么，直接说就行。',
  amap: '你好，我已经帮你打开了高德地图，请问需要帮忙吗？',
  train12306: '你好，我已经帮你打开了12306，请问需要帮忙吗？',
  trip: '你好，我已经帮你打开了订票页面，请问需要帮忙吗？',
}
function classifyPage(url) {
  if (typeof url !== 'string') return null
  if (/uri\.amap\.com\/navigation/i.test(url)) return { page: 'navigation', navigating: true }
  if (/amap|gaode/i.test(url)) return { page: 'amap', navigating: false }
  if (/12306/i.test(url)) return { page: 'train12306', navigating: false }
  if (/ctrip|fliggy|qunar/i.test(url)) return { page: 'trip', navigating: false }
  return null
}
// 判断外链是不是桌宠自己打开的（vs 主窗口智能助手）。
function senderIsPet(sender) {
  return !!(petWindow && !petWindow.isDestroyed() && sender === petWindow.webContents)
}
// fromPet=true（桌宠自己打开的）才让桌宠出声问候；主窗口智能助手打开时助手已自己播报，
// 桌宠只静默进入页面模式，避免两层语音重叠。
function notifyPageEntered(url, fromPet) {
  const info = classifyPage(url)
  if (!info) return
  const now = Date.now()
  if (lastPageGreetAt[info.page] && now - lastPageGreetAt[info.page] < PAGE_GREET_COOLDOWN) return
  lastPageGreetAt[info.page] = now
  if (petWindow && !petWindow.isDestroyed()) {
    petWindow.webContents.send('pet:page-entered', {
      page: info.page,
      navigating: !!info.navigating,
      greeting: fromPet ? (PAGE_GREETINGS[info.page] || '') : '',
      url,
    })
  }
}

// ── 携程航班：交给系统默认浏览器打开 ──────────────────────────────
// 说明：携程 whaleguard 风控会拦截 Electron 内嵌窗口（返回白屏 blockId），
// 反检测也无法稳定绕过，因此直接用系统默认浏览器打开航线+日期预填好的携程列表页，确保能正常查看。
// 携程当前有效深链（实测 2026-12-12）：/online/list/oneway-{机场码小写}-{机场码小写}
// 带尾缀 0（wuh0-tfu0）与斜杠式 /oneway/wuh0-tfu0 都会重定向到首页并显示无关默认机场
function _validCtripDate(value) {
  const date = String(value || '').trim()
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return false
  const parsed = new Date(`${date}T00:00:00Z`)
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === date
}
function _validAirportCode(value) {
  const v = String(value || '').trim().toUpperCase()
  return /^[A-Z0-9]{3}$/.test(v)
}
function ctripListUrl(fromCode, toCode, date) {
  return `https://flights.ctrip.com/online/list/oneway-${fromCode.toLowerCase()}-${toCode.toLowerCase()}?depdate=${date}&cabin=y_s_c_f&adult=1&child=0&infant=0`
}
function openCtripWindow({ from, to, date } = {}, fromPet = false) {
  const fromCode = String(from || '').trim().toUpperCase()
  const toCode = String(to || '').trim().toUpperCase()
  const d = String(date || '').trim()

  // 与 normalizeAirlineBooking 对齐的严格校验
  if (!_validAirportCode(fromCode)) return { ok: false, error: 'invalid from airport code (expected 3 letters/digits)' }
  if (!_validAirportCode(toCode))   return { ok: false, error: 'invalid to airport code (expected 3 letters/digits)' }
  if (fromCode === toCode)          return { ok: false, error: 'same origin and destination' }
  if (!_validCtripDate(d))          return { ok: false, error: 'invalid departure date (expected YYYY-MM-DD)' }

  const url = ctripListUrl(fromCode, toCode, d)
  shell.openExternal(url)
  notifyPageEntered(url, fromPet)   // 进入订票页 → 桌宠自动问候 / 进入页面模式
  return { ok: true, url, fromCode, toCode, date: d }
}

ipcMain.handle('open-ctrip-window', (evt, payload) => openCtripWindow(payload, senderIsPet(evt.sender)))

// ── 航司官网查询窗口：只为已验证的官网预填航线/日期，查询与购票仍由用户确认 ──
let airlineBookingWindow = null
ipcMain.handle('open-airline-booking', async (_evt, payload) => {
  const normalized = normalizeAirlineBooking(payload)
  if (!normalized.ok) return normalized

  try {
    if (airlineBookingWindow && airlineBookingWindow.isDestroyed()) airlineBookingWindow = null
    if (!airlineBookingWindow) {
      const airlineSession = session.fromPartition('persist:airline-booking')
      airlineSession.setPermissionRequestHandler((_wc, _permission, callback) => callback(false))
      airlineBookingWindow = new BrowserWindow({
        width: 1180,
        height: 860,
        minWidth: 900,
        minHeight: 650,
        title: '声行 · 航空订票查询',
        autoHideMenuBar: true,
        backgroundColor: '#ffffff',
        webPreferences: {
          contextIsolation: true,
          nodeIntegration: false,
          sandbox: true,
          session: airlineSession,
        },
      })
      airlineBookingWindow.on('closed', () => { airlineBookingWindow = null })
      airlineBookingWindow.webContents.setWindowOpenHandler(({ url }) => {
        if (/^https?:\/\//i.test(url) && airlineBookingWindow && !airlineBookingWindow.isDestroyed()) {
          airlineBookingWindow.loadURL(url).catch(() => {})
        }
        return { action: 'deny' }
      })
    }

    const win = airlineBookingWindow
    const contents = win.webContents
    await contents.loadURL(normalized.url)
    if (airlineBookingWindow !== win || win.isDestroyed() || win.webContents !== contents) {
      return { ok: false, error: 'booking window changed' }
    }
    win.show()
    win.focus()
    const result = await contents.executeJavaScript(buildAirlineFillScript(normalized.payload), true)
    diag(`[airline-booking] ${normalized.payload.code} filled=${!!result?.filled} url=${contents.getURL()}`)
    return { ...result, ok: !!result?.filled }
  } catch (error) {
    const message = error && error.message ? error.message : String(error)
    diag(`[airline-booking] FAILED ${normalized.payload.code}: ${message}`)
    return { ok: false, error: message }
  }
})

// ── 通用外链打开：agent 播报里出现的 12306/携程/高德等链接，盲人看不见也复制不了，
//    直接帮用户用系统默认浏览器打开（查看 / 付款 / 导航都在浏览器或官方 App 完成）。──
ipcMain.handle('open-external-url', async (evt, url) => {
  if (typeof url === 'string' && /^https?:\/\//i.test(url)) {
    let host = ''
    try { host = new URL(url).hostname } catch { host = 'invalid-url' }
    try {
      await shell.openExternal(url)
      diag(`[external-url] opened host=${host} sender=${senderIsPet(evt.sender) ? 'pet' : 'chat'}`)
      notifyPageEntered(url, senderIsPet(evt.sender))   // 服务页 → 桌宠自动问候 / 进入页面模式
      return { ok: true, host }
    } catch (e) {
      diag(`[external-url] FAILED host=${host} error=${e && e.message ? e.message : String(e)}`)
      return { ok: false, host, error: e && e.message ? e.message : String(e) }
    }
  }
  return { ok: false, error: 'invalid url' }
})

// ── 网页阅读器：在应用内打开网页 → Readability 去噪提取正文 → 分段朗读 ──
// 为什么在主进程做：Python 后端拿不到 DOM，只有 Electron 的 BrowserWindow 能执行页面 JS。
// 风控页（携程等）会白屏拦截 → 提取失败时降级提示，不阻塞。
const READABILITY_PATH = path.join(__dirname, '..', 'node_modules', '@mozilla', 'readability', 'Readability.js')
let _readabilitySrc = null
function getReadabilitySrc() {
  if (_readabilitySrc === null) {
    try { _readabilitySrc = fs.readFileSync(READABILITY_PATH, 'utf-8') } catch (e) { _readabilitySrc = ''; diag('readability 读取失败: ' + e) }
  }
  return _readabilitySrc
}

// 解码文本中残留的 URL 百分号编码（如 12306 页面的「武汉%2CWHN」），
// 仅当存在 %XX（百分号+两位十六进制）模式且解码成功时替换，避免误伤正常百分号。
function decodePct(text) {
  if (typeof text !== 'string' || !/%[0-9A-Fa-f]{2}/.test(text)) return text
  try { return decodeURIComponent(text) } catch { return text }
}

// 正文切成适合朗读的小段：在句号/问号处断开，每段约 80~140 字
function splitSegments(text) {
  const raw = String(text || '').replace(/\s+/g, ' ').trim()
  if (!raw) return []
  const parts = raw.split(/(?<=[。！？!?；;])/).map(s => s.trim()).filter(Boolean)
  const segs = []
  let cur = ''
  for (const s of parts) {
    if (cur.length >= 80 && (cur + s).length > 140) { segs.push(cur); cur = s }
    else cur += s
  }
  if (cur) segs.push(cur)
  return segs
}

function createReaderWindow() {
  if (readerWindow && !readerWindow.isDestroyed()) return readerWindow
  // 阅读器用独立 session：URL 来自 LLM 输出，可能是任意网页，
  // 隔离默认 session 的麦克风/摄像头/定位授权，阅读器只需 DOM。
  const readerSession = session.fromPartition('persist:reader')
  readerSession.setPermissionRequestHandler((_wc, _perm, cb) => cb(false))
  readerWindow = new BrowserWindow({
    width: 900, height: 700, title: '声行 · 朗读',
    autoHideMenuBar: true, backgroundColor: '#ffffff',
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true, session: readerSession },
  })
  readerWindow.on('closed', () => { readerWindow = null; readerState = null })
  // 阅读器里点的外链仍在本窗口导航（保持可继续读），不弹系统浏览器
  readerWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (readerWindow && !readerWindow.isDestroyed()) { readerWindow.loadURL(url); return { action: 'deny' } }
    return { action: 'allow' }
  })
  return readerWindow
}

async function loadAndExtract(url) {
  const src = getReadabilitySrc()
  if (!src) return { ok: false, error: '阅读器组件缺失，无法提取页面内容。' }
  const win = createReaderWindow()
  readerState = null
  win.show()
  let loadTimer = null
  let ok = false
  try {
    try {
      await Promise.race([
        win.loadURL(url),
        new Promise((_, rej) => {
          loadTimer = setTimeout(() => rej(new Error('timeout')), 25000)
        }),
      ])
    } catch (e) {
      return { ok: false, error: '页面加载失败（' + (e.message || e) + '），可能是网络问题或地址不对。' }
    } finally {
      if (loadTimer) { clearTimeout(loadTimer); loadTimer = null }
    }
    await new Promise(r => setTimeout(r, 900))   // 给 SPA 一点渲染时间
    let result = null
    try {
      // Readability 源码注入页面主世界（executeJavaScript 不受页面 CSP 限制），再执行提取；
      // 用 JSON 字符串回传，避免结构化克隆边界问题。
      const iife = ";(()=>{try{var d=document.cloneNode(true);var r=new Readability(d).parse();if(!r)return JSON.stringify({ok:false,reason:'no-article'});var t=(r.title||'')+'\\n'+(r.textContent||'');return JSON.stringify({ok:true,title:r.title||'',text:t});}catch(e){return JSON.stringify({ok:false,reason:String(e)});}})();"
      const raw = await win.webContents.executeJavaScript(src + iife)
      result = JSON.parse(raw)
    } catch (e) {
      return { ok: false, error: '提取失败：' + (e.message || e) }
    }
    if (!result || !result.ok || !result.text) {
      return { ok: false, error: '这个页面的内容提取不了（可能是动态加载或被网站拦截），你可以换个页面试试。' }
    }
    // 12306 等页面 DOM 文本可能含百分号编码（如「武汉%2CWHN」），提取后统一解码，
    // 让 LLM 总结要点与后续朗读都拿到干净文本。
    result.text = decodePct(result.text)
    if (result.title) result.title = decodePct(result.title)
    const segments = splitSegments(result.text)
    if (!segments.length) return { ok: false, error: '页面没有可朗读的文字。' }
    readerState = { url, title: result.title || '', segments, index: 0 }
    diag('read:load ok segs=' + segments.length + ' title=' + (result.title || ''))
    ok = true
    // text 给前端做 LLM 总结要点（截断避免超大）；segments 留在主进程供「下一段」
    return { ok: true, title: result.title || '', segment: segments[0], total: segments.length, text: result.text.slice(0, 8000) }
  } finally {
    // 失败（含超时/提取失败/无内容）时关闭阅读器窗口：超时后 win.loadURL 仍在后台
    // 导航，窗口会残留；close 可中止它。成功时保留窗口（readerState 已设）供「下一段」。
    if (!ok && win && !win.isDestroyed()) { win.close() }
  }
}

ipcMain.handle('read:load', async (_evt, url) => {
  if (typeof url !== 'string' || !/^https?:\/\//i.test(url)) return { ok: false, error: '给我的地址不对，得是 http 或 https 开头的网址。' }
  return await loadAndExtract(url)
})

ipcMain.handle('read:next', () => {
  if (!readerState) return { ok: false, error: '没有正在读的页面。' }
  readerState.index = Math.min(readerState.index + 1, readerState.segments.length - 1)
  return { ok: true, segment: readerState.segments[readerState.index], index: readerState.index, total: readerState.segments.length, hasMore: readerState.index < readerState.segments.length - 1 }
})

ipcMain.handle('read:close', () => {
  try { if (readerWindow && !readerWindow.isDestroyed()) readerWindow.close() } catch (e) {}
  readerWindow = null; readerState = null
  return true
})

// ── 视觉识别独立窗口（手语识别 / 表情识别）────────────────────────────
// 独立 BrowserWindow 加载 vision.html：打开后用户仍可正常使用声行主界面，
// 关掉它只销毁识别窗口、不退出主程序。必须用默认 session（不传自定义 session），
// 这样才会走 app.whenReady 里对默认 session 放的 media 摄像头/麦克风授权。
function openVisionWindow(tab) {
  const wanted = (tab === 'face' || tab === 'qr') ? tab : 'sign'
  if (visionWindow && !visionWindow.isDestroyed()) {
    if (visionWindow.isMinimized()) visionWindow.restore()
    visionWindow.show()
    visionWindow.focus()
    try { visionWindow.webContents.send('vision:switch-tab', wanted) } catch (e) {}
    return visionWindow
  }
  visionWindow = new BrowserWindow({
    width: 1040,
    height: 760,
    minWidth: 820,
    minHeight: 580,
    title: '声行 · 视觉识别（手语 / 表情 / 识物）',
    icon: path.join(__dirname, 'app-icon.ico'),
    backgroundColor: '#f5f7fa',
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      preload: path.join(__dirname, 'preload.cjs'),
      // 用户切回主窗口用声行时，视觉窗口默认会被 Chromium 降频；关掉它保证摄像头预览/识别节奏不掉
      backgroundThrottling: false,
    },
  })
  visionWindow.on('closed', () => {
    speechArbiter.releaseOwner('vision')
    visionWindow = null
  })
  // 页面加载完成后再把页签推过去：loadFile 时若立刻 send，渲染进程可能还没挂上监听
  visionWindow.webContents.once('did-finish-load', () => {
    if (visionWindow && !visionWindow.isDestroyed()) {
      try { visionWindow.webContents.send('vision:switch-tab', wanted) } catch (e) {}
    }
  })
  // 独立窗口不跟随页面内链接导航：外链交给系统浏览器，避免识别窗口被网页顶替
  visionWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (typeof url === 'string' && /^https?:\/\//i.test(url)) { try { shell.openExternal(url) } catch (e) {} }
    return { action: 'deny' }
  })
  const devUrl = process.env.ELECTRON_RENDERER_URL
  if (devUrl) {
    visionWindow.loadURL(devUrl.replace(/\/+$/, '') + '/vision.html?tab=' + wanted)
  } else {
    visionWindow.loadFile(path.join(__dirname, '..', 'dist', 'vision.html'), { query: { tab: wanted } })
  }
  return visionWindow
}

ipcMain.handle('vision:open', (_evt, tab) => {
  try {
    openVisionWindow(tab)
    return { ok: true }
  } catch (e) {
    diag('vision:open err: ' + e)
    return { ok: false, error: String(e) }
  }
})

ipcMain.handle('vision:close', () => {
  try { if (visionWindow && !visionWindow.isDestroyed()) visionWindow.close() } catch (e) {}
  visionWindow = null
  return { ok: true }
})

// ── 听障实时字幕独立窗口 ──────────────────────────────────────────
// 点「开始字幕」前不采集任何声音；抓电脑声音时走 app.whenReady 里注册的
// setDisplayMediaRequestHandler（Windows 回环音频），抓麦克风走默认 session 放行的 media。
function openCaptionsWindow() {
  if (captionsWindow && !captionsWindow.isDestroyed()) {
    if (captionsWindow.isMinimized()) captionsWindow.restore()
    captionsWindow.show()
    captionsWindow.focus()
    return captionsWindow
  }
  captionsWindow = new BrowserWindow({
    width: 980,
    height: 720,
    minWidth: 720,
    minHeight: 520,
    title: '声行 · 实时字幕（听障辅助）',
    icon: path.join(__dirname, 'app-icon.ico'),
    backgroundColor: '#0b1220',
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      preload: path.join(__dirname, 'preload.cjs'),
      // 用户点「开始字幕」后采集声音的 AudioContext 必须能立即运行（不能被自动播放策略挂起）
      autoplayPolicy: 'no-user-gesture-required',
      // 用户切回别的主窗口时字幕窗口仍需持续采集声音
      backgroundThrottling: false,
    },
  })
  captionsWindow.on('closed', () => { captionsWindow = null })
  captionsWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (typeof url === 'string' && /^https?:\/\//i.test(url)) { try { shell.openExternal(url) } catch (e) {} }
    return { action: 'deny' }
  })
  const devUrl = process.env.ELECTRON_RENDERER_URL
  if (devUrl) {
    captionsWindow.loadURL(devUrl.replace(/\/+$/, '') + '/captions.html')
  } else {
    captionsWindow.loadFile(path.join(__dirname, '..', 'dist', 'captions.html'))
  }
  return captionsWindow
}

ipcMain.handle('captions:open', () => {
  try {
    openCaptionsWindow()
    return { ok: true }
  } catch (e) {
    diag('captions:open err: ' + e)
    return { ok: false, error: String(e) }
  }
})

ipcMain.handle('captions:close', () => {
  try { if (captionsWindow && !captionsWindow.isDestroyed()) captionsWindow.close() } catch (e) {}
  captionsWindow = null
  return { ok: true }
})

ipcMain.handle('captions:pin', (_evt, on) => {
  try {
    if (captionsWindow && !captionsWindow.isDestroyed()) {
      captionsWindow.setAlwaysOnTop(!!on)
      return { ok: true, pinned: captionsWindow.isAlwaysOnTop() }
    }
  } catch (e) { diag('captions:pin err: ' + e) }
  return { ok: false, pinned: false }
})

// 当前实际注册成功的全局快捷键（可能因占用回退）；作品介绍页据此显示，避免文档写死误导
ipcMain.handle('app:get-hotkey', () => ({ ok: true, hotkey: registeredHotkey || '' }))

// ── 剪贴板：盲人复制网址后说「读一下」，前端取剪贴板里的 URL，不用念网址 ──
// Electron 45 起主进程 clipboard.readText() 返回 Promise<string>（W3C 风格），必须 await；
// 直接塞进 String() 会变成 "[object Promise]"，导致剪贴板网址朗读与监听全部失效。
ipcMain.handle('clipboard:read-text', async () => {
  try { return { ok: true, text: toClipboardText(await clipboard.readText()) } } catch (e) { return { ok: false, error: String(e) } }
})

// 剪贴板监听：盲人复制了网址，桌宠主动语音提醒「说读一下即可」，
// 把「记得要先复制」的心智负担降到最低（老人/新手也能用）。
let _clipWatchTimer = null
let _clipPolling = false     // 上一次异步 readText 尚未返回时跳过本轮，避免并发重入
let _lastClipUrl = ''        // 已提醒过的网址（去重，同一网址不反复提醒）
let _lastClipNotifyAt = 0    // 上次提醒时间戳（连复制多个不同网址时，最小间隔 8s 避免吵）
function startClipboardWatch() {
  if (_clipWatchTimer) return
  _clipWatchTimer = setInterval(async () => {
    if (_clipPolling) return
    _clipPolling = true
    try {
      const url = extractHttpUrl(await clipboard.readText())
      // 空或与上次已提醒的相同 → 跳过；_lastClipUrl 只在真正推送后更新，
      // 这样桌宠隐藏时复制的网址，等桌宠重新显示后仍会补提醒一次。
      if (!url || url === _lastClipUrl) return
      if (!petWindow || petWindow.isDestroyed() || !petWindow.isVisible()) return
      const now = Date.now()
      if (now - _lastClipNotifyAt < 8000) return
      _lastClipUrl = url
      _lastClipNotifyAt = now
      petWindow.webContents.send('pet:clipboard-url', { url })
      diag('clipboard url detected -> pet: ' + url.slice(0, 60))
    } catch (e) { diag('clipboard watch err: ' + e) }
    finally { _clipPolling = false }
  }, 1500)
}

// ── 屏幕取图 / 选屏器：截图、录屏、读屏、识屏统一先选“全屏 / 某个屏幕 / 某个窗口” ──
// 选屏器是独立小窗口（picker.html），由 pickCaptureSource(purpose) 打开，
// 返回 {ok:true, source:{id,name,kind}} 或 {ok:false, cancelled:true}。
let capturePicker = null // { purpose, sources, resolve, win }

function finishCapturePicker(result) {
  const cur = capturePicker
  if (!cur) return
  capturePicker = null
  try { if (cur.win && !cur.win.isDestroyed()) cur.win.hide() } catch (_) {}
  try { if (cur.win && !cur.win.isDestroyed()) cur.win.close() } catch (_) {}
  // 等隐藏/关闭先落到屏幕再开始截屏，避免“全屏”截图把选屏器自己也截进去
  setTimeout(() => {
    try { cur.resolve(result ? { ok: true, source: result } : { ok: false, cancelled: true }) } catch (_) {}
  }, 90)
}

async function listCaptureSourcesForPicker() {
  const primary = screen.getPrimaryDisplay()
  const scale = primary.scaleFactor || 1
  const { width: lw, height: lh } = primary.size || primary.workAreaSize
  const width = Math.max(320, Math.round(lw * scale * 0.35))
  const height = Math.max(200, Math.round(lh * scale * 0.35))
  const sources = await desktopCapturer.getSources({
    types: ['screen', 'window'],
    thumbnailSize: { width, height },
    fetchWindowIcons: true,
  })
  const primaryId = String(primary.id)
  const screenCount = sources.filter(s => String(s.id || '').startsWith('screen:')).length
  const list = []
  for (const s of sources) {
    const id = String(s.id || '')
    if (!id) continue
    const isScreen = id.startsWith('screen:')
    const rawName = String(s.name || '').trim()
    if (!isScreen) {
      if (!rawName) continue
      // 不把桌宠自己和选屏器自己列进去
      if (rawName === '小伴' || rawName.startsWith('声行 · 选择要')) continue
    }
    let displayId = ''
    try { displayId = String(s.display_id || '') } catch (_) {}
    const isPrimary = isScreen && (displayId === primaryId || (!displayId && screenCount === 1))
    list.push({
      id,
      kind: isScreen ? 'screen' : 'window',
      name: isScreen ? (isPrimary ? '整个屏幕（主屏幕）' : `扩展屏幕 ${displayId || ''}`.trim()) : rawName.slice(0, 80),
      primary: isPrimary,
      thumbnail: s.thumbnail && !s.thumbnail.isEmpty() ? s.thumbnail.toDataURL() : '',
      icon: !isScreen && s.appIcon && !s.appIcon.isEmpty() ? s.appIcon.toDataURL() : '',
    })
  }
  list.sort((a, b) => Number(b.primary) - Number(a.primary) || (a.kind === b.kind ? 0 : (a.kind === 'screen' ? -1 : 1)))
  return list
}

function pickCaptureSource(purpose = '操作') {
  const label = String(purpose || '操作').replace(/[^\u4e00-\u9fa5A-Za-z0-9]/g, '').slice(0, 8) || '操作'
  return new Promise((resolve) => {
    let settled = false
    const settle = (v) => { if (settled) return; settled = true; try { resolve(v) } catch (_) {} }
    ;(async () => {
      try {
        if (capturePicker) finishCapturePicker(null)
        const sources = await listCaptureSourcesForPicker()
        const win = new BrowserWindow({
          width: 780,
          height: 580,
          minWidth: 620,
          minHeight: 430,
          title: `声行 · 选择要${label}的屏幕或窗口`,
          icon: path.join(__dirname, 'app-icon.ico'),
          backgroundColor: '#0b1220',
          autoHideMenuBar: true,
          alwaysOnTop: true,
          show: false,
          webPreferences: {
            contextIsolation: true,
            nodeIntegration: false,
            sandbox: true,
            preload: path.join(__dirname, 'preload.cjs'),
          },
        })
        capturePicker = { purpose: label, sources, resolve: settle, win }
        win.on('closed', () => {
          if (capturePicker && capturePicker.win === win) finishCapturePicker(null)
        })
        win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
        win.webContents.on('will-navigate', (event) => event.preventDefault())
        const devUrl = process.env.ELECTRON_RENDERER_URL
        if (devUrl) await win.loadURL(devUrl.replace(/\/+$/, '') + '/picker.html')
        else await win.loadFile(path.join(__dirname, '..', 'dist', 'picker.html'))
        if (capturePicker && capturePicker.win === win && !win.isDestroyed()) {
          win.show()
          win.focus()
          diag(`picker opened purpose=${label} sources=${sources.length}`)
        }
      } catch (e) {
        diag('pickCaptureSource err: ' + (e && e.stack ? e.stack : e))
        if (capturePicker && capturePicker.resolve === settle) finishCapturePicker(null)
        else settle({ ok: false, cancelled: true, error: '打开选屏窗口失败：' + String(e && e.message || e) })
      }
    })()
  })
}

ipcMain.handle('screen:pick-source', async (_e, purpose) => pickCaptureSource(purpose))
ipcMain.handle('picker:list-sources', async () => {
  const cur = capturePicker
  if (!cur) return { ok: false, cancelled: true, purpose: '', sources: [] }
  return { ok: true, purpose: cur.purpose, sources: cur.sources.map(s => ({ ...s })) }
})
ipcMain.handle('picker:select', (_e, id) => {
  const cur = capturePicker
  if (!cur) return { ok: false, cancelled: true }
  const found = (cur.sources || []).find(s => s.id === String(id || ''))
  if (!found) return { ok: false, error: '没有找到所选屏幕或窗口' }
  finishCapturePicker({ id: found.id, name: found.name, kind: found.kind })
  return { ok: true }
})
ipcMain.on('picker:cancel', () => finishCapturePicker(null))

// 取图：不传 sourceId → 主屏整屏 JPEG；传 {sourceId} → 指定屏幕或窗口（按该来源成像）
async function grabSourceImage(payload = {}, format = 'jpeg') {
  const primary = screen.getPrimaryDisplay()
  // desktopCapturer 的 thumbnailSize 使用物理像素。高分屏若只传逻辑尺寸，
  // 会把 150% 缩放下的文字主动缩小 1.5 倍，视觉模型更容易漏字/猜内容。
  const scale = primary.scaleFactor || 1
  const { width: logicalW, height: logicalH } = primary.size || primary.workAreaSize
  const fullW = Math.round(logicalW * scale)
  const fullH = Math.round(logicalH * scale)
  const sourceId = payload && typeof payload === 'object' && payload.sourceId ? String(payload.sourceId) : ''
  const isWindow = sourceId.startsWith('window:')
  const types = sourceId ? (isWindow ? ['window'] : ['screen']) : ['screen']
  // 窗口来源只拉窗口列表；单窗口封顶 2560×1600，避免多窗口按 4K 缩略图占满内存
  const thumbW = sourceId ? Math.min(fullW, 2560) : fullW
  const thumbH = sourceId ? Math.min(fullH, 1600) : fullH
  const sources = await desktopCapturer.getSources({
    types,
    thumbnailSize: { width: thumbW, height: thumbH },
  })
  if (!sources.length) throw new Error(sourceId ? '所选窗口已经关闭，请重新选择' : '没找到屏幕')
  let source = null
  if (sourceId) source = sources.find(s => String(s.id) === sourceId)
  else source = sources.find(s => String(s.display_id) === String(primary.id)) || sources[0]
  if (!source) throw new Error('所选窗口已经关闭，请重新选择')
  const size = source.thumbnail.getSize()
  const image = format === 'png' ? source.thumbnail.toPNG() : source.thumbnail.toJPEG(80)
  return { source, size, image }
}

const captureWithSource = async (payload = {}, format = 'png') => {
  try {
    const { source, size, image } = await grabSourceImage(payload, format)
    return {
      ok: true,
      image: image.toString('base64'),
      width: size.width,
      height: size.height,
      name: String(source.name || ''),
    }
  } catch (e) {
    return { ok: false, error: String(e && e.message || e) }
  }
}

const resolveSourceMeta = async (payload = {}) => {
  const sourceId = payload && payload.sourceId ? String(payload.sourceId) : ''
  if (!sourceId) return null
  const types = sourceId.startsWith('window:') ? ['window'] : ['screen']
  const sources = await desktopCapturer.getSources({
    types,
    thumbnailSize: { width: 1, height: 1 },
    fetchWindowIcons: false,
  })
  const found = sources.find(s => String(s.id) === sourceId)
  if (!found) throw new Error('所选窗口已经关闭，请重新选择')
  return { id: String(found.id), name: String(found.name || '所选窗口') }
}

ipcMain.handle('screen:capture', async (_event, options = {}) => {
  try {
    const picked = options && typeof options === 'object' ? options : {}
    const { source, size, image } = await grabSourceImage(picked, 'jpeg')
    diag(`screen:capture source=${source.id} actual=${size.width}x${size.height} name=${String(source.name || '').slice(0, 40)}`)
    // JPEG 质量 80：保留足够文字边缘，体积仍远低于接口 8MB base64 上限。
    return {
      ok: true,
      image: image.toString('base64'),
      width: size.width,
      height: size.height,
      name: String(source.name || ''),
    }
  } catch (e) {
    return { ok: false, error: String(e && e.message || e) }
  }
})

// ── 安全电脑控制：音量 / 媒体键 / 截屏保存 / 固定应用白名单 ──────────
registerComputerControlIpc({ app, diag, pickCaptureSource, captureWithSource, resolveSourceMeta })

// ── 桌宠状态转发：主窗口语音状态 → pet 切形象状态 ─────────────────
ipcMain.on('pet:set-state', (_evt, state) => {
  petCurrentState = state  // 主进程也存一份，动态 clamp 用
  diag('[DEBUG] pet:set-state received: ' + state + ' petWindow=' + !!petWindow)
  if (petWindow && !petWindow.isDestroyed()) {
    diag('[DEBUG] → forwarding to pet window')
    petWindow.webContents.send('pet:state', state)
  } else {
    diag('[DEBUG] ⚠️ petWindow 不存在或已销毁！')
  }
})
// 桌宠被点击 → 通知主窗口触发语音唤醒
ipcMain.on('pet:clicked', () => {
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send('pet:wake')
})
// 桌宠窗口尺寸（固定常量，绝不从 win.getSize() 读）。
// 【关键 bug 修复】Electron + Windows 高 DPI（scaleFactor=1.5）下，每次 setPosition
// 后 win.getSize() 会因 DPI 取整漂移 +1px。旧代码把漂移后的假宽度喂给了两处：
//   ① clamp 算 maxX（宽度算大→右边界算小→拖不到屏幕最右）；
//   ② pet:bubble-hover 的 setBounds({width: 漂移值}) 把假宽度物理写回窗口，
//      窗口真被拉宽到上千 px → 头像在宽窗口里居中、#menu(right:2px) 跑到窗口最右端，
//      于是「右键菜单离头像很远」+「拖不到最右」两个症状同时出现。
// 现统一用固定常量，主进程自己维护当前高度（bubble-hover 切换时更新），彻底斩断漂移反馈回路。
const PET_W = 240   // avatar 容器 150px 居中，窗口留空间给气泡/菜单
const PET_NORMAL_H = 320
const PET_EXPANDED_H = 520
let petCurH = PET_NORMAL_H   // 主进程维护的当前窗口高度
let petBubbleActive = false   // 气泡显示中：clamp 留空间给气泡，不让气泡溢出屏幕顶
let petCurrentState = 'idle'  // 当前桌宠状态（渲染层同步过来）

// 每张 PNG contain 缩到 150 容器后的精确透明 padding
// 动态 clamp 根据当前 state 精确补偿，让机器人内容刚好贴屏幕边
const STATE_PADDING = {
  'confirm': {padLeft:25, padRight:28},
  'dragging': {padLeft:36, padRight:39},
  'error': {padLeft:33, padRight:35},
  'gesture': {padLeft:15, padRight:13},
  'goodbye': {padLeft:17, padRight:18},
  'hover': {padLeft:32, padRight:24},
  'idle': {padLeft:34, padRight:31},
  'listening': {padLeft:34, padRight:26},
  'located': {padLeft:34, padRight:33},
  'navigate': {padLeft:35, padRight:20},
  'puzzled': {padLeft:15, padRight:23},
  'recording': {padLeft:30, padRight:25},
  'reminder': {padLeft:0, padRight:0},
  'speaking': {padLeft:14, padRight:15},
  'thinking': {padLeft:33, padRight:31},
  'welcome': {padLeft:21, padRight:28},
}
const BUBBLE_AVATAR_GAP = 88  // avatar 上方要留够气泡高度(≈80px) + gap(8px)

// 桌宠窗口位置钳制：拖动/伸缩时始终留在当前显示器工作区内
// 但要留足"avatar 能拖到屏幕最顶"的空间——avatar 在窗口底部（CSS bottom:0），
// avatar 相对窗口顶 = h - avatar_h = h - 150。要让 avatar 绝对顶到 screenY=0，
// 窗口 Y 最低要允许到 -(h - 150)，即 minY = wa.y - (h - 150)。
// 但如果气泡在 avatar 上方显示，气泡顶 = windowY + h - 150 - 88，
// avatar 到顶时气泡顶会溢出屏幕 88px。所以气泡显示时要往上推 avatar 88px。
function clampPetToScreen(x, y, h = petCurH) {
  try {
    const w = PET_W
    const display = screen.getDisplayNearestPoint({ x: Math.round(x + w / 2), y: Math.round(y + h / 2) })
    const wa = display.workArea
    // avatar 在窗口内居中（left:50% + translateX(-50%)）= 宽 150px，窗口宽 240px → 左右各留 45px 透明边。
    // 让窗口能向左/右各溢出 45px，avatar 就能真正贴到屏幕 workArea 的左右边缘，而不是永远留一截空白。
    // 机器人内容（PNG 非透明部分）需要完整可见 + 能贴屏幕边缘
    // === 动态 clamp：根据当前 state 精确补偿透明 padding ===
    // 窗口透明边 45px + 当前 state 的 padding → 机器人内容刚好贴屏幕边缘
    // 同时：窗口总溢出量必须 <= 当前 state 的 padding（保证机器人不消失）
    const pad = STATE_PADDING[petCurrentState] || {padLeft:0, padRight:0}
    // 窗口最多能溢出到：左边 pad.padLeft 让机器人贴左，右边 pad.padRight 让机器人贴右
    const LEFT_OFFSET = Math.round((PET_W - 150) / 2) + pad.padLeft    // 45 + state.padLeft
    const RIGHT_OFFSET = Math.round((PET_W - 150) / 2) + pad.padRight  // 45 + state.padRight
    const minX = wa.x - LEFT_OFFSET
    const maxX = wa.x + wa.width - w + RIGHT_OFFSET
    diagThrottled('clamp-bounds', `clamp[${petCurrentState}] bounds: minX=${minX} maxX=${maxX} pad=(${pad.padLeft},${pad.padRight})`)
    const avatarOffsetFromWindowTop = h - 150   // avatar 贴窗口底部 → 相对窗口顶偏移
    let minY = wa.y - avatarOffsetFromWindowTop   // avatar 能到 screenY=0
    if (petBubbleActive) minY += BUBBLE_AVATAR_GAP   // 有气泡时 avatar 上方留空间
    const maxY = wa.y + wa.height - h
    const ox = x, oy = y
    x = Math.max(minX, Math.min(maxX, x))
    y = Math.max(minY, Math.min(maxY, y))
    diagThrottled('clamp-inout', `clamp in=(${Math.round(ox)},${Math.round(oy)}) ${w}x${h} bubble=${petBubbleActive} wa.w=${wa.width} wa.h=${wa.height} sf=${display.scaleFactor} → out=(${Math.round(x)},${Math.round(y)})`)
  } catch (e) { diag('clampPetToScreen err: ' + e) }
  return [Math.round(x), Math.round(y)]
}
// 桌宠 → 主进程：拖动窗口（渲染层算好增量，主进程执行 setPosition；用 IPC 而非 CSS app-region，避免与点击冲突）
ipcMain.on('pet:move', (_evt, dx, dy) => {
  if (petWindow && !petWindow.isDestroyed()) {
    const [x, y] = petWindow.getPosition()
    const [nx, ny] = clampPetToScreen(x + (dx || 0), y + (dy || 0))
    // 漂移防御：高 DPI 下 getSize 可能持续漂大，一旦实际尺寸偏离固定值 >2px 就掰回，
    // 避免越拖窗口越大（旧 bug 就是这样把窗口拉到上千 px 宽的）。
    let aw = PET_W, ah = petCurH
    try { [aw, ah] = petWindow.getSize() } catch {}
    if (Math.abs(aw - PET_W) > 2 || Math.abs(ah - petCurH) > 2) {
      petWindow.setBounds({ x: nx, y: ny, width: PET_W, height: petCurH })
    } else {
      petWindow.setPosition(nx, ny)
    }
    // 验证：Electron transparent 窗口可能被 DWM 钳到正坐标，读回来确认
    try {
      const [rx, ry] = petWindow.getPosition()
      if (rx !== nx || ry !== ny) {
        diagThrottled('pet-dwm', `⚠️ pet:move DWM 钳位！请求 (${nx},${ny}) 实际 (${rx},${ry})`, 2000)
      } else {
        diagThrottled('pet-move', `pet:move dx=${dx} dy=${dy} cur=(${x},${y}) → set(${nx},${ny}) ✓`)
      }
    } catch {}
  }
})
// 桌宠 → 主进程：气泡悬停看长文时，把窗口向上临时加高（底部锚定，头像不动）；离开缩回
ipcMain.on('pet:bubble-hover', (_evt, active) => {
  if (!petWindow || petWindow.isDestroyed()) return
  const targetH = active ? PET_EXPANDED_H : PET_NORMAL_H
  if (targetH === petCurH) return
  const [x, y] = petWindow.getPosition()
  const bottom = y + petCurH          // 保持底部不动，向上长 / 向下缩
  petCurH = targetH
  const [nx, ny] = clampPetToScreen(x, bottom - targetH, targetH)
  petWindow.setBounds({ x: nx, y: ny, width: PET_W, height: targetH })   // 宽度固定，绝不写漂移值
})
// 桌宠 → 主进程：气泡显示/隐藏，通知 clamp 调整 minY（避免气泡溢出屏幕顶部）
// 如果气泡显示时窗口已靠上，clamp 会自动往下推 avatar 留够空间。
ipcMain.on('pet:bubble-show', (_evt, active) => {
  petBubbleActive = !!active
  if (petWindow && !petWindow.isDestroyed()) {
    const [x, y] = petWindow.getPosition()
    const [nx, ny] = clampPetToScreen(x, y)
    if (nx !== x || ny !== y) petWindow.setPosition(nx, ny)
    diag(`petBubbleActive=${petBubbleActive} clamp adjust=(${x},${y})→(${nx},${ny})`)
  }
})
// 主窗口 → 桌宠：显示气泡文本（聊天朗读同步），token 用于播报结束时精确收起
ipcMain.on('pet:show-bubble', (_evt, text, token) => {
  if (petWindow && !petWindow.isDestroyed()) petWindow.webContents.send('pet:bubble', text, token)
})
// 主窗口 → 桌宠：朗读结束/停止，请求收起气泡（由渲染层核对 token）
ipcMain.on('pet:hide-bubble', (_evt, token) => {
  if (petWindow && !petWindow.isDestroyed()) petWindow.webContents.send('pet:bubble-hide', token)
})
// 主窗口 → 桌宠：唤醒后让桌宠开始桌面语音流程（不打开聊天页）
ipcMain.on('pet:start-voice', () => {
  if (petWindow && !petWindow.isDestroyed()) petWindow.webContents.send('pet:start-voice')
})
// 桌宠 → 主窗口：右键菜单动作
ipcMain.on('pet:menu-action', (_evt, action) => {
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send('pet:menu-action', action)
})
// 桌宠 → 主进程：渲染层检测鼠标是否悬停在小伴交互区（头像/气泡/菜单）→ 切换鼠标穿透
// （这是 forward 事件正常时的快速通道；主进程命中轮询是系统浮层后转发停摆时的兜底，两者写同一标志）
ipcMain.on('pet:mouse-over', (_evt, over) => {
  petMouseOver = !!over
  applyPetClickThrough()
})
// 桌宠 → 主进程：上报交互区矩形（头像/气泡/菜单，CSS px 相对窗口客户区），供主进程全局命中轮询用
ipcMain.on('pet:rects', (_evt, rects) => {
  if (Array.isArray(rects)) {
    petHitRects = rects
    // 显示后矩形可能晚于 show 到达；收到即重算，不依赖鼠标再次移动。
    updatePetHitTest()
  }
})
// 桌宠 → 主进程：诊断日志（绕开 console-message 直接写 crash.log）
ipcMain.on('pet:diag', (_evt, msg) => { diag('[pet-diag] ' + msg) })
// 桌宠 → 主进程：静默播放 base64 音频（绕开渲染进程音频栈，完全不弹窗）
ipcMain.handle('pet:play-audio', async (_evt, base64, ext) => {
  const { spawn } = require('child_process')
  const tmp = require('os').tmpdir()
  const id = Math.random().toString(36).slice(2, 10)
  const filepath = path.join(tmp, `sx-pet-${id}.${ext || 'mp3'}`)
  try {
    fs.writeFileSync(filepath, Buffer.from(base64, 'base64'))
    const size = Buffer.byteLength(base64, 'base64')
    diag(`[pet-play] 写入临时文件 size=${size}`)
    
    // 用 PowerShell MediaPlayer COM——完全静默不弹窗
    // 去掉之前死循环的 while(-not $p.mediaCollection)（那个属性永远是 null）
    const psScript = `
$ErrorActionPreference = 'SilentlyContinue'
$path = '${filepath.replace(/\\/g, '\\')}'
try {
  $player = New-Object -ComObject MediaPlayer.MediaPlayer
  $player.settings.autoStart = $false
  $player.open($path)
  $player.Play()
  # 等播放自然结束（最多 30 秒）
  $deadline = (Get-Date).AddSeconds(30)
  while ((Get-Date) -lt $deadline) {
    # playState 1=Stopped, 2=Paused, 3=Playing, 6=Buffering
    if ($player.playState -eq 1 -and $player.controls.currentPosition -gt 0) { break }
    Start-Sleep -Milliseconds 200
  }
  Start-Sleep -Milliseconds 300
  $player.close()
  [void][System.Runtime.Interopservices.Marshal]::ReleaseComObject($player)
  Write-Host 'DONE_OK'
} catch {
  Write-Host ('DONE_ERR:' + $_.Exception.Message)
}
`
    await new Promise((resolve) => {
      let output = ''
      const proc = spawn('powershell', ['-NoProfile', '-WindowStyle', 'Hidden', '-Command', psScript], {
        windowsHide: true,
        detached: false,
        stdio: ['ignore', 'pipe', 'pipe'],
      })
      proc.stdout.on('data', d => output += d.toString())
      proc.stderr.on('data', d => diag('[pet-play] ps-stderr: ' + d.toString().trim()))
      const killTimer = setTimeout(() => {
        try { proc.kill() } catch (_) {}
        diag('[pet-play] 超时强杀')
      }, 40000)
      proc.on('close', () => {
        clearTimeout(killTimer)
        diag('[pet-play] PowerShell 退出，输出: ' + output.trim().slice(0, 80))
        resolve({ ok: true })
      })
      proc.on('error', (e) => {
        clearTimeout(killTimer)
        diag('[pet-play] spawn 失败: ' + e.message)
        resolve({ ok: false, error: e.message })
      })
    })
    return { ok: true }
  } catch (e) {
    diag('[pet-play] 失败: ' + (e?.message || e))
    return { ok: false, error: String(e?.message || e) }
  }
})
// 桌宠 → 主进程：拖动开始/结束。拖动期间强制接收鼠标，避免光标移出头像矩形时被切回穿透导致拖动中断
ipcMain.on('pet:drag-start', () => { petDragging = true; applyPetClickThrough() })
ipcMain.on('pet:drag-end', () => {
  petDragging = false
  updatePetHitTest()
  applyPetClickThrough()
  // === 释放鼠标后强制吸附到最贴边位置 ===
  // 用户鼠标拖不到 clamp 边界（鼠标先到屏幕边缘），所以主动贴边
  // 但只在窗口靠近某一边时才吸附，不抢用户中间位置
  try {
    const [cx, cy] = petWindow.getPosition()
    const [ax, ay] = clampPetToScreen(cx, cy)
    // 如果 clamp 位置和当前位置差距 < 80px，说明用户想贴边，直接移过去
    const dx = ax - cx, dy = ay - cy
    if (Math.abs(dx) < 80 && Math.abs(dy) < 80 && (Math.abs(dx) > 0 || Math.abs(dy) > 0)) {
      petWindow.setPosition(ax, ay)
      diag(`drag-end: 吸附贴边 (${cx},${cy}) → (${ax},${ay})`)
    }
  } catch(e) { diag('drag-end snap err: ' + e) }
})
// 桌宠 → 主进程：右键菜单已显示 / 已关闭 → 启停「点窗口外自动关菜单」监视
// 菜单打开期间强制接收鼠标（否则穿透会让菜单点不到），关闭后恢复按悬停判定
ipcMain.on('pet:menu-shown', () => { petMenuOpen = true; applyPetClickThrough(); startMenuCloseWatch() })
ipcMain.on('pet:menu-hidden', () => { petMenuOpen = false; applyPetClickThrough(); stopMenuCloseWatch() })
// 桌宠 → 主窗口：语音流程结束，恢复唤醒
ipcMain.on('pet:voice-end', () => {
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send('pet:voice-end')
})
// 桌宠 → 主窗口：唤醒状态变化（唤醒监听已移到桌宠，主窗口仅用于首页文案显示）
ipcMain.on('pet:wake-state', (_evt, state) => {
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send('pet:wake-state', state)
})
// ── 跨窗口声音仲裁：只停另一个 renderer 的声音，不改变页面/任务状态 ──
function speechOwnerForEvent(evt) {
  if (mainWindow && !mainWindow.isDestroyed() && evt.sender === mainWindow.webContents) return 'main'
  if (petWindow && !petWindow.isDestroyed() && evt.sender === petWindow.webContents) return 'pet'
  // 视觉识别独立窗口（识物 / 表情 / 手势）也要能认领 TTS 播报，否则 speak() 被拒后静默无声音
  if (visionWindow && !visionWindow.isDestroyed() && evt.sender === visionWindow.webContents) return 'vision'
  return null
}
ipcMain.handle('speech:claim', (evt, requestId, kind) => {
  const owner = speechOwnerForEvent(evt)
  const result = speechArbiter.claim(owner, kind, requestId)
  if (!result.granted) return result
  const previousRequestId = result.preemptedRequestId
  if (result.preemptOwner === 'main' && mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send('speech:preempt-main', previousRequestId)
  } else if (result.preemptOwner === 'pet' && petWindow && !petWindow.isDestroyed()) {
    petWindow.webContents.send('speech:preempt-pet', previousRequestId)
  } else if (result.preemptOwner === 'vision' && visionWindow && !visionWindow.isDestroyed()) {
    // 视觉窗口的 useSpeech 复用了 preload 的 onMainSpeechPreempt（同一频道，各自独立实例）
    visionWindow.webContents.send('speech:preempt-main', previousRequestId)
  }
  return result
})
ipcMain.on('speech:release', (evt, requestId) => {
  const owner = speechOwnerForEvent(evt)
  if (owner) speechArbiter.release(owner, requestId)
})

// 主窗口 → 桌宠：暂停/恢复唤醒（日程/对话录音时让麦，结束后恢复）
ipcMain.on('pet:wake-pause', () => {
  if (petWindow && !petWindow.isDestroyed()) petWindow.webContents.send('pet:wake-pause')
})
ipcMain.on('pet:wake-resume', () => {
  if (petWindow && !petWindow.isDestroyed()) petWindow.webContents.send('pet:wake-resume')
})
// 桌宠 → 主窗口：打开并聚焦主窗口
ipcMain.on('pet:open-main', () => {
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) mainWindow.restore()
    mainWindow.show()
    mainWindow.focus()
  }
})
// 桌宠 → 主进程：退出整个应用（桌宠右键菜单「退出声行」）
ipcMain.on('pet:quit', () => { quitApp() })
// 桌宠 → 主进程：右键菜单「隐藏桌宠」
ipcMain.on('pet:hide', () => {
  hidePetWindow('右键菜单')
})

// ── 智能助手会话跨窗口同步（桌宠/助手共用同一 activeSessionId）──────────
ipcMain.handle('backend:ensure-ready', async () => {
  const ok = await ensureBackendReady()
  return { ok, restartCount: backendRestartCount, lastExitCode: backendLastExitCode }
})
ipcMain.handle('backend:status', async () => ({
  healthy: !!(await checkBackendHealth()),
  supervised: !!backendProc,
  restartCount: backendRestartCount,
  lastExitCode: backendLastExitCode,
}))
ipcMain.handle('chat:get-active-session', async () => ensureActiveSession())
ipcMain.on('chat:set-active-session', (_evt, id) => {
  if (!id || id === activeSessionId) return
  activeSessionId = id
  persistActiveSession(id)   // 切换即落盘，重启后恢复
  broadcastAll('chat:active-session-changed', id)
})
// 一端 append 消息 → 转发给其它窗口实时显示（发送端自己不收，避免重复）
ipcMain.on('chat:append-message', (evt, payload) => {
  broadcastToOthers(evt.sender, 'chat:message-appended', payload)
})
// 会话列表变化（新建/删除/重命名）→ 通知其它窗口刷新
ipcMain.on('chat:sessions-changed', (evt) => {
  broadcastToOthers(evt.sender, 'chat:sessions-changed', null)
})
// 日程被 agent 增删改 → 把变更带给其它窗口回写各自的 IndexedDB 并刷新日历
ipcMain.on('events:changed', (evt, payload) => {
  broadcastToOthers(evt.sender, 'events:changed', payload)
})
// 无障碍模式在主窗口 / 桌宠之间同步；发送端已更新，故只转发给其它窗口
ipcMain.on('settings:changed', (evt, payload) => {
  broadcastToOthers(evt.sender, 'settings:changed', payload)
})
// 新窗口启动后请求其它窗口的当前设置，避免 file:// 下 localStorage 不共享
ipcMain.on('settings:request', (evt) => {
  broadcastToOthers(evt.sender, 'settings:request', null)
})

// ── 单实例锁：僵尸锁自检 + 重复启动聚焦已有窗口 ────────────────────
// Windows 上主进程崩溃后，命名互斥量（SingleInstanceLock）和 lockfile
// 可能被残留僵尸进程或后端 Python 持有，导致新实例永远拿不到锁。
// 这里先读 watchdog state.json 的 parentPid，核实"持有者"是否真在活。
function isProcessAlive(pid) {
  if (!pid || typeof pid !== 'number') return false
  try { process.kill(pid, 0); return true }
  catch (e) { return e.code === 'EPERM' }  // 权限不足 = 进程仍在
}
function tryClearZombieLock() {
  try {
    const dir = path.join(app.getPath('userData'), 'watchdog')
    const sf = path.join(dir, 'state.json')
    let parentPid = 0
    try {
      if (fs.existsSync(sf)) {
        const st = JSON.parse(fs.readFileSync(sf, 'utf8'))
        parentPid = st.parentPid || 0
      }
    } catch (_) {}
    // 没有记录或记录 PID 已死 → 锁是僵尸的
    // 特例：PID 活着但没主窗口（僵尸进程占锁，不响应 second-instance）→ 也当僵尸处理
    let isZombieHolder = false
    if (parentPid && isProcessAlive(parentPid)) {
      let hasWindow = false
      try {
        // 用 execFileSync 直接跑 powershell.exe，不走 shell → 不弹黑窗
        const psOut = execFileSync(
          'powershell', ['-NoProfile', '-WindowStyle', 'Hidden', '-Command',
            `try { $p = Get-Process -Id ${parentPid} -ErrorAction Stop; if ($p.MainWindowTitle -and $p.MainWindowTitle.Length -gt 0) { 'HAS_WINDOW' } else { 'NO_WINDOW' } } catch { 'GONE' }`],
          { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'], timeout: 3000, windowsHide: true }
        ).trim()
        hasWindow = psOut.includes('HAS_WINDOW')
      } catch (_) { /* ignore ps 异常，按有窗口处理保守点 */ hasWindow = true }
      if (hasWindow) {
        diag(`单实例锁持有者 parentPid=${parentPid} 有主窗口，是真实例，不自愈`)
        return false
      } else {
        diag(`单实例锁持有者 parentPid=${parentPid} 活着但无窗口（僵尸进程），强制自愈`)
        isZombieHolder = true
      }
    }
    diag(`单实例锁疑似僵尸锁（parentPid=${parentPid} 已死或无记录），尝试自愈`)
    // 1) 清残留声行.exe 进程 + 后端 python（主进程崩溃后 lockfile 句柄可能被后端继承）
    try {
      // 1a) 杀残留声行.exe — 直接跑 tasklist.exe，不走 shell
      const out = execFileSync('tasklist', ['/FO', 'CSV', '/V'], { encoding: 'utf8', windowsHide: true })
      for (const line of out.split(/\r?\n/)) {
        const m = line.match(/^"(.+?)","(\d+)"/)
        if (!m) continue
        const img = m[1].toLowerCase(), pid = parseInt(m[2], 10)
        if ((img.includes('声行') || img.includes('shengxing')) && pid !== process.pid) {
          diag(`强杀残留声行进程 pid=${pid} image=${m[1]}`)
          try { execFileSync('taskkill', ['/PID', String(pid), '/F'], { windowsHide: true }) } catch (_) {}
        }
      }
      // 1b) 杀 calendar_backend 后端 python（用 wmic 拿 ExecutablePath 精确匹配，不碰 LLaMA-Factory）
      try {
        const wmic = execFileSync('wmic', ['process', 'where', "name='python.exe'", 'get', 'ProcessId,ExecutablePath', '/FORMAT:CSV'],
          { encoding: 'utf8', windowsHide: true })
        for (const line of wmic.split(/\r?\n/)) {
          const m = line.match(/^"?(\d+)"?,"(.+?)"?$/)
          if (!m) continue
          const pid = parseInt(m[1], 10)
          const ep = (m[2] || '').toLowerCase()
          if (ep.includes('calendar_backend') || (ep.includes('shengxing') && ep.includes('python'))) {
            diag(`强杀残留后端 python pid=${pid} path=${m[2]}`)
            try { execFileSync('taskkill', ['/PID', String(pid), '/F'], { windowsHide: true }) } catch (_) {}
          }
        }
      } catch (_) {}
    } catch (e) { diag('扫残留进程异常: ' + e) }
    // 2) 等互斥量/句柄释放，再删 lockfile
    for (let i = 0; i < 5; i++) {
      try { fs.unlinkSync(path.join(app.getPath('userData'), 'lockfile')); break } catch (_) {}
      // 用 sleep 替代 ping 127.0.0.1 — 不走 shell，不弹黑窗
      const start = Date.now(); while (Date.now() - start < 2000) { /* 阻塞 2s */ }
    }
    return true
  } catch (e) {
    diag('僵尸锁自检异常: ' + e)
    return false
  }
}

let _gotLock = app.requestSingleInstanceLock()
if (!_gotLock && tryClearZombieLock()) {
  diag('已清僵尸锁，重试 requestSingleInstanceLock')
  _gotLock = app.requestSingleInstanceLock()
}
if (!_gotLock) {
  diag('最终仍拿不到单实例锁，退出（或被用户手动关了另一个实例再试）')
  app.quit()
} else {
  app.on('second-instance', () => {
    showMain()   // 重复启动 → 唤回主窗口（可能正被 hide 到托盘）
  })

  app.whenReady().then(async () => {
    startWatchdog()   // 主进程被 TDR 整崩时自动重启（须在 userData 可用后）
    // 放行权限：定位（附近搜索/导航）+ 麦克风/摄像头（语音输入）。
    // 桌面应用不弹系统授权框，直接放行；file:// 下 getUserMedia 也必须经此放行。
    session.defaultSession.setPermissionRequestHandler((_wc, permission, callback) => {
      callback(
        permission === 'geolocation' ||
        permission === 'media' ||
        permission === 'microphone' ||
        permission === 'camera' ||
        permission === 'display-capture'
      )
    })
    // 关键缺口：只 setPermissionRequestHandler 不够！
    // navigator.permissions.query({name: 'camera'}) 走的是 CheckHandler，
    // 没设它就会返回 'denied'，Chromium 内部可能因此跳过某些设备。
    session.defaultSession.setPermissionCheckHandler((_wc, permission) => {
      return (
        permission === 'geolocation' ||
        permission === 'media' ||
        permission === 'microphone' ||
        permission === 'camera' ||
        permission === 'display-capture'
      )
    })
    // 听障实时字幕：仅当用户在字幕窗口点「开始字幕」才会调用 getDisplayMedia。
    // Windows 下用 loopback 回环采集电脑正在播放的声音，不弹系统屏幕选择框。
    try {
      if (typeof session.defaultSession.setDisplayMediaRequestHandler === 'function') {
        session.defaultSession.setDisplayMediaRequestHandler(async (_request, callback) => {
          try {
            const sources = await desktopCapturer.getSources({ types: ['screen'], thumbnailSize: { width: 1, height: 1 } })
            if (!sources || !sources.length) { callback({}); return }
            callback({ video: sources[0], audio: 'loopback' })
          } catch (e) {
            diag('displayMedia handler err: ' + e)
            callback({})
          }
        })
      }
    } catch (e) { diag('setDisplayMediaRequestHandler err: ' + e) }
    // Electron 21+ 支持 setDevicePermissionHandler，让 enumerateDevices() 能枚举到设备。
    // 旧版 Electron 没有此方法 — try-catch 安全降级，不让它搞崩整个启动。
    try {
      if (typeof session.defaultSession.setDevicePermissionHandler === 'function') {
        session.defaultSession.setDevicePermissionHandler((_details) => true)
      }
    } catch (e) { /* ignore — 旧版 Electron 不支持 */ }
    // 后端在后台启动，不阻塞主窗口/桌宠显示：前端本地优先，
    // useBackend 会自动重试探活，后端就绪后日历 store 补一次同步。
    startBackend().catch((e) => logBackend('后台启动后端异常: ' + e + '\n'))
    createWindow()
    createPetWindow()
    startClipboardWatch()   // 监听剪贴板新网址，主动提醒盲人说「读一下」
    createTray()   // 启动即建托盘，关主窗口后随时可唤回/退出
    // 手势常驻监听：默认不开（见 gestureWatchEnabled 注释）；只有在托盘里开过才连摄像头
    gestureWatchEnabled = loadGesturePref()
    if (gestureWatchEnabled) {
      ensureBackendReady().then(() => {
        if (gestureWatchEnabled) createGestureWatcher()
      }).catch(() => {
        if (gestureWatchEnabled) createGestureWatcher()   // 页面自身会轮询重探后端
      })
    }
    // 全局快捷键：切换桌宠显示/隐藏。逐个尝试，自动选第一个未被其它应用占用的组合，避免冲突。
    const HOTKEY_CANDIDATES = ['Control+Alt+H', 'Control+Shift+H', 'Alt+H', 'Super+H', 'Control+Alt+Shift+H']
    for (const acc of HOTKEY_CANDIDATES) {
      try {
        if (globalShortcut.register(acc, () => togglePet())) { registeredHotkey = acc; break }
      } catch (e) { diag('注册快捷键异常 ' + acc + ': ' + e) }
    }
    diag('全局快捷键注册结果: ' + (registeredHotkey || '全部失败'))
    if (tray) {
      tray.setToolTip('声行 · ' + (registeredHotkey || '无快捷键') + ' 切换桌宠')
      try { tray.setContextMenu(buildTrayMenu()) } catch (e) {}
    }

    // 【已移除 VID 禁用逻辑】
    // 之前的 VID_2B7E 异步禁用代码会把 OPPO 手机 USB 摄像头杀了。
    // 但现在内置摄像头 (VID_04F2) 被 PnP 锁成 Unknown 状态，
    // OPPO 是唯一能用的摄像头 — 绝对不能再自杀它！
    //
    // 如果以后有需要，改成"用户选了 OPPO 才禁"，而不是启动就禁。

    app.on('activate', () => {
      showMain()
    })
  })

  app.on('window-all-closed', () => {
    // 不杀 backend：backend 由外部 backend_guard 守护（开机自启 + 独立巡检），
    // Electron 只负责 UI，退出/崩溃时 backend 继续服务；下次 Electron 启动会复用。
    // 但如果 backendProc 是 Electron 自己 spawn 的（还没 detached 或 guard 还没接管），
    // 让 killBackend 内部先探测复用再决定是否杀。
    app.quit()
  })
  app.on('before-quit', () => {
    markNormalStop()
    // 同上：不 killBackend，交给外部守护
  })
}
