import { useCalendarStore } from '@/stores/calendar'
import { recognizeVoice, recognizeAsr } from '@/api'
import { ElMessage } from 'element-plus'
import { getUserMediaWithPreferredMic } from '@/utils/micDevice'

// ─── WAV 编码（浏览器端，无需 ffmpeg） ──────────────────────────

/**
 * AudioBuffer → WAV Blob（16-bit PCM, 单声道）
 * 免 ffmpeg 依赖，后端 pydub/Whisper 均可直接解码 WAV。
 */
function encodeWAV(audioBuffer) {
  const numChannels = audioBuffer.numberOfChannels
  const sampleRate = audioBuffer.sampleRate
  const length = audioBuffer.length * numChannels * 2
  const buffer = new ArrayBuffer(44 + length)
  const view = new DataView(buffer)

  function wstr(off, s) {
    for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i))
  }

  // RIFF header
  wstr(0, 'RIFF')
  view.setUint32(4, 36 + length, true)
  wstr(8, 'WAVE')

  // fmt chunk (PCM)
  wstr(12, 'fmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true)
  view.setUint16(22, numChannels, true)
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * numChannels * 2, true)
  view.setUint16(32, numChannels * 2, true)
  view.setUint16(34, 16, true)

  // data chunk
  wstr(36, 'data')
  view.setUint32(40, length, true)

  const channels = Array.from({ length: numChannels }, (_, c) =>
    audioBuffer.getChannelData(c)
  )
  let offset = 44
  for (let i = 0; i < audioBuffer.length; i++) {
    for (let c = 0; c < numChannels; c++) {
      const s = Math.max(-1, Math.min(1, channels[c][i]))
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true)
      offset += 2
    }
  }
  return new Blob([buffer], { type: 'audio/wav' })
}

/** webm Blob → WAV Blob */
async function convertToWav(webmBlob) {
  const arrayBuf = await webmBlob.arrayBuffer()
  const audioCtx = new AudioContext({ sampleRate: 16000 })
  const audioBuf = await audioCtx.decodeAudioData(arrayBuf)
  const wavBlob = encodeWAV(audioBuf)
  audioCtx.close()
  return wavBlob
}

// ─── 录音逻辑 ──────────────────────────────────────────────────

