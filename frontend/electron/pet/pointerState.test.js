import { describe, it, expect, vi } from 'vitest'
import { createPetHoverReporter } from './pointerState'

describe('createPetHoverReporter', () => {
  it('首次进入和离开只在状态变化时上报', () => {
    const report = vi.fn()
    const hover = createPetHoverReporter(report)
    expect(hover.update(true)).toBe(true)
    expect(hover.update(true)).toBe(false)
    expect(hover.update(false)).toBe(true)
    expect(hover.update(false)).toBe(false)
    expect(report.mock.calls).toEqual([[true], [false]])
  })

  it('隐藏重置后，重新显示时同一悬停位置仍会重新上报', () => {
    const report = vi.fn()
    const hover = createPetHoverReporter(report)
    hover.update(true)
    hover.reset()
    expect(hover.over).toBe(false)
    expect(report.mock.calls.at(-1)).toEqual([false])

    // 鼠标在重新显示后再次进入头像；即使坐标与隐藏前相同，也必须发送 true。
    expect(hover.update(true)).toBe(true)
    expect(report.mock.calls.at(-1)).toEqual([true])
    expect(report.mock.calls.map(call => call[0])).toEqual([true, false, true])
  })
})
