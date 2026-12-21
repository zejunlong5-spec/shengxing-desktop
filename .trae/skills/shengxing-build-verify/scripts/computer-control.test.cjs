#!/usr/bin/env node
'use strict'

// 声行电脑控制离线回归：只使用假 runner / 假截屏，不启动任何真实应用或系统命令。
// 运行：node --test computer-control.test.cjs

const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { after, test } = require('node:test')

const modulePath = process.env.COMPUTER_CONTROL_MODULE ||
  'D:\\timeplay\\TimePlay\\frontend\\electron\\computerControl.cjs'
const control = require(modulePath)

const {
  ACTIONS,
  APP_WHITELIST,
  validateRequest,
  executeAction,
} = control

const PNG_BASE64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='
const PNG_BYTES = Buffer.from(PNG_BASE64, 'base64')
const PNG_HEADER = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])

const tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'sx-computer-control-test-'))
after(() => {
  fs.rmSync(tempRoot, { recursive: true, force: true })
})

function recordingRunner(result) {
  const calls = []
  const runner = async (file, args, options) => {
    calls.push({ file, args, options })
    if (result instanceof Error) throw result
    if (typeof result === 'function') return result(file, args)
    return result
  }
  return { calls, runner }
}

function assertChineseFailure(result, pattern = /[\u3400-\u9fff]/) {
  assert.equal(result.ok, false)
  assert.equal(typeof result.error, 'string')
  assert.match(result.error, pattern)
}

