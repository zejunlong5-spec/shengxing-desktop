'use strict'

// 安全电脑控制执行层回归（node:test，无额外依赖）。
// 运行：node --test electron/computerControl.test.cjs
// 所有系统副作用均通过注入 runner/captureScreenshot 隔离，不真实按键/开应用。

const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

const {
  ACTIONS,
  APP_WHITELIST,
  validateRequest,
  executeAction,
  __resetMuteStateForTest,
} = require('./computerControl.cjs')

// 仅用于通过 PNG 签名校验；执行层不会真正解码像素。
const PNG_1X1 =
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='

test('白名单包含 10 个固定动作与 6 个应用', () => {
  assert.deepEqual([...ACTIONS].sort(), [
    'media_next', 'media_play_pause', 'media_previous', 'open_app',
    'screenshot', 'start_screen_record', 'stop_screen_record',
    'volume_down', 'volume_mute', 'volume_up',
  ].sort())
  assert.deepEqual([...APP_WHITELIST].sort(), [
    'browser', 'notepad', 'calculator', 'explorer', 'wechat', 'qq',
  ].sort())
})

test('validateRequest 接受所有无参动作', () => {
  for (const action of ACTIONS) {
    if (action === 'open_app') continue
    const r = validateRequest({ action })
    assert.equal(r.ok, true, `${action} 应合法`)
  }
})

test('validateRequest 接受全部白名单应用', () => {
  for (const appId of APP_WHITELIST) {
    const r = validateRequest({ action: 'open_app', appId })
    assert.equal(r.ok, true, `${appId} 应合法`)
    assert.equal(r.appId, appId)
  }
})

test('validateRequest 拒绝越权/伪造字段', () => {
  const bad = [
    null, undefined, [], 'open_app', {},
    { action: 'rm_rf' },
    { action: '' },
    { action: 123 },
    { action: 'volume_up', command: 'whoami' },
    { action: 'open_app', appId: 'notepad', args: ['/c'] },
    { action: 'open_app', appId: 'C:\\Windows\\System32\\cmd.exe' },
    { action: 'open_app' },
    { action: 'open_app', appId: '' },
    { action: 'volume_up', appId: 'notepad' },
    { action: 'screenshot', path: 'C:\\temp\\x.png' },
    { action: 'start_screen_record', path: 'C:\\temp\\x.webm' },
    { action: 'stop_screen_record', duration: 10 },
    { action: 'open_app', appId: 'qq', args: ['/c'] },
  ]
  for (const payload of bad) {
    const r = validateRequest(payload)
    assert.equal(r.ok, false, `应拒绝: ${JSON.stringify(payload)}`)
    assert.equal(typeof r.error, 'string')
  }
})

test('validateRequest 拒绝原型链与访问器绕过', () => {
  const proto = { action: 'volume_up' }
  const inherited = Object.create(proto)
  assert.equal(validateRequest(inherited).ok, false)

  const accessor = {}
  Object.defineProperty(accessor, 'action', {
    enumerable: true,
    get() { throw new Error('must not read accessor') },
  })
  assert.equal(validateRequest(accessor).ok, false)

  const symbol = { action: 'volume_up', [Symbol('x')]: 1 }
  assert.equal(validateRequest(symbol).ok, false)
})

test('6 个按键动作只调用固定 runner，且不携带请求字符串', async () => {
  const calls = []
  const runner = async (file, args) => { calls.push({ file, args }) }
  for (const action of [
    'volume_up', 'volume_down', 'volume_mute',
    'media_play_pause', 'media_next', 'media_previous',
  ]) {
    const r = await executeAction({ action }, { runner })
    assert.equal(r.ok, true, `${action} 应成功: ${r.error || ''}`)
  }
  assert.equal(calls.length, 6)
  for (const c of calls) {
    assert.equal(c.file, 'powershell.exe')
    assert.ok(c.args.includes('-EncodedCommand'))
    // 编码后的固定脚本不含任何外部输入；参数数量固定。
    assert.equal(c.args.length, 6)
  }
})

test('volume_mute 按追踪状态交替播报：静音、取消静音、静音', async () => {
  __resetMuteStateForTest()
  const runner = async () => {}
  const first = await executeAction({ action: 'volume_mute' }, { runner })
  assert.equal(first.ok, true)
  assert.equal(first.message, '已切换静音。')
  const second = await executeAction({ action: 'volume_mute' }, { runner })
  assert.equal(second.ok, true)
  assert.equal(second.message, '已取消静音。')
  const third = await executeAction({ action: 'volume_mute' }, { runner })
  assert.equal(third.ok, true)
  assert.equal(third.message, '已切换静音。')
  __resetMuteStateForTest()
})

test('runner 抛错/返回失败时返回 ok:false 且不 reject', async () => {
  const throwing = await executeAction(
    { action: 'volume_up' },
    { runner: async () => { throw new Error('boom') } },
  )
  assert.equal(throwing.ok, false)
  assert.match(throwing.error, /调高音量失败/)

  const failed = await executeAction(
    { action: 'media_next' },
    { runner: async () => ({ ok: false, error: 'x' }) },
  )
  assert.equal(failed.ok, false)
  assert.equal(typeof failed.error, 'string')

  const falseResult = await executeAction(
    { action: 'volume_down' },
    { runner: async () => false },
  )
  assert.equal(falseResult.ok, false)
})

