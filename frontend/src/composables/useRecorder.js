import { useCalendarStore } from '@/stores/calendar'
import { recognizeVoice, recognizeAsr } from '@/api'
import { ElMessage } from 'element-plus'
import { getUserMediaWithPreferredMic } from '@/utils/micDevice'

// ─── WAV 编码（浏览器端，无需 ffmpeg） ──────────────────────────

/** AudioBuffer → WAV Blob（16-bit PCM, 单声道） */
function encodeWAV(audioBuffer) {
  const numChannels = audioBuffer.numberOfChannels
  const sampleRate = audioBuffer.sampleRate
  const length = audioBuffer.length * numChannels * 2
  const buffer = new ArrayBuffer(44 + length)
  const view = new DataView(buffer)
  const wstr = (off, s) => { for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i)) }
  wstr(0, 'RIFF'); view.setUint32(4, 36 + length, true)
  wstr(8, 'WAVE'); wstr(12, 'fmt ')
  view.setUint32(16, 16, true); view.setUint16(20, 1, true)
  view.setUint16(22, numChannels, true); view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * numChannels * 2, true)
  view.setUint16(32, numChannels * 2, true); view.setUint16(34, 16, true)
  wstr(36, 'data'); view.setUint32(40, length, true)
  const channels = Array.from({ length: numChannels }, (_, c) => audioBuffer.getChannelData(c))
  let offset = 44
  for (let i = 0; i < audioBuffer.length; i++) {
    for (let c = 0; c < numChannels; c++) {
      const s = Math.max(-1, Math.min(1, channels[c][i]))
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true); offset += 2
    }
  }
  return new Blob([buffer], { type: 'audio/wav' })
}

/** webm Blob → WAV Blob */
async function convertToWav(webmBlob) {
  const arrayBuf = await webmBlob.arrayBuffer()
  const audioCtx = new AudioContext({ sampleRate: 16000 })
  const audioBuf = await audioCtx.decodeAudioData(arrayBuf)
  const wavBlob = encodeWAV(audioBuf); audioCtx.close()
  return wavBlob
}

// ─── WS URL：跟 Electron 后端走同主机 ──────────────────────────

function _wsUrl(port = 8000) {
  const loc = window.location
  const host = loc.hostname || '127.0.0.1'
  return `ws://${host}:${port}/api/voice/ws-stream`
}

// ─── 录音逻辑 ──────────────────────────────────────────────────

