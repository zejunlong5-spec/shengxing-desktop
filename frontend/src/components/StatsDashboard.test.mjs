// @vitest-environment happy-dom
// I-13 / TR-I-13.2：组件挂载实测，覆盖打开、真实数据、空态、失败不白屏、
// 关闭按钮、Esc 退出与页面隐藏暂停/恢复轮询。
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { nextTick } from 'vue'

import StatsDashboard from './StatsDashboard.vue'

const getStatsOverview = vi.fn()
vi.mock('@/api', () => ({
  getStatsOverview: (...args) => getStatsOverview(...args),
}))

const SAMPLE = {
  generated_at: '2026-12-10 10:00:00',
  events: { total: 120, today: 4, this_week: 18, this_month: 42 },
  voice: {
    total: 300, success: 270, success_rate: 90, avg_latency_ms: 1234,
    avg_confidence: 0.91, llm_count: 160, rule_count: 110,
    by_intent: [{ intent: 'add', count: 20 }, { intent: 'query', count: 10 }],
    daily: [{ date: '12-04', count: 3 }, { date: '12-05', count: 5 }],
  },
  system: {
    stations: 5000, db_size_kb: 2048, uptime_seconds: 3661,
    llm_configured: true, asr_backend: 'vosk', asr_configured: true,
  },
}

let wrapper
beforeEach(() => {
  getStatsOverview.mockReset()
  document.body.innerHTML = ''
})
afterEach(() => {
  wrapper?.unmount()
  wrapper = null
  document.body.innerHTML = ''
})

// 组件把内容 Teleport 到 body，断言一律走 document。
const bodyText = () => document.body.textContent || ''
const q = (sel) => document.querySelector(sel)
const qAll = (sel) => document.querySelectorAll(sel)

function mountOpen() {
  wrapper = mount(StatsDashboard, {
    props: { modelValue: true },
    attachTo: document.body,
  })
  return wrapper
}

describe('StatsDashboard 挂载行为', () => {
  test('打开即请求并渲染真实数据，状态为实时有效', async () => {
    getStatsOverview.mockResolvedValue({ status: 'success', data: SAMPLE })
    mountOpen()
    await flushPromises()
    await nextTick()

    expect(getStatsOverview).toHaveBeenCalledTimes(1)
    expect(q('h2')?.textContent).toBe('实时成果数据大屏')
    expect(bodyText()).toContain('120') // 总日程
    expect(bodyText()).toContain('请求处理成功率')
    expect(bodyText()).toContain('近 7 天成功记录的语音请求')
    expect(bodyText()).toContain('非 ASR 汉字准确率')
    expect(q('.live-state')?.textContent).toContain('已获取本机数据')
  })

  test('空 overview 不白屏：布局完整、数值安全归零', async () => {
    getStatsOverview.mockResolvedValue({ data: {} })
    mountOpen()
    await flushPromises()
    await nextTick()

    expect(q('.stats-screen')).toBeTruthy()
    expect(q('.error-banner')).toBeNull()
    expect(qAll('.kpi-card').length).toBe(6)
    expect(bodyText()).not.toContain('NaN')
    expect(bodyText()).not.toContain('undefined')
  })

  test('请求失败不白屏：错误条出现但标题与布局保留', async () => {
    getStatsOverview.mockRejectedValue(new Error('network down'))
    mountOpen()
    await flushPromises()
    await nextTick()

    expect(q('.error-banner')).toBeTruthy()
    expect(bodyText()).toContain('统计数据同步失败')
    expect(q('h2')?.textContent).toBe('实时成果数据大屏')
    expect(q('.stats-body')).toBeTruthy()
  })

  test('点击关闭按钮触发 update:modelValue=false 与 close', async () => {
    getStatsOverview.mockResolvedValue({ data: SAMPLE })
    mountOpen()
    await flushPromises()
    await nextTick()

    q('.close-button')?.click()
    await nextTick()
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([false])
    expect(wrapper.emitted('close')).toBeTruthy()
  })

  test('按下 Esc 关闭大屏', async () => {
    getStatsOverview.mockResolvedValue({ data: SAMPLE })
    mountOpen()
    await flushPromises()

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await nextTick()
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([false])
  })

  test('页面隐藏时暂停请求，重新可见后恢复', async () => {
    getStatsOverview.mockResolvedValue({ data: SAMPLE })
    mountOpen()
    await flushPromises()
    expect(getStatsOverview).toHaveBeenCalledTimes(1)

    Object.defineProperty(document, 'hidden', { value: true, configurable: true })
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    expect(getStatsOverview).toHaveBeenCalledTimes(1) // 隐藏时不发请求

    Object.defineProperty(document, 'hidden', { value: false, configurable: true })
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    expect(getStatsOverview).toHaveBeenCalledTimes(2) // 恢复可见后补发
  })
})
