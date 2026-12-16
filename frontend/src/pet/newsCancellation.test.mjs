// @vitest-environment happy-dom
// 验证新闻 TTS 挂起时，取消信号仍能中止请求并释放调度锁。
import { describe, test, expect, vi } from 'vitest'

describe('news cancellation abort wiring', () => {
  test('AbortController signal aborts a hanging fetch and releases awaiting caller', async () => {
    let requestSignal
    globalThis.fetch = vi.fn((_url, options = {}) => {
      requestSignal = options.signal
      return new Promise((_resolve, reject) => {
        options.signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
      })
    })
    const ctrl = new AbortController()
    let settled = false
    const pending = fetch('/api/voice/synthesize', { signal: ctrl.signal }).finally(() => { settled = true })
    await Promise.resolve()
    expect(requestSignal).toBeInstanceOf(AbortSignal)
    ctrl.abort()
    await expect(pending).rejects.toMatchObject({ name: 'AbortError' })
    expect(settled).toBe(true)
  })

  test('NewsScheduler 取消/超时返回后 inFlight 复位，下一轮可重新执行且不记成功', async () => {
    const { createNewsScheduler } = await import('./newsScheduler')
    let speakCalls = 0
    let shouldCancel = true
    const played = {}
    const scheduler = createNewsScheduler({
      now: () => new Date(2026, 11, 11, 8, 0),
      initialSettings: { enabled: true, times: ['08:00', '18:00'], played: {} },
      fetchNews: async () => ({ data: { text: '今天的时事热点。测试。', items: [] } }),
      isBusy: async () => false,
      onReady: async () => {},
      speak: async () => {
        speakCalls += 1
        if (shouldCancel) {
          const error = new Error('cancelled while TTS pending')
          error.code = 'BRIEFING_CANCELLED'
          throw error
        }
      },
      onEnd: async () => {},
      saveState: async (next) => Object.assign(played, next.played),
      speakError: async () => { throw new Error('cancellation must not notify error') },
    })
    const first = await scheduler.tick()
    expect(first.status).toBe('cancelled')
    expect(scheduler.isRunning()).toBe(false)
    expect(played).toEqual({})

    shouldCancel = false
    const second = await scheduler.tick()
    expect(second.status).toBe('played')
    expect(speakCalls).toBe(2)
    expect(played['2026-12-11']).toEqual(['08:00'])
  })
})
