// @vitest-environment happy-dom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { shallowMount, flushPromises } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { getLlmStatus, switchLlm } from '@/api'

// 首次动态导入完整聊天组件的冷启动可能超过 5s；保留 20s 死锁保护。
vi.setConfig({ testTimeout: 20000, hookTimeout: 20000 })

const settings = vi.hoisted(() => ({
  isCare: false, auditoryFeedback: false, msgReplay: false,
  confirmGate: false, setMode: vi.fn(),
}))

const store = vi.hoisted(() => ({
  messages: [], sessions: [], activeId: 's1',
  init: vi.fn(async () => {}), appendUser: vi.fn(), appendAssistant: vi.fn(),
  appendError: vi.fn(), newSession: vi.fn(), deleteSession: vi.fn(),
  switchSession: vi.fn(async () => {}),
}))

vi.mock('@/api', async (importOriginal) => ({
  ...(await importOriginal()),
  agentChat: vi.fn(), getLlmStatus: vi.fn(async () => ({ data: {} })),
  switchLlm: vi.fn(), readScreen: vi.fn(),
}))
vi.mock('@/composables/useRecorder', () => ({
  useRecorder: () => ({
    startRecording: vi.fn(), stopRecording: vi.fn(async () => ({ text: '' })),
    cancelRecording: vi.fn(), finishRecording: vi.fn(),
  }),
}))
vi.mock('@/composables/useSpeech', () => ({ useSpeech: () => ({ speak: vi.fn(), stop: vi.fn() }) }))
vi.mock('@/composables/usePageReader', () => ({ usePageReader: () => ({
  tryHandleCommand: vi.fn(() => false), deactivate: vi.fn(), handleReadPages: vi.fn(),
}) }))
vi.mock('@/composables/useCue', () => ({ useCue: () => ({ tick: vi.fn(), success: vi.fn(), arrive: vi.fn(), fail: vi.fn() }) }))
vi.mock('@/composables/useReminder', () => ({ acknowledgeReminders: vi.fn() }))
vi.mock('@/stores/settings', () => ({ useSettingsStore: () => settings }))
vi.mock('@/stores/conversations', () => ({ useConversationsStore: () => store }))
vi.mock('@/stores/calendar', () => ({ useCalendarStore: () => ({
  voiceState: 'idle', reloadEvents: vi.fn(),
}) }))

const ElButton = defineComponent({
  name: 'ElButton',
  props: { loading: Boolean, disabled: Boolean },
  template: '<button :disabled="disabled || loading"><slot /></button>',
})

let wrapper
beforeEach(() => {
  settings.isCare = false
  // providers+models 与真实后端白名单响应同构：modelOptions 会拆出
  // “供应商|模型”复合选项，currentModelKey 回显也用同一复合 key。
  getLlmStatus.mockResolvedValue({
    data: {
      current: 'zhipu', model: 'glm-test', available: ['zhipu', 'deepseek'],
      providers: [
        { name: 'zhipu', configured: true, models: ['glm-test'] },
        { name: 'deepseek', configured: true, models: ['deepseek-test'] },
      ],
    },
  })
  switchLlm.mockResolvedValue({
    data: {
      current: 'deepseek', model: 'deepseek-test', available: ['zhipu', 'deepseek'],
      providers: [
        { name: 'zhipu', configured: true, models: ['glm-test'] },
        { name: 'deepseek', configured: true, models: ['deepseek-test'] },
      ],
    },
  })
  store.sessions = [
    { id: 's1', title: '第一个会话' },
    { id: 's2', title: '第二个会话' },
  ]
  store.activeId = 's1'
  store.messages = []
  store.switchSession.mockClear()
})
afterEach(() => { wrapper?.unmount(); wrapper = null })

describe('AgentChat session keyboard access', () => {
  it('uses a real button for each session and switches with Enter', async () => {
    wrapper = shallowMount((await import('./AgentChat.vue')).default, {
      props: { modelValue: true },
      global: {
        stubs: {
          'el-button': ElButton,
          'el-popconfirm': { template: '<div><slot name="reference" /></div>' },
        },
      },
    })
    await flushPromises()

    const second = wrapper.findAll('.session-switch').find(b => b.text() === '第二个会话')
    expect(second).toBeTruthy()
    expect(second.attributes('aria-current')).toBeUndefined()
    second.element.focus()
    await second.trigger('keydown.enter')
    await second.trigger('click')

    expect(store.switchSession).toHaveBeenCalledWith('s2')
    expect(second.element.tagName).toBe('BUTTON')
    expect(wrapper.find('.session-del').attributes('aria-label')).toBe('删除这个对话')
  })
})

