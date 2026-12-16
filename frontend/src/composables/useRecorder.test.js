// @vitest-environment happy-dom
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'

const { voice, messages, store } = vi.hoisted(() => {
  const store = { voiceState: 'idle', setVoiceState: vi.fn((s) => { store.voiceState = s }) }
  return { voice: vi.fn(), messages: vi.fn(), store }
})

vi.mock('@/stores/calendar', () => ({ useCalendarStore: () => store }))
vi.mock('@/api', () => ({ recognizeVoice: voice, recognizeAsr: voice }))
vi.mock('element-plus', () => ({ ElMessage: { warning: messages, error: messages, info: messages } }))
vi.mock('@/utils/micDevice', () => ({
  getUserMediaWithPreferredMic: vi.fn(() => Promise.resolve(window.__stream)),
}))

import { useRecorder } from './useRecorder'

class FakeAudioContext {
  constructor() { this.sampleRate = 16000; this.closed = false }
  createMediaStreamSource() { return { connect() {} } }
  createGain() { return { gain: { value: 1 }, connect() {}, disconnect() {} } }
  createScriptProcessor() {
    const processor = {
      connect() {},
      disconnect() {},
      onaudioprocess: null,
      emit(sample = 0.1) {
        this.onaudioprocess?.({ inputBuffer: { getChannelData: () => new Float32Array(4096).fill(sample) } })
      },
    }
    queueMicrotask(() => { for (let i = 0; i < 4; i++) processor.emit() })
    return processor
  }
  createAnalyser() {
    return {
      fftSize: 512,
      getByteTimeDomainData(buf) { for (let i = 0; i < buf.length; i++) buf[i] = i % 2 ? 255 : 0 },
    }
  }
  async decodeAudioData() {
    return {
      numberOfChannels: 1,
      sampleRate: 16000,
      length: 1600,
      getChannelData: () => new Float32Array(1600).fill(0.05),
    }
  }
  close() { this.closed = true; return Promise.resolve() }
}

class FakeMediaRecorder {
  static instances = []
  static isTypeSupported() { return true }
  constructor() {
    this.mimeType = 'audio/webm'
    this.state = 'inactive'
    this.chunks = []
    this.autoStop = true
    FakeMediaRecorder.instances.push(this)
  }
  start() { this.state = 'recording' }
  stop() {
    if (this.state === 'inactive') return
    this.state = 'inactive'
    this.ondataavailable?.({ data: new Blob([new Uint8Array(2000)], { type: 'audio/webm' }) })
    if (this.autoStop) queueMicrotask(() => this.onstop?.())
  }
}

beforeEach(() => {
  vi.useFakeTimers()
  store.voiceState = 'idle'
  store.setVoiceState.mockClear()
  voice.mockReset()
  messages.mockReset()
  FakeMediaRecorder.instances = []
  window.AudioContext = FakeAudioContext
  window.MediaRecorder = FakeMediaRecorder
  const track = { stop: vi.fn() }
  window.__stream = { getTracks: () => [track] }
})

afterEach(() => {
  vi.useRealTimers()
})

