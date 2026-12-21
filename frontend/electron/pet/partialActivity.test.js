import { describe, expect, test } from 'vitest'

import { createPartialActivityGuard } from './partialActivity.js'

describe('partialActivity 文本增长守卫', () => {
  test('最近文本增长时，首次能量停录会被短暂暂缓', () => {
    const g = createPartialActivityGuard()
    g.observe('今天天气怎么样', 1000)
    g.observe('今天天气怎么样我想', 1700)

    expect(g.shouldHoldStop({ now: 2600, silenceStart: 2400 })).toBe(true)
    expect(g.shouldHoldStop({ now: 4300, silenceStart: 2400 })).toBe(false)
  })

  test('第一次有效转写可作为最近语音活动，不依赖第二次文本增长', () => {
    const g = createPartialActivityGuard()
    g.observe('今天天气怎么样', 1800)
    expect(g.shouldHoldStop({ now: 2700, silenceStart: 2400 })).toBe(true)
  })

  test('没有新文本且没有在途请求时不暂缓', () => {
    const g = createPartialActivityGuard()
    g.observe('今天天气怎么样', 1000)
    g.observe('今天天气怎么样', 1800)

    expect(g.shouldHoldStop({ now: 4000, silenceStart: 2400 })).toBe(false)
  })

  test('在途识别请求给一次等待，但不会无限续期', () => {
    const g = createPartialActivityGuard()
    expect(g.shouldHoldStop({
      now: 3000, silenceStart: 2400, partialInFlight: true,
    })).toBe(true)
    expect(g.shouldHoldStop({
      now: 4700, silenceStart: 2400, partialInFlight: true,
    })).toBe(false)
  })

  test('同一停顿内持续增长可续期，但总宽限不超过 maxHoldMs', () => {
    const g = createPartialActivityGuard({ waitMs: 1600, maxHoldMs: 4000 })
    g.observe('开场', 1000)
    g.observe('第一段内容', 2500)
    expect(g.shouldHoldStop({ now: 2600, silenceStart: 2400 })).toBe(true)

    g.observe('第一段内容还有第二段', 3500)
    expect(g.shouldHoldStop({ now: 3600, silenceStart: 2400 })).toBe(true)

    g.observe('第一段内容还有第二段以及第三段', 4800)
    expect(g.shouldHoldStop({ now: 4900, silenceStart: 2400 })).toBe(true)

    expect(g.shouldHoldStop({ now: 6700, silenceStart: 2400 })).toBe(false)
  })

  test('新的停顿重新获得宽限；reset 清空滑动窗口与状态', () => {
    const g = createPartialActivityGuard()
    g.observe('初始文本', 500)
    g.observe('明天的日程', 1000)
    expect(g.shouldHoldStop({ now: 1100, silenceStart: 900 })).toBe(true)

    g.observe('明天的日程还有', 5000)
    expect(g.shouldHoldStop({ now: 5100, silenceStart: 4800 })).toBe(true)

    g.reset()
    expect(g.shouldHoldStop({ now: 9000, silenceStart: 8900 })).toBe(false)
  })

  test('4 秒滑动窗口丢掉旧前缀时，仍能识别新增后缀', () => {
    const g = createPartialActivityGuard({ minNewChars: 2 })
    g.observe('一二三四五六七八九十', 1000)
    const result = g.observe('五六七八九十今天天气', 1800)
    expect(result.grew).toBe(true)
    expect(result.newChars).toBe(4)
  })

  test('文本持续 1.8 秒未增长且结果新鲜时才允许 ASR 辅助端点', () => {
    const g = createPartialActivityGuard()
    g.observe('明天的日程', 1000)
    expect(g.isStable({ now: 2500, lastResultAt: 1800 })).toBe(false)
    expect(g.isStable({ now: 2900, lastResultAt: 2800 })).toBe(true)
    expect(g.isStable({ now: 7000, lastResultAt: 2800 })).toBe(false)

    g.observe('明天的日程还有', 3000)
    expect(g.isStable({ now: 3500, lastResultAt: 3400 })).toBe(false)
  })

  test('ASR 辅助停录可要求再确认一轮，但仍受总宽限限制', () => {
    const g = createPartialActivityGuard()
    g.observe('完整指令', 1000)
    expect(g.shouldHoldStop({
      now: 3000, silenceStart: 2800, confirmAsr: true,
    })).toBe(true)
    expect(g.shouldHoldStop({
      now: 4700, silenceStart: 2800, confirmAsr: true,
    })).toBe(false)
  })

  test('空文本不会清空上一次有效文本，也不会制造增长', () => {
    const g = createPartialActivityGuard()
    g.observe('明天的日程', 1000)
    const r = g.observe('', 1800)
    expect(r.grew).toBe(false)
    expect(g.getState().lastText).toBe('明天的日程')
  })
})
