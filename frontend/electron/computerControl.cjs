'use strict'

// 声行安全电脑控制：只执行固定动作和固定应用。
// 请求中不允许出现 command、path、args、url、script 等执行输入；
// runner / captureScreenshot / app 等依赖只能由主进程在服务端注入。

const fs = require('node:fs')
const fsp = fs.promises
const os = require('node:os')
const path = require('node:path')
const { execFile: nodeExecFile } = require('node:child_process')

const ACTIONS = Object.freeze([
  'volume_up',
  'volume_down',
  'volume_mute',
  'media_play_pause',
  'media_next',
  'media_previous',
  'screenshot',
  'start_screen_record',
  'stop_screen_record',
  'open_app',
])

const APP_WHITELIST = Object.freeze([
  'browser',
  'notepad',
  'calculator',
  'explorer',
  'wechat',
  'qq',
])

// 兼容仅需要应用 ID 列表的调用方；与 APP_WHITELIST 是同一个冻结数组。
const APP_IDS = APP_WHITELIST

const ACTION_SET = new Set(ACTIONS)
const APP_ID_SET = new Set(APP_WHITELIST)
const OPEN_APP = 'open_app'
const SCREENSHOT = 'screenshot'
const START_SCREEN_RECORD = 'start_screen_record'
const STOP_SCREEN_RECORD = 'stop_screen_record'

const APP_LABELS = Object.freeze({
  browser: '浏览器',
  notepad: '记事本',
  calculator: '计算器',
  explorer: '文件资源管理器',
  wechat: '微信',
  qq: 'QQ',
})

const SUCCESS_MESSAGES = Object.freeze({
  volume_up: '已调高音量。',
  volume_down: '已调低音量。',
  volume_mute: '已切换静音。',
  media_play_pause: '已切换播放或暂停。',
  media_next: '已切换到下一首。',
  media_previous: '已切换到上一首。',
  screenshot: '截图已保存。',
  start_screen_record: '已开始录屏。',
  stop_screen_record: '录屏已停止并保存。',
})

// 静音切换后需按切换后的实际状态播报。部分机器的音频驱动 hook 了 IMMDevice，
// 系统静音状态无法可靠查询（Activate 返回 S_OK 但不写接口指针），因此采用本地
// 状态追踪：声行是用户静音操作的主入口，每次点击翻转状态并按预期状态播报；
// 若用户经外部多媒体键改变系统状态，播报可能与系统不同步，以声行操作为准。
const VOLUME_UNMUTE_MESSAGE = '已取消静音。'
let lastKnownMuteState = false

const FAILURE_LABELS = Object.freeze({
  volume_up: '调高音量失败',
  volume_down: '调低音量失败',
  volume_mute: '切换静音失败',
  media_play_pause: '控制播放或暂停失败',
  media_next: '切换下一首失败',
  media_previous: '切换上一首失败',
  screenshot: '截图失败',
  start_screen_record: '开始录屏失败',
  stop_screen_record: '停止录屏失败',
  open_app: '打开应用失败',
})

// 固定虚拟键码，请求内容只用于选择这里的常量，绝不进入脚本或命令行。
const KEY_VK = Object.freeze({
  volume_up: 0xaf,         // VK_VOLUME_UP
  volume_down: 0xae,       // VK_VOLUME_DOWN
  volume_mute: 0xad,       // VK_VOLUME_MUTE
  media_play_pause: 0xb3,  // VK_MEDIA_PLAY_PAUSE
  media_next: 0xb0,        // VK_MEDIA_NEXT_TRACK
  media_previous: 0xb1,    // VK_MEDIA_PREV_TRACK
})

// start 的第一个空引号是窗口标题；其后的目标全部来自固定白名单。
const APP_LAUNCH = Object.freeze({
  browser: Object.freeze({ file: 'cmd.exe', args: ['/d', '/s', '/c', 'start', '', 'msedge.exe'] }),
  notepad: Object.freeze({ file: 'cmd.exe', args: ['/d', '/s', '/c', 'start', '', 'notepad.exe'] }),
  calculator: Object.freeze({ file: 'cmd.exe', args: ['/d', '/s', '/c', 'start', '', 'calc.exe'] }),
  explorer: Object.freeze({ file: 'cmd.exe', args: ['/d', '/s', '/c', 'start', '', 'explorer.exe'] }),
})

