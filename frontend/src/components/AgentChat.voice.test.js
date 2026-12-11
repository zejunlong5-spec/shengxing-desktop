// @vitest-environment happy-dom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { shallowMount, flushPromises } from '@vue/test-utils'
import { defineComponent } from 'vue'

const recorder = vi.hoisted(() => ({
  start: vi.fn(), stop: vi.fn(), cancel: vi.fn(), finish: vi.fn(),
  calendar: { voiceState: 'idle' },
}))

vi.mock('@/api', () => ({
  agentChat: vi.fn(), getLlmStatus: vi.fn(async () => ({ data: {} })),
  switchLlm: vi.fn(), readScreen: vi.fn(),
}))
vi.mock('@/composables/useRecorder', () => ({
  useRecorder: () => ({
    startRecording: recorder.start,
    stopRecording: recorder.stop,
    cancelRecording: recorder.cancel,
    finishRecording: recorder.finish,
  }),
}))
vi.mock('@/composables/useSpeech', () => ({ useSpeech: () => ({ speak: vi.fn(), stop: vi.fn() }) }))
vi.mock('@/composables/usePageReader', () => ({ usePageReader: () => ({
  tryHandleCommand: vi.fn(() => false), deactivate: vi.fn(), handleReadPages: vi.fn(),
}) }))
vi.mock('@/composables/useCue', () => ({ useCue: () => ({ tick: vi.fn(), success: vi.fn(), arrive: vi.fn(), fail: vi.fn() }) }))
vi.mock('@/composables/useReminder', () => ({ acknowledgeReminders: vi.fn() }))
vi.mock('@/stores/settings', () => ({ useSettingsStore: () => ({
  isCare: false, auditoryFeedback: false, msgReplay: false, confirmGate: false, setMode: vi.fn(),
}) }))
vi.mock('@/stores/conversations', () => ({ useConversationsStore: () => ({
  messages: [], sessions: [], activeId: 's1', init: vi.fn(async () => {}), appendUser: vi.fn(),
  appendAssistant: vi.fn(), appendError: vi.fn(), newSession: vi.fn(), deleteSession: vi.fn(),
}) }))
vi.mock('@/stores/calendar', () => ({
  useCalendarStore: () => ({ reloadEvents: vi.fn(), ...recorder.calendar }),
}))

const ElButton = defineComponent({
  name: 'ElButton',
  props: { loading: Boolean, disabled: Boolean, type: String },
  emits: ['click'],
  template: '<button :disabled="disabled || loading" @click="$emit(\'click\')"><slot /></button>',
})

let wrapper
beforeEach(() => {
  recorder.start.mockReset()
  recorder.stop.mockReset()
  recorder.cancel.mockReset()
  recorder.finish.mockReset()
  recorder.start.mockResolvedValue({})
  recorder.stop.mockResolvedValue({ text: '' })
  recorder.calendar.voiceState = 'idle'
})
afterEach(() => { wrapper?.unmount(); wrapper = null })

describe('AgentChat voice button', () => {
  it('keeps the stop button clickable while recording and resets after empty ASR', async () => {
    wrapper = shallowMount((await import('./AgentChat.vue')).default, {
      props: { modelValue: true },
      global: { stubs: { 'el-button': ElButton } },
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
})