describe('AgentChat model selector in standard and care modes', () => {
  async function mountChat() {
    wrapper = shallowMount((await import('./AgentChat.vue')).default, {
      props: { modelValue: true },
      global: {
        stubs: {
          'el-button': ElButton,
          'el-select': defineComponent({
            name: 'ElSelect',
            props: { modelValue: String },
            template: '<select class="model-select-stub" :value="modelValue"><slot /></select>',
          }),
          'el-option': defineComponent({
            name: 'ElOption',
            props: { label: String, value: String, disabled: Boolean },
            template: '<option :value="value" :disabled="disabled">{{ label }}</option>',
          }),
          'el-popconfirm': { template: '<div><slot name="reference" /></div>' },
        },
      },
    })
    await flushPromises()
  }

  it.each([false, true])('keeps the same model selector visible when isCare=%s', async (isCare) => {
    settings.isCare = isCare
    await mountChat()

    const bar = wrapper.find('.model-bar')
    const select = wrapper.find('.model-select-stub')
    expect(bar.exists()).toBe(true)
    expect(select.exists()).toBe(true)
    expect(select.element.value).toBe('zhipu|glm-test')
    expect(wrapper.findAll('option').map(o => o.text())).toEqual(['智谱 · glm-test', 'DeepSeek · deepseek-test'])
    expect(wrapper.find('.model-id').exists()).toBe(!isCare)
  })

  it('switches provider through the existing API without creating a session or sending a message', async () => {
    settings.isCare = true
    await mountChat()
    store.newSession.mockClear()
    store.appendUser.mockClear()

    await wrapper.findComponent({ name: 'ElSelect' }).vm.$emit('change', 'deepseek')
    await flushPromises()

    expect(switchLlm).toHaveBeenCalledWith('deepseek', undefined)
    expect(wrapper.find('.model-select-stub').element.value).toBe('deepseek|deepseek-test')
    expect(store.newSession).not.toHaveBeenCalled()
    expect(store.appendUser).not.toHaveBeenCalled()
    expect(store.switchSession).not.toHaveBeenCalled()
  })

  it('hides unconfigured providers from the switcher', async () => {
    getLlmStatus.mockResolvedValue({
      data: {
        current: 'zhipu', model: 'glm-test', available: [], current_configured: false,
        providers: [
          { name: 'zhipu', configured: false },
          { name: 'deepseek', configured: true, models: ['deepseek-test'] },
          { name: 'qwen', configured: false },
        ],
      },
    })
    await mountChat()

    // 未配置 Key 的供应商（zhipu/qwen）不进下拉，只显示已配置的 deepseek
    expect(wrapper.findAll('option').map(o => o.text())).toEqual(['DeepSeek · deepseek-test'])
    expect(wrapper.find('.model-bar').exists()).toBe(true)
    expect(wrapper.find('.model-select-stub').exists()).toBe(true)
  })

  it('retries model status when chat is reopened after a cold-start failure', async () => {
    getLlmStatus.mockRejectedValueOnce(new Error('backend not ready'))
    await mountChat()
    expect(wrapper.find('.model-bar').exists()).toBe(false)

    await wrapper.setProps({ modelValue: false })
    getLlmStatus.mockResolvedValueOnce({
      data: {
        current: 'zhipu', model: 'glm-test', available: ['zhipu'],
        providers: [{ name: 'zhipu', configured: true, models: ['glm-test'] }],
      },
    })
    await wrapper.setProps({ modelValue: true })
    await flushPromises()

    expect(getLlmStatus).toHaveBeenCalledTimes(2)
    expect(wrapper.find('.model-bar').exists()).toBe(true)
    expect(wrapper.find('.model-select-stub').element.value).toBe('zhipu|glm-test')
  })

  it('does not let a stale status response overwrite a completed provider switch', async () => {
    getLlmStatus.mockResolvedValueOnce({
      data: {
        current: 'zhipu', model: 'glm-test', available: ['zhipu', 'deepseek'],
        providers: [
          { name: 'zhipu', configured: true, models: ['glm-test'] },
          { name: 'deepseek', configured: true, models: ['deepseek-test'] },
        ],
      },
    })
    await mountChat()
    await wrapper.setProps({ modelValue: false })
    let resolveStatus
    getLlmStatus.mockReturnValueOnce(new Promise(resolve => { resolveStatus = resolve }))
    await wrapper.setProps({ modelValue: true })

    await wrapper.findComponent({ name: 'ElSelect' }).vm.$emit('change', 'deepseek')
    await flushPromises()
    expect(wrapper.find('.model-select-stub').element.value).toBe('deepseek|deepseek-test')

    resolveStatus({
      data: { current: 'zhipu', model: 'stale', available: ['zhipu', 'deepseek'] },
    })
    await flushPromises()

    expect(wrapper.find('.model-select-stub').element.value).toBe('deepseek|deepseek-test')
    expect(switchLlm).toHaveBeenCalledTimes(1)
  })
})