const EXEC_OPTIONS = Object.freeze({
  windowsHide: true,
  timeout: 15000,
  maxBuffer: 1024 * 1024,
})

const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])
const SCREENSHOT_DIR_NAME = '屏幕截图'
const RECORD_DIR_NAME = '录屏'

let screenshotSequence = 0

function failure(error) {
  return { ok: false, error }
}

function ownDataDescriptor(object, key) {
  const descriptor = Object.getOwnPropertyDescriptor(object, key)
  return descriptor && 'value' in descriptor ? descriptor : null
}

/**
 * 校验渲染层请求。
 * 只接受普通对象（或 null 原型对象）上的 action，以及 open_app 必需的 appId。
 * Reflect.ownKeys 同时拒绝不可枚举字段和 Symbol 字段；访问器属性也不读取。
 */
function validateRequest(payload) {
  try {
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
      return failure('请求格式无效，必须是对象。')
    }

    const prototype = Object.getPrototypeOf(payload)
    if (prototype !== Object.prototype && prototype !== null) {
      return failure('请求格式无效，必须是普通对象。')
    }

    const keys = Reflect.ownKeys(payload)
    for (const key of keys) {
      if (typeof key !== 'string' || (key !== 'action' && key !== 'appId')) {
        return failure('请求包含不支持的字段，只能使用 action 和 appId。')
      }
    }

    const actionDescriptor = ownDataDescriptor(payload, 'action')
    if (!actionDescriptor) {
      return failure('请求缺少有效的 action。')
    }

    const action = actionDescriptor.value
    if (typeof action !== 'string' || !ACTION_SET.has(action)) {
      return failure('不支持的电脑操作。')
    }

    const hasAppId = keys.includes('appId')
    if (action === OPEN_APP) {
      const appIdDescriptor = ownDataDescriptor(payload, 'appId')
      if (!hasAppId || !appIdDescriptor || typeof appIdDescriptor.value === 'undefined') {
        return failure('打开应用时必须指定 appId。')
      }

      const appId = appIdDescriptor.value
      if (typeof appId !== 'string' || !APP_ID_SET.has(appId)) {
        return failure('不支持的应用，只能打开浏览器、记事本、计算器、文件资源管理器、微信或 QQ。')
      }
      return { ok: true, action, appId }
    }

    if (hasAppId) {
      return failure('只有 open_app 操作允许提供 appId。')
    }

    return { ok: true, action }
  } catch {
    return failure('请求格式无效，无法读取。')
  }
}

function keyScript(vk) {
  const hex = `0x${vk.toString(16).toUpperCase()}`
  return `$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class ShengXingComputerKey {
  [DllImport("user32.dll")]
  public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);
}
'@
[ShengXingComputerKey]::keybd_event(${hex}, 0, 0, [UIntPtr]::Zero)
[ShengXingComputerKey]::keybd_event(${hex}, 0, 2, [UIntPtr]::Zero)
`
}

function encodePowerShell(script) {
  return Buffer.from(script, 'utf16le').toString('base64')
}

// 模块加载时一次性生成固定脚本，执行期没有任何请求字符串拼接。
const ENCODED_KEY_COMMANDS = Object.freeze(
  Object.fromEntries(
    Object.entries(KEY_VK).map(([action, vk]) => [action, encodePowerShell(keyScript(vk))]),
  ),
)

