// @vitest-environment happy-dom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { shallowMount, flushPromises } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { agentChat, agentChatStream } from '@/api'
import { runComputerAction } from '@/utils/computerAction'

// AgentChat 连带 Element Plus/工具模块首次动态导入在较慢机器上可能超过默认 5s。
// 20s 仍能捕获真正的挂载/事件死锁，同时避免把冷启动误判为功能超时。
vi.setConfig({ testTimeout: 20000, hookTimeout: 20000 })

const store = vi.hoisted(() => ({
  messages: [], sessions: [], activeId: 's1',
  init: vi.fn(), appendUser: vi.fn(), appendAssistant: vi.fn(), appendError: vi.fn(),
  appendLocalOnly: vi.fn((role, text, steps, sessionId) => ({ id: 'ph-test', role, text, steps, sessionId })),
  patchMessage: vi.fn(), removeMessage: vi.fn(),
  commitStreamedMessage: vi.fn((id, payload, sessionId) => {
    store.appendAssistant({ reply: payload.reply, steps: payload.steps || [] }, sessionId)
    return { id, ...payload }
  }),
  newSession: vi.fn(), deleteSession: vi.fn(), switchSession: vi.fn(),
}))

vi.mock('@/api', async (importOriginal) => ({
  ...(await importOriginal()),
  agentChat: vi.fn(), agentChatStream: vi.fn(),
  getLlmStatus: vi.fn(async () => ({ data: {} })),
  switchLlm: vi.fn(), readScreen: vi.fn(),
}))
vi.mock('@/composables/useRecorder', () => ({ useRecorder: () => ({
  startRecording: vi.fn(), stopRecording: vi.fn(), cancelRecording: vi.fn(), finishRecording: vi.fn(),
}) }))
vi.mock('@/composables/useSpeech', () => ({ useSpeech: () => ({ speak: vi.fn(), stop: vi.fn() }) }))
vi.mock('@/composables/usePageReader', () => ({ usePageReader: () => ({
  tryHandleCommand: vi.fn(() => false), deactivate: vi.fn(), handleReadPages: vi.fn(),
}) }))
vi.mock('@/utils/computerAction', () => ({ runComputerAction: vi.fn() }))
vi.mock('@/utils/eventChanges', () => ({ applyEventChanges: vi.fn(async () => true) }))
vi.mock('@/composables/useCue', () => ({ useCue: () => ({ tick: vi.fn(), success: vi.fn(), arrive: vi.fn(), fail: vi.fn() }) }))
vi.mock('@/composables/useReminder', () => ({ acknowledgeReminders: vi.fn() }))
vi.mock('@/stores/settings', () => ({ useSettingsStore: () => ({
  isCare: false, auditoryFeedback: false, msgReplay: false, confirmGate: false, setMode: vi.fn(),
}) }))
vi.mock('@/stores/conversations', () => ({ useConversationsStore: () => store }))
vi.mock('@/stores/calendar', () => ({ useCalendarStore: () => ({ reloadEvents: vi.fn(), voiceState: 'idle' }) }))

const ElButton = defineComponent({
  name: 'ElButton',
  props: { loading: Boolean, disabled: Boolean },
  template: '<button :disabled="disabled || loading"><slot /></button>',
})
const ElInput = defineComponent({
  name: 'ElInput',
  props: { modelValue: String },
  emits: ['update:modelValue'],
  template: '<input :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />',
})

let wrapper
beforeEach(() => {
  vi.clearAllMocks()
  store.activeId = 's1'
  store.messages = []
  store.init.mockResolvedValue(undefined)
  agentChat.mockResolvedValue({ data: { reply: '今天没有日程。', steps: [] } })
  // 组件已改用 SSE；测试仍复用 agentChat 的响应/拒绝模型，保持原有请求语义断言。
  agentChatStream.mockImplementation(async (message, sessionId, location, gate, handlers) => {
    const response = await agentChat(message, sessionId, location, gate)
    handlers?.onDone?.(response.data)
  })
  runComputerAction.mockResolvedValue({ reply: '已打开' })
  Object.defineProperty(navigator, 'geolocation', {
    configurable: true,
    value: { getCurrentPosition: vi.fn() },
  })
  window.electron = { chatSessionsChanged: vi.fn(), ensureBackendReady: vi.fn() }
})
afterEach(() => { wrapper?.unmount(); wrapper = null })

