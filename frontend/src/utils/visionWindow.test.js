import { describe, it, expect, vi } from 'vitest'
import { normalizeVisionTab, openVisionWindow } from './visionWindow'

describe('视觉识别独立窗口打开策略', () => {
  it('页签只接受 sign / face / qr，其它值回落手语', () => {
    expect(normalizeVisionTab('sign')).toBe('sign')
    expect(normalizeVisionTab('face')).toBe('face')
    expect(normalizeVisionTab('qr')).toBe('qr')
    expect(normalizeVisionTab(undefined)).toBe('sign')
    expect(normalizeVisionTab('evil')).toBe('sign')
  })

  it('桌面端走独立窗口：不触发主窗口弹窗回退', () => {
    const openVisionWindowBridge = vi.fn().mockResolvedValue({ ok: true })
    const fallback = vi.fn()
    const used = openVisionWindow('face', fallback, { openVisionWindow: openVisionWindowBridge })
    expect(used).toBe(true)
    expect(openVisionWindowBridge).toHaveBeenCalledWith('face')
    expect(fallback).not.toHaveBeenCalled()
  })

  it('浏览器/无桥接时回退弹窗，并规范化页签', () => {
    const fallback = vi.fn()
    expect(openVisionWindow('face', fallback, null)).toBe(false)
    expect(fallback).toHaveBeenCalledWith('face')
    const fallback2 = vi.fn()
    expect(openVisionWindow('xxx', fallback2, {})).toBe(false)
    expect(fallback2).toHaveBeenCalledWith('sign')
  })

  it('桥接同步抛错时仍回退弹窗，避免点了没反应', () => {
    const fallback = vi.fn()
    const used = openVisionWindow('sign', fallback, { openVisionWindow: () => { throw new Error('ipc dead') } })
    expect(used).toBe(false)
    expect(fallback).toHaveBeenCalledWith('sign')
  })
})