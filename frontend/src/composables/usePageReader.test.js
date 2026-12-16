// @vitest-environment happy-dom
import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({ summarizePage: vi.fn() }))
vi.mock('../api', () => ({ summarizePage: api.summarizePage }))

import { usePageReader } from './usePageReader'

describe('usePageReader session ownership', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.electron = {
      readPage: vi.fn(),
      closeReader: vi.fn(),
    }
  })

  it('does not append the closing hint after speech is preempted', async () => {
    const speak = vi.fn((text, voice, onEnd) => {
      if (text.includes('页面摘要')) onEnd?.({ interrupted: true, reason: 'external' })
      else onEnd?.({ interrupted: false })
    })
    const reader = usePageReader({ speak, stop: vi.fn(), canSpeak: () => true })
    window.electron.readPage.mockResolvedValue({ ok: true, text: 'body', segment: 'segment' })
    api.summarizePage.mockResolvedValue({ data: { reply: '【要点】页面摘要' } })

    await reader.handleReadPages(['https://example.com'], 'session-A')
    await reader.flush()

    expect(speak).toHaveBeenCalledOnce()
    expect(speak.mock.calls[0][0]).toContain('页面摘要')
  })

  it('keeps asynchronous page summaries in the requesting session', async () => {
    let resolvePage
    window.electron.readPage.mockImplementation(() => new Promise(resolve => {
      resolvePage = resolve
    }))
    api.summarizePage.mockResolvedValue({ data: { reply: '【要点】页面摘要' } })
    const pushMsg = vi.fn()
    const reader = usePageReader({
      speak: vi.fn(),
      stop: vi.fn(),
      pushMsg,
      canSpeak: () => false,
    })

    const handling = reader.handleReadPages(['https://example.com'], 'session-A')
    resolvePage({ ok: true, text: 'page body', segment: 'first paragraph' })
    await handling
    await reader.flush()

    expect(pushMsg).toHaveBeenCalledWith(
      'assistant', '好的，我打开页面读给你听……', [], 'session-A')
    expect(pushMsg).toHaveBeenCalledWith(
      'assistant', '【要点】页面摘要', [], 'session-A')
    expect(pushMsg).not.toHaveBeenCalledWith(
      expect.anything(), expect.anything(), expect.anything(), 'session-B')
  })
})