async function mountChat() {
  wrapper = shallowMount((await import('./AgentChat.vue')).default, {
    props: { modelValue: true },
    global: { stubs: { 'el-button': ElButton, 'el-input': ElInput } },
  })
  await flushPromises()
}

describe('AgentChat responsive request startup', () => {
  it('retries session initialization every time chat opens after an earlier failure', async () => {
    store.init.mockResolvedValueOnce(undefined)
    const Chat = (await import('./AgentChat.vue')).default
    wrapper = shallowMount(Chat, {
      props: { modelValue: false },
      global: { stubs: { 'el-button': ElButton, 'el-input': ElInput } },
    })
    await flushPromises()
    expect(store.init).toHaveBeenCalledTimes(1)

    await wrapper.setProps({ modelValue: true })
    await flushPromises()

    expect(store.init).toHaveBeenCalledTimes(2)
  })

  it('does not wait for geolocation before sending a schedule query', async () => {
    await mountChat()
    const input = wrapper.find('input')
    await input.setValue('查询今天的日程')
    await wrapper.vm.sendText()
    await flushPromises()

    expect(navigator.geolocation.getCurrentPosition).not.toHaveBeenCalled()
    expect(agentChat).toHaveBeenCalledWith('查询今天的日程', 's1', null, false)
    expect(store.appendUser).toHaveBeenCalledWith('查询今天的日程', 's1')
    expect(store.appendAssistant).toHaveBeenCalledWith(
      expect.objectContaining({ reply: '今天没有日程。' }), 's1')
  })

  it('recovers the backend but never automatically resends an unknown-outcome request', async () => {
    const connectionError = new Error('Network Error')
    agentChat.mockRejectedValue(connectionError)
    window.electron.ensureBackendReady.mockResolvedValue({ ok: true })
    await mountChat()
    await wrapper.find('input').setValue('我确认删除')
    await wrapper.vm.sendText()
    await flushPromises()

    expect(window.electron.ensureBackendReady).toHaveBeenCalledOnce()
    expect(agentChat).toHaveBeenCalledOnce()
    expect(store.appendError).toHaveBeenCalledWith(
      expect.stringContaining('是否已完成尚不确定'), 's1')
    expect(store.appendAssistant).not.toHaveBeenCalled()
  })

  it('does not retry a server error that may follow a confirmed write', async () => {
    const serverError = Object.assign(new Error('server error'), { response: { status: 500 } })
    agentChat.mockRejectedValue(serverError)
    window.electron.ensureBackendReady.mockResolvedValue({ ok: true })
    await mountChat()
    await wrapper.find('input').setValue('我确认删除')
    await wrapper.vm.sendText()
    await flushPromises()

    expect(agentChat).toHaveBeenCalledOnce()
    expect(window.electron.ensureBackendReady).not.toHaveBeenCalled()
    expect(store.appendError).toHaveBeenCalled()
  })

  it('binds the response to the originating session when another window changes it', async () => {
    let resolveChat
    agentChat.mockImplementation(() => new Promise(resolve => { resolveChat = resolve }))
    await mountChat()
    await wrapper.find('input').setValue('查询今天的日程')
    const sending = wrapper.vm.sendText()
    await flushPromises()

    store.activeId = 'other-session'
    resolveChat({ data: { reply: '原会话的回复', steps: [] } })
    await sending
    await flushPromises()

    expect(store.appendAssistant).toHaveBeenCalledWith(
      expect.objectContaining({ reply: '原会话的回复' }), 's1')
    expect(window.electron.chatSessionsChanged).toHaveBeenCalled()
  })

  it('rechecks session after computer action and event write-back awaits', async () => {
    let resolveAction
    runComputerAction.mockImplementation(() => new Promise(resolve => { resolveAction = resolve }))
    agentChat.mockResolvedValue({
      data: { reply: '正在打开', steps: [], computer_action: { action: 'open_notepad' } },
    })
    await mountChat()
    await wrapper.find('input').setValue('打开记事本')
    const sending = wrapper.vm.sendText()
    await flushPromises()

    store.activeId = 'new-session'
    resolveAction({ reply: '已打开记事本' })
    await sending
    await flushPromises()

    expect(store.appendAssistant).toHaveBeenCalledWith(
      expect.objectContaining({ reply: '已打开记事本' }), 's1')
    expect(store.appendAssistant).not.toHaveBeenCalledWith(expect.anything(), 'new-session')
    expect(window.electron.chatSessionsChanged).toHaveBeenCalled()
  })
})
