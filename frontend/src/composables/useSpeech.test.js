// @vitest-environment happy-dom
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({ synthesizeSpeech: vi.fn(), tryNvdaSpeak: vi.fn(), cancelNvdaSpeech: vi.fn() }))
vi.mock('../api', () => api)
vi.mock('../stores/settings', () => ({
  useSettingsStore: () => ({ speechVolume: 80, ttsHumanize: false }),
  speechVolumeScale: () => 0.8,
}))

class FakeAudio {
  static instances = []
  constructor(url) {
    this.url = url
    this.paused = false
    this.onended = null
    this.onerror = null
    this.play = vi.fn(async () => {})
    this.pause = vi.fn(() => { this.paused = true })
    FakeAudio.instances.push(this)
  }
}

describe('useSpeech interruption ownership', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    FakeAudio.instances = []
    globalThis.Audio = FakeAudio
    globalThis.SpeechSynthesisUtterance = class {
      constructor(text) { this.text = text }
    }
    window.SpeechSynthesisUtterance = globalThis.SpeechSynthesisUtterance
    window.electron = {
      petShowBubble: vi.fn(), petHideBubble: vi.fn(), petWakePause: vi.fn(), petWakeResume: vi.fn(),
      speechClaim: vi.fn(async () => ({ granted: true })),
      speechRelease: vi.fn(),
      onMainSpeechPreempt: vi.fn(),
    }
    window.speechSynthesis = { cancel: vi.fn(), speak: vi.fn(), getVoices: () => [] }
    api.tryNvdaSpeak.mockResolvedValue({ data: { spoken: false } })
    api.cancelNvdaSpeech.mockResolvedValue({ data: { cancelled: false } })
    api.synthesizeSpeech.mockResolvedValue(new Blob(['x'.repeat(2048)], { type: 'audio/mpeg' }))
    URL.createObjectURL = vi.fn(() => 'blob:test')
    URL.revokeObjectURL = vi.fn()
  })
  afterEach(async () => {
    const { useSpeech } = await import('./useSpeech')
    useSpeech().stop()
    vi.useRealTimers()
  })

  it('does not call onEnd while TTS is pending or audio is still playing', async () => {
    let resolveTts
    api.synthesizeSpeech.mockImplementation(() => new Promise(resolve => {
      resolveTts = resolve
    }))
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()
    const ended = vi.fn()
    const pending = speech.speak('还在合成', undefined, ended)
    await vi.waitFor(() => expect(resolveTts).toBeTypeOf('function'))
    expect(ended).not.toHaveBeenCalled()

    resolveTts(new Blob(['x'.repeat(2048)], { type: 'audio/mpeg' }))
    await pending
    expect(ended).not.toHaveBeenCalled()
    const audio = FakeAudio.instances[0]
    audio.onended?.()
    expect(ended).toHaveBeenCalledOnce()
  })

  it('keeps NVDA probe and backend synthesis failures silent while retaining fallback', async () => {
    api.tryNvdaSpeak.mockRejectedValue(new Error('backend starting'))
    api.synthesizeSpeech.mockRejectedValue(new Error('network unavailable'))
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()

    await speech.speak('启动问候')

    expect(api.tryNvdaSpeak).toHaveBeenCalledWith(
      '启动问候', 'main', expect.any(Number), { silent: true },
    )
    expect(api.synthesizeSpeech).toHaveBeenCalledWith(
      '启动问候', undefined, { silent: true },
    )
    expect(window.speechSynthesis.speak).toHaveBeenCalledOnce()
  })

  it('ignores a stale audio error after a newer utterance starts', async () => {
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()
    await speech.speak('第一条回复')
    const first = FakeAudio.instances[0]
    await speech.speak('第二条回复')
    const second = FakeAudio.instances[1]

    first.onerror?.(new Error('interrupted'))

    expect(second.paused).toBe(false)
    expect(window.speechSynthesis.speak).not.toHaveBeenCalled()
    expect(window.electron.petWakeResume).not.toHaveBeenCalled()
  })

  it('does not play a late backend response after stop', async () => {
    let resolveTts
    api.synthesizeSpeech.mockImplementation(() => new Promise(resolve => { resolveTts = resolve }))
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()
    const pending = speech.speak('迟到的回复')
    await vi.waitFor(() => expect(resolveTts).toBeTypeOf('function'))
    speech.stop()
    resolveTts(new Blob(['x'.repeat(2048)], { type: 'audio/mpeg' }))
    await pending

    expect(FakeAudio.instances).toHaveLength(0)
    expect(window.speechSynthesis.speak).not.toHaveBeenCalled()
    expect(window.electron.petHideBubble).toHaveBeenCalled()
  })

  it('shows the reply bubble before TTS and hides only its own token at the end', async () => {
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()
    await speech.speak('完整回复 https://example.com/path', undefined, undefined)

    expect(window.electron.petShowBubble).toHaveBeenCalledWith('完整回复', expect.any(Number))
    const shownToken = window.electron.petShowBubble.mock.calls[0][1]
    const audio = FakeAudio.instances[0]
    audio.onended?.()
    expect(window.electron.petHideBubble).toHaveBeenCalledWith(shownToken)
  })

  it('shows the original marked reply instead of speech-only pause commas', async () => {
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()
    const raw = '明天有【1】项日程：\n1. 07:00 【起床】'
    const spoken = '明天有1项日程：\n1. 07:00 起床'
    await speech.speak(spoken, undefined, undefined, { bubbleText: raw })

    expect(window.electron.petShowBubble).toHaveBeenCalledWith(
      '明天有1项日程：\n1. 07:00 起床', expect.any(Number),
    )
    expect(window.electron.petShowBubble.mock.calls[0][0]).not.toContain('1，项')
  })

  it('replaces an older bubble without an extra hide, then hides only current token', async () => {
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()
    await speech.speak('第一条')
    const firstToken = window.electron.petShowBubble.mock.calls[0][1]
    await speech.speak('第二条')
    const secondToken = window.electron.petShowBubble.mock.calls[1][1]

    expect(firstToken).not.toBe(secondToken)
    expect(window.electron.petHideBubble).not.toHaveBeenCalledWith(firstToken)
    const audio = FakeAudio.instances[1]
    audio.onended?.()
    expect(window.electron.petHideBubble).toHaveBeenCalledWith(secondToken)
  })

  it('hides the bubble and resumes wake only when current audio ends', async () => {
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()
    const ended = vi.fn()
    await speech.speak('完整回复', undefined, ended)
    const audio = FakeAudio.instances[0]
    audio.onended?.()

    expect(ended).toHaveBeenCalledOnce()
    expect(window.electron.petHideBubble).toHaveBeenCalled()
    expect(window.electron.petWakeResume).toHaveBeenCalled()
  })

  it('settles a playing chain exactly once when replaced by new speech', async () => {
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()
    const firstEnded = vi.fn()
    await speech.speak('第一段网页要点', undefined, firstEnded)
    const first = FakeAudio.instances[0]

    const secondEnded = vi.fn()
    await speech.speak('第二段网页要点', undefined, secondEnded)

    expect(first.paused).toBe(true)
    expect(firstEnded).toHaveBeenCalledOnce()
    expect(secondEnded).not.toHaveBeenCalled()
    first.onended?.()
    first.onerror?.(new Error('late'))
    expect(firstEnded).toHaveBeenCalledOnce()
    expect(window.electron.petWakeResume).not.toHaveBeenCalled()
  })

  it('starts browser fallback only once when audio error and play rejection coincide', async () => {
    globalThis.SpeechSynthesisUtterance = class {
      constructor(text) { this.text = text }
    }
    let rejectPlay
    const audio = {
      volume: 1,
      onended: null,
      onerror: null,
      pause: vi.fn(),
      play: vi.fn(() => new Promise((resolve, reject) => { rejectPlay = reject })),
    }
    globalThis.Audio = class {
      constructor() { return audio }
    }
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()
    const pending = speech.speak('播放失败兜底')
    await vi.waitFor(() => expect(rejectPlay).toBeTypeOf('function'))

    audio.onerror?.(new Error('decode failed'))
    rejectPlay(new Error('interrupted'))
    await pending

    expect(window.speechSynthesis.speak).toHaveBeenCalledOnce()
  })

  it('keeps the newest ownership when an old onEnd synchronously starts another speak', async () => {
    api.synthesizeSpeech.mockImplementation(async () => new Blob(
      ['x'.repeat(2048)], { type: 'audio/mpeg' }))
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()
    const thirdEnded = vi.fn()
    let thirdStarted = false
    const firstEnded = vi.fn(() => {
      if (!thirdStarted) {
        thirdStarted = true
        void speech.speak('第三次朗读', undefined, thirdEnded)
      }
    })

    await speech.speak('第一次朗读', undefined, firstEnded)
    const replacementEnded = vi.fn()
    const replacement = speech.speak('第二次朗读', undefined, replacementEnded)
    await vi.waitFor(() => expect(firstEnded).toHaveBeenCalledOnce())
    await replacement
    await vi.waitFor(() => expect(FakeAudio.instances.length).toBeGreaterThanOrEqual(2))
    // C 是在 A 的 onEnd 中同步启动的，因此 B 已被 C 取代、只结算一次；
    // 但仍有效的 C 绝不能被外层 B 的收尾提前结束。
    expect(replacementEnded).toHaveBeenCalledOnce()
    expect(thirdEnded).not.toHaveBeenCalled()

    speech.stop()
    expect(replacementEnded).toHaveBeenCalledOnce()
    expect(thirdEnded).toHaveBeenCalledOnce()
  })

  it('skips automatic context speech while an answer is being synthesized', async () => {
    let resolveAnswerTts
    api.synthesizeSpeech.mockImplementation(() => new Promise(resolve => { resolveAnswerTts = resolve }))
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()
    const answerEnded = vi.fn()
    const contextEnded = vi.fn()
    const answer = speech.speak('正在回答', undefined, answerEnded)
    await vi.waitFor(() => expect(resolveAnswerTts).toBeTypeOf('function'))

    await speech.speak('当前在日程页', undefined, contextEnded, { kind: 'context' })

    expect(contextEnded).toHaveBeenCalledWith(expect.objectContaining({ interrupted: true, reason: 'busy' }))
    expect(window.electron.speechClaim).toHaveBeenCalledTimes(1)
    expect(window.electron.petShowBubble).not.toHaveBeenCalledWith('当前在日程页', expect.any(Number))
    resolveAnswerTts(new Blob(['x'.repeat(2048)], { type: 'audio/mpeg' }))
    await answer
    FakeAudio.instances[0].onended?.()
    expect(answerEnded).toHaveBeenCalledWith(expect.objectContaining({ interrupted: false }))
  })

  it('does not cancel the current answer when context claim arrives late', async () => {
    let resolveClaim
    window.electron.speechClaim.mockImplementation(() => new Promise(resolve => { resolveClaim = resolve }))
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()
    const answerEnded = vi.fn()
    const contextEnded = vi.fn()
    // answer 先占用本地活动集；context 会直接跳过，不会发出迟到的认领。
    const answer = speech.speak('正式回复', undefined, answerEnded)
    await vi.waitFor(() => expect(window.electron.speechClaim).toHaveBeenCalledOnce())
    await speech.speak('自动位置', undefined, contextEnded, { kind: 'context' })
    resolveClaim({ granted: true })
    await answer

    expect(FakeAudio.instances).toHaveLength(1)
    expect(contextEnded).toHaveBeenCalledWith(expect.objectContaining({ reason: 'busy' }))
  })

  it('stops main audio on pet preemption and reports interrupted with wake handoff', async () => {
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()
    const ended = vi.fn()
    await speech.speak('主窗口回答', undefined, ended)
    const audio = FakeAudio.instances[0]
    const onPreempt = window.electron.onMainSpeechPreempt.mock.calls[0][0]

    onPreempt()

    expect(audio.paused).toBe(true)
    expect(ended).toHaveBeenCalledWith(expect.objectContaining({ interrupted: true, reason: 'external' }))
    // 清除桌宠的 externalMainBusy；桌宠收到后会因自己仍在播报而跳过实际开麦。
    expect(window.electron.petWakeResume).toHaveBeenCalledOnce()
    expect(window.electron.speechRelease).toHaveBeenCalled()
    audio.onended?.()
    expect(ended).toHaveBeenCalledOnce()
  })

  it('does not play a pending main TTS after pet preemption', async () => {
    let resolveTts
    api.synthesizeSpeech.mockImplementation(() => new Promise(resolve => { resolveTts = resolve }))
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()
    const ended = vi.fn()
    const pending = speech.speak('迟到的主窗口回复', undefined, ended)
    await vi.waitFor(() => expect(resolveTts).toBeTypeOf('function'))
    window.electron.onMainSpeechPreempt.mock.calls[0][0]()
    resolveTts(new Blob(['x'.repeat(2048)], { type: 'audio/mpeg' }))
    await pending

    expect(FakeAudio.instances).toHaveLength(0)
    expect(window.speechSynthesis.speak).not.toHaveBeenCalled()
    expect(ended).toHaveBeenCalledWith(expect.objectContaining({ interrupted: true }))
  })

  it('cancels browser fallback speech on explicit stop and ignores late end', async () => {
    api.synthesizeSpeech.mockRejectedValue(new Error('tts unavailable'))
    const utterances = []
    globalThis.SpeechSynthesisUtterance = class {
      constructor(text) { this.text = text; utterances.push(this) }
    }
    const { useSpeech } = await import('./useSpeech')
    const speech = useSpeech()
    const ended = vi.fn()
    await speech.speak('浏览器朗读', undefined, ended)

    expect(window.speechSynthesis.speak).toHaveBeenCalledOnce()
    const utterance = utterances[0]
    speech.stop()
    utterance.onend?.()
    utterance.onerror?.(new Error('canceled'))

    expect(window.speechSynthesis.cancel).toHaveBeenCalled()
    expect(ended).toHaveBeenCalledOnce()
    expect(window.electron.petWakeResume).toHaveBeenCalled()
  })
})
