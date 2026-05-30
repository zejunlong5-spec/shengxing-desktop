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

export function useRecorder() {
  const store = useCalendarStore()

  let mediaRecorder = null
  let chunks = []
  let recordingStream = null
  let maxDurationTimer = null
  let _deferred = null
  const MAX_DURATION = 15_000 // 15 秒，与 Day1 voice_validator 60s 上限留余量

  async function startRecording() {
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
    mediaRecorder = new MediaRecorder(recordingStream, {
      mimeType: getSupportedMimeType(),
    })

    mediaRecorder.ondataavailable = (e) => {
      if (e.data.size > 0) chunks.push(e.data)
    }

    mediaRecorder.onstop = async () => {
      releaseStream()

      const rawBlob = new Blob(chunks, { type: mediaRecorder.mimeType })

      // 过滤过短录音（< 0.3 秒，与 Day1 voice_validator 一致）
      if (rawBlob.size < 1000) {
        store.setVoiceState('idle')
        if (_deferred) { _deferred(null); _deferred = null }
        return
      }

      store.setVoiceState('processing')

      try {
        // webm → WAV 转换（免 ffmpeg）
        const wavBlob = await convertToWav(rawBlob)
        const res = await recognizeVoice(wavBlob)
        if (_deferred) {
          _deferred(res.data)
          _deferred = null
        }
      } catch {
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
      _deferred = resolve
      mediaRecorder.stop()
    })
  }

  function cancelRecording() {
    clearTimeout(maxDurationTimer)
    _deferred = null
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

  return { startRecording, stopRecording, cancelRecording }
}