test('open_app 走白名单，未安装返回中文提示', async () => {
  const opened = []
  const ok = await executeAction(
    { action: 'open_app', appId: 'notepad' },
    { openApp: async (id) => { opened.push(id); return '' } },
  )
  assert.equal(ok.ok, true)
  assert.deepEqual(opened, ['notepad'])

  const missing = await executeAction(
    { action: 'open_app', appId: 'wechat' },
    { openApp: async () => ({ ok: false, code: 'APP_NOT_INSTALLED' }) },
  )
  assert.equal(missing.ok, false)
  assert.match(missing.error, /微信/)
})

test('微信/QQ从固定候选或注册表安装目录解析，拒绝伪装程序', async () => {
  const launched = []
  const registry = async (key) => {
    if (key === 'HKCU\\Software\\Tencent\\Weixin') {
      return '\r\n    InstallPath    REG_SZ    E:\\weixin\r\n'
    }
    if (key.includes('Uninstall\\QQ')) {
      return '    DisplayIcon    REG_SZ    C:\\Program Files\\Tencent\\QQNT\\QQ.exe,0\r\n'
    }
    return ''
  }
  const fileExists = async (candidate) => /^E:\\weixin\\Weixin\.exe$|QQNT\\QQ\.exe$/i.test(candidate)
  const runner = async (file, args, options) => {
    launched.push(options.env.SHENGXING_APP_TARGET)
  }

  const wechat = await executeAction(
    { action: 'open_app', appId: 'wechat' },
    { runner, fileExists, queryRegistry: registry },
  )
  const qq = await executeAction(
    { action: 'open_app', appId: 'qq' },
    { runner, fileExists, queryRegistry: registry },
  )
  assert.equal(wechat.ok, true, wechat.error)
  assert.equal(qq.ok, true, qq.error)
  assert.match(launched[0], /^E:\\weixin\\Weixin\.exe$/i)
  assert.match(launched[1], /QQNT\\QQ\.exe$/i)

  const disguised = await executeAction(
    { action: 'open_app', appId: 'qq' },
    { qqPath: 'C:\\Windows\\System32\\cmd.exe', runner },
  )
  assert.equal(disguised.ok, false)
  assert.equal(launched.length, 2)

  const missingQq = await executeAction(
    { action: 'open_app', appId: 'qq' },
    { qqInstalled: false },
  )
  assert.equal(missingQq.ok, false)
  assert.match(missingQq.error, /QQ/)
})

test('录屏动作只调用固定 recorder 依赖并透传保存结果', async () => {
  const calls = []
  const started = await executeAction(
    { action: 'start_screen_record' },
    { startScreenRecord: async () => { calls.push('start'); return { ok: true, message: '开始' } } },
  )
  const stopped = await executeAction(
    { action: 'stop_screen_record' },
    { stopScreenRecord: async () => { calls.push('stop'); return { ok: true, path: 'C:\\Pictures\\a.webm' } } },
  )
  assert.equal(started.ok, true)
  assert.equal(stopped.ok, true)
  assert.equal(stopped.path, 'C:\\Pictures\\a.webm')
  assert.deepEqual(calls, ['start', 'stop'])

  const unavailable = await executeAction({ action: 'start_screen_record' }, {})
  assert.equal(unavailable.ok, false)
  assert.match(unavailable.error, /录屏/)
})

test('screenshot 校验 PNG 并写入专用目录', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'sx-png-'))
  try {
    const r = await executeAction(
      { action: 'screenshot' },
      {
        picturesRoot: root,
        captureScreenshot: async () => ({ ok: true, image: PNG_1X1 }),
      },
    )
    assert.equal(r.ok, true, r.error || '')
    assert.ok(fs.existsSync(r.path))
    const bytes = fs.readFileSync(r.path)
    assert.equal(bytes.subarray(0, 8).toString('hex'), '89504e470d0a1a0a')
    assert.equal(path.basename(path.dirname(r.path)), '屏幕截图')
  } finally {
    fs.rmSync(root, { recursive: true, force: true })
  }
})

test('screenshot 坏数据/捕获异常均返回 ok:false', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'sx-png-bad-'))
  try {
    const bad = await executeAction(
      { action: 'screenshot' },
      { picturesRoot: root, captureScreenshot: async () => 'not-a-png' },
    )
    assert.equal(bad.ok, false)
    assert.match(bad.error, /PNG|截图/)

    const boom = await executeAction(
      { action: 'screenshot' },
      {
        picturesRoot: root,
        captureScreenshot: async () => { throw new Error('capture down') },
      },
    )
    assert.equal(boom.ok, false)
    assert.equal(typeof boom.error, 'string')
  } finally {
    fs.rmSync(root, { recursive: true, force: true })
  }
})

test('非法请求不会触发任何副作用', async () => {
  let called = 0
  const r = await executeAction(
    { action: 'volume_up', command: 'del /f /s /q C:\\' },
    { runner: async () => { called += 1 } },
  )
  assert.equal(r.ok, false)
  assert.equal(called, 0)
})