// 应用目标只经本次子进程环境变量传给固定脚本，不拼进脚本或命令行。
// 关键：先查进程是否已存在 → 存在则激活窗口（AppActivate），不存在才 Start-Process
// 避免每次"打开微信"都开新实例 → 微信多开 → 要求重新登录。
// 微信特殊处理：Weixin.exe 在后台/托盘时 MainWindowHandle=0，要用 EnumWindows 找可见窗口。
const ENCODED_APP_LAUNCH = encodePowerShell(`$ErrorActionPreference = 'Stop'
$target = $env:SHENGXING_APP_TARGET
if ([string]::IsNullOrWhiteSpace($target)) { throw 'Missing application target' }
if (-not (Test-Path -LiteralPath $target -PathType Leaf)) { throw 'Application target not found' }
$appName = [System.IO.Path]::GetFileNameWithoutExtension($target)
$existing = Get-Process -Name $appName -ErrorAction SilentlyContinue | Select-Object -First 1
if ($existing) {
  $hwnd = $existing.MainWindowHandle
  if ($hwnd -eq [IntPtr]::Zero) {
    # MainWindowHandle=0（托盘/后台），用 EnumWindows 扫所有顶层窗口找属于该进程的
    Add-Type @"
using System;
using System.Runtime.InteropServices;
public class Win32Enum {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern int GetWindowTextLength(IntPtr h);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, System.Text.StringBuilder s, int max);
}
"@
    $foundHwnd = [IntPtr]::Zero
    # 注意：$pid 是 PowerShell 内置只读变量（当前 shell PID），不能赋值！要用别的变量名
    $targetPid = $existing.Id
    [Win32Enum]::EnumWindows({ param($h,$l)
      $procId = 0
      [Win32Enum]::GetWindowThreadProcessId($h, [ref]$procId) | Out-Null
      if ($procId -eq $targetPid -and [Win32Enum]::IsWindowVisible($h)) {
        $len = [Win32Enum]::GetWindowTextLength($h)
        if ($len -gt 0) { $script:foundHwnd = $h; return $false }
      }
      return $true
    }, [IntPtr]::Zero) | Out-Null
    if ($foundHwnd -ne [IntPtr]::Zero) { $hwnd = $foundHwnd }
  }
  if ($hwnd -ne [IntPtr]::Zero) {
    Add-Type @"
using System;
using System.Runtime.InteropServices;
public class Win32Act {
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
}
"@
    [Win32Act]::ShowWindow($hwnd, 9)  # SW_RESTORE
    Start-Sleep -Milliseconds 200
    [Win32Act]::SetForegroundWindow($hwnd)
    Write-Host "Activated existing $appName (hwnd=$hwnd)"
    exit 0
  }
  # 进程存在但 MainWindowHandle=0 + EnumWindows 也找不到可见顶层窗口
  # （微信/QQ 托盘图标是 Shell_NotifyIcon 机制，不在 EnumWindows 扫描范畴）
  # 托盘进程不持有主窗口 → 强杀所有同 appName 进程 + Start-Process
  # → 新实例启动时会弹主窗口（已登录态由微信/QQ 本地 session 缓存保留）
  Write-Host "Process $appName in tray (no visible window) — force restart"
  Get-Process -Name $appName -ErrorAction SilentlyContinue | Stop-Process -Force
  Start-Sleep -Milliseconds 500
  Start-Process -FilePath $target
  Write-Host "Force-launched new $appName"
  exit 0
}
Start-Process -FilePath $target
Write-Host "Launched new $appName"
`)

function makeError(code, publicMessage) {
  const error = new Error(publicMessage || code || '电脑操作失败')
  if (code) error.code = code
  if (publicMessage) error.publicMessage = publicMessage
  return error
}

function assertRunnerSuccess(result) {
  if (result === false) {
    throw makeError('RUNNER_FAILED')
  }
  if (typeof result === 'number' && result !== 0) {
    throw makeError('RUNNER_FAILED')
  }
  if (result && typeof result === 'object') {
    if (result.ok === false) {
      const error = makeError(
        typeof result.code === 'string' ? result.code : 'RUNNER_FAILED',
        result.code === 'APP_NOT_INSTALLED' ? '没有找到指定应用，可能尚未安装。' : '',
      )
      error.dependencyError = result.error
      throw error
    }
    if (typeof result.code === 'number' && result.code !== 0) {
      throw makeError('RUNNER_FAILED')
    }
  }
}