export function useRecorder(options = {}) {
  const store = useCalendarStore()

  // 外部回调：VAD 自动停止时，识别结果通过这里交给调用方（手动停止仍走 stopRecording 的 Promise）
  const _onResult = typeof options.onResult === 'function' ? options.onResult : null
  // 主聊天只需要文本；日程页仍使用 recognizeVoice 的结构化 NLP 结果。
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
  let _completion = null      // 本轮从 onstop 到识别结束的唯一 Promise
  // 音量监测：判断是否录到静音（麦克风没采到声 / 被占用）
  let _monitorCtx = null
  let _monitorRAF = null
  let _maxVolume = 0
  // VAD（语音活动检测）：说完停顿后自动停止并发送，盲人无需找停止按钮
  let _vadState = 'waiting'   // waiting → speaking → stopped
  let _silenceStart = null    // 进入静音的时间戳
  let _manualStop = false     // true=手动停止走 Promise；false=VAD 自动停止走 onResult
  let _generation = 0         // 使被取消/被新一轮录音取代的旧异步回调失效
  let _starting = null        // getUserMedia 进行中的启动 Promise，防止重复点击抢麦
  let _stopping = false       // 已请求停止；onstop 可能尚未触发，重复点击仍返回 _completion
  let _pcmProcessor = null
  let _pcmSilentGain = null
  let _pcmRing = []
  let _partialTimer = null
  let _partialInFlight = false
  const MAX_DURATION = 15_000 // 15 秒，与 Day1 voice_validator 60s 上限留余量
  const SPEECH_THRESHOLD = 18 // 判定开口说话的音量峰值（开口检测要灵敏，用瞬时峰值）
  const SILENCE_DURATION = 1500 // 静音持续多久自动停止（毫秒）
  // VAD 静音判定改用「RMS 滑动窗口平均 + 自适应噪声基线」：
  // 原来用瞬时峰值，嘈杂环境下一帧杂音就会重置静音计时，导致说完迟迟不停止。
  const VAD_WINDOW = 24        // RMS 滑动窗口帧数（@60fps 约 400ms），平滑突发杂音
  const NOISE_LEARN = 0.985    // 噪声基线低通系数（越大跟踪越慢），嘈杂环境阈值自动抬高
  const SILENCE_MARGIN = 1.9   // 静音阈值 = 噪声基线 × 该系数
  const SILENCE_RMS_FLOOR = 4  // 静音阈值下限（极安静环境保底）
  const SILENCE_RMS_CEIL = 18  // 静音阈值上限（避免说话声把基线拉高后误判句中停顿）

  // 用 AnalyserNode 实时采音量峰值；不录音也能跑，失败不影响主流程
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
      let _rmsWindow = []   // 最近 VAD_WINDOW 帧的 RMS，用于滑动窗口平均
      let _noiseRms = 0     // 自适应噪声基线（缓慢跟踪环境底噪）
      const tick = () => {
        analyser.getByteTimeDomainData(buf)
        let peak = 0
        let sumSq = 0
        for (let i = 0; i < buf.length; i++) {
          const v = buf[i] - 128        // 有符号振幅 -128..127
          const a = v < 0 ? -v : v
          if (a > peak) peak = a
          sumSq += v * v
        }
        const rms = Math.sqrt(sumSq / buf.length)   // 均方根能量 0..128
        if (peak > _maxVolume) _maxVolume = peak

        // 自适应噪声基线：低通跟踪底噪，嘈杂环境阈值自动抬高
        if (_noiseRms === 0) _noiseRms = rms
        else _noiseRms = _noiseRms * NOISE_LEARN + rms * (1 - NOISE_LEARN)
        const silenceThresh = Math.min(
          Math.max(_noiseRms * SILENCE_MARGIN, SILENCE_RMS_FLOOR),
          SILENCE_RMS_CEIL
        )

        // 滑动窗口平均 RMS：抑制单次突发杂音，避免一帧噪音就重置静音计时
        _rmsWindow.push(rms)
        if (_rmsWindow.length > VAD_WINDOW) _rmsWindow.shift()
        let winSum = 0
        for (let i = 0; i < _rmsWindow.length; i++) winSum += _rmsWindow[i]
        const avgRms = winSum / _rmsWindow.length

        // VAD：开口用瞬时峰值（灵敏）；说完用窗口平均 RMS 持续低于阈值 1.5s 判定
        if (_vadState !== 'stopped') {
          if (_vadState === 'waiting') {
            if (peak >= SPEECH_THRESHOLD) {
              _vadState = 'speaking'
              _silenceStart = null
            }
          } else if (_vadState === 'speaking') {
            if (avgRms < silenceThresh) {
              const now = performance.now()
              if (_silenceStart == null) {
                _silenceStart = now
              } else if (now - _silenceStart >= SILENCE_DURATION) {
                _vadState = 'stopped'
                _autoStop()
                return // 已触发停止，不再继续采样
              }
            } else {
              _silenceStart = null // 平均能量回升，重置静音计时
            }
          }
        }
        _monitorRAF = requestAnimationFrame(tick)
      }
      tick()
    } catch { /* 监测失败不影响录音 */ }
  }
  function _stopVolumeMonitor() {
    if (_monitorRAF) { cancelAnimationFrame(_monitorRAF); _monitorRAF = null }
    if (_partialTimer) { clearInterval(_partialTimer); _partialTimer = null }
    try { _pcmProcessor?.disconnect() } catch {}
    try { _pcmSilentGain?.disconnect() } catch {}
    _pcmProcessor = null
    _pcmSilentGain = null
    _pcmRing = []
    if (_monitorCtx) {
      try { _monitorCtx.close() } catch {}
      _monitorCtx = null
    }
  }

  function _startFinishPhraseMonitor(stream, generation) {
    if (!_recognizeEarly || !_isFinishPhrase || !_monitorCtx) return
    try {
      const source = _monitorCtx.createMediaStreamSource(stream)
      const processor = _monitorCtx.createScriptProcessor(4096, 1, 1)
      const silent = _monitorCtx.createGain()
      silent.gain.value = 0
      const inputRate = _monitorCtx.sampleRate || 48000
      const targetRate = 16000
      _pcmProcessor = processor
      _pcmSilentGain = silent
      _pcmRing = []
      processor.onaudioprocess = (event) => {
        const input = event.inputBuffer.getChannelData(0)
        const ratio = inputRate / targetRate
        const length = Math.floor(input.length / ratio)
        for (let i = 0; i < length; i++) {
          const sample = Math.max(-1, Math.min(1, input[Math.floor(i * ratio)] || 0))
          _pcmRing.push(sample < 0 ? sample * 32768 : sample * 32767)
        }
        const max = targetRate * 6
        if (_pcmRing.length > max) _pcmRing.splice(0, _pcmRing.length - max)
      }
      // 零增益 sink 只驱动音频处理，不会把麦克风播放到扬声器。
      source.connect(processor)
      processor.connect(silent)
      silent.connect(_monitorCtx.destination)

      const buildWav = (samples) => {
        const buffer = new ArrayBuffer(44 + samples.length * 2)
        const view = new DataView(buffer)
        const write = (offset, text) => {
          for (let i = 0; i < text.length; i++) view.setUint8(offset + i, text.charCodeAt(i))
        }
        write(0, 'RIFF'); view.setUint32(4, 36 + samples.length * 2, true)
        write(8, 'WAVE'); write(12, 'fmt '); view.setUint32(16, 16, true)
        view.setUint16(20, 1, true); view.setUint16(22, 1, true)
        view.setUint32(24, targetRate, true); view.setUint32(28, targetRate * 2, true)
        view.setUint16(32, 2, true); view.setUint16(34, 16, true)
        write(36, 'data'); view.setUint32(40, samples.length * 2, true)
        samples.forEach((sample, index) => view.setInt16(44 + index * 2, sample, true))
        return new Blob([buffer], { type: 'audio/wav' })
      }

      const poll = async () => {
        if (_partialInFlight || _stopping || generation !== _generation) return
        if (store.voiceState !== 'recording' || _pcmRing.length < targetRate) return
        _partialInFlight = true
        try {
          const samples = _pcmRing.slice(-targetRate * 4)
          const response = await _recognizeEarly(buildWav(samples))
          const text = response?.data?.text || ''
          if (generation !== _generation || _stopping || store.voiceState !== 'recording') return
          if (_isFinishPhrase(text)) {
            _onFinishPhrase?.(text)
            _autoStop()
          }
        } catch {
          // 本地结束短语只是加速通道；失败时仍由 VAD/15 秒上限和 Whisper 收尾。
        } finally {
          _partialInFlight = false
        }
      }
      _partialTimer = setInterval(poll, 1000)
    } catch {
      // 不支持 ScriptProcessor 时保留原有 VAD 录音，不影响正常说话。
    }
  }

  // VAD 自动停止：不设 _deferred，识别结果通过 _onResult 回调交给调用方
  function _autoStop() {
    if (!mediaRecorder || store.voiceState !== 'recording') return
    clearTimeout(maxDurationTimer)
    _manualStop = false
    _stopping = true
    try { mediaRecorder.stop() } catch { /* onstop/重复停止兜底 */ }
  }

  async function startRecording() {
    // getUserMedia 可能等待用户授权数秒。期间必须保持 starting/recording 状态，
    // 否则按钮看似可再次点击，实际上会并发打开多个麦克风。
    if (_starting || _stopping || _completion) return null
    if (store.voiceState === 'processing' || store.voiceState === 'speaking') {
      store.setVoiceState('idle')
    }
    if (store.voiceState !== 'idle') return null

    const generation = ++_generation
    store.setVoiceState('recording')
    const start = (async () => {
      let stream
      try {
        stream = await getUserMediaWithPreferredMic({
          audio: {
            channelCount: 1,
            sampleRate: 16000,
            echoCancellation: true,
            noiseSuppression: true,
          },
        })
      } catch (err) {
        if (generation === _generation) {
          if (err?.name === 'NotAllowedError') {
            ElMessage.warning('请允许麦克风权限后重试')
          } else {
            ElMessage.error('无法访问麦克风，请检查设备')
          }
          store.setVoiceState('idle')
        }
        return null
      }
      // 用户在授权等待期间关闭了聊天/取消录音：立即释放迟到的麦克风流。
      if (generation !== _generation) {
        stream.getTracks().forEach((t) => t.stop())
        return null
      }

      recordingStream = stream
      chunks = []
      _stopping = false
      _completion = new Promise((resolve) => { _resolveCompletion = resolve })
      _vadState = 'waiting'
      _silenceStart = null
      _manualStop = false
      _startVolumeMonitor(stream)
      _startFinishPhraseMonitor(stream, generation)
      let recorder
      try {
        recorder = new MediaRecorder(stream, { mimeType: getSupportedMimeType() })
      } catch (err) {
        console.error('录音器启动失败', err)
        ElMessage.error('录音器启动失败，请重试')
        releaseStream()
        _stopVolumeMonitor()
        _resolveCompletion?.(null)
        _completion = null
        _resolveCompletion = null
        _stopping = false
        mediaRecorder = null
        if (generation === _generation) store.setVoiceState('idle')
        return null
      }
      mediaRecorder = recorder

      recorder.ondataavailable = (e) => {
        if (generation === _generation && e.data.size > 0) chunks.push(e.data)
      }

      recorder.onerror = (event) => {
        console.error('录音器错误', event?.error || event)
      }

      recorder.onstop = () => {
        // cancelRecording 已递增 generation 并释放资源；旧 onstop 不得再识别或改状态。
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
          // 过滤过短录音（< 0.3 秒，与 Day1 voice_validator 一致）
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

      try {
        recorder.start()
      } catch (err) {
        console.error('录音启动失败', err)
        ElMessage.error('无法开始录音，请重试')
        releaseStream()
        _stopVolumeMonitor()
        _resolveCompletion?.(null)
        _completion = null
        _resolveCompletion = null
        _stopping = false
        mediaRecorder = null
        store.setVoiceState('idle')
        return null
      }

      // 超时自动停止并识别，不能像旧实现那样直接丢弃已录的 15 秒音频。
      maxDurationTimer = setTimeout(() => {
        if (generation === _generation && store.voiceState === 'recording') {
          ElMessage.info('录音已达最长时间（15秒），正在识别')
          _manualStop = false
          _vadState = 'stopped'
          try { recorder.stop() } catch { /* onstop/重复停止兜底 */ }
        }
      }, MAX_DURATION)
      return recorder
    })()

    _starting = start
    try {
      return await start
    } finally {
      if (_starting === start) _starting = null
    }
  }

  async function stopRecording() {
    // 授权尚未完成时点击停止：取消本次启动并释放可能迟到的流。
    if (_starting) {
      cancelRecording()
      await _starting.catch(() => null)
      return null
    }
    if (_completion) {
      // 即使 VAD 已先触发 stop，也改由本次调用方消费结果，避免重复发送。
      _manualStop = true
    }
    if (!mediaRecorder || store.voiceState !== 'recording') {
      return _completion || null
    }

    clearTimeout(maxDurationTimer)
    _manualStop = true
    _vadState = 'stopped'
    _stopping = true
    try {
      if (mediaRecorder.state === 'recording') mediaRecorder.stop()
    } catch (err) {
      console.error('停止录音失败', err)
      store.setVoiceState('idle')
      _resolveCompletion?.(null)
      _completion = null
      _resolveCompletion = null
      _stopping = false
    }
    return _completion
  }

  function cancelRecording() {
    _generation += 1
    clearTimeout(maxDurationTimer)
    maxDurationTimer = null
    // 立即结算正在等待的 stopRecording()，否则组件会一直停在 voiceBusy；
    // 之后旧 ASR 的 finish() 仍持有自己的 resolve，但不会再操作全局状态。
    const complete = _resolveCompletion
    _completion = null
    _resolveCompletion = null
    _stopping = false
    complete?.(null)
    _vadState = 'stopped'
    _silenceStart = null
    _stopVolumeMonitor()
    if (mediaRecorder) {
      const recorder = mediaRecorder
      mediaRecorder = null
      recorder.onstop = null
      recorder.ondataavailable = null
      recorder.onerror = null
      if (recorder.state === 'recording') {
        try { recorder.stop() } catch { /* already stopped */ }
      }
    }
    releaseStream()
    chunks = []
    store.setVoiceState('idle')
  }

  function releaseStream() {
    if (recordingStream) {
      recordingStream.getTracks().forEach((t) => t.stop())
      recordingStream = null
    }
  }

  function getSupportedMimeType() {
    const types = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4']
    for (const t of types) {
      if (MediaRecorder.isTypeSupported(t)) return t
    }
    return ''
  }

  // 调用方处理完识别结果后调用，把 voiceState 从 processing 置回 idle，
  // 确保下一次录音不会被 startRecording 的 idle 拦截卡死。
  function finishRecording() {
    store.setVoiceState('idle')
  }

  return { startRecording, stopRecording, cancelRecording, finishRecording }
}
