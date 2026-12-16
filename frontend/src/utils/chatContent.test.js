import { describe, expect, it } from 'vitest'
import {
  cleanAssistantText,
  stripStreamControlJson,
  hasToolCallMetadata,
} from './chatContent'

const chunk = {
  index: 0,
  finish_reason: 'tool_calls',
  delta: {
    role: 'assistant', content: null, reasoning_content: null,
    tool_calls: [{
      id: 'call_1', index: 0, type: 'function',
      function: { name: 'read_webpage', arguments: '{"url":"https://www.qq.com"}' },
      search_result: null,
    }],
    attachments: null, metadata: null,
  },
}

const rawChunk = JSON.stringify(chunk)

describe('chat control JSON cleanup', () => {
  it('removes the real leaked chunk but keeps natural acknowledgement', () => {
    const text = `好的，我来打开北京QQ的页面。请稍等。${rawChunk}`
    expect(stripStreamControlJson(text)).toBe('好的，我来打开北京QQ的页面。请稍等。')
    expect(cleanAssistantText(text)).not.toContain('finish_reason')
    expect(cleanAssistantText(text)).not.toContain('read_webpage')
  })

  it('uses a human fallback when the whole message is protocol JSON', () => {
    const cleaned = cleanAssistantText(rawChunk)
    expect(cleaned).toContain('相关链接')
    expect(cleaned).not.toContain('tool_calls')
  })

  it('does not delete ordinary text or business JSON', () => {
    const normal = 'G81 次二等座有票，07:26 出发。'
    expect(cleanAssistantText(normal)).toBe(normal)
    const business = '返回 {"ok":true,"data":{"msg":"已打开"}}'
    expect(cleanAssistantText(business)).toBe(business)
    const explanation = '{"finish_reason":"表示结束原因"} 是字段示例'
    expect(cleanAssistantText(explanation)).toBe(explanation)
  })

  it('detects tool-call intermediate messages for history filtering', () => {
    expect(hasToolCallMetadata({ role: 'assistant', text: '好的', tool_calls: [{}] })).toBe(true)
    expect(hasToolCallMetadata({ role: 'assistant', text: '最终答复', tool_calls: [] })).toBe(false)
    expect(hasToolCallMetadata({ role: 'user', text: '打开QQ', tool_calls: [{}] })).toBe(false)
  })
})
