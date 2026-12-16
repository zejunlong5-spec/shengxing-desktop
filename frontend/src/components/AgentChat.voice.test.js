// @vitest-environment happy-dom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { shallowMount, flushPromises } from '@vue/test-utils'
import { defineComponent, reactive } from 'vue'
import { ElMessage } from 'element-plus'

vi.mock('element-plus', async (importOriginal) => {
  const actual = await importOriginal()
  return { ...actual, ElMessage: messageApi }
})

// 首次动态导入完整聊天组件的冷启动可能超过 5s；保留 20s 死锁保护。
vi.setConfig({ testTimeout: 20000, hookTimeout: 20000 })

const recorder = vi.hoisted(() => ({
  start: vi.fn(), stop: vi.fn(), cancel: vi.fn(), finish: vi.fn(), onResult: null,
  isEarlyStopText: null,
  recognize: vi.fn(), getUserMedia: vi.fn(), realUseRecorder: null, useReal: false,
  calendar: {
    voiceState: 'idle',
    setVoiceState(value) { recorder.calendar.voiceState = value },
  },
}))
const api = vi.hoisted(() => ({ stream: vi.fn() }))
const speech = vi.hoisted(() => ({ speak: vi.fn(), stop: vi.fn(), speaking: { value: false } }))
const reader = vi.hoisted(() => ({
  active: false, tryHandleCommand: vi.fn(() => false), deactivate: vi.fn(),
  handleReadPages: vi.fn(), isActive: vi.fn(() => reader.active),
}))
const messageApi = vi.hoisted(() => ({ info: vi.fn(), warning: vi.fn(), error: vi.fn(), success: vi.fn() }))
const chatSettings = vi.hoisted(() => ({
  isCare: false, auditoryFeedback: false, msgReplay: false, quickActions: false,
  errorSuggestions: false, confirmGate: false, setMode: vi.fn(),
}))
const conversations = vi.hoisted(() => ({
  activeId: 's1',
  messages: [],
  appendUser: vi.fn(),
  appendLocalOnly: vi.fn((role, text, steps, sessionId) => {
    const msg = { id: 'ph-voice', role, text, steps, sessionId }
    conversations.messages.push(msg)
    return msg
  }),
  patchMessage: vi.fn((id, patch) => {
    const msg = conversations.messages.find(m => m.id === id)
    if (msg && patch.text !== undefined) msg.text = patch.text
  }),
  commitStreamedMessage: vi.fn((id, patch) => {
    const msg = conversations.messages.find(m => m.id === id)
    if (msg) Object.assign(msg, { text: patch.reply, steps: patch.steps })
  }),
  removeMessage: vi.fn(),
}))

vi.mock('@/api', () => ({
  agentChat: vi.fn(), agentChatStream: api.stream, recognizeVoice: recorder.recognize,
  recognizeAsr: recorder.recognize,
  recognizeAsrPartial: vi.fn(),
  getLlmStatus: vi.fn(async () => ({ data: {} })),
  switchLlm: vi.fn(), readScreen: vi.fn(),
}))
vi.mock('@/utils/micDevice', () => ({
  getUserMediaWithPreferredMic: (...args) => recorder.getUserMedia(...args),
}))
vi.mock('@/composables/useRecorder', async (importOriginal) => {
  const actual = await importOriginal()
  recorder.realUseRecorder = actual.useRecorder
  return {
    useRecorder: (options = {}) => {
      if (recorder.useReal) return recorder.realUseRecorder(options)
      recorder.onResult = options.onResult || null
      recorder.isEarlyStopText = options.isEarlyStopText || null
      return {
        startRecording: recorder.start,
        stopRecording: recorder.stop,
        cancelRecording: recorder.cancel,
        finishRecording: recorder.finish,
      }
    },
  }
})
vi.mock('@/composables/useSpeech', () => ({ useSpeech: () => speech }))
vi.mock('@/composables/usePageReader', () => ({ usePageReader: () => reader }))
vi.mock('@/composables/useCue', () => ({ useCue: () => ({ tick: vi.fn(), success: vi.fn(), arrive: vi.fn(), fail: vi.fn() }) }))
vi.mock('@/composables/useReminder', () => ({ acknowledgeReminders: vi.fn() }))
vi.mock('@/stores/settings', () => ({ useSettingsStore: () => reactive(chatSettings) }))
vi.mock('@/stores/conversations', () => ({ useConversationsStore: () => ({
  sessions: [], ...conversations, init: vi.fn(async () => {}),
  appendAssistant: vi.fn(), appendError: vi.fn(), newSession: vi.fn(), deleteSession: vi.fn(),
}) }))
vi.mock('@/stores/calendar', () => ({
  useCalendarStore: () => ({ reloadEvents: vi.fn(), ...recorder.calendar }),
}))

