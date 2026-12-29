// 桌宠专用的 /api/agent/chat/stream SSE 消费器（不依赖 DOM，便于单测）。
// 协议与主窗口 api/index.js 的 agentChatStream 一致：
//   event: delta  data: "文本增量"
//   event: done   data: {完整 result，含 reply/steps/read_pages/event_changes/...}
//   event: error  data: {"message": "..."}
// 设计取舍：
//  - 只抛出带 code 的 AgentStreamError，让调用方区分「请求根本没被服务端接收的 HTTP 错误」
//    （可安全回退非流式 /agent/chat）与「流已建立后中途失败」（agent 可能已执行过工具写入，
//    绝不能自动重发，避免重复建日程/重复查票）。
//  - 用户取消（AbortSignal）产生的 AbortError 原样抛出，由上层静默收尾。

export class AgentStreamError extends Error {
  constructor(message, { code = 'stream_error', status = 0 } = {}) {
    super(message)
    this.name = 'AgentStreamError'
    this.code = code
    this.status = status
  }
}

/** 解析单个 SSE 帧（两段换行分隔）。返回 { event, data } 或 null；data 为 JSON 解析结果。 */
export function parseSseFrame(frame) {
  let event = ''
  const dataLines = []
  for (const rawLine of String(frame || '').split(/\r?\n/)) {
    if (rawLine.startsWith('event:')) event = rawLine.slice(6).trim()
    else if (rawLine.startsWith('data:')) dataLines.push(rawLine.slice(5).replace(/^ /, ''))
  }
  if (!event || !dataLines.length) return null
  const payload = dataLines.join('\n').trim()
  if (!payload) return null
  try {
    return { event, data: JSON.parse(payload) }
  } catch {
    return null
  }
}

/**
 * 请求 /agent/chat/stream 并读完整个 SSE 流。
 * @param {object} opts
 * @param {string} opts.apiBase 形如 http://127.0.0.1:8000/api
 * @param {object} opts.body { message, session_id, lat?, lon? }
 * @param {AbortSignal|null} opts.signal
 * @param {Function} [opts.fetchImpl]
 * @param {(piece: string) => void} [opts.onDelta] 每个正文增量回调
 * @returns {Promise<object>} done 帧携带的完整结果
 */
export async function consumeAgentChatStream({
  apiBase = '', body, signal = null, fetchImpl = fetch, onDelta = null,
} = {}) {
  let resp
  try {
    resp = await fetchImpl(`${apiBase}/agent/chat/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...body, confirm_gate: true }),
      ...(signal ? { signal } : {}),
    })
  } catch (e) {
    if (e?.name === 'AbortError') throw e
    // 连接阶段失败（后端没起/端口不通）：不是 AgentStreamError，调用方可以安全走非流式兜底。
    throw e
  }
  if (!resp || !resp.ok || !resp.body) {
    throw new AgentStreamError(`stream http ${resp ? resp.status : 0}`, {
      code: 'http', status: resp ? resp.status : 0,
    })
  }
  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let donePayload = null
  let errorMessage = ''
  const handleFrame = (frame) => {
    const parsed = parseSseFrame(frame)
    if (!parsed) return
    if (parsed.event === 'delta') {
      const piece = typeof parsed.data === 'string' ? parsed.data : ''
      if (piece) {
        try { onDelta?.(piece) } catch { /* 展示层异常不影响继续接收 */ }
      }
    } else if (parsed.event === 'done') {
      const d = parsed.data
      // 正常是 result 本体；兼容外层再包一层 data 的返回。
      donePayload = (d && typeof d === 'object' && d.data && typeof d.data === 'object' && !('reply' in d))
        ? d.data : d
    } else if (parsed.event === 'error') {
      errorMessage = (parsed.data && (parsed.data.message || parsed.data.error)) || 'stream error'
    }
  }
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const sepRe = /\r?\n\r?\n/
      let m
      while ((m = sepRe.exec(buffer)) !== null) {
        const frame = buffer.slice(0, m.index)
        buffer = buffer.slice(m.index + m[0].length)
        handleFrame(frame)
        if (donePayload || errorMessage) break
      }
      if (donePayload || errorMessage) break
    }
    if (!donePayload && !errorMessage) {
      buffer += decoder.decode()
      if (buffer.trim()) handleFrame(buffer)
    }
  } catch (e) {
    if (e?.name === 'AbortError') throw e
    throw new AgentStreamError(`stream read failed: ${e?.message || e}`, { code: 'incomplete' })
  } finally {
    try { reader.cancel?.()?.catch?.(() => {}) } catch { /* ignore */ }
  }
  if (errorMessage) throw new AgentStreamError(errorMessage, { code: 'server_error' })
  if (!donePayload) throw new AgentStreamError('stream ended without done', { code: 'incomplete' })
  return donePayload
}