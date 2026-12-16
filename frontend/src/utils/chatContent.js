// 聊天正文展示/朗读清洗。只移除具有明显模型响应协议特征的 JSON，
// 不删除普通 JSON 代码示例，也不改写用户消息或数据库原文。

const CONTROL_KEYS = ['finish_reason', 'tool_calls', 'reasoning_content']
const RAW_DUMP_OK_RE = /['"]ok['"]\s*:\s*(?:true|false)/i
export const RAW_DUMP_REPLY = '我已经帮你查到了，详细内容放在下方的「相关链接」里。需要我把关键信息念给你听吗？'

function looksLikeStreamChunk(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  if (value.object === 'chat.completion.chunk' || value.object === 'chat.completion') return true
  if ('finish_reason' in value && ('delta' in value || 'choices' in value)) return true
  if (value.delta && typeof value.delta === 'object'
      && CONTROL_KEYS.some(key => key in value.delta)) return true
  if (Array.isArray(value.choices)) {
    return value.choices.some(choice => {
      if (!choice || typeof choice !== 'object') return false
      if (choice.finish_reason != null) return true
      if (choice.delta && typeof choice.delta === 'object'
          && CONTROL_KEYS.some(key => key in choice.delta)) return true
      return choice.message && typeof choice.message === 'object'
        && 'tool_calls' in choice.message
    })
  }
  return false
}

function scanJsonObjects(text, removeControl) {
  let output = ''
  let cursor = 0
  while (cursor < text.length) {
    const start = text.indexOf('{', cursor)
    if (start < 0) {
      output += text.slice(cursor)
      break
    }
    output += text.slice(cursor, start)

    let depth = 0
    let inString = false
    let escaped = false
    let end = -1
    for (let i = start; i < text.length; i++) {
      const ch = text[i]
      if (inString) {
        if (escaped) escaped = false
        else if (ch === '\\') escaped = true
        else if (ch === '"') inString = false
        continue
      }
      if (ch === '"') inString = true
      else if (ch === '{') depth++
      else if (ch === '}') {
        depth--
        if (depth === 0) { end = i + 1; break }
      }
    }
    if (end < 0) {
      output += text.slice(start)
      break
    }

    const raw = text.slice(start, end)
    let parsed = null
    try { parsed = JSON.parse(raw) } catch { /* 普通文本或截断 JSON */ }
    if (parsed && looksLikeStreamChunk(parsed)) {
      if (!removeControl) return raw
      cursor = end
      continue
    }
    output += raw
    cursor = end
  }
  return output
}

export function stripStreamControlJson(text) {
  const raw = String(text || '')
  if (!CONTROL_KEYS.some(key => raw.includes(key))) return raw
  const cleaned = scanJsonObjects(raw, true)
    .replace(/[ \t]{2,}/g, ' ')
    .replace(/\n{3,}/g, '\n\n')
    .replace(/([，,、；;：:])\s*(?=[。！？!?]|$)/g, '')
    .trim()
  return cleaned
}

export function cleanAssistantText(text) {
  const raw = String(text || '')
  const withoutControl = stripStreamControlJson(raw)
  if (!withoutControl) {
    return CONTROL_KEYS.some(key => raw.includes(key)) ? RAW_DUMP_REPLY : ''
  }
  const head = withoutControl.replace(/^\s*```(?:json|python)?\s*/i, '').trimStart()
  if (/^[[({]/.test(head) && RAW_DUMP_OK_RE.test(withoutControl)) return RAW_DUMP_REPLY
  return withoutControl
}

export function hasToolCallMetadata(message) {
  return !!message && message.role === 'assistant'
    && Array.isArray(message.tool_calls) && message.tool_calls.length > 0
}