export function useRecorder(options = {}) {
  const store = useCalendarStore()
  const _onResult = typeof options.onResult === 'function' ? options.onResult : null
  const _onPartial = typeof options.onPartial === 'function' ? options.onPartial : null
  const _recognize = typeof options.recognize === 'function' ? options.recognize : recognizeVoice
  const _recognizeEarly = typeof options.recognizeEarly === 'function' ? options.recognizeEarly : null
  const _isEarlyStopText = typeof options.isEarlyStopText === 'function' ? options.isEarlyStopText : null
  const _isFinishPhrase = typeof options.isFinishPhrase === 'function' ? options.isFinishPhrase : null
  const _onFinishPhrase = typeof options.onFinishPhrase === 'function' ? options.onFinishPhrase : null

  let mediaRecorder = null
  let chunks = []
  let recordingStream = null
  let maxDurationTimer = null
  let _resolveCompletion = null
  let _completion = null
  let _monitorCtx = null
  let _monitorRAF = null
  let _maxVolume = 0
  let _vadState = 'waiting'
  let _silenceStart = null
  let _manualStop = false
  let _generation = 0
  let _starting = null
  let _stopping = false
  let _pcmProcessor = null
  let _pcmSilentGain = null
  let _pcmRing = []
  let _partialTimer = null
  let _partialInFlight = false

  // ── WebSocket 流式相关 ──────────────────────────────────
  let _ws = null
  let _wsReady = false        // 已收到 ready 帧
  let _wsPartialText = ''    // 累积 partial（覆盖式，后端流式是 replace 模式）
  let _wsFallback = false     // WS 连不上/后端层 1 不可用时为 true，退回批处理
  let _wsSamplesSent = 0     // 已发给后端的采样点（用于 flush 时计算 duration_ms）
  let _onWsFinal = null      // onstop 等待 WS final 帧时的回调
  const WS_SAMPLE_RATE = 16000

  const MAX_DURATION = 15_000
  const SPEECH_THRESHOLD = 18
  const SILENCE_DURATION = 1500
  const VAD_WINDOW = 24
  const NOISE_LEARN = 0.985
  const SILENCE_MARGIN = 1.9
  const SILENCE_RMS_FLOOR = 4
  const SILENCE_RMS_CEIL = 18

  // ─── WebSocket 连接 ──────────────────────────────────────

  function _openWS() {
    _wsFallback = false
    _wsPartialText = ''
    _wsSamplesSent = 0
    if (_ws) { try { _ws.close() } catch {} ; _ws = null }
    try {
      _ws = new WebSocket(_wsUrl())
      _ws.binaryType = 'arraybuffer'
      _wsReady = false

      const genAtOpen = _generation

      _ws.onopen = () => {
        if (!_ws || genAtOpen !== _generation) return
        _ws.send(JSON.stringify({ type: 'init' }))
      }

      _ws.onmessage = (evt) => {
        if (genAtOpen !== _generation) return
        if (typeof evt.data !== 'string') return
        try {
          const msg = JSON.parse(evt.data)
          switch (msg.type) {
            case 'ready':
              _wsReady = true
              break
            case 'partial': {
              const text = msg.text || ''
              if (text !== _wsPartialText) {
                _wsPartialText = text
                _onPartial?.({ text, is_final: false, backend: msg.backend })
              }
              break
            }
            case 'final': {
              const text = msg.text || ''
              const result = {
                text,
                confidence: 0.85,
                duration_ms: msg.duration_ms,
                streaming: true,
              }
              if (_onWsFinal) { const cb = _onWsFinal; _onWsFinal = null; cb(result) }
              break
            }
            case 'error': {
              console.warn('[ws-stream] error:', msg.msg)
              // 失败必须有用户可见反馈，不能只打控制台：说明已降级、给出下一步。
              ElMessage({
                type: 'warning', duration: 6000, showClose: true,
                message: '实时语音识别暂时不可用，已改用录完后识别。如果一直没反应，请检查麦克风权限和本地服务，或先打字输入。',
              })
              _wsFallback = true
              if (_onWsFinal) { const cb = _onWsFinal; _onWsFinal = null; cb(null) }
              break
            }
          }
        } catch { /* 坏 JSON 忽略 */ }
      }

      _ws.onerror = () => { /* 等 onclose 处理 */ }
      _ws.onclose = () => {
        if (genAtOpen !== _generation) return
        if (!_wsReady) _wsFallback = true
        if (_onWsFinal) { const cb = _onWsFinal; _onWsFinal = null; cb(null) }
        _ws = null
      }
    } catch (e) {
      _wsFallback = true
      _ws = null
    }
  }

  function _closeWS(sendFinish = true) {
    if (!_ws) return
    try {
      if (sendFinish && _wsReady && _ws.readyState === WebSocket.OPEN) {
        _ws.send(JSON.stringify({ type: 'finish' }))
      }
      // 等后端 final，最多 3s
    } catch { /* ignore */ }
    // 不立即 close，让 onclose 处理状态
  }

  /** Int16 Float32 采样 → Int16 PCM 二进制块 */
  function _toInt16PCM(samples) {
    const buf = new Int16Array(samples.length)
    for (let i = 0; i < samples.length; i++) {
      const s = Math.max(-1, Math.min(1, samples[i]))
      buf[i] = s < 0 ? s * 0x8000 : s * 0x7fff
    }
    return buf.buffer
  }

  // ─── 音量监测（复用现有 VAD） ─────────────────────────────

  function _startVolumeMonitor(stream) {
    _maxVolume = 0
    try {
      const AC = window.AudioContext || window.webkitAudioContext
      if (!AC) return
      _monitorCtx = new AC()
      const src = _monitorCtx.createMediaStreamSource(stream)
      const analyser = _monitorCtx.createAnalyser()
      analyser.fftSize = 512
      src.connect(analyser)
      const buf = new Uint8Array(analyser.fftSize)
      let _rmsWindow = []; let _noiseRms = 0
      const tick = () => {
        analyser.getByteTimeDomainData(buf)
        let peak = 0; let sumSq = 0
        for (let i = 0; i < buf.length; i++) {
          const v = buf[i] - 128; const a = v < 0 ? -v : v
          if (a > peak) peak = a; sumSq += v * v
        }
        const rms = Math.sqrt(sumSq / buf.length)
        if (peak > _maxVolume) _maxVolume = peak
        if (_noiseRms === 0) _noiseRms = rms
        else _noiseRms = _noiseRms * NOISE_LEARN + rms * (1 - NOISE_LEARN)
        const silenceThresh = Math.min(Math.max(_noiseRms * SILENCE_MARGIN, SILENCE_RMS_FLOOR), SILENCE_RMS_CEIL)
        _rmsWindow.push(rms); if (_rmsWindow.length > VAD_WINDOW) _rmsWindow.shift()
        let winSum = 0
        for (let i = 0; i < _rmsWindow.length; i++) winSum += _rmsWindow[i]
        const avgRms = winSum / _rmsWindow.length
        if (_vadState !== 'stopped') {
          if (_vadState === 'waiting' && peak >= SPEECH_THRESHOLD) { _vadState = 'speaking'; _silenceStart = null }
          else if (_vadState === 'speaking') {
            if (avgRms < silenceThresh) {
              const now = performance.now()
              if (_silenceStart == null) _silenceStart = now
              else if (now - _silenceStart >= SILENCE_DURATION) { _vadState = 'stopped'; _autoStop(); return }
            } else _silenceStart = null
          }
        }
        _monitorRAF = requestAnimationFrame(tick)
      }
      tick()
    } catch { }
  }
  function _stopVolumeMonitor() {
    if (_monitorRAF) { cancelAnimationFrame(_monitorRAF); _monitorRAF = null }
    if (_partialTimer) { clearInterval(_partialTimer); _partialTimer = null }
    try { _pcmProcessor?.disconnect() } catch {}
    try { _pcmSilentGain?.disconnect() } catch {}
    _pcmProcessor = null; _pcmSilentGain = null; _pcmRing = []
    if (_monitorCtx) { try { _monitorCtx.close() } catch {}; _monitorCtx = null }
  }

  // ─── ScriptProcessor：重采样 + 同时喂 WS PCM + 本地 finish phrase ──

  function _startAudioProcessing(stream, generation) {
    if (!_monitorCtx) return
    try {
      const source = _monitorCtx.createMediaStreamSource(stream)
      // 2048 帧 @ ~48kHz → 约 43ms 一块，够密
      const processor = _monitorCtx.createScriptProcessor(2048, 1, 1)
      const silent = _monitorCtx.createGain()
      silent.gain.value = 0
      const inputRate = _monitorCtx.sampleRate || 48000
      const targetRate = WS_SAMPLE_RATE
      _pcmProcessor = processor; _pcmSilentGain = silent; _pcmRing = []

      processor.onaudioprocess = (event) => {
        if (generation !== _generation || _stopping) return
        const input = event.inputBuffer.getChannelData(0)
        // 重采样
        const ratio = inputRate / targetRate
        const length = Math.floor(input.length / ratio)
        const int16 = new Int16Array(length)
        for (let i = 0; i < length; i++) {
          const s = Math.max(-1, Math.min(1, input[Math.floor(i * ratio)] || 0))
          int16[i] = s < 0 ? s * 32768 : s * 32767
        }
        // 本地 finish phrase 检测 ring（保留旧逻辑）
        const pcmRing = Array.from(int16)
        const max = targetRate * 6
        _pcmRing.push(...pcmRing)
        if (_pcmRing.length > max) _pcmRing.splice(0, _pcmRing.length - max)
        // ── 实时发 WebSocket（二进制 PCM）──
        if (_wsReady && !_wsFallback && _ws?.readyState === WebSocket.OPEN) {
          _ws.send(int16.buffer)
          _wsSamplesSent += length
        }
      }

      source.connect(processor); processor.connect(silent); silent.connect(_monitorCtx.destination)
    } catch { /* ScriptProcessor 不支持时保留旧 VAD 逻辑 */ }
  }

  function _buildWavFromRing(samples) {
    const targetRate = WS_SAMPLE_RATE
    const buffer = new ArrayBuffer(44 + samples.length * 2)
    const view = new DataView(buffer)
    const w = (o, t) => { for (let i = 0; i < t.length; i++) view.setUint8(o + i, t.charCodeAt(i)) }
    w(0, 'RIFF'); view.setUint32(4, 36 + samples.length * 2, true); w(8, 'WAVE'); w(12, 'fmt ')
    view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true)
    view.setUint32(24, targetRate, true); view.setUint32(28, targetRate * 2, true)
    view.setUint16(32, 2, true); view.setUint16(34, 16, true); w(36, 'data')
    view.setUint32(40, samples.length * 2, true)
    samples.forEach((s, i) => view.setInt16(44 + i * 2, s, true))
    return new Blob([buffer], { type: 'audio/wav' })
  }

  // ─── 定时 finish phrase 检测（旧逻辑，保留作 fallback）────────

  function _startFinishPhrasePolling(generation) {
    if (!_recognizeEarly || !_isFinishPhrase) return
    const poll = async () => {
      if (_partialInFlight || _stopping || generation !== _generation) return
      if (store.voiceState !== 'recording' || _pcmRing.length < WS_SAMPLE_RATE) return
      // WS 流式启用时 finish phrase 已由后端覆盖，前端不再轮询
      if (_wsReady && !_wsFallback) return
      _partialInFlight = true
      try {
        const samples = _pcmRing.slice(-WS_SAMPLE_RATE * 4)
        const response = await _recognizeEarly(_buildWavFromRing(samples))
        const text = response?.data?.text || ''
        if (generation !== _generation || _stopping || store.voiceState !== 'recording') return
        if (_isFinishPhrase(text)) { _onFinishPhrase?.(text); _autoStop() }
      } catch { } finally { _partialInFlight = false }
    }
    _partialTimer = setInterval(poll, 1000)
  }

  function _autoStop() {
    if (!mediaRecorder || store.voiceState !== 'recording') return
    clearTimeout(maxDurationTimer)
    _manualStop = false
    _stopping = true
    try { mediaRecorder.stop() } catch { }
  }

  // ─── startRecording ──────────────────────────────────────

  async function startRecording() {
    if (_starting || _stopping || _completion) return null
    if (store.voiceState === 'processing' || store.voiceState === 'speaking') store.setVoiceState('idle')
    if (store.voiceState !== 'idle') return null

    const generation = ++_generation
    store.setVoiceState('recording')

    // 尝试连接 WebSocket（不阻塞：连不上就走 fallback）
    _openWS()

    const start = (async () => {
      let stream
      try {
        stream = await getUserMediaWithPreferredMic({
          audio: { channelCount: 1, sampleRate: 16000, echoCancellation: true, noiseSuppression: true },
        })
      } catch (err) {
        if (generation === _generation) {
          const message = err?.name === 'NotAllowedError'
            ? '麦克风权限未开启：请在 Windows 设置 → 隐私和安全性 → 麦克风里允许桌面应用访问，再点一次麦克风；也可以先打字输入。'
            : err?.name === 'NotFoundError'
              ? '没有找到麦克风：请插好耳机或麦克风，确认 Windows 声音设置里能看到它，再点一次；也可以先打字输入。'
              : '麦克风暂时用不了：可能被其他程序占用，请关掉占用麦克风的程序后重试；也可以先打字输入。'
          ElMessage({ type: 'warning', duration: 7000, showClose: true, message })
          store.setVoiceState('idle')
        }
        return null
      }
      if (generation !== _generation) { stream.getTracks().forEach(t => t.stop()); return null }

      recordingStream = stream
      chunks = []
      _stopping = false
      _completion = new Promise((resolve) => { _resolveCompletion = resolve })
      _vadState = 'waiting'; _silenceStart = null; _manualStop = false
      _startVolumeMonitor(stream)
      _startAudioProcessing(stream, generation)
      _startFinishPhrasePolling(generation)

      let recorder
      try { recorder = new MediaRecorder(stream, { mimeType: _mime() }) }
      catch { ElMessage({ type: 'error', duration: 6000, showClose: true, message: '录音没能启动：请检查麦克风是否被占用或权限是否开启，再试一次；也可以先打字输入。' }); _cleanupOnFail(); return null }
      mediaRecorder = recorder
      recorder.ondataavailable = (e) => { if (generation === _generation && e.data.size > 0) chunks.push(e.data) }
      recorder.onerror = () => { }

      recorder.onstop = () => {
        if (generation !== _generation) return
        clearTimeout(maxDurationTimer)
        releaseStream()
        _stopVolumeMonitor()

        const rawBlob = new Blob(chunks, { type: recorder.mimeType })
        const manual = _manualStop
        const complete = _resolveCompletion
        const finish = (result) => {
          // cancel 后可能已经开始新一轮；旧 onstop/ASR 只能结算自己的 Promise，
          // 不能把新一轮的 _completion 清掉或解除其 stopping 状态。
          if (generation === _generation) {
            _completion = null
            _resolveCompletion = null
            _stopping = false
          }
          complete?.(result)
          return result
        }
        ;(async () => {
          // 过滤过短录音
          if (rawBlob.size < 1000) {
            if (generation === _generation) {
              store.setVoiceState('idle')
              if (!manual) _onResult?.(null)
            }
            return finish(null)
          }
          // 静音检测：全程音量过低，多半是麦克风没采到声（被占用/系统静音/权限）
          if (_maxVolume < 8) {
            if (generation === _generation) {
              ElMessage.warning('没检测到声音，请检查麦克风是否被占用或系统静音')
              store.setVoiceState('idle')
              if (!manual) _onResult?.(null)
            }
            return finish(null)
          }

          // ── WebSocket 流式路径（仅当连接就绪且未降级）──
          const usedWS = _wsReady && !_wsFallback && _ws && _ws.readyState === WebSocket.OPEN
          if (usedWS) {
            const wsResult = await new Promise((resolve) => {
              const timer = setTimeout(() => { _onWsFinal = null; resolve(null) }, 2500)
              _onWsFinal = (result) => { clearTimeout(timer); resolve(result) }
              _closeWS(true)
            })
            try { _ws?.close() } catch { }
            _ws = null
            if (generation !== _generation) return null
            if (wsResult) {
              store.setVoiceState('processing')
              if (!manual && _onResult) _onResult(wsResult)
              return finish(wsResult)
            }
            // 超时 / WS 报错 —— 走批处理兜底
          }

          if (generation === _generation) store.setVoiceState('processing')
          try {
            // webm → WAV 转换（免 ffmpeg）
            const wavBlob = await convertToWav(rawBlob)
            if (_recognizeEarly && _isEarlyStopText && _isEarlyStopText()) {
              try {
                const early = await _recognizeEarly(wavBlob)
                const earlyText = early?.data?.text || ''
                if (generation === _generation && _isEarlyStopText(earlyText)) {
                  const result = { text: earlyText, confidence: 0.8, early_stop: true }
                  if (!manual && _onResult) _onResult(result)
                  return finish(result)
                }
              } catch { /* 快速通道失败时继续完整识别，不能让录音状态悬空 */ }
              if (generation !== _generation) return null
            }
            const res = await _recognize(wavBlob)
            const result = res.data
            if (generation !== _generation) return null
            // 自动停句只回调一次；按钮/手动停止由 stopRecording 的 Promise 消费。
            if (!manual && _onResult) _onResult(result)
            return finish(result)
          } catch (err) {
            if (generation === _generation) {
              console.error('语音识别失败', err)
              ElMessage.error('语音识别出错，请重试')
              store.setVoiceState('idle')
              if (!manual) _onResult?.(null)
            }
            return finish(null)
          }
        })()
      }

      try { recorder.start() }
      catch { ElMessage({ type: 'error', duration: 6000, showClose: true, message: '录音没能启动：请检查麦克风是否被占用或权限是否开启，再试一次；也可以先打字输入。' }); _cleanupOnFail(); return null }

      maxDurationTimer = setTimeout(() => {
        if (generation === _generation && store.voiceState === 'recording') {
          ElMessage.info('录音已达最长时间（15秒），正在识别')
          _manualStop = false; _vadState = 'stopped'
          try { recorder.stop() } catch { }
        }
      }, MAX_DURATION)
      return recorder
    })()

    _starting = start
    try { return await start } finally { if (_starting === start) _starting = null }
  }

  function _cleanupOnFail() {
    _stopVolumeMonitor(); releaseStream()
    _resolveCompletion?.(null); _completion = null; _resolveCompletion = null; _stopping = false
    if (mediaRecorder) { const r = mediaRecorder; mediaRecorder = null; try { if (r.state === 'recording') r.stop() } catch {} }
    store.setVoiceState('idle')
  }

  async function stopRecording() {
    if (_starting) { cancelRecording(); await _starting.catch(() => null); return null }
    if (_completion) { _manualStop = true }
    if (!mediaRecorder || store.voiceState !== 'recording') return _completion || null
    clearTimeout(maxDurationTimer); _manualStop = true; _vadState = 'stopped'; _stopping = true
    try { if (mediaRecorder.state === 'recording') mediaRecorder.stop() }
    catch { store.setVoiceState('idle'); _resolveCompletion?.(null); _completion = null; _resolveCompletion = null; _stopping = false }
    return _completion
  }

  function cancelRecording() {
    _generation += 1
    clearTimeout(maxDurationTimer); maxDurationTimer = null
    const complete = _resolveCompletion
    _completion = null; _resolveCompletion = null; _stopping = false
    _onWsFinal = null
    complete?.(null)
    _vadState = 'stopped'; _silenceStart = null
    _stopVolumeMonitor()
    _closeWS(false)
    if (_ws) { try { _ws.close() } catch {}; _ws = null }
    if (mediaRecorder) {
      const recorder = mediaRecorder; mediaRecorder = null
      recorder.onstop = null; recorder.ondataavailable = null; recorder.onerror = null
      if (recorder.state === 'recording') try { recorder.stop() } catch {}
    }
    releaseStream(); chunks = []; store.setVoiceState('idle')
  }

  function releaseStream() {
    if (recordingStream) { recordingStream.getTracks().forEach(t => t.stop()); recordingStream = null }
  }

  function _mime() {
    const types = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4']
    for (const t of types) if (MediaRecorder.isTypeSupported(t)) return t
    return ''
  }

  function finishRecording() { store.setVoiceState('idle') }

  return { startRecording, stopRecording, cancelRecording, finishRecording }
}