function runNodeExecFile(execFileImpl, file, args, execOptions = EXEC_OPTIONS) {
  return new Promise((resolve, reject) => {
    let settled = false
    const finish = (error, stdout, stderr) => {
      if (settled) return
      settled = true
      if (error) {
        if (error && !error.stderr && typeof stderr === 'string' && stderr) {
          try { error.stderr = stderr } catch { /* 只读错误对象忽略 */ }
        }
        reject(error)
        return
      }
      resolve({ stdout: stdout || '', stderr: stderr || '' })
    }

    let returned
    try {
      if (execFileImpl === nodeExecFile || execFileImpl.length >= 4) {
        returned = execFileImpl(file, args, execOptions, finish)
      } else {
        returned = execFileImpl(file, args, finish)
      }
    } catch (error) {
      finish(error)
      return
    }

    // 也兼容返回 Promise 的 execFile 测试替身。
    if (returned && typeof returned.then === 'function') {
      returned.then(
        (result) => {
          if (settled) return
          if (result === false) {
            finish(makeError('RUNNER_FAILED'))
          } else if (result && typeof result === 'object' && result.ok === false) {
            finish(makeError(result.code || 'RUNNER_FAILED'))
          } else {
            finish(null, result && result.stdout, result && result.stderr)
          }
        },
        (error) => finish(error),
      )
    }
  })
}

async function runFixedCommand(options, file, args, extraEnv) {
  const fixedArgs = [...args]
  const execOptions = extraEnv
    ? { ...EXEC_OPTIONS, env: { ...process.env, ...extraEnv } }
    : EXEC_OPTIONS

  if (typeof options.runner === 'function') {
    // runner: async (file, args, options) => void | {ok?:boolean}
    if (options.runner.length >= 4) {
      await runNodeExecFile(options.runner, file, fixedArgs, execOptions)
    } else {
      const result = await options.runner(file, fixedArgs, execOptions)
      assertRunnerSuccess(result)
    }
    return
  }

  if (typeof options.execFile === 'function') {
    await runNodeExecFile(options.execFile, file, fixedArgs, execOptions)
    return
  }

  await runNodeExecFile(nodeExecFile, file, fixedArgs, execOptions)
}

function uniqueStrings(values) {
  return [...new Set(values.filter((value) => typeof value === 'string' && value))]
}

const APP_TARGET_RULES = Object.freeze({
  wechat: Object.freeze({
    exeNames: Object.freeze(['Weixin.exe', 'WeChat.exe']),
    shortcutNames: Object.freeze(['微信.lnk', 'WeChat.lnk', 'Weixin.lnk']),
    label: '微信',
  }),
  qq: Object.freeze({
    exeNames: Object.freeze(['QQ.exe']),
    shortcutNames: Object.freeze(['QQ.lnk', '腾讯QQ.lnk']),
    label: 'QQ',
  }),
})

const APP_REGISTRY_KEYS = Object.freeze({
  wechat: Object.freeze([
    ['HKCU\\Software\\Tencent\\Weixin', 'InstallPath'],
    ['HKCU\\Software\\Tencent\\WeChat', 'InstallPath'],
    ['HKLM\\SOFTWARE\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\WeChat', 'DisplayIcon'],
    ['HKLM\\SOFTWARE\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Weixin', 'DisplayIcon'],
  ]),
  qq: Object.freeze([
    ['HKCU\\Software\\Tencent\\QQNT', 'InstallPath'],
    ['HKCU\\Software\\Tencent\\QQ', 'InstallPath'],
    ['HKLM\\SOFTWARE\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\QQ', 'DisplayIcon'],
  ]),
})

function buildAppCandidates(appId) {
  const programRoots = uniqueStrings([
    'C:\\Program Files',
    'C:\\Program Files (x86)',
    process.env.ProgramFiles,
    process.env['ProgramFiles(x86)'],
  ])
  const localAppData = process.env.LOCALAPPDATA
  const roamingAppData = process.env.APPDATA
  const programData = process.env.ProgramData || 'C:\\ProgramData'
  const rules = APP_TARGET_RULES[appId]
  const executables = []
  const append = (root, ...parts) => {
    if (root) executables.push(path.join(root, ...parts))
  }

  for (const root of programRoots) {
    if (appId === 'wechat') {
      append(root, 'Tencent', 'Weixin', 'Weixin.exe')
      append(root, 'Tencent', 'WeChat', 'WeChat.exe')
      append(root, 'Weixin', 'Weixin.exe')
    } else {
      append(root, 'Tencent', 'QQNT', 'QQ.exe')
      append(root, 'Tencent', 'QQ', 'Bin', 'QQ.exe')
    }
  }
  if (localAppData) {
    if (appId === 'wechat') {
      append(localAppData, 'Programs', 'Tencent', 'Weixin', 'Weixin.exe')
      append(localAppData, 'Programs', 'Tencent', 'WeChat', 'WeChat.exe')
    } else {
      append(localAppData, 'Programs', 'Tencent', 'QQNT', 'QQ.exe')
    }
  }

  const startMenuRoots = uniqueStrings([
    path.join(programData, 'Microsoft', 'Windows', 'Start Menu', 'Programs'),
    roamingAppData
      ? path.join(roamingAppData, 'Microsoft', 'Windows', 'Start Menu', 'Programs')
      : '',
  ])
  const folders = appId === 'wechat'
    ? ['', '微信', 'WeChat', 'Weixin', 'Tencent', '腾讯', '腾讯软件']
    : ['', 'QQ', '腾讯QQ', 'Tencent', '腾讯', '腾讯软件']
  const shortcuts = []
  for (const root of startMenuRoots) {
    for (const folder of folders) {
      for (const name of rules.shortcutNames) {
        shortcuts.push(path.join(root, folder, name))
      }
    }
  }
  return uniqueStrings([...executables, ...shortcuts])
}