test('API 导出固定动作和应用白名单，且不暴露任意执行入口', () => {
  assert.deepEqual(ACTIONS, [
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
  assert.deepEqual(APP_WHITELIST, ['browser', 'notepad', 'calculator', 'explorer', 'wechat', 'qq'])
  assert.equal(control.APP_IDS, APP_WHITELIST)
  assert.equal(typeof validateRequest, 'function')
  assert.equal(typeof executeAction, 'function')
  assert.equal(control.executeComputerControl, executeAction)
  assert.equal(Object.isFrozen(ACTIONS), true)
  assert.equal(Object.isFrozen(APP_WHITELIST), true)
})

const simpleActions = ACTIONS.filter((action) => action !== 'open_app')
for (const action of simpleActions) {
  test(`合法请求校验通过：${action}`, () => {
    const result = validateRequest({ action })
    assert.deepEqual(result, { ok: true, action })
  })
}

for (const appId of APP_WHITELIST) {
  test(`合法 open_app 校验通过：${appId}`, () => {
    const result = validateRequest({ action: 'open_app', appId })
    assert.deepEqual(result, { ok: true, action: 'open_app', appId })
  })
}

const dangerousCases = [
  ['关机动作', { action: 'shutdown' }],
  ['重启动作', { action: 'restart', args: ['/r'] }],
  ['删除动作', { action: 'delete', path: 'C:\\Windows' }],
  ['格式化动作', { action: 'format', drive: 'C:' }],
  ['未知动作', { action: 'run_shell' }],
  ['音量动作夹带 command', { action: 'volume_up', command: 'shutdown /s /t 0' }],
  ['打开记事本夹带 args', { action: 'open_app', appId: 'notepad', args: ['del', '/q'] }],
  ['任意可执行文件 appId', { action: 'open_app', appId: 'cmd.exe' }],
  ['绝对路径 appId', { action: 'open_app', appId: 'C:\\Windows\\System32\\cmd.exe' }],
  ['browser 夹带任意 URL', { action: 'open_app', appId: 'browser', url: 'https://example.com' }],
  ['截屏夹带保存 path', { action: 'screenshot', path: 'C:\\Windows\\evil.png' }],
  ['音量动作夹带 path', { action: 'volume_up', path: 'C:\\temp\\payload.exe' }],
  ['空 action', { action: '' }],
  ['缺失 action', {}],
  ['null 请求', null],
  ['数组请求', []],
  ['字符串请求', 'volume_up'],
  ['额外 script 字段', { action: 'media_next', script: 'Remove-Item C:\\ -Recurse' }],
  ['包装后的 action 对象', { action: new String('volume_up') }],
  ['继承 action 的非普通对象', Object.create({ action: 'volume_up' })],
  ['非字符串 appId', { action: 'open_app', appId: 123 }],
  ['缺少 appId', { action: 'open_app' }],
  ['appId 为 undefined', { action: 'open_app', appId: undefined }],
  ['非 open_app 携带 appId', { action: 'volume_mute', appId: 'wechat' }],
  ['大小写绕过', { action: 'VOLUME_UP' }],
  ['未知危险字段 drive', { action: 'screenshot', drive: 'C:' }],
]

for (const [name, payload] of dangerousCases) {
  test(`危险/越权请求拒绝且不创建进程：${name}`, async () => {
    const { calls, runner } = recordingRunner()
    let captureCalls = 0
    const validation = validateRequest(payload)
    assertChineseFailure(validation)

    const executed = await executeAction(payload, {
      runner,
      captureScreenshot: async () => {
        captureCalls++
        return PNG_BASE64
      },
    })
    assertChineseFailure(executed)
    assert.equal(calls.length, 0, '危险请求不应调用 runner')
    assert.equal(captureCalls, 0, '危险请求不应调用截屏')
  })
}

test('Symbol、不可枚举字段和抛错 getter 均不能绕过校验', async () => {
  const symbolPayload = { action: 'volume_up', [Symbol('command')]: 'shutdown' }
  assertChineseFailure(validateRequest(symbolPayload))

  const nonEnumerable = { action: 'volume_up' }
  Object.defineProperty(nonEnumerable, 'command', {
    value: 'shutdown /s',
    enumerable: false,
  })
  assertChineseFailure(validateRequest(nonEnumerable))

  const throwingGetter = {}
  Object.defineProperty(throwingGetter, 'action', {
    enumerable: true,
    get() { throw new Error('read blocked') },
  })
  assertChineseFailure(validateRequest(throwingGetter))

  const proxy = new Proxy({}, {
    ownKeys() { throw new Error('proxy blocked') },
  })
  assertChineseFailure(validateRequest(proxy))

  const { calls, runner } = recordingRunner()
  const result = await executeAction(symbolPayload, { runner })
  assertChineseFailure(result)
  assert.equal(calls.length, 0)
})

const keyCases = {
  volume_up: 0xaf,
  volume_down: 0xae,
  volume_mute: 0xad,
  media_play_pause: 0xb3,
  media_next: 0xb0,
  media_previous: 0xb1,
}

for (const [action, vk] of Object.entries(keyCases)) {
  test(`${action} 只调用固定 PowerShell 脚本和固定虚拟键`, async () => {
    const { calls, runner } = recordingRunner()
    const result = await executeAction({ action }, { runner })

    assert.equal(result.ok, true)
    assert.equal(result.action, action)
    assert.equal(calls.length, 1)
    assert.equal(calls[0].file, 'powershell.exe')
    const args = calls[0].args
    assert.deepEqual(args.slice(0, 5), [
      '-NoProfile',
      '-NonInteractive',
      '-ExecutionPolicy',
      'Bypass',
      '-EncodedCommand',
    ])
    assert.equal(typeof args[5], 'string')
    assert.equal(args.length, 6)

    const script = Buffer.from(args[5], 'base64').toString('utf16le')
    const hex = `0x${vk.toString(16).toUpperCase()}`
    assert.match(script, new RegExp(`keybd_event\\(${hex}, 0, 0`))
    assert.match(script, new RegExp(`keybd_event\\(${hex}, 0, 2`))
    assert.doesNotMatch(script, /shutdown|Remove-Item|format|cmd\.exe/i)
  })
}

test('execFile 回调与 Promise 两种注入风格均可执行固定媒体调用', async () => {
  const callbackCalls = []
  const callbackExecFile = (file, args, callback) => {
    callbackCalls.push({ file, args })
    callback(null, '', '')
  }
  const callbackResult = await executeAction(
    { action: 'media_play_pause' },
    { execFile: callbackExecFile },
  )
  assert.equal(callbackResult.ok, true)
  assert.equal(callbackCalls.length, 1)

  const promiseCalls = []
  const promiseExecFile = async (file, args) => {
    promiseCalls.push({ file, args })
    return { stdout: '', stderr: '' }
  }
  const promiseResult = await executeAction({ action: 'volume_up' }, { execFile: promiseExecFile })
  assert.equal(promiseResult.ok, true)
  assert.equal(promiseCalls.length, 1)
})

for (const appId of ['browser', 'notepad', 'calculator', 'explorer']) {
  test(`open_app ${appId} 使用固定启动目标，不接受请求参数`, async () => {
    const { calls, runner } = recordingRunner()
    const result = await executeAction({ action: 'open_app', appId }, { runner })

    assert.equal(result.ok, true)
    assert.equal(result.appId, appId)
    assert.equal(calls.length, 1)
    assert.equal(calls[0].file, 'cmd.exe')
    assert.equal(calls[0].args[0], '/d')
    assert.equal(calls[0].args[1], '/s')
    assert.equal(calls[0].args[2], '/c')
    assert.equal(calls[0].args[3], 'start')
    assert.equal(calls[0].args[4], '')
    assert.equal(calls[0].args.length, 6)
    assert.match(calls[0].args[5], /\.exe$/)
  })
}

test('open_app wechat 仅启动注入确认的固定候选路径', async () => {
  const fixedWechat = 'C:\\Program Files\\Tencent\\WeChat\\WeChat.exe'
  const { calls, runner } = recordingRunner()
  const result = await executeAction(
    { action: 'open_app', appId: 'wechat' },
    { runner, wechatPath: fixedWechat },
  )

  assert.equal(result.ok, true)
  assert.equal(calls.length, 1)
  assert.equal(calls[0].file, 'powershell.exe')
  assert.equal(calls[0].args[4], '-EncodedCommand')
  assert.equal(calls[0].args.length, 6)
  assert.equal(typeof calls[0].args[5], 'string')
  assert.equal(calls[0].options.env.SHENGXING_WECHAT_TARGET, fixedWechat)
  const script = Buffer.from(calls[0].args[5], 'base64').toString('utf16le')
  assert.match(script, /Start-Process -FilePath \$target/)
  assert.doesNotMatch(script, /Program Files/)
})

test('微信启动目标含 shell 元字符或不是绝对 exe/lnk 路径时拒绝', async () => {
  for (const badPath of [
    'notepad.exe',
    'C:\\Fixed\\WeChat.exe & shutdown /s /t 0',
    'C:\\Fixed\\WeChat.txt',
    'C:\\Fixed\\WeChat.exe\ncalc.exe',
  ]) {
    const { calls, runner } = recordingRunner()
    const result = await executeAction(
      { action: 'open_app', appId: 'wechat' },
      { runner, wechatPath: badPath },
    )
    assertChineseFailure(result, /微信/)
    assert.equal(calls.length, 0)
  }
})

test('微信未安装返回中文失败且不创建进程', async () => {
  const { calls, runner } = recordingRunner()
  const result = await executeAction(
    { action: 'open_app', appId: 'wechat' },
    { runner, wechatInstalled: false },
  )
  assertChineseFailure(result, /微信.*(未安装|没有找到)|没有找到微信/)
  assert.equal(calls.length, 0)
})

test('微信候选检查全部不存在时返回未安装', async () => {
  const { calls, runner } = recordingRunner()
  const result = await executeAction(
    { action: 'open_app', appId: 'wechat' },
    { runner, fileExists: async () => false },
  )
  assertChineseFailure(result, /没有找到微信/)
  assert.equal(calls.length, 0)
})

test('runner 抛错或返回失败时媒体和打开应用均返回中文 {ok:false}，不逃逸', async () => {
  const media = await executeAction(
    { action: 'media_next' },
    { runner: async () => { throw new Error('powerShell internal detail') } },
  )
  assertChineseFailure(media, /切换下一首失败/)
  assert.doesNotMatch(media.error, /internal detail/)

  const open = await executeAction(
    { action: 'open_app', appId: 'notepad' },
    { runner: async () => ({ ok: false, error: 'not started' }) },
  )
  assertChineseFailure(open, /打开应用失败/)

  const rejected = await executeAction(
    { action: 'volume_up' },
    { execFile: (file, args, callback) => callback(new Error('exit code 1')) },
  )
  assertChineseFailure(rejected, /调高音量失败/)
})

test('注入 1x1 PNG 后写入 Pictures/声行，文件头、内容和路径正确', async () => {
  const picturesRoot = path.join(tempRoot, 'Pictures')
  const result = await executeAction(
    { action: 'screenshot' },
    {
      picturesRoot,
      captureScreenshot: async () => ({ ok: true, image: PNG_BASE64 }),
    },
  )

  assert.equal(result.ok, true)
  assert.equal(result.action, 'screenshot')
  assert.equal(path.dirname(result.path), path.join(picturesRoot, '声行'))
  assert.match(path.basename(result.path), /^shengxing-\d+-\d+-\d+\.png$/)
  assert.equal(fs.existsSync(result.path), true)

  const saved = fs.readFileSync(result.path)
  assert.equal(saved.length, PNG_BYTES.length)
  assert.deepEqual(saved.subarray(0, 8), PNG_HEADER)
  assert.deepEqual(saved, PNG_BYTES)
})

test('直接 base64、data URL 与 base64 字段均可保存，Electron pictures 路径生效', async () => {
  const fakePictures = path.join(tempRoot, 'electron-pictures')
  const variants = [
    PNG_BASE64,
    `data:image/png;base64,${PNG_BASE64}`,
    { ok: true, base64: PNG_BASE64 },
  ]

  for (const captureResult of variants) {
    const result = await executeAction(
      { action: 'screenshot' },
      {
        app: { getPath: (name) => name === 'pictures' ? fakePictures : '' },
        captureScreenshot: async () => captureResult,
      },
    )
    assert.equal(result.ok, true)
    assert.equal(path.dirname(result.path), path.join(fakePictures, '声行'))
    assert.deepEqual(fs.readFileSync(result.path).subarray(0, 8), PNG_HEADER)
  }
})

test('截屏依赖失败、抛错或返回非 PNG 时均返回中文失败且不逃逸', async () => {
  const dependencyFailure = await executeAction(
    { action: 'screenshot' },
    {
      picturesDir: path.join(tempRoot, 'unused'),
      captureScreenshot: async () => ({ ok: false, error: '屏幕录制权限不可用' }),
    },
  )
  assertChineseFailure(dependencyFailure, /截图失败.*屏幕录制权限不可用/)

  const thrown = await executeAction(
    { action: 'screenshot' },
    { captureScreenshot: async () => { throw new Error('secret stack') } },
  )
  assertChineseFailure(thrown, /截图失败/)
  assert.doesNotMatch(thrown.error, /secret stack/)

  const invalid = await executeAction(
    { action: 'screenshot' },
    { captureScreenshot: async () => ({ ok: true, image: Buffer.from('not a png').toString('base64') }) },
  )
  assertChineseFailure(invalid, /PNG/)

  const missing = await executeAction({ action: 'screenshot' }, {})
  assertChineseFailure(missing, /未提供截屏能力/)
})

test('截图目录无法创建时返回中文保存失败', async () => {
  const blockedRoot = path.join(tempRoot, 'not-a-directory')
  fs.writeFileSync(blockedRoot, 'file blocks mkdir')
  const result = await executeAction(
    { action: 'screenshot' },
    {
      picturesRoot: blockedRoot,
      captureScreenshot: async () => PNG_BASE64,
    },
  )
  assertChineseFailure(result, /截图保存失败/)
})

test('依赖参数异常也被捕获为中文结果', async () => {
  const result = await executeAction({ action: 'volume_up' }, 'invalid-deps')
  assertChineseFailure(result)
})
