// @vitest-environment happy-dom
// 回归测试：记忆面板必须按 {status, message, data} 包装解析后端响应。
// 2026-12-29 之前这里按裸数据解析，导致「全部记忆」永远是空的、搜索永远没结果、
// 状态行不显示、添加成功却提示 id=undefined。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises, enableAutoUnmount } from '@vue/test-utils'

const mocks = vi.hoisted(() => ({
  success: vi.fn(),
  error: vi.fn(),
  confirm: vi.fn(),
}))

vi.mock('element-plus', () => ({
  ElMessage: { success: mocks.success, error: mocks.error, warning: vi.fn(), info: vi.fn() },
  ElMessageBox: { confirm: mocks.confirm },
}))

import MemoryPanel from './MemoryPanel.vue'

enableAutoUnmount(afterEach)

const stubs = {
  'el-input': {
    props: ['modelValue'],
    emits: ['update:modelValue'],
    template: `<div class="input-wrap">
      <input :value="modelValue" @input="$emit('update:modelValue', $event.target.value)" />
      <slot name="append" />
    </div>`,
  },
  'el-button': {
    template: `<button @click="$emit('click', $event)"><slot /></button>`,
  },
  'el-select': { props: ['modelValue'], template: '<div class="select"><slot /></div>' },
  'el-option': { props: ['label', 'value'], template: '<div class="option" />' },
  'el-tabs': {
    props: ['modelValue'],
    emits: ['update:modelValue'],
    template: '<div class="tabs"><slot /></div>',
  },
  'el-tab-pane': { props: ['label', 'name'], template: '<div class="pane" :data-name="name">{{ label }}</div>' },
  'el-tag': { props: ['type'], template: '<span class="tag"><slot /></span>' },
}

function wrapped(data) {
  return { status: 'ok', message: '', data }
}

let calls = []

function stubFetch() {
  calls = []
  globalThis.fetch = vi.fn(async (url, opts = {}) => {
    const u = String(url)
    calls.push({ url: u, method: (opts.method || 'GET').toUpperCase() })
    if (u.includes('/memory/status')) {
      return { ok: true, json: async () => wrapped({
        total: 2, vector_count: 0, local_vector_count: 2, coverage: '2/2',
        vec_provider: 'local-bge-small-zh', min_sim: 0.4, db_path: 'C:/x/声行/calendar.db',
        backend: 'sqlite-vec (cosine)',
      }) }
    }
    if (u.includes('/memory/list')) {
      return { ok: true, json: async () => wrapped({
        total: 2,
        items: [
          { category: 'person', key: 'name', value: '龙泽俊' },
          { category: 'preference', key: 'seat', value: '靠窗' },
        ],
      }) }
    }
    if (u.includes('/memory/search')) {
      return { ok: true, json: async () => wrapped({
        query: '我叫什么名字',
        results: [{ category: 'person', key: 'name', value: '龙泽俊', cosine_dist: 0.545, similarity: 0.455, score: 0.7275 }],
      }) }
    }
    if (u.includes('/memory/add')) {
      return { ok: true, json: async () => wrapped({ id: 7, category: 'preference', key: '我喜欢', value: '我喜欢周杰伦' }) }
    }
    if (u.includes('/memory/reindex')) {
      return { ok: true, json: async () => wrapped({ reindexed: 2 }) }
    }
    throw new Error('unexpected url: ' + u)
  })
}

async function mountPanel() {
  const wrapper = mount(MemoryPanel, { global: { stubs } })
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  mocks.success.mockClear()
  mocks.error.mockClear()
  stubFetch()
})

describe('MemoryPanel 响应解析', () => {
  it('状态行显示记忆条数、语义向量覆盖与来源', async () => {
    const wrapper = await mountPanel()
    const status = wrapper.find('.mp-status')
    expect(status.exists()).toBe(true)
    expect(status.text()).toContain('2')
    expect(status.text()).toContain('2/2')
    expect(status.text()).toContain('本地语义模型')
  })

  it('全部记忆页签真的列出记忆（不再恒为空）', async () => {
    const wrapper = await mountPanel()
    await wrapper.findComponent('.tabs').vm.$emit('update:modelValue', 'list')
    await flushPromises()
    const items = wrapper.findAll('.mp-list-item')
    expect(items.length).toBe(2)
    expect(wrapper.text()).toContain('龙泽俊')
    expect(wrapper.text()).toContain('靠窗')
  })

  it('向量搜索返回结果并显示相似度', async () => {
    const wrapper = await mountPanel()
    const inputs = wrapper.findAll('.input-wrap input')
    await inputs[1].setValue('我叫什么名字')
    const searchBtn = wrapper.findAll('button').find(b => b.text().includes('搜索'))
    await searchBtn.trigger('click')
    await flushPromises()
    const results = wrapper.findAll('.mp-result')
    expect(results.length).toBe(1)
    expect(results[0].text()).toContain('龙泽俊')
    expect(results[0].find('.mp-score-num').text()).toBe('0.46')
  })

  it('添加记忆后提示真实主键 id', async () => {
    const wrapper = await mountPanel()
    const inputs = wrapper.findAll('.input-wrap input')
    await inputs[0].setValue('我喜欢周杰伦')
    const addBtn = wrapper.findAll('button').find(b => b.text().includes('➕'))
    await addBtn.trigger('click')
    await flushPromises()
    expect(mocks.success).toHaveBeenCalled()
    expect(String(mocks.success.mock.calls[0][0])).toContain('id=7')
  })

  it('重建向量按钮调用 /memory/reindex 并提示条数', async () => {
    const wrapper = await mountPanel()
    const btn = wrapper.findAll('button').find(b => b.text().includes('重建向量'))
    await btn.trigger('click')
    await flushPromises()
    expect(calls.some(c => c.url.includes('/memory/reindex') && c.method === 'POST')).toBe(true)
    expect(String(mocks.success.mock.calls[0][0])).toContain('2')
  })
})
