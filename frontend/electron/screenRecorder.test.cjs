'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { ScreenRecorder } = require('./screenRecorder.cjs')

const EBML = Buffer.from([0x1a, 0x45, 0xdf, 0xa3, 0x01, 0x02, 0x03])

function fakeIpc() {
  const handlers = new Map()
  return {
    on: (channel, fn) => handlers.set(channel, fn),
    handle: (channel, fn) => handlers.set(channel, fn),
    emit: (channel, event, payload) => handlers.get(channel)(event, payload),
  }
}

async function harness() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sx-record-test-'))
  const recorder = new ScreenRecorder({ picturesDir: dir })
  const ipc = fakeIpc()
  recorder.registerIpc(ipc)
  recorder._createWindow = async (rec) => {
    const webContents = {
      send: (channel) => {
        if (channel === 'recorder:start') {
          setImmediate(() => rec.started.resolve({ ok: true, audio: false }))
        } else if (channel === 'recorder:stop') {
          setImmediate(() => ipc.emit('recorder:finished', { sender: webContents }, { mimeType: 'video/webm' }))
        }
      },
    }
    rec.win = {
      webContents,
      isDestroyed: () => false,
      destroy: () => {},
    }
    // 与真实 _createWindow 一致：页面加载完成后由主进程发送开始采集。
    webContents.send('recorder:start')
  }
  return { recorder, ipc, dir }
}

test('未开始录制时停止返回明确提示', async () => {
  const { recorder, dir } = await harness()
  try {
    const result = await recorder.stop()
    assert.equal(result.ok, false)
    assert.match(result.error, /没有正在进行/)
  } finally {
    fs.rmSync(dir, { recursive: true, force: true })
  }
})

test('开始后拒绝重复开始，停止时按顺序写块、关句柄并保存 WebM', async () => {
  const { recorder, ipc, dir } = await harness()
  try {
    const started = await recorder.start()
    assert.equal(started.ok, true, started.error)
    const rec = recorder.current
    assert.ok(rec.filePath.startsWith(dir))

    const duplicate = await recorder.start()
    assert.equal(duplicate.ok, false)
    assert.equal(duplicate.code, 'ALREADY_RECORDING')

    const event = { sender: rec.win.webContents }
    const chunk = await ipc.emit('recorder:chunk', event, new Uint8Array(EBML))
    assert.deepEqual(chunk, { ok: true })
    const rejected = await ipc.emit(
      'recorder:chunk',
      { sender: {} },
      new Uint8Array(EBML),
    )
    assert.deepEqual(rejected, { ok: false })

    const stopped = await recorder.stop()
    assert.equal(stopped.ok, true, stopped.error)
    assert.equal(stopped.bytes, EBML.length)
    assert.ok(fs.existsSync(stopped.path))
    assert.deepEqual(fs.readFileSync(stopped.path).subarray(0, 4), EBML.subarray(0, 4))
    assert.equal(rec.handle, null)
    assert.equal(recorder.current, null)
  } finally {
    fs.rmSync(dir, { recursive: true, force: true })
  }
})

test('没有任何视频数据时不留下空录制文件', async () => {
  const { recorder, dir } = await harness()
  try {
    const started = await recorder.start()
    assert.equal(started.ok, true)
    const filePath = recorder.current.filePath
    const stopped = await recorder.stop()
    assert.equal(stopped.ok, false)
    assert.equal(stopped.code, 'EMPTY_RECORDING')
    assert.equal(fs.existsSync(filePath), false)
  } finally {
    fs.rmSync(dir, { recursive: true, force: true })
  }
})

test('start({source}) 把选屏器选中的窗口记到本次录制上', async () => {
  const { recorder, dir } = await harness()
  try {
    const started = await recorder.start({ source: { id: 'window:123:0', name: '记事本' } })
    assert.equal(started.ok, true, started.error)
    const rec = recorder.current
    assert.deepEqual(rec.source, { id: 'window:123:0', name: '记事本' })
    await recorder.stop()
  } finally {
    fs.rmSync(dir, { recursive: true, force: true })
  }
})

test('_chooseSource 优先使用选中的来源；否则退回 captureSource / 主屏', async () => {
  let fallbackCalls = 0
  const recorder = new ScreenRecorder({
    captureSource: async () => { fallbackCalls += 1; return { id: 'screen:fallback', name: '主屏' } },
  })
  const chosen = await recorder._chooseSource({ source: { id: 'window:9:0', name: '浏览器' } })
  assert.equal(chosen.id, 'window:9:0')
  assert.equal(fallbackCalls, 0)
  const fallback = await recorder._chooseSource({})
  assert.equal(fallback.id, 'screen:fallback')
  assert.equal(fallbackCalls, 1)
})
