// @vitest-environment happy-dom
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import SettingsPanel from './SettingsPanel.vue'
import { useSettingsStore } from '@/stores/settings'

const getNewsHotspots = vi.fn()
const speak = vi.fn(async () => {})
vi.mock('@/api', () => ({
  getNewsHotspots: (...args) => getNewsHotspots(...args),
}))
vi.mock('@/composables/useSpeech', () => ({
  useSpeech: () => ({ speak }),
}))
vi.mock('@/composables/useCue', () => ({
  useCue: () => ({ tick: vi.fn(), success: vi.fn() }),
}))

let wrapper
beforeEach(() => {
  localStorage.clear()
  getNewsHotspots.mockReset()
  speak.mockClear()
  setActivePinia(createPinia())
  document.body.innerHTML = ''
})
afterEach(() => {
  wrapper?.unmount()
  wrapper = null
  document.body.innerHTML = ''
})

function mountPanel() {
  wrapper = mount(SettingsPanel, {
    props: { modelValue: true },
    attachTo: document.body,
    global: {
      stubs: {
        'el-dialog': { template: '<div><slot /></div>' },
        'el-switch': {
          props: ['modelValue'],
          emits: ['change'],
          template: '<button class="switch-stub" @click="$emit(\'change\', !modelValue)">{{ modelValue ? "on" : "off" }}</button>',
        },
        'el-time-picker': {
          props: ['modelValue'],
          emits: ['update:modelValue'],
          template: '<input class="time-stub" :value="modelValue" @change="$emit(\'update:modelValue\', $event.target.value)" />',
        },
        'el-slider': { template: '<input class="slider-stub" />' },
        'el-button': {
          emits: ['click'],
          template: '<button class="button-stub" @click="$emit(\'click\')"><slot /></button>',
        },
      },
    },
  })
  return wrapper
}

describe('NewsSettings', () => {
  test('两个时间和开关写入 store；切换模式不重置', async () => {
    const w = mountPanel()
    const switches = w.findAll('.switch-stub')
    // 最后一个开关是时事热点（前面有无障碍项、简报）。
    const newsSwitch = switches.at(-1)
    await newsSwitch.trigger('click')
    const inputs = w.findAll('.time-stub')
    expect(inputs).toHaveLength(3) // 日程简报一个 + 新闻两个
    await inputs[1].setValue('07:20')
    await inputs[2].setValue('21:10')
    const raw = JSON.parse(localStorage.getItem('sx_settings_v1'))
    expect(raw.newsEnabled).toBe(true)
    expect(raw.newsTimes).toEqual(['07:20', '21:10'])

    const store = useSettingsStore()
    store.setMode('standard')
    expect(store.newsTimes).toEqual(['07:20', '21:10'])
    expect(store.newsEnabled).toBe(true)
  })

  test('点击立即播报只请求一次，展示来源并朗读正文', async () => {
    getNewsHotspots.mockResolvedValue({
      status: 'success',
      data: {
        text: '今天的时事热点。第一条，测试新闻。',
        items: [{ title: '测试新闻', summary: '事实', source_name: '示例网', url: 'https://example.com/news' }],
      },
    })
    const w = mountPanel()
    const preview = w.findAll('.button-stub').find((b) => b.text().includes('立即播报'))
    expect(preview).toBeTruthy()
    expect(getNewsHotspots).not.toHaveBeenCalled()
    await preview.trigger('click')
    await flushPromises()
    expect(getNewsHotspots).toHaveBeenCalledTimes(1)
    expect(speak).toHaveBeenCalledWith('今天的时事热点。第一条，测试新闻。')
    expect(document.querySelector('.news-sources a')?.href).toBe('https://example.com/news')
    expect(document.body.textContent).toContain('示例网')
  })

  test('接口失败显示后端安全原因，不调用朗读', async () => {
    getNewsHotspots.mockRejectedValue({ response: { data: { detail: { message: '联网搜索失败，请检查网络后稍后再试。' } } } })
    const w = mountPanel()
    const preview = w.findAll('.button-stub').find((b) => b.text().includes('立即播报'))
    await preview.trigger('click')
    await flushPromises()
    expect(speak).not.toHaveBeenCalled()
    expect(document.querySelector('.news-status.error')?.textContent).toContain('联网搜索失败')
  })
})
