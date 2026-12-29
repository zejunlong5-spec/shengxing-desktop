import { describe, expect, it, vi } from 'vitest'

import {
  AgentStreamError, consumeAgentChatStream, parseSseFrame,
} from './chatStream'

function chunksResponse(chunks, { status = 200, ok = true, body = true } = {}) {
  let i = 0
  const enc = new TextEncoder()
  return {
    status,
    ok,
    body: body ? {
      getReader() {
        return {
          async read() {
            if (i >= chunks.length) return { done: true, value: undefined }
            const c = chunks[i++]
            return { done: false, value: typeof c === 'string' ? enc.encode(c) : c }
          },
          cancel: vi.fn(async () => {}),
        }
      },
    } : null,
  }
}

describe('parseSseFrame', () => {
  it('parses delta / done / error frames and ignores comments', () => {
    expect(parseSseFrame('event: delta\ndata: "你好"')).toEqual({ event: 'delta', data: '你好' })
    expect(parseSseFrame('event: done\ndata: {"reply":"好","steps":[]}')).toEqual({
      event: 'done', data: { reply: '好', steps: [] },
    })
    expect(parseSseFrame(': ping')).toBeNull()
    expect(parseSseFrame('event: delta\ndata: not-json')).toBeNull()
    expect(parseSseFrame('')).toBeNull()
  })
})

describe('consumeAgentChatStream', () => {
  it('posts to /agent/chat/stream and returns done result while forwarding deltas split across chunks', async () => {
    const fetchImpl = vi.fn(async () => chunksResponse([
      'event: delta\ndata: "你',
      '好"\n\nevent: delta\ndata: "，小伴"\n\n',
      'event: done\ndata: {"reply":"你好，小伴","steps":[{"tool":"x"}],"read_pages":[]}\n\n',
    ]))
    const deltas = []
    const result = await consumeAgentChatStream({
      apiBase: 'http://127.0.0.1:8000/api',
      body: { message: '你好', session_id: 's1' },
      fetchImpl,
      onDelta: d => deltas.push(d),
    })

    expect(fetchImpl).toHaveBeenCalledOnce()
    const [url, options] = fetchImpl.mock.calls[0]
    expect(url).toBe('http://127.0.0.1:8000/api/agent/chat/stream')
    expect(options.method).toBe('POST')
    expect(JSON.parse(options.body)).toEqual({ message: '你好', session_id: 's1', confirm_gate: true })
    expect(deltas).toEqual(['你好', '，小伴'])
    expect(result).toEqual({ reply: '你好，小伴', steps: [{ tool: 'x' }], read_pages: [] })
  })

  it('decodes multi-byte UTF-8 characters split across network chunks', async () => {
    const enc = new TextEncoder()
    const bytes = enc.encode('event: delta\ndata: "小伴"\n\nevent: done\ndata: {"reply":"小伴"}\n\n')
    // 在每个汉字字节中间切断（首帧 data 里的 UTF-8 多字节被拆开）
    const cut = 24
    const fetchImpl = vi.fn(async () => chunksResponse([bytes.slice(0, cut), bytes.slice(cut)]))
    const deltas = []
    const result = await consumeAgentChatStream({
      apiBase: '/api', body: { message: 'x', session_id: 's' }, fetchImpl, onDelta: d => deltas.push(d),
    })
    expect(deltas).toEqual(['小伴'])
    expect(result).toEqual({ reply: '小伴' })
  })

  it('handles CRLF frame separators and accepts a done payload wrapped in data', async () => {
    const fetchImpl = vi.fn(async () => chunksResponse([
      'event: done\r\ndata: {"data":{"reply":"包了一层","steps":[]}}\r\n\r\n',
    ]))
    const result = await consumeAgentChatStream({ apiBase: '/api', body: {}, fetchImpl })
    expect(result).toEqual({ reply: '包了一层', steps: [] })
  })

  it('prefers authoritative reply in done over streamed text and tolerates bad frames', async () => {
    const fetchImpl = vi.fn(async () => chunksResponse([
      'event: delta\ndata: "草稿"\n\n',
      'event: delta\ndata: {bad json\n\n',
      'event: done\ndata: {"reply":"清洗后的正文"}\n\n',
      'event: delta\ndata: "done后多余帧忽略"\n\n',
    ]))
    const deltas = []
    const result = await consumeAgentChatStream({ apiBase: '/api', body: {}, fetchImpl, onDelta: d => deltas.push(d) })
    expect(deltas).toEqual(['草稿'])
    expect(result.reply).toBe('清洗后的正文')
  })

  it('throws AgentStreamError code=http for non-2xx so callers can safely fall back', async () => {
    const fetchImpl = vi.fn(async () => chunksResponse([], { status: 503, ok: false }))
    await expect(consumeAgentChatStream({ apiBase: '/api', body: {}, fetchImpl })).rejects.toMatchObject({
      name: 'AgentStreamError', code: 'http', status: 503,
    })
  })

  it('throws code=server_error on error frame (mid-run failure, must not be retried)', async () => {
    const fetchImpl = vi.fn(async () => chunksResponse([
      'event: delta\ndata: "半截"\n\n',
      'event: error\ndata: {"message":"boom"}\n\n',
    ]))
    await expect(consumeAgentChatStream({ apiBase: '/api', body: {}, fetchImpl })).rejects.toMatchObject({
      name: 'AgentStreamError', code: 'server_error', message: 'boom',
    })
  })

  it('throws code=incomplete when the stream ends without a done frame', async () => {
    const fetchImpl = vi.fn(async () => chunksResponse(['event: delta\ndata: "只说了一半"\n\n']))
    await expect(consumeAgentChatStream({ apiBase: '/api', body: {}, fetchImpl })).rejects.toMatchObject({
      name: 'AgentStreamError', code: 'incomplete',
    })
  })

  it('rethrows AbortError untouched when the caller cancels', async () => {
    const abortErr = new DOMException('The operation was aborted.', 'AbortError')
    const fetchImpl = vi.fn(async () => { throw abortErr })
    await expect(consumeAgentChatStream({ apiBase: '/api', body: {}, fetchImpl })).rejects.toBe(abortErr)
    expect(abortErr).toBeInstanceOf(DOMException)
    expect(new AgentStreamError('x')).toBeInstanceOf(Error)
  })

  it('wraps mid-stream read errors as incomplete (not http) so caller keeps partial text instead of retrying', async () => {
    const enc = new TextEncoder()
    const resp = {
      ok: true, status: 200,
      body: {
        getReader() {
          let n = 0
          return {
            async read() {
              n += 1
              if (n === 1) return { done: false, value: enc.encode('event: delta\ndata: "半截"\n\n') }
              throw new TypeError('network reset')
            },
            cancel: vi.fn(async () => {}),
          }
        },
      },
    }
    await expect(consumeAgentChatStream({ apiBase: '/api', body: {}, fetchImpl: vi.fn(async () => resp) }))
      .rejects.toMatchObject({ name: 'AgentStreamError', code: 'incomplete' })
  })
})