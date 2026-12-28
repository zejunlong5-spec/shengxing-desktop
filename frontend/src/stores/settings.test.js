import { describe, it, expect, beforeEach } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useSettingsStore } from './settings'

function mockStorage(raw) {
  const data = raw ? { sx_settings_v1: raw } : {}
  globalThis.localStorage = {
    getItem: (k) => (k in data ? data[k] : null),
    setItem: (k, v) => { data[k] = String(v) },
    removeItem: (k) => { delete data[k] },
  }
  return data
}

describe('settings 默认值与首启', () => {
  beforeEach(() => { setActivePinia(createPinia()) })

  it('全新安装：默认朗读音量非静音、未完成首启引导', () => {
    mockStorage(null)
    const s = useSettingsStore()
    expect(s.speechVolume).toBe(80)
    expect(s.onboarded).toBe(false)
  })

  it('老存档：已保存音量不受影响、不弹首启引导', () => {
    mockStorage(JSON.stringify({ mode: 'standard', speechVolume: 30 }))
    const s = useSettingsStore()
    expect(s.speechVolume).toBe(30)
    expect(s.onboarded).toBe(true)
  })

  it('切安心模式时音量为 0 恢复到 80，标准模式不擅自改', () => {
    mockStorage(JSON.stringify({ mode: 'standard', speechVolume: 0, onboarded: true }))
    const s = useSettingsStore()
    s.setMode('standard')
    expect(s.speechVolume).toBe(0)
    s.setMode('care')
    expect(s.speechVolume).toBe(80)
  })

  it('首启选择安心模式后只出现一次', () => {
    mockStorage(null)
    const s = useSettingsStore()
    s.completeOnboarding('care')
    expect(s.mode).toBe('care')
    expect(s.minimalHome).toBe(true)
    expect(s.onboarded).toBe(true)
  })
})