function normalizeAppTarget(appId, target) {
  const rules = APP_TARGET_RULES[appId]
  const allowedNames = new Set([...rules.exeNames, ...rules.shortcutNames].map((n) => n.toLowerCase()))
  if (
    typeof target !== 'string' ||
    !target.trim() ||
    target.length > 520 ||
    !/^[A-Za-z]:[\\/]/.test(target) ||
    !/\.(?:exe|lnk)$/i.test(target) ||
    /[\0\r\n&|<>^%!"]/.test(target)
  ) {
    throw makeError('APP_TARGET_INVALID', `打开${rules.label}失败：找到的启动路径不受信任。`)
  }
  const normalized = path.normalize(target.trim().replace(/^"|"$/g, ''))
  if (!allowedNames.has(path.basename(normalized).toLowerCase())) {
    throw makeError('APP_TARGET_INVALID', `打开${rules.label}失败：启动程序名称不受信任。`)
  }
  return normalized
}

function registryValueCandidates(appId, rawValue) {
  const value = String(rawValue || '').trim().replace(/^"|"$/g, '')
  if (!value || /%|\r|\n/.test(value) || !/^[A-Za-z]:[\\/]/.test(value)) return []
  const clean = value.replace(/,\s*\d+\s*$/, '')
  const rules = APP_TARGET_RULES[appId]
  if (/\.exe$/i.test(clean)) return [clean]
  return rules.exeNames.map((name) => path.join(clean, name))
}

function parseRegistryOutput(appId, stdout, valueName) {
  const candidates = []
  for (const line of String(stdout || '').split(/\r?\n/)) {
    const match = /REG_(?:SZ|EXPAND_SZ)\s+(.+)$/i.exec(line)
    if (!match || !line.toLowerCase().includes(valueName.toLowerCase())) continue
    candidates.push(...registryValueCandidates(appId, match[1].trim()))
  }
  return candidates
}

async function queryRegistryValue(key, valueName, options) {
  if (typeof options.queryRegistry === 'function') {
    return await options.queryRegistry(key, valueName)
  }
  try {
    const result = await runNodeExecFile(nodeExecFile, 'reg.exe', [
      'query', key, '/v', valueName,
    ], { ...EXEC_OPTIONS, timeout: 5000 })
    return result.stdout || ''
  } catch {
    return ''
  }
}

async function resolveAppTarget(appId, options) {
  const explicitKey = `${appId}Path`
  if (Object.prototype.hasOwnProperty.call(options, explicitKey)) {
    if (typeof options[explicitKey] !== 'string' || !options[explicitKey].trim()) return ''
    return normalizeAppTarget(appId, options[explicitKey])
  }
  if (appId === 'wechat' && Object.prototype.hasOwnProperty.call(options, 'wechatPath')) {
    if (typeof options.wechatPath !== 'string' || !options.wechatPath.trim()) return ''
    return normalizeAppTarget(appId, options.wechatPath)
  }
  if (options[`${appId}Installed`] === false ||
      (appId === 'wechat' && options.wechatInstalled === false)) return ''

  if (typeof options.findAppTarget === 'function') {
    const target = await options.findAppTarget(appId)
    if (target) return normalizeAppTarget(appId, target)
  }
  if (appId === 'wechat' && typeof options.findWechatTarget === 'function') {
    const target = await options.findWechatTarget()
    if (target) return normalizeAppTarget(appId, target)
  }

  if (typeof options.appExists === 'function') {
    const installed = await options.appExists(appId)
    if (!installed) return ''
  }

  const fileExists = typeof options.fileExists === 'function'
    ? options.fileExists
    : async (candidate) => {
      try {
        return fs.statSync(candidate).isFile()
      } catch {
        return false
      }
    }
  const tryCandidate = async (candidate) => {
    try {
      const normalized = normalizeAppTarget(appId, candidate)
      return await fileExists(normalized) ? normalized : ''
    } catch {
      return ''
    }
  }

  // ⚠️ 顺序关键：先查 Registry（HKCU 是微信/QQ 自己写的安装路径，最准）
  //    再扫硬编码 fallback 路径。反过来会命中 C:\Program Files\... 旧版残留！
  for (const [key, valueName] of APP_REGISTRY_KEYS[appId]) {
    const stdout = await queryRegistryValue(key, valueName, options)
    for (const candidate of parseRegistryOutput(appId, stdout, valueName)) {
      const found = await tryCandidate(candidate)
      if (found) return found
    }
  }
  for (const candidate of buildAppCandidates(appId)) {
    const found = await tryCandidate(candidate)
    if (found) return found
  }
  return ''
}

function ensureSubFolder(directory, subFolderName) {
  return path.basename(directory) === subFolderName
    ? directory
    : path.join(directory, subFolderName)
}

function electronApp() {
  try {
    // 仅在 Electron 主进程内运行时取得 app；普通 Node 测试不依赖 electron。
    const electron = require('electron')
    return electron && electron.app && typeof electron.app.getPath === 'function'
      ? electron.app
      : null
  } catch {
    return null
  }
}

async function resolvePicturesDirectory(options) {
  if (typeof options.picturesDir === 'string' && options.picturesDir.trim()) {
    return path.resolve(options.picturesDir)
  }

  if (typeof options.picturesRoot === 'string' && options.picturesRoot.trim()) {
    return ensureSubFolder(path.resolve(options.picturesRoot), SCREENSHOT_DIR_NAME)
  }

  if (typeof options.getPicturesDir === 'function') {
    const directory = await options.getPicturesDir()
    if (typeof directory === 'string' && directory.trim()) {
      return ensureSubFolder(path.resolve(directory), SCREENSHOT_DIR_NAME)
    }
  }

  const app = options.app || electronApp()
  if (app && typeof app.getPath === 'function') {
    try {
      const pictures = app.getPath('pictures')
      if (typeof pictures === 'string' && pictures.trim()) {
        return path.join(pictures, SCREENSHOT_DIR_NAME)
      }
    } catch {
    }
  }

  return path.join(os.homedir(), 'Pictures', SCREENSHOT_DIR_NAME)
}

function decodePng(raw) {
  let buffer

  if (Buffer.isBuffer(raw)) {
    buffer = raw
  } else if (typeof raw === 'string') {
    let base64 = raw.trim()
    const dataUrl = /^data:image\/png;base64,([\s\S]*)$/i.exec(base64)
    if (dataUrl) base64 = dataUrl[1]
    base64 = base64.replace(/\s+/g, '')

    if (!base64 || base64.length % 4 !== 0 || !/^[A-Za-z0-9+/]*={0,2}$/.test(base64)) {
      throw makeError('INVALID_PNG', '截图失败：截屏实现没有返回有效的 PNG 数据。')
    }

    buffer = Buffer.from(base64, 'base64')
  } else {
    throw makeError('INVALID_PNG', '截图失败：截屏实现没有返回有效的 PNG 数据。')
  }

  if (buffer.length <= PNG_SIGNATURE.length || !buffer.subarray(0, 8).equals(PNG_SIGNATURE)) {
    throw makeError('INVALID_PNG', '截图失败：截屏实现没有返回有效的 PNG 图片。')
  }
  return buffer
}

function dependencyChinese(value, prefix) {
  if (typeof value !== 'string') return ''
  const clean = value.replace(/\s+/g, ' ').trim().slice(0, 100)
  if (!clean || !/[\u3400-\u9fff]/.test(clean)) return ''
  return `${prefix}${clean.replace(/[。.!！?？]+$/, '')}。`
}

async function saveScreenshot(options) {
  if (typeof options.captureScreenshot !== 'function') {
    throw makeError('CAPTURE_UNAVAILABLE', '截图失败：主进程未提供截屏能力。')
  }

  let captured
  try {
    captured = await options.captureScreenshot()
  } catch (error) {
    const chinese = dependencyChinese(error && error.message, '截图失败：')
    if (chinese) throw makeError('CAPTURE_FAILED', chinese)
    throw makeError('CAPTURE_FAILED', '截图失败，请稍后重试。')
  }

  if (captured && typeof captured === 'object' && captured.ok === false) {
    const chinese = dependencyChinese(captured.error, '截图失败：')
    if (captured.code === 'APP_NOT_INSTALLED') {
      throw makeError('APP_NOT_INSTALLED')
    }
    throw makeError('CAPTURE_FAILED', chinese || '截图失败，请稍后重试。')
  }

  let raw
  if (typeof captured === 'string' || Buffer.isBuffer(captured)) {
    raw = captured
  } else if (captured && typeof captured === 'object') {
    if (captured.ok !== true && typeof captured.ok !== 'undefined') {
      throw makeError('CAPTURE_FAILED', '截图失败，请稍后重试。')
    }
    raw = captured.image || captured.base64
  }

  const png = decodePng(raw)
  const directory = await resolvePicturesDirectory(options)

  try {
    await fsp.mkdir(directory, { recursive: true })
  } catch {
    throw makeError('SCREENSHOT_SAVE', '截图保存失败：无法创建图片目录，请检查权限或磁盘空间。')
  }

  for (let attempt = 0; attempt < 20; attempt++) {
    screenshotSequence += 1
    const filePath = path.join(
      directory,
      `shengxing-${Date.now()}-${process.pid}-${screenshotSequence}.png`,
    )
    try {
      await fsp.writeFile(filePath, png, { flag: 'wx' })
      return filePath
    } catch (error) {
      if (error && error.code === 'EEXIST') continue
      throw makeError('SCREENSHOT_SAVE', '截图保存失败：无法写入图片文件，请检查目录权限或磁盘空间。')
    }
  }

  throw makeError('SCREENSHOT_SAVE', '截图保存失败：无法生成唯一文件名，请稍后重试。')
}

async function openApplication(appId, options) {
  if (typeof options.openApp === 'function') {
    const result = await options.openApp(appId)

    if (result === false || (result && typeof result === 'object' && result.ok === false)) {
      const code = result && result.code
      if (code === 'APP_NOT_INSTALLED' || (result && /未安装|未找到/.test(String(result.error || '')))) {
        throw makeError('APP_NOT_INSTALLED', `没有找到${APP_LABELS[appId]}，可能尚未安装。`)
      }
      const chinese = result && dependencyChinese(result.error, '打开应用失败：')
      throw makeError(code || 'OPEN_APP_FAILED', chinese || '')
    }

    // Electron shell.openPath 的约定：成功返回 ''，失败返回非空错误字符串。
    if (typeof result === 'string' && result.trim()) {
      throw makeError('OPEN_APP_FAILED')
    }
    return
  }

  let file
  let args
  let extraEnv

  if (appId === 'wechat' || appId === 'qq') {
    const target = await resolveAppTarget(appId, options)
    if (!target) throw makeError('APP_NOT_INSTALLED', `没有找到${APP_LABELS[appId]}，可能尚未安装。`)
    file = 'powershell.exe'
    args = [
      '-NoProfile',
      '-NonInteractive',
      '-ExecutionPolicy',
      'Bypass',
      '-EncodedCommand',
      ENCODED_APP_LAUNCH,
    ]
    extraEnv = {
      SHENGXING_APP_TARGET: target,
      ...(appId === 'wechat' ? { SHENGXING_WECHAT_TARGET: target } : {}),
    }
  } else {
    const launch = APP_LAUNCH[appId]
    if (!launch) throw makeError('APP_NOT_WHITELISTED')
    file = launch.file
    args = launch.args
  }

  await runFixedCommand(options, file, args, extraEnv)
}

function catchFailure(action, error) {
  try {
    if (error && typeof error === 'object' && typeof error.publicMessage === 'string' && error.publicMessage) {
      return failure(error.publicMessage)
    }

    let code = ''
    try { code = error && error.code } catch { /* 异常错误对象按未知失败处理 */ }

    if (code === 'APP_NOT_INSTALLED') {
      return failure(error.publicMessage || '没有找到指定应用，可能尚未安装。')
    }
    if (code === 'ENOENT') {
      return failure(`${FAILURE_LABELS[action] || '电脑操作'}失败：所需的系统程序不存在或无法启动。`)
    }

    const label = FAILURE_LABELS[action] || '电脑操作'
    return failure(`${label}，请稍后重试。`)
  } catch {
    return failure('电脑操作失败，请稍后重试。')
  }
}

/**
 * 执行固定动作，永不 reject。
 *
 * @param {object} payload 仅允许 {action} 或 {action:'open_app',appId}
 * @param {object|Function} [deps]
 *   - runner(file,args,options)：异步执行固定命令，测试注入首选
 *   - execFile(file,args,callback)：兼容 child_process.execFile 风格
 *   - captureScreenshot()：返回 {ok:true,image(base64)}、{ok:true,base64} 或 base64
 *   - app：Electron app，用于 app.getPath('pictures')
 *   - picturesRoot：图片根目录，默认在其下创建“声行”
 *   - picturesDir：直接指定最终保存目录（主要供测试）
 *   - openApp(appId)：替代默认启动实现
 *   - findWechatTarget() / wechatPath / wechatInstalled / appExists / fileExists：微信检查注入
 * @returns {Promise<{ok:true,path?:string}|{ok:false,error:string}>}
 */
async function executeAction(payload, deps = {}) {
  let action = ''

  try {
    const validated = validateRequest(payload)
    if (!validated.ok) return validated

    action = validated.action
    const options = typeof deps === 'function' ? { runner: deps } : (deps || {})
    if (typeof options !== 'object') {
      return failure('电脑操作失败：执行依赖格式无效。')
    }

    if (action === START_SCREEN_RECORD || action === STOP_SCREEN_RECORD) {
      const recorderMethod = action === START_SCREEN_RECORD ? 'startScreenRecord' : 'stopScreenRecord'
      if (typeof options[recorderMethod] !== 'function') {
        throw makeError('RECORDER_UNAVAILABLE', '录屏失败：主进程未提供录制能力。')
      }
      const result = await options[recorderMethod]()
      if (!result || typeof result !== 'object') {
        throw makeError('RECORDER_FAILED')
      }
      return result
    }

    if (action === SCREENSHOT) {
      const filePath = await saveScreenshot(options)
      return {
        ok: true,
        action,
        path: filePath,
        message: SUCCESS_MESSAGES.screenshot,
      }
    }

    if (action === OPEN_APP) {
      await openApplication(validated.appId, options)
      return {
        ok: true,
        action,
        appId: validated.appId,
        message: `已打开${APP_LABELS[validated.appId]}。`,
      }
    }

    const encoded = ENCODED_KEY_COMMANDS[action]
    if (!encoded) throw makeError('UNSUPPORTED_ACTION')

    await runFixedCommand(options, 'powershell.exe', [
      '-NoProfile',
      '-NonInteractive',
      '-ExecutionPolicy',
      'Bypass',
      '-EncodedCommand',
      encoded,
    ])

    if (action === 'volume_mute') {
      // VK_VOLUME_MUTE 只是切换；播报前按追踪状态确定本次切换的方向。
      lastKnownMuteState = !lastKnownMuteState
      return {
        ok: true,
        action,
        message: lastKnownMuteState ? SUCCESS_MESSAGES.volume_mute : VOLUME_UNMUTE_MESSAGE,
      }
    }

    return { ok: true, action, message: SUCCESS_MESSAGES[action] }
  } catch (error) {
    return catchFailure(action, error)
  }
}

module.exports = Object.freeze({
  ACTIONS,
  APP_WHITELIST,
  APP_IDS,
  APP_LABELS,
  validateRequest,
  resolvePicturesDirectory,
  executeAction,
  // 保留语义明确的别名，便于主进程按既有命名接入。
  executeComputerControl: executeAction,
  // 测试专用：重置静音状态追踪（仅测试注入 runner 的场景使用）。
  __resetMuteStateForTest: () => { lastKnownMuteState = false },
})
