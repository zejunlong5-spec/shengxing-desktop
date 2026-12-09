import { useCalendarStore } from '@/stores/calendar'
import { recognizeVoice } from '@/api'
import { ElMessage } from 'element-plus'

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

  let mediaRecorder = null
  let chunks = []
  let recordingStream = null
  let maxDurationTimer = null
  let _deferred = null
  // 音量监测：判断是否录到静音（麦克风没采到声 / 被占用）
  let _monitorCtx = null
  let _monitorRAF = null
  let _maxVolume = 0
  // VAD（语音活动检测）：说完停顿后自动停止并发送，盲人无需找停止按钮
  let _vadState = 'waiting'   // waiting → speaking → stopped
  let _silenceStart = null    // 进入静音的时间戳
  let _manualStop = false     // true=手动停止走 Promise；false=VAD 自动停止走 onResult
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
    if (_monitorCtx) {
      try { _monitorCtx.close() } catch {}
      _monitorCtx = null
    }
  }

  // VAD 自动停止：不设 _deferred，识别结果通过 _onResult 回调交给调用方
  function _autoStop() {
    if (!mediaRecorder || store.voiceState !== 'recording') return
    clearTimeout(maxDurationTimer)
    _manualStop = false
    _deferred = null
    try { mediaRecorder.stop() } catch { /* ignore */ }
  }

  async function startRecording() {
    // 自愈：若上次卡在 processing/speaking（调用方未正确收尾），强制重置，避免二次录音无反应
    if (store.voiceState === 'processing' || store.voiceState === 'speaking') {
      store.setVoiceState('idle')
    }
    if (store.voiceState !== 'idle') return

    try {
      recordingStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          sampleRate: 16000,
          echoCancellation: true,
          noiseSuppression: true,
        },
      })
    } catch (err) {
      if (err.name === 'NotAllowedError') {
        ElMessage.warning('请允许麦克风权限后重试')
      } else {
        ElMessage.error('无法访问麦克风，请检查设备')
      }
      return
    }

    chunks = []
    _deferred = null
    _vadState = 'waiting'
    _silenceStart = null
    _manualStop = false
    _startVolumeMonitor(recordingStream)
    mediaRecorder = new MediaRecorder(recordingStream, {
      mimeType: getSupportedMimeType(),
    })

    mediaRecorder.ondataavailable = (e) => {
      if (e.data.size > 0) chunks.push(e.data)
    }

    mediaRecorder.onstop = async () => {
      releaseStream()
      _stopVolumeMonitor()

      const rawBlob = new Blob(chunks, { type: mediaRecorder.mimeType })

      // 过滤过短录音（< 0.3 秒，与 Day1 voice_validator 一致）
      if (rawBlob.size < 1000) {
        store.setVoiceState('idle')
        if (_deferred) { _deferred(null); _deferred = null }
        return
      }

      // 静音检测：全程音量过低，多半是麦克风没采到声（被占用/系统静音/权限）
      if (_maxVolume < 8) {
        ElMessage.warning('没检测到声音，请检查麦克风是否被占用或系统静音')
        store.setVoiceState('idle')
        if (_deferred) { _deferred(null); _deferred = null }
        return
      }

      store.setVoiceState('processing')

      try {
        // webm → WAV 转换（免 ffmpeg）
        const wavBlob = await convertToWav(rawBlob)
        const res = await recognizeVoice(wavBlob)
        const result = res.data
        // 手动停止走 Promise；VAD 自动停止走 onResult 回调（二者互斥，不会重复处理）
        if (!_manualStop && _onResult) {
          _onResult(result)
        }
        if (_deferred) {
          _deferred(result)
          _deferred = null
        }
      } catch (err) {
        console.error('语音识别失败', err)
        ElMessage.error('语音识别出错，请重试')
        store.setVoiceState('idle')
        if (_deferred) { _deferred(null); _deferred = null }
      }
    }

    mediaRecorder.start()
    store.setVoiceState('recording')

    // 超时自动停止
    maxDurationTimer = setTimeout(() => {
      if (store.voiceState === 'recording') {
        ElMessage.info('录音已达最长时间（15秒）')
        cancelRecording()
      }
    }, MAX_DURATION)
  }

  function stopRecording() {
    return new Promise((resolve) => {
      if (!mediaRecorder || store.voiceState !== 'recording') {
        resolve(null)
        return
      }
      clearTimeout(maxDurationTimer)
      _manualStop = true
      _deferred = resolve
      mediaRecorder.stop()
    })
  }

  function cancelRecording() {
    clearTimeout(maxDurationTimer)
    _deferred = null
    _vadState = 'stopped'
    _silenceStart = null
    _stopVolumeMonitor()
    if (mediaRecorder) {
      mediaRecorder.onstop = () => {}
      if (mediaRecorder.state === 'recording') mediaRecorder.stop()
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