const ElButton = defineComponent({
  name: 'ElButton',
  props: { loading: Boolean, disabled: Boolean, type: String, title: String },
  emits: ['click'],
  template: '<button :disabled="disabled || loading" :title="title" @click="$emit(\'click\')"><slot /></button>',
})
const ElInput = defineComponent({
  name: 'ElInput',
  props: { modelValue: String, disabled: Boolean },
  emits: ['update:modelValue'],
  template: '<input :value="modelValue" :disabled="disabled" @input="$emit(\'update:modelValue\', $event.target.value)" />',
})

let wrapper
beforeEach(() => {
  recorder.start.mockReset()
  recorder.stop.mockReset()
  recorder.cancel.mockReset()
  recorder.finish.mockReset()
  recorder.recognize.mockReset()
  recorder.getUserMedia.mockReset()
  recorder.useReal = false
  recorder.start.mockResolvedValue({})
  recorder.stop.mockResolvedValue({ text: '' })
  recorder.calendar.voiceState = 'idle'
  chatSettings.isCare = false
  chatSettings.msgReplay = false
  chatSettings.quickActions = false
  chatSettings.errorSuggestions = false
  conversations.messages.length = 0
  conversations.appendUser.mockClear()
  conversations.appendLocalOnly.mockClear()
  conversations.commitStreamedMessage.mockClear()
  api.stream.mockReset()
  speech.speak.mockReset()
  speech.stop.mockReset()
  speech.speaking.value = false
  reader.active = false
  reader.tryHandleCommand.mockClear()
  reader.deactivate.mockClear()
  reader.handleReadPages.mockClear()
  Object.values(messageApi).forEach(fn => fn.mockClear())
  window.electron = {
    chatSessionsChanged: vi.fn(), ensureBackendReady: vi.fn(), petShowBubble: vi.fn(),
  }
  Object.defineProperty(navigator, 'geolocation', {
    configurable: true,
    value: { getCurrentPosition: vi.fn() },
  })
})
afterEach(() => { wrapper?.unmount(); wrapper = null })

