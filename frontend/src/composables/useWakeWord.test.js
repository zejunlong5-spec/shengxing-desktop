// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const createKeywordSpotter = vi.fn()
const resolveMicDeviceId = vi.fn()
const getUserMediaWithPreferredMic = vi.fn()

vi.mock('@sherpaw/kws', () => ({
  createKeywordSpotter: (...args) => createKeywordSpotter(...args),
}))
vi.mock('@/utils/micDevice', () => ({
  resolveMicDeviceId: (...args) => resolveMicDeviceId(...args),
  getUserMediaWithPreferredMic: (...args) => getUserMediaWithPreferredMic(...args),
}))

import { useWakeWord } from './useWakeWord'

function flushPromises() {
  return new Promise((resolve) => setTimeout(resolve, 0))
}

beforeEach(() => {
  vi.clearAllMocks()
  resolveMicDeviceId.mockResolvedValue(undefined)
  getUserMediaWithPreferredMic.mockResolvedValue({
    getAudioTracks: () => [],
    getTracks: () => [],
  })
  createKeywordSpotter.mockResolvedValue({
    reset: vi.fn(),
    processAudio: vi.fn(async () => []),
  })
  vi.stubGlobal('fetch', vi.fn(async (url) => ({
    ok: true,
    status: 200,
    json: async () => ({ files: [] }),
    arrayBuffer: async () => new ArrayBuffer(8),
    url: String(url),
  })))
  Object.defineProperty(navigator, 'mediaDevices', {
    configurable: true,
    value: {
      getUserMedia: vi.fn(async () => ({ getTracks: () => [] })),
      enumerateDevices: vi.fn(async () => []),
    },
  })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('useWakeWord wake variants', () => {
  it('registers 小伴 and 小小伴 pronunciations together', async () => {
    const wake = useWakeWord()
    wake.start('小伴', vi.fn())
    await flushPromises()
    await flushPromises()

    expect(createKeywordSpotter).toHaveBeenCalledTimes(1)
    const config = createKeywordSpotter.mock.calls[0][0]
    expect(config.keywords[0].matches).toHaveLength(4)
    expect(config.keywords[0].matches.some((m) => (
      m.tokens.join(' ') === 'x iǎo x iǎo b àn'
    ))).toBe(true)
    // 0.15 会漏掉带逗号停顿的「小伴，明天下午三点提醒我开会」（得分 0.12~0.15），回归锁到 0.10
    expect(config.keywords[0].threshold).toBe(0.1)
    expect(config.keywords[1].label).toBe('__stop__')
    wake.stop()
  })
})

describe('useWakeWord stop-only mode', () => {
  it('switches between wake and stop-only without reloading the spotter', async () => {
    const wake = useWakeWord()
    wake.start('小伴', vi.fn(), vi.fn())
    await flushPromises()
    await flushPromises()
    expect(wake.mode).toBe('wake')

    wake.resume('stop-only')
    await flushPromises()
    expect(wake.mode).toBe('stop-only')
    expect(createKeywordSpotter).toHaveBeenCalledTimes(1)

    wake.pause()
    wake.resume('wake')
    await flushPromises()
    expect(wake.mode).toBe('wake')
    expect(createKeywordSpotter).toHaveBeenCalledTimes(1)
    wake.stop()
  })
})

describe('useWakeWord stop confirmation', () => {
  it('accepts a KWS stop hit even when post-AEC RMS is below the wake gate', async () => {
    let processor = null
    class FakeAudioContext {
      constructor() {
        this.sampleRate = 16000
        this.state = 'running'
        this.destination = {}
        this.close = vi.fn(async () => {})
        this.createMediaStreamSource = vi.fn(() => ({ connect: vi.fn(), disconnect: vi.fn() }))
        this.createGain = vi.fn(() => ({ gain: {}, connect: vi.fn(), disconnect: vi.fn() }))
        this.createScriptProcessor = vi.fn(() => {
          processor = { connect: vi.fn(), disconnect: vi.fn(), onaudioprocess: null }
          return processor
        })
      }
    }
    vi.stubGlobal('AudioContext', FakeAudioContext)
    const processAudio = vi.fn()
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([{ label: '__stop__' }])
    createKeywordSpotter.mockResolvedValue({ reset: vi.fn(), processAudio })
    const onStop = vi.fn()
    const wake = useWakeWord()
    wake.start('小伴', vi.fn(), onStop)
    await flushPromises()
    await flushPromises()
    wake.resume('stop-only')
    await flushPromises()
    await flushPromises()

    const event = { inputBuffer: { getChannelData: () => new Float32Array(4096).fill(0.001) } }
    await processor.onaudioprocess(event)
    await processor.onaudioprocess(event)

    expect(onStop).toHaveBeenCalledTimes(1)
    expect(wake.mode).toBe('stop-only')
    wake.stop()
  })
})

describe('useWakeWord pre-roll noise baseline', () => {
  it('passes pre-wake RMS to onWake for recording gain conversion', async () => {
    let processor = null
    const closeContext = vi.fn(async () => {})
    class FakeAudioContext {
      constructor() {
        this.sampleRate = 16000
        this.state = 'running'
        this.destination = {}
        this.close = closeContext
        this.createMediaStreamSource = vi.fn(() => ({ connect: vi.fn(), disconnect: vi.fn() }))
        this.createGain = vi.fn(() => ({ gain: {}, connect: vi.fn(), disconnect: vi.fn() }))
        this.createScriptProcessor = vi.fn(() => {
          processor = { connect: vi.fn(), disconnect: vi.fn(), onaudioprocess: null }
          return processor
        })
      }
    }
    vi.stubGlobal('AudioContext', FakeAudioContext)
    createKeywordSpotter.mockResolvedValue({
      reset: vi.fn(),
      processAudio: vi.fn()
        .mockResolvedValueOnce([])
        .mockResolvedValueOnce([{ label: '小伴' }]),
    })
    let now = 20000
    const dateSpy = vi.spyOn(Date, 'now').mockImplementation(() => now)
    const onWake = vi.fn()
    try {
      const wake = useWakeWord()
      wake.start('小伴', onWake)
      await flushPromises()
      await flushPromises()
      expect(processor).toBeTruthy()

      const event = { inputBuffer: { getChannelData: () => new Float32Array(4096).fill(0.01) } }
      await processor.onaudioprocess(event)
      now += 1000
      await processor.onaudioprocess(event)

      expect(onWake).toHaveBeenCalledTimes(1)
      expect(onWake.mock.calls[0][0]).toBeGreaterThan(0.015)
      expect(onWake.mock.calls[0][0]).toBeLessThan(0.025)
    } finally {
      dateSpy.mockRestore()
    }
  })
})

describe('useWakeWord async microphone ownership', () => {
  it('releases a stream that arrives after pause instead of starting a second audio graph', async () => {
    let resolveMic
    getUserMediaWithPreferredMic.mockImplementation(() => new Promise((resolve) => {
      resolveMic = resolve
    }))
    const stopTrack = vi.fn()
    const closeContext = vi.fn(async () => {})
    const createMediaStreamSource = vi.fn(() => { throw new Error('stale source must not be connected') })
    class FakeAudioContext {
      constructor() {
        this.sampleRate = 16000
        this.state = 'running'
        this.destination = {}
        this.close = closeContext
        this.createMediaStreamSource = createMediaStreamSource
        this.createScriptProcessor = vi.fn()
        this.createGain = vi.fn()
      }
    }
    vi.stubGlobal('AudioContext', FakeAudioContext)

    const wake = useWakeWord()
    wake.start('小伴', vi.fn())
    await flushPromises()
    await flushPromises()
    expect(getUserMediaWithPreferredMic).toHaveBeenCalledTimes(1)

    wake.pause()
    resolveMic({ getAudioTracks: () => [], getTracks: () => [{ stop: stopTrack }] })
    await flushPromises()
    await flushPromises()

    expect(stopTrack).toHaveBeenCalledTimes(1)
    expect(createMediaStreamSource).not.toHaveBeenCalled()
    expect(closeContext).not.toHaveBeenCalled()
    expect(wake.state.value).toBe('idle')
  })
})