describe('useRecorder recovery state machine', () => {
  it('cancels a pending permission request and releases the late stream', async () => {
    let resolveMic
    const { getUserMediaWithPreferredMic } = await import('@/utils/micDevice')
    getUserMediaWithPreferredMic.mockImplementationOnce(() => new Promise((resolve) => { resolveMic = resolve }))
    const recorder = useRecorder()
    const starting = recorder.startRecording()
    expect(store.voiceState).toBe('recording')

    recorder.cancelRecording()
    expect(store.voiceState).toBe('idle')
    const track = { stop: vi.fn() }
    const stream = { getTracks: () => [track] }
    resolveMic(stream)
    await expect(starting).resolves.toBeNull()
    expect(track.stop).toHaveBeenCalledOnce()

    // 取消后允许立即开始新一轮，不被旧的 _starting Promise 卡住。
    const second = recorder.startRecording()
    await expect(second).resolves.toBeTruthy()
    expect(store.voiceState).toBe('recording')
    recorder.cancelRecording()
  })

  it('resets processing state after ASR failure so the next recording can start', async () => {
    voice.mockRejectedValueOnce(new Error('network'))
    const recorder = useRecorder()
    await recorder.startRecording()
    const result = await recorder.stopRecording()

    expect(result).toBeNull()
    expect(store.voiceState).toBe('idle')
    expect(messages).toHaveBeenCalled()

    voice.mockResolvedValueOnce({ data: { text: '今天天气', confidence: 0.8 } })
    await recorder.startRecording()
    const second = await recorder.stopRecording()
    expect(second.text).toBe('今天天气')
    expect(store.voiceState).toBe('processing')
    recorder.finishRecording()
    expect(store.voiceState).toBe('idle')
  })

  it('delivers a manual stop only through Promise, not the auto-stop callback', async () => {
    const onResult = vi.fn()
    voice.mockResolvedValueOnce({ data: { text: '开会', confidence: 0.9 } })
    const recorder = useRecorder({ onResult })
    await recorder.startRecording()
    const result = await recorder.stopRecording()

    expect(result.text).toBe('开会')
    expect(onResult).not.toHaveBeenCalled()
    recorder.finishRecording()
  })

  it('takes over a VAD-triggered stop without losing the result or duplicating callback', async () => {
    const onResult = vi.fn()
    voice.mockResolvedValueOnce({ data: { text: '马上导航', confidence: 0.9 } })
    const recorder = useRecorder({ onResult })
    await recorder.startRecording()
    const instance = FakeMediaRecorder.instances[0]
    instance.stop() // 模拟 VAD/超时先停止；此时 onstop 尚在微任务中
    const result = await recorder.stopRecording()

    expect(result.text).toBe('马上导航')
    expect(onResult).not.toHaveBeenCalled()
    expect(voice).toHaveBeenCalledOnce()
    recorder.finishRecording()
  })

  it('resolves a pending stop promise when recognition is cancelled', async () => {
    let rejectAsr
    voice.mockImplementationOnce(() => new Promise((resolve, reject) => { rejectAsr = reject }))
    const recorder = useRecorder()
    await recorder.startRecording()
    const stopping = recorder.stopRecording()
    await vi.waitFor(() => expect(voice).toHaveBeenCalledOnce())

    recorder.cancelRecording()
    await expect(stopping).resolves.toBeNull()

    // 旧 ASR 失败迟到时，不得弹错误或把新一轮 idle 状态清掉。
    voice.mockResolvedValueOnce({ data: { text: '新一轮', confidence: 0.9 } })
    await recorder.startRecording()
    rejectAsr(new Error('late failure'))
    await Promise.resolve()
    expect(store.voiceState).toBe('recording')
    const next = await recorder.stopRecording()
    expect(next.text).toBe('新一轮')
    recorder.finishRecording()
  })

  it('does not deliver a late ASR result after cancellation', async () => {
    let resolveAsr
    const onResult = vi.fn()
    voice.mockImplementationOnce(() => new Promise((resolve) => { resolveAsr = resolve }))
    const recorder = useRecorder({ onResult })
    await recorder.startRecording()
    const stopping = recorder.stopRecording()
    await vi.waitFor(() => expect(voice).toHaveBeenCalledOnce())
    recorder.cancelRecording()
    resolveAsr({ data: { text: '停止生成', confidence: 0.9 } })

    await expect(stopping).resolves.toBeNull()
    await Promise.resolve()
    expect(onResult).not.toHaveBeenCalled()
  })

  it('notifies auto-stop failure once and leaves manual failure to the Promise', async () => {
    const onResult = vi.fn()
    voice.mockRejectedValue(new Error('network'))
    const recorder = useRecorder({ onResult })
    await recorder.startRecording()
    FakeMediaRecorder.instances[0].stop()
    await vi.waitFor(() => expect(onResult).toHaveBeenCalledOnce())
    expect(onResult).toHaveBeenCalledWith(null)
    expect(store.voiceState).toBe('idle')

    onResult.mockClear()
    await recorder.startRecording()
    await expect(recorder.stopRecording()).resolves.toBeNull()
    expect(onResult).not.toHaveBeenCalled()
  })

  it('uses early partial stop result and skips full ASR when it matches', async () => {
    const early = vi.fn().mockResolvedValue({ data: { text: '停止生成' } })
    const recorder = useRecorder({
      recognizeEarly: early,
      isEarlyStopText: text => text === undefined || text === '停止生成',
    })
    await recorder.startRecording()
    await expect(recorder.stopRecording()).resolves.toMatchObject({ text: '停止生成', early_stop: true })
    expect(early).toHaveBeenCalledOnce()
    expect(voice).not.toHaveBeenCalled()
  })

  it('falls back to full ASR when early partial does not match', async () => {
    const early = vi.fn().mockResolvedValue({ data: { text: '明天天气' } })
    voice.mockResolvedValue({ data: { text: '明天天气怎么样' } })
    const recorder = useRecorder({
      recognizeEarly: early,
      isEarlyStopText: text => text === undefined || text === '停止生成',
    })
    await recorder.startRecording()
    await expect(recorder.stopRecording()).resolves.toMatchObject({ text: '明天天气怎么样' })
    expect(early).toHaveBeenCalledOnce()
    expect(voice).toHaveBeenCalledOnce()
  })

  it('自动停止短语命中后只停录一次，最终仍使用完整 ASR 文本', async () => {
    const onResult = vi.fn()
    const onFinishPhrase = vi.fn()
    const early = vi.fn().mockResolvedValue({ data: { text: '我说完了' } })
    voice.mockResolvedValueOnce({ data: { text: '打开微信。我说完了。', confidence: 0.8 } })
    const recorder = useRecorder({
      onResult,
      onFinishPhrase,
      recognizeEarly: early,
      isFinishPhrase: (text) => text === '我说完了',
    })
    await recorder.startRecording()
    const instance = FakeMediaRecorder.instances[0]
    // 运行一次 1s 轮询；假音频节点已提供足够的 PCM 数据。
    vi.advanceTimersByTime(1100)
    await vi.waitFor(() => expect(early).toHaveBeenCalled())
    await vi.waitFor(() => expect(onFinishPhrase).toHaveBeenCalledWith('我说完了'))
    await vi.waitFor(() => expect(onResult).toHaveBeenCalledOnce())
    expect(voice).toHaveBeenCalledOnce()
    expect(onResult.mock.calls[0][0].text).toContain('打开微信')
    expect(instance.state).toBe('inactive')
  })

  it('结束短语 partial 请求失败不影响手动停止和完整识别', async () => {
    const early = vi.fn().mockRejectedValue(new Error('offline'))
    voice.mockResolvedValueOnce({ data: { text: '明天天气', confidence: 0.9 } })
    const recorder = useRecorder({
      recognizeEarly: early,
      isFinishPhrase: () => true,
    })
    await recorder.startRecording()
    vi.advanceTimersByTime(1100)
    await vi.waitFor(() => expect(early).toHaveBeenCalled())
    await expect(recorder.stopRecording()).resolves.toMatchObject({ text: '明天天气' })
    expect(voice).toHaveBeenCalledOnce()
  })

  it('keeps a stopping promise for repeated stop clicks', async () => {
    let resolveAsr
    voice.mockImplementationOnce(() => new Promise((resolve) => { resolveAsr = resolve }))
    const recorder = useRecorder()
    await recorder.startRecording()
    const first = recorder.stopRecording()
    const second = recorder.stopRecording()
    await vi.waitFor(() => expect(voice).toHaveBeenCalledOnce())
    resolveAsr({ data: { text: '导航', confidence: 0.9 } })
    await expect(first).resolves.toMatchObject({ text: '导航' })
    await expect(second).resolves.toMatchObject({ text: '导航' })
    expect(voice).toHaveBeenCalledOnce()
    recorder.finishRecording()
  })
})