describe('AgentChat voice button', () => {
  it('keeps the stop button clickable while recording and resets after empty ASR', async () => {
    wrapper = shallowMount((await import('./AgentChat.vue')).default, {
      props: { modelValue: true },
      global: { stubs: { 'el-button': ElButton, 'el-input': ElInput } },
    })
    await flushPromises()

    const mic = () => wrapper.find('button[title="按住/点击说话"], button[title="停止录音"]')
    expect(mic().exists()).toBe(true)
    await mic().trigger('click')
    await flushPromises()

    // 关键回归：不能因为 voiceBusy=true 就把录音中的按钮 loading/disabled。
    expect(mic().attributes('title')).toBe('停止录音')
    expect(mic().attributes('disabled')).toBeUndefined()

    await mic().trigger('click')
    await flushPromises()
    expect(recorder.stop).toHaveBeenCalledOnce()
    expect(recorder.finish).toHaveBeenCalled()
    expect(mic().attributes('title')).toBe('按住/点击说话')
    expect(mic().attributes('disabled')).toBeUndefined()
  })

  async function mountChat() {
    wrapper = shallowMount((await import('./AgentChat.vue')).default, {
      props: { modelValue: true },
      global: { stubs: { 'el-button': ElButton, 'el-input': ElInput } },
    })
    await flushPromises()
  }

  async function clickMic() {
    const mic = wrapper.find('button[title="按住/点击说话"], button[title="说“停止生成”"], button[title="停止录音"]')
    expect(mic.exists()).toBe(true)
    expect(mic.attributes('disabled')).toBeUndefined()
    await mic.trigger('click')
    await flushPromises()
  }

  async function sendVoice(text) {
    await clickMic()
    recorder.stop.mockResolvedValueOnce({ text })
    await clickMic()
  }

  async function sendFirstVoiceMessage() {
    await sendVoice('写一篇长文')
    expect(api.stream).toHaveBeenCalledOnce()
    // 语音提问说完就应释放麦克风，不能让整个生成过程都显示识别中/禁用。
    const mic = wrapper.find('button[title="说“停止生成”"], button[title="停止录音"]')
    expect(mic.exists()).toBe(true)
    expect(mic.attributes('disabled')).toBeUndefined()
  }

  function deferredStream() {
    const d = {}
    d.promise = new Promise((resolve, reject) => { d.resolve = resolve; d.reject = reject })
    return d
  }

  function installControlledStreams() {
    const streams = []
    api.stream.mockImplementation((message, sid, loc, gate, handlers, signal) => {
      const d = deferredStream()
      d.message = message
      d.handlers = handlers
      d.signal = signal
      d.abortError = () => {
        const err = new Error('aborted')
        err.name = 'AbortError'
        return err
      }
      signal.addEventListener('abort', () => d.reject(d.abortError()))
      streams.push(d)
      return d.promise
    })
    return streams
  }

  it('enables early stop during reply speech without a speaking reference error', async () => {
    speech.speaking.value = true
    await mountChat()
    expect(recorder.isEarlyStopText()).toBe(true)
    expect(() => recorder.isEarlyStopText('停止')).not.toThrow()
    expect(recorder.isEarlyStopText('停止')).toBe(true)
  })

  it('mirrors streamed answer text to the pet bubble before final TTS starts', async () => {
    const streams = installControlledStreams()
    await mountChat()
    await sendFirstVoiceMessage()
    streams[0].handlers.onDelta('已查到明天武汉到贵阳的车票。')
    await vi.waitFor(() => expect(window.electron.petShowBubble).toHaveBeenCalledWith(
      '已查到明天武汉到贵阳的车票。', expect.stringMatching(/^stream-/),
    ))
  })

  it('follows streaming output only while the user is at the latest message', async () => {
    const streams = installControlledStreams()
    await mountChat()
    await sendFirstVoiceMessage()
    const list = wrapper.find('.msg-list').element
    let distanceToBottom = 0
    Object.defineProperties(list, {
      scrollHeight: { configurable: true, get: () => 1000 },
      clientHeight: { configurable: true, get: () => 400 },
      scrollTop: {
        configurable: true,
        get: () => distanceToBottom,
        set: (value) => { distanceToBottom = value },
      },
    })

    streams[0].handlers.onDelta('第一段回复')
    await flushPromises()
    expect(list.scrollTop).toBe(1000)

    // 用户向上翻阅；后续流式文字不得把视图强行拉回底部。
    distanceToBottom = 200
    await wrapper.find('.msg-list').trigger('scroll')
    streams[0].handlers.onDelta('，后续长回复')
    await flushPromises()
    expect(list.scrollTop).toBe(200)

    // 用户回到底部后恢复跟随（距底 40px，处于 48px 容差内）。
    distanceToBottom = 560
    await wrapper.find('.msg-list').trigger('scroll')
    streams[0].handlers.onDelta('，最后一段')
    await flushPromises()
    expect(list.scrollTop).toBe(1000)

    streams[0].handlers.onDone({ reply: '第一段回复，后续长回复，最后一段', steps: [] })
    streams[0].resolve()
    await flushPromises()
  })

  it('replays only human-readable text from old protocol-polluted history', async () => {
    chatSettings.msgReplay = true
    conversations.messages.push({
      id: 'old-clean', role: 'assistant',
      text: '好的，我来打开页面。{"index":0,"finish_reason":"tool_calls","delta":{"tool_calls":[]}}',
    })
    await mountChat()

    const replay = wrapper.find('.replay-btn')
    expect(replay.exists()).toBe(true)
    await replay.trigger('click')

    const spoken = speech.speak.mock.calls[0][0]
    expect(spoken).toContain('好的，我来打开页面')
    expect(spoken).not.toContain('finish_reason')
    expect(spoken).not.toContain('tool_calls')
  })

  it('hides the tail of an encoded amap URL in old history and replay', async () => {
    chatSettings.msgReplay = true
    conversations.messages.push({
      id: 'old-amap', role: 'assistant',
      text: '好的，已为你生成步行导航链接。\n' +
        'https://uri.amap.com/navigation?to=114.29,30.57&from=114.39,30.49,' +
        '%E6%AD%A6%E6%B1%89%E5%B7%A5%E7%A8%8B%E5%A4%A7%E5%AD%A6%28%E5%8D%97%E9%97%A8%29' +
        '&from_coordinate=gaode',
    })
    await mountChat()

    const messageText = wrapper.find('.msg.assistant .text').text()
    expect(messageText).toContain('好的，已为你生成步行导航链接')
    expect(messageText).not.toContain('from_coordinate')
    expect(messageText).not.toContain(')&')

    await wrapper.find('.replay-btn').trigger('click')
    const spoken = speech.speak.mock.calls[0][0]
    expect(spoken).not.toContain('from_coordinate')
    expect(spoken).not.toContain('uri.amap.com')
  })

  it('scrolls again after the replay button appears under a completed reply', async () => {
    chatSettings.msgReplay = true
    const streams = installControlledStreams()
    await mountChat()
    await sendFirstVoiceMessage()
    const list = wrapper.find('.msg-list').element
    let scrollTop = 0
    let height = 800
    Object.defineProperties(list, {
      scrollHeight: { configurable: true, get: () => height },
      clientHeight: { configurable: true, get: () => 400 },
      scrollTop: { configurable: true, get: () => scrollTop, set: (v) => { scrollTop = v } },
    })
    streams[0].handlers.onDelta('完整回复')
    await flushPromises()
    expect(scrollTop).toBe(800)

    height = 846 // “重听”按钮出现后新增的高度
    streams[0].handlers.onDone({ reply: '完整回复', steps: [] })
    streams[0].resolve()
    await flushPromises()
    await vi.waitFor(() => expect(wrapper.find('.replay-btn').exists()).toBe(true))
    expect(scrollTop).toBe(846)
  })

  it('keeps the latest message visible when care-mode layout shrinks the scroller', async () => {
    await mountChat()
    const list = wrapper.find('.msg-list').element
    let scrollTop = 0
    Object.defineProperties(list, {
      scrollHeight: { configurable: true, get: () => 1106 },
      clientHeight: { configurable: true, get: () => 365 },
      scrollTop: { configurable: true, get: () => scrollTop, set: v => { scrollTop = v } },
    })
    list.scrollTop = 741 // 已跟随到底
    chatSettings.isCare = true
    chatSettings.quickActions = true
    await flushPromises()
    await vi.waitFor(() => expect(scrollTop).toBe(1106))
  })

  it('does not yank a user who scrolled up after an accessibility layout change', async () => {
    await mountChat()
    const list = wrapper.find('.msg-list').element
    let scrollTop = 100
    Object.defineProperties(list, {
      scrollHeight: { configurable: true, get: () => 1106 },
      clientHeight: { configurable: true, get: () => 365 },
      scrollTop: { configurable: true, get: () => scrollTop, set: v => { scrollTop = v } },
    })
    await wrapper.find('.msg-list').trigger('scroll')
    // 清空挂载/进入会话时已排队的 nextTick 与滚底帧，只观察本次重排。
    await new Promise(resolve => setTimeout(resolve, 0))
    scrollTop = 100
    await wrapper.find('.msg-list').trigger('scroll')
    chatSettings.msgReplay = true
    chatSettings.quickActions = true
    await flushPromises()
    await new Promise(resolve => requestAnimationFrame(resolve))
    expect(scrollTop).toBe(100)
  })

  it('cancels an already playing waiting prompt when first answer delta arrives', async () => {
    vi.useFakeTimers()
    try {
      const streams = installControlledStreams()
      await mountChat()
      await sendFirstVoiceMessage()
      await vi.advanceTimersByTimeAsync(4600)
      expect(speech.speak).toHaveBeenCalledWith(
        '还在查询中，请稍等一下', undefined, expect.any(Function),
      )
      streams[0].handlers.onDelta('车次')
      await flushPromises()
      expect(speech.stop).toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })

  async function startStopVoiceRecognition() {
    await clickMic()
    let resolveAsr
    const pending = new Promise(resolve => { resolveAsr = resolve })
    recorder.stop.mockReturnValueOnce(pending)
    const stopping = clickMic()
    return { pending, resolveAsr, stopping }
  }

  it('turns a stop-generation voice command into abort instead of a new message', async () => {
    let rejectStream
    api.stream.mockImplementation((message, sid, loc, gate, handlers, signal) => new Promise((resolve, reject) => {
      signal.addEventListener('abort', () => {
        const err = new Error('aborted')
        err.name = 'AbortError'
        reject(err)
      })
      rejectStream = reject
    }))
    await mountChat()
    await sendFirstVoiceMessage()
    expect(api.stream).toHaveBeenCalledOnce()

    const mic = () => wrapper.find('button[title="说“停止生成”"], button[title="停止录音"]')
    expect(mic().attributes('disabled')).toBeUndefined()
    await mic().trigger('click')
    await flushPromises()
    expect(recorder.start).toHaveBeenCalledTimes(2)
    expect(wrapper.text()).toContain('正在聆听')

    recorder.stop.mockResolvedValue({ text: '小伴，停止生成。' })
    await mic().trigger('click')
    await flushPromises()

    const signal = api.stream.mock.calls[0][5]
    expect(signal.aborted).toBe(true)
    expect(conversations.appendUser).toHaveBeenCalledTimes(1)
    expect(conversations.appendUser.mock.calls[0][0]).toBe('写一篇长文')
    expect(conversations.commitStreamedMessage).toHaveBeenCalledOnce()
    expect(conversations.commitStreamedMessage.mock.calls[0][1].reply).toContain('已停止生成')
    expect(recorder.finish).toHaveBeenCalled()
    expect(rejectStream).toBeTypeOf('function')
  })

  it('does not send a non-stop voice command concurrently; keeps it in the input instead', async () => {
    api.stream.mockImplementation(() => new Promise(() => {}))
    await mountChat()
    await sendFirstVoiceMessage()

    const mic = () => wrapper.find('button[title="说“停止生成”"], button[title="停止录音"]')
    await mic().trigger('click')
    await flushPromises()
    recorder.stop.mockResolvedValue({ text: '明天武汉到北京的高铁' })
    await mic().trigger('click')
    await flushPromises()

    expect(api.stream).toHaveBeenCalledOnce()
    expect(conversations.appendUser).toHaveBeenCalledTimes(1)
    expect(wrapper.find('input').element.value).toBe('明天武汉到北京的高铁')
    expect(ElMessage.info).toHaveBeenCalledWith(expect.stringContaining('已放到输入框'))
    expect(recorder.finish).toHaveBeenCalled()
  })

  it('handles VAD auto-stop while generating and does not send the stop phrase', async () => {
    api.stream.mockImplementation((message, sid, loc, gate, handlers, signal) => new Promise((resolve, reject) => {
      signal.addEventListener('abort', () => {
        const err = new Error('aborted')
        err.name = 'AbortError'
        reject(err)
      })
    }))
    await mountChat()
    await sendFirstVoiceMessage()

    const mic = wrapper.find('button[title="说“停止生成”"]')
    await mic.trigger('click')
    await flushPromises()
    // 真实录音器在 VAD 自动停止后走 onResult，而不是第二次点击的 stop Promise。
    await recorder.onResult?.({ text: '停止生成' })
    await flushPromises()

    const signal = api.stream.mock.calls[0][5]
    expect(signal.aborted).toBe(true)
    expect(conversations.appendUser).toHaveBeenCalledTimes(1)
    expect(conversations.appendUser.mock.calls[0][0]).toBe('写一篇长文')
    expect(wrapper.find('button[title="按住/点击说话"]').exists()).toBe(true)
  })

  it('stops before the first delta and immediately accepts the next voice question', async () => {
    const streams = installControlledStreams()
    await mountChat()
    await sendFirstVoiceMessage()

    const asr = await startStopVoiceRecognition()
    asr.resolveAsr({ text: '停止生成' })
    await asr.stopping
    await flushPromises()

    expect(streams[0].signal.aborted).toBe(true)
    expect(conversations.commitStreamedMessage).toHaveBeenCalledOnce()
    expect(conversations.commitStreamedMessage.mock.calls[0][1].reply).toBe('（已停止生成）')
    expect(speech.speak.mock.calls.map(call => call[0])).not.toContain('已经写出的一半')
    expect(wrapper.find('button[title="按住/点击说话"]').exists()).toBe(true)

    await sendVoice('下一条正常问题')
    expect(api.stream).toHaveBeenCalledTimes(2)
    expect(streams[1].message).toBe('下一条正常问题')
    expect(streams[1].signal.aborted).toBe(false)
    expect(conversations.appendUser).toHaveBeenCalledTimes(2)
  })

  it('keeps streamed partial text and does not run speech or completion side effects after stop', async () => {
    const streams = installControlledStreams()
    await mountChat()
    await sendFirstVoiceMessage()
    streams[0].handlers.onDelta('已经写出的一半')
    await flushPromises()

    const asr = await startStopVoiceRecognition()
    asr.resolveAsr({ text: '停止' })
    await asr.stopping
    await flushPromises()

    expect(streams[0].signal.aborted).toBe(true)
    expect(conversations.commitStreamedMessage.mock.calls[0][1].reply)
      .toBe('已经写出的一半\n\n（已停止生成）')
    expect(speech.speak.mock.calls.map(call => call[0])).not.toContain('已经写出的一半')
    expect(api.stream).toHaveBeenCalledOnce()
  })

  it('cancels delayed thinking speech as soon as the first content delta arrives', async () => {
    vi.useFakeTimers()
    const streams = installControlledStreams()
    await mountChat()
    const input = wrapper.find('input')
    await input.setValue('长问题')
    await input.trigger('keyup.enter')
    await flushPromises()
    speech.speak.mockClear()

    streams[0].handlers.onDelta('已经开始的正文')
    await vi.advanceTimersByTimeAsync(12000)
    expect(speech.speak).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('已经开始的正文')
    vi.useRealTimers()
  })

  it('collapses thinking UI immediately even if the aborted network promise never settles', async () => {
    api.stream.mockImplementation(() => new Promise(() => {}))
    await mountChat()
    const input = wrapper.find('input')
    await input.setValue('长问题')
    await input.trigger('keyup.enter')
    await flushPromises()
    expect(wrapper.text()).toContain('小伴正在思考，随时可叫停')

    const halt = wrapper.find('.halt-btn')
    await halt.trigger('click')

    expect(wrapper.find('.halt-btn').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('小伴正在思考，随时可叫停')
    expect(wrapper.text()).toContain('（已停止生成）')
    expect(wrapper.find('button[title="按住/点击说话"]').exists()).toBe(true)
    expect(conversations.commitStreamedMessage).toHaveBeenCalledOnce()

    // UI 已恢复，可直接发下一问；旧 Promise 永远 pending 也不能阻塞新请求。
    api.stream.mockImplementationOnce(() => new Promise(() => {}))
    await input.setValue('下一问')
    await input.trigger('keyup.enter')
    await flushPromises()
    expect(api.stream).toHaveBeenCalledTimes(2)
    expect(wrapper.find('.halt-btn').exists()).toBe(true)
  })

  it('treats a late stop ASR as stop-speech when generation finished during recognition', async () => {
    const streams = installControlledStreams()
    await mountChat()
    await sendFirstVoiceMessage()

    const asr = await startStopVoiceRecognition()
    streams[0].handlers.onDone({ reply: '完整回复', steps: [] })
    streams[0].resolve()
    await flushPromises()
    expect(speech.speak.mock.calls.map(call => call[0])).toContain('完整回复')
    speech.stop.mockClear()

    asr.resolveAsr({ text: '别说了' })
    await asr.stopping
    await flushPromises()

    expect(api.stream).toHaveBeenCalledOnce()
    expect(conversations.appendUser).toHaveBeenCalledTimes(1)
    expect(speech.stop).toHaveBeenCalledOnce()
    expect(wrapper.find('input').element.value).toBe('')
  })

  it('does not let a stale stop command abort a newer request', async () => {
    const streams = installControlledStreams()
    await mountChat()
    await sendFirstVoiceMessage()

    const asr = await startStopVoiceRecognition()
    streams[0].handlers.onDone({ reply: '旧回复', steps: [] })
    streams[0].resolve()
    await flushPromises()

    const input = wrapper.find('input')
    await input.setValue('开始下一问')
    await input.trigger('keyup.enter')
    await flushPromises()
    expect(api.stream).toHaveBeenCalledTimes(2)
    speech.stop.mockClear()

    asr.resolveAsr({ text: '停止生成' })
    await asr.stopping
    await flushPromises()

    expect(streams[1].signal.aborted).toBe(false)
    expect(speech.stop).not.toHaveBeenCalled()
    expect(conversations.appendUser.mock.calls.at(-1)[0]).toBe('开始下一问')
  })

  it('connects real recorder VAD/ASR callbacks to abort and recover the chat microphone', async () => {
    recorder.useReal = true
    class IntegrationAudioContext {
      constructor() { this.sampleRate = 16000 }
      createMediaStreamSource() { return { connect() {} } }
      createAnalyser() {
        return { fftSize: 512, getByteTimeDomainData(buf) { for (let i = 0; i < buf.length; i++) buf[i] = i % 2 ? 255 : 0 } }
      }
      async decodeAudioData() {
        return {
          numberOfChannels: 1, sampleRate: 16000, length: 1600,
          getChannelData: () => new Float32Array(1600).fill(0.05),
        }
      }
      async close() {}
    }
    class IntegrationMediaRecorder {
      static last = null
      static isTypeSupported() { return true }
      constructor() {
        this.mimeType = 'audio/webm'
        this.state = 'inactive'
        IntegrationMediaRecorder.last = this
      }
      start() { this.state = 'recording' }
      stop() {
        if (this.state === 'inactive') return
        this.state = 'inactive'
        this.ondataavailable?.({ data: new Blob([new Uint8Array(2000)], { type: 'audio/webm' }) })
        queueMicrotask(() => this.onstop?.())
      }
    }
    window.AudioContext = IntegrationAudioContext
    window.MediaRecorder = IntegrationMediaRecorder
    recorder.getUserMedia.mockResolvedValue({ getTracks: () => [{ stop: vi.fn() }] })
    recorder.recognize.mockResolvedValue({ data: { text: '停止生成', confidence: 0.95 } })

    const streams = installControlledStreams()
    await mountChat()
    const input = wrapper.find('input')
    await input.setValue('写一篇长文')
    await input.trigger('keyup.enter')
    await flushPromises()
    expect(api.stream).toHaveBeenCalledOnce()

    // 第二轮完整经过真实 useRecorder：MediaRecorder.onstop → WAV → ASR → onResult。
    await clickMic()
    const media = IntegrationMediaRecorder.last
    media.stop()
    await vi.waitFor(() => expect(streams[0].signal.aborted).toBe(true))
    await flushPromises()

    expect(recorder.recognize).toHaveBeenCalledOnce()
    expect(conversations.appendUser).toHaveBeenCalledTimes(1)
    expect(conversations.commitStreamedMessage.mock.calls[0][1].reply).toContain('已停止生成')
    expect(recorder.calendar.voiceState).toBe('idle')
    expect(wrapper.find('button[title="按住/点击说话"]').exists()).toBe(true)
  })

  it('uses a standalone stop phrase during TTS playback without sending a new question', async () => {
    const streams = installControlledStreams()
    await mountChat()
    await sendFirstVoiceMessage()
    streams[0].handlers.onDone({ reply: '这是一段正在朗读的回复。', steps: [] })
    streams[0].resolve()
    await flushPromises()
    expect(speech.speak.mock.calls.map(call => call[0])).toContain('这是一段正在朗读的回复。')
    speech.stop.mockClear()

    await sendVoice('别说了')
    await flushPromises()

    expect(speech.stop).toHaveBeenCalledOnce()
    expect(api.stream).toHaveBeenCalledOnce()
    expect(conversations.appendUser).toHaveBeenCalledTimes(1)
    expect(wrapper.find('input').element.value).toBe('')
  })

  it('invalidates the independent page-reader queue when stop is spoken during playback', async () => {
    reader.active = true
    await mountChat()

    await sendVoice('停止')
    await flushPromises()

    expect(reader.deactivate).toHaveBeenCalledWith({ stopAudio: false })
    expect(speech.stop).toHaveBeenCalledOnce()
    expect(api.stream).not.toHaveBeenCalled()
    expect(conversations.appendUser).not.toHaveBeenCalled()
  })

  it('preserves normal speech if text generation starts while ASR is pending', async () => {
    const streams = installControlledStreams()
    await mountChat()
    await clickMic()
    let resolveAsr
    recorder.stop.mockReturnValueOnce(new Promise(resolve => { resolveAsr = resolve }))
    const stopping = clickMic()

    const input = wrapper.find('input')
    await input.setValue('文字先发起')
    await input.trigger('keyup.enter')
    await flushPromises()
    expect(api.stream).toHaveBeenCalledOnce()

    resolveAsr({ text: '稍后识别完的问题' })
    await stopping
    await flushPromises()

    expect(api.stream).toHaveBeenCalledOnce()
    expect(conversations.appendUser).toHaveBeenCalledTimes(1)
    expect(wrapper.find('input').element.value).toBe('稍后识别完的问题')
  })

  it('drops a late ASR result after chat close and reopen even if a new round starts', async () => {
    await mountChat()
    await clickMic()
    let resolveOld
    recorder.stop.mockReturnValueOnce(new Promise(resolve => { resolveOld = resolve }))
    const stoppingOld = clickMic()

    await wrapper.setProps({ modelValue: false })
    await wrapper.setProps({ modelValue: true })
    await clickMic()

    resolveOld({ text: '迟到的旧指令' })
    await stoppingOld
    await flushPromises()

    expect(api.stream).not.toHaveBeenCalled()
    expect(conversations.appendUser).not.toHaveBeenCalled()
    expect(wrapper.find('input').element.value).toBe('')

    recorder.stop.mockResolvedValueOnce({ text: '新一轮正常问题' })
    await clickMic()
    await flushPromises()
    expect(api.stream).toHaveBeenCalledOnce()
    expect(api.stream.mock.calls[0][0]).toBe('新一轮正常问题')
  })
})
