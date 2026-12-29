'use strict'

const fsp = require('node:fs').promises
const path = require('node:path')
const { app } = require('electron')

const RECORD_DIR_NAME = '录屏'
const START_TIMEOUT_MS = 20000
const STOP_TIMEOUT_MS = 20000
const MAX_CHUNK_BYTES = 16 * 1024 * 1024
const EBML_HEADER = Buffer.from([0x1a, 0x45, 0xdf, 0xa3])

function deferred() {
  let resolve
  let reject
  const promise = new Promise((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

function withTimeout(promise, milliseconds, code) {
  let timer
  return Promise.race([
    promise,
    new Promise((_, reject) => {
      timer = setTimeout(() => {
        const error = new Error(code)
        error.code = code
        reject(error)
      }, milliseconds)
      if (typeof timer.unref === 'function') timer.unref()
    }),
  ]).finally(() => clearTimeout(timer))
}

function publicFailure(code, error) {
  const messages = {
    ALREADY_RECORDING: '录屏已经开始了；说“停止录屏”即可结束并保存。',
    STOPPING: '录屏正在停止并保存，请稍等。',
    NOT_RECORDING: '当前没有正在进行的录屏。',
    START_TIMEOUT: '开始录屏失败：屏幕采集没有及时响应，请稍后重试。',
    STOP_TIMEOUT: '停止录屏失败：视频保存没有及时完成，请稍后在图片文件夹检查文件。',
    CAPTURE_FAILED: '开始录屏失败：无法获取屏幕画面或系统声音，请检查系统权限和音频设备。',
    RECORDER_FAILED: '录屏失败：采集过程中断，请重新开始。',
    EMPTY_RECORDING: '录屏保存失败：没有收到有效的视频数据。',
    RECORDING_WRITE: '录屏保存失败：无法写入视频文件，请检查磁盘空间和目录权限。',
  }
  return {
    ok: false,
    code,
    error: (error && error.publicMessage) || messages[code] || '录屏操作失败，请稍后重试。',
  }
}

class ScreenRecorder {
  constructor({ app, diag = () => {}, picturesRoot, picturesDir, captureSource } = {}) {
    this.app = app
    this.diag = diag
    this.picturesRoot = picturesRoot
    this.picturesDir = picturesDir
    this.captureSource = captureSource
    this.current = null
    this.lastResult = null
    this.sequence = 0
    this.ipcRegistered = false
  }

  registerIpc(ipcMain) {
    if (this.ipcRegistered) return
    this.ipcRegistered = true

    ipcMain.on('recorder:started', (event, payload) => {
      const rec = this._senderRecord(event)
      if (!rec || rec.phase !== 'starting') return
      if (payload && payload.ok === false) {
        rec.started.resolve({ ok: false, error: String(payload.error || '') })
      } else {
        rec.audio = !!(payload && payload.audio)
        rec.started.resolve({ ok: true, audio: rec.audio })
      }
    })

    ipcMain.on('recorder:error', (event, payload) => {
      const rec = this._senderRecord(event)
      if (!rec) return
      this.diag('[screen-recorder] renderer error: ' + JSON.stringify({
        code: payload && payload.code,
        name: payload && payload.name,
        message: payload && payload.message,
      }))
      if (payload && payload.code === 'AUDIO_FALLBACK') {
        this.diag('[screen-recorder] system audio unavailable, fallback to video only')
      } else if (rec.phase === 'starting') {
        rec.started.resolve({ ok: false, code: 'CAPTURE_FAILED' })
      } else {
        rec.rendererError = 'RECORDER_FAILED'
      }
    })

    ipcMain.handle('recorder:chunk', async (event, chunk) => {
      const rec = this._senderRecord(event)
      if (!rec || !rec.handle) return { ok: false }
      try {
        let buffer
        if (Buffer.isBuffer(chunk)) buffer = chunk
        else if (chunk instanceof ArrayBuffer) buffer = Buffer.from(chunk)
        else if (ArrayBuffer.isView(chunk)) buffer = Buffer.from(chunk.buffer, chunk.byteOffset, chunk.byteLength)
        else if (Array.isArray(chunk) && chunk.every((n) => Number.isInteger(n) && n >= 0 && n <= 255)) buffer = Buffer.from(chunk)
        else return { ok: false }
        if (!buffer.length || buffer.length > MAX_CHUNK_BYTES) return { ok: false }
        if (!rec.header && buffer.length >= 4) rec.header = buffer.subarray(0, 4)
        await rec.handle.write(buffer, 0, buffer.length, null)
        rec.bytes += buffer.length
        return { ok: true }
      } catch (error) {
        rec.writeError = error
        this.diag('[screen-recorder] chunk write failed: ' + (error && error.message || error))
        return { ok: false }
      }
    })

    ipcMain.on('recorder:finished', (event, payload) => {
      const rec = this._senderRecord(event)
      if (!rec) return
      rec.mimeType = String(payload && payload.mimeType || 'video/webm').slice(0, 100)
      rec.finished.resolve({ ok: true })
      // 用户直接在系统采集条里结束时，主进程没有正在等待的 stop()；
      // 这里也要关闭文件句柄，不能泄漏到下一次录制。
      if (rec.phase === 'recording') {
        this._finalize(rec).then((result) => {
          if (this.current === rec) this.current = null
          this.lastResult = result
        }).catch(() => {})
      }
    })
  }

  _senderRecord(event) {
    const rec = this.current
    if (!rec || !rec.win || rec.win.isDestroyed()) return null
    return event && event.sender === rec.win.webContents ? rec : null
  }

  async _chooseSource(rec) {
    // 用户在选屏器里选过的来源优先：{id,name}（屏幕或某个窗口）
    const chosen = rec && rec.source
    if (chosen && chosen.id) return chosen
    if (typeof this.captureSource === 'function') return await this.captureSource()
    const { desktopCapturer, screen } = require('electron')
    const sources = await desktopCapturer.getSources({
      types: ['screen'],
      thumbnailSize: { width: 1, height: 1 },
      fetchWindowIcons: false,
    })
    if (!sources.length) throw Object.assign(new Error('No screen source'), { code: 'CAPTURE_FAILED' })
    let primaryId = ''
    try { primaryId = String(screen.getPrimaryDisplay().id) } catch {}
    return sources.find((s) => String(s.display_id || '') === primaryId) || sources[0]
  }

  _configureSession(session, rec) {
    session.setPermissionRequestHandler((_wc, permission, callback) => {
      callback(permission === 'media' || permission === 'display-capture')
    })
    session.setPermissionCheckHandler((_wc, permission) =>
      permission === 'media' || permission === 'display-capture')
    session.setDisplayMediaRequestHandler((request, callback) => {
      if (this.current !== rec || !request.videoRequested || rec.phase === 'stopping') {
        callback(null)
        return
      }
      this._chooseSource(rec).then((source) => {
        callback({
          video: { id: String(source.id), name: String(source.name || '主屏幕') },
          // 不请求麦克风；只录制系统播放声音。音频不可用时由采集页降级为无声。
          audio: request.audioRequested ? 'loopback' : undefined,
        })
      }).catch((error) => {
        this.diag('[screen-recorder] choose source failed: ' + (error && error.message || error))
        callback(null)
      })
    })
  }

  async _prepareFile(rec) {
    // 录屏 → Videos\录屏\（独立于截图的 Pictures\屏幕截图\）
    let directory = this.picturesDir
      ? path.resolve(this.picturesDir)
      : null
    if (!directory) {
      try {
        const videos = app.getPath('videos')
        directory = path.join(videos, RECORD_DIR_NAME)
      } catch {
        const os = require('node:os')
        directory = path.join(os.homedir(), 'Videos', RECORD_DIR_NAME)
      }
    }
    await fsp.mkdir(directory, { recursive: true })
    for (let attempt = 0; attempt < 20; attempt++) {
      this.sequence += 1
      const filePath = path.join(
        directory,
        `shengxing-record-${Date.now()}-${process.pid}-${this.sequence}.webm`,
      )
      try {
        rec.handle = await fsp.open(filePath, 'wx')
        rec.filePath = filePath
        return
      } catch (error) {
        if (error && error.code === 'EEXIST') continue
        error.code = 'RECORDING_WRITE'
        throw error
      }
    }
    const error = new Error('Cannot allocate recording file')
    error.code = 'RECORDING_WRITE'
    throw error
  }

  async _createWindow(rec) {
    const { BrowserWindow, session } = require('electron')
    const recorderSession = session.fromPartition('persist:shengxing-screen-recorder')
    rec.session = recorderSession
    this._configureSession(recorderSession, rec)

    const win = new BrowserWindow({
      show: false,
      width: 320,
      height: 240,
      frame: false,
      skipTaskbar: true,
      focusable: false,
      webPreferences: {
        preload: path.join(__dirname, 'screenRecorderPreload.cjs'),
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
        backgroundThrottling: false,
        session: recorderSession,
        autoplayPolicy: 'no-user-gesture-required',
      },
    })
    rec.win = win
    win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
    win.webContents.on('will-navigate', (event) => event.preventDefault())
    win.on('closed', () => {
      if (rec.win === win) rec.win = null
      if (rec.phase === 'starting') rec.started.resolve({ ok: false, code: 'CAPTURE_FAILED' })
    })
    await win.loadFile(path.join(__dirname, 'screenRecorder.html'))
    if (this.current !== rec || !rec.win || win.isDestroyed()) {
      throw Object.assign(new Error('Recorder closed'), { code: 'CAPTURE_FAILED' })
    }
    win.webContents.send('recorder:start', {})
  }

  async start(options = {}) {
    if (this.current) {
      return publicFailure(this.current.phase === 'stopping' ? 'STOPPING' : 'ALREADY_RECORDING')
    }
    this.lastResult = null
    const wanted = options && options.source && options.source.id
      ? { id: String(options.source.id), name: String(options.source.name || '所选窗口') }
      : null
    const rec = {
      phase: 'starting',
      started: deferred(),
      finished: deferred(),
      source: wanted,
      handle: null,
      filePath: '',
      bytes: 0,
      header: null,
      audio: false,
      writeError: null,
      rendererError: '',
      finalizePromise: null,
    }
    this.current = rec

    try {
      await this._prepareFile(rec)
      await this._createWindow(rec)
      const started = await withTimeout(rec.started.promise, START_TIMEOUT_MS, 'START_TIMEOUT')
      if (!started.ok) throw Object.assign(new Error('Capture failed'), { code: started.code || 'CAPTURE_FAILED' })
      if (rec.writeError) throw rec.writeError
      rec.phase = 'recording'
      return {
        ok: true,
        action: 'start_screen_record',
        audio: !!started.audio,
        message: started.audio
          ? '已开始录屏，将录制屏幕和系统声音；说“停止录屏”即可结束并保存。'
          : '已开始录屏，当前只录制屏幕画面；说“停止录屏”即可结束并保存。',
      }
    } catch (error) {
      const code = error && error.code
      await this._discard(rec)
      if (this.current === rec) this.current = null
      this.diag('[screen-recorder] start failed: ' + code)
      return publicFailure(code || 'CAPTURE_FAILED')
    }
  }

  async stop() {
    if (!this.current) {
      if (this.lastResult) {
        const result = this.lastResult
        this.lastResult = null
        return result
      }
      return publicFailure('NOT_RECORDING')
    }
    const rec = this.current
    if (rec.phase === 'stopping') return publicFailure('STOPPING')

    try {
      if (rec.phase === 'starting') {
        const started = await withTimeout(rec.started.promise, START_TIMEOUT_MS, 'START_TIMEOUT')
        if (!started.ok) throw Object.assign(new Error('Capture failed'), { code: 'CAPTURE_FAILED' })
      }
      if (rec.writeError) throw rec.writeError
      rec.phase = 'stopping'
      if (rec.win && !rec.win.isDestroyed()) {
        rec.win.webContents.send('recorder:stop')
      } else {
        throw Object.assign(new Error('Recorder window missing'), { code: 'RECORDER_FAILED' })
      }
      const finished = await withTimeout(rec.finished.promise, STOP_TIMEOUT_MS, 'STOP_TIMEOUT')
      if (!finished.ok) throw Object.assign(new Error('Recorder did not finish'), { code: 'RECORDER_FAILED' })
      if (rec.rendererError) throw Object.assign(new Error(rec.rendererError), { code: rec.rendererError })
      if (rec.writeError) throw rec.writeError
      const result = await this._finalize(rec)
      if (this.current === rec) this.current = null
      return result
    } catch (error) {
      const code = error && error.code
      await this._discard(rec)
      if (this.current === rec) this.current = null
      return publicFailure(code || 'RECORDER_FAILED')
    }
  }

  _finalize(rec) {
    if (rec.finalizePromise) return rec.finalizePromise
    rec.finalizePromise = (async () => {
      if (rec.handle) {
        try { await rec.handle.sync() } catch {}
        try { await rec.handle.close() } catch {}
        rec.handle = null
      }
      if (rec.win && !rec.win.isDestroyed()) rec.win.destroy()
      rec.win = null
      if (!rec.bytes || !rec.header || !rec.header.equals(EBML_HEADER)) {
        if (rec.filePath) { try { await fsp.unlink(rec.filePath) } catch {} }
        const error = Object.assign(new Error('Empty or invalid WebM'), { code: 'EMPTY_RECORDING' })
        throw error
      }
      return {
        ok: true,
        action: 'stop_screen_record',
        path: rec.filePath,
        bytes: rec.bytes,
        mimeType: rec.mimeType || 'video/webm',
        message: '录屏已停止，视频已保存到图片文件夹的「声行」目录。',
      }
    })()
    return rec.finalizePromise
  }

  async _discard(rec) {
    if (rec.handle) {
      try { await rec.handle.close() } catch {}
      rec.handle = null
    }
    if (rec.win && !rec.win.isDestroyed()) rec.win.destroy()
    rec.win = null
    rec.finished.resolve({ ok: false })
    if (!rec.bytes && rec.filePath) {
      try { await fsp.unlink(rec.filePath) } catch {}
    }
  }
}

module.exports = { ScreenRecorder, RECORD_DIR_NAME }
