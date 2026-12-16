// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { agentChatStream } from './index'

function bodyFromChunks(chunks) {
  const encoder = new TextEncoder()
  let index = 0
  return {
    getReader() {
      return {
        async read() {
          if (index >= chunks.length) return { done: true, value: undefined }
          return { done: false, value: encoder.encode(chunks[index++]) }
        },
      }
    },
  }
}

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn())
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('agentChatStream abort and SSE framing', () => {
  it('passes the exact abort signal to fetch and parses frames split across chunks', async () => {
    const controller = new AbortController()
    const onDelta = vi.fn()
    const onDone = vi.fn()
    fetch.mockResolvedValueOnce({
      ok: true,
      body: bodyFromChunks([
        'event: delta\ndata: "你',
        '好"\n\nevent: delta\ndata: "，小伴"\n\n',
        'event: done\ndata: {"reply":"你好，小伴","steps":[]}\n\n',
      ]),
    })

    await agentChatStream('你好', 's1', null, true, { onDelta, onDone }, controller.signal)

    expect(fetch).toHaveBeenCalledOnce()
    const [url, options] = fetch.mock.calls[0]
    expect(String(url)).toContain('/agent/chat/stream')
    expect(options.method).toBe('POST')
    expect(options.signal).toBe(controller.signal)
    expect(JSON.parse(options.body)).toMatchObject({ message: '你好', session_id: 's1' })
    expect(onDelta.mock.calls.map(call => call[0])).toEqual(['你好', '，小伴'])
    expect(onDone).toHaveBeenCalledWith({ reply: '你好，小伴', steps: [] })
  })

  it('rejects with AbortError when the caller aborts before response headers', async () => {
    const controller = new AbortController()
    fetch.mockImplementationOnce((url, options) => new Promise((resolve, reject) => {
      options.signal.addEventListener('abort', () => {
        const err = new DOMException('The operation was aborted.', 'AbortError')
        reject(err)
      })
    }))

    const pending = agentChatStream('长文', 's1', null, true, {}, controller.signal)
    controller.abort()

    await expect(pending).rejects.toMatchObject({ name: 'AbortError' })
    expect(fetch).toHaveBeenCalledOnce()
  })

  it('rejects when the stream ends without done so the chat can handle an incomplete reply', async () => {
    fetch.mockResolvedValueOnce({
      ok: true,
      body: bodyFromChunks(['event: delta\ndata: "半句"\n\n']),
    })
    const onDelta = vi.fn()

    await expect(agentChatStream('长文', 's1', null, true, { onDelta }))
      .rejects.toThrow('stream ended without done')
    expect(onDelta).toHaveBeenCalledWith('半句')
  })
})
