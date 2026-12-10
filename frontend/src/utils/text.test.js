import { describe, expect, test } from 'vitest'

import {
  decodePct,
  extractUrl,
  wantsToRead,
  stripMarkers,
  markersToSpeech,
  splitSentences,
} from './text.js'

describe('extractUrl', () => {
  test('提取第一个网址并去掉中文句尾标点', () => {
    expect(extractUrl('读一下 https://example.com/article?id=1。')).toBe(
      'https://example.com/article?id=1',
    )
  })

  test('兼容大写协议、右括号和多个网址', () => {
    expect(extractUrl('先看（HTTPS://example.com/a），再看 https://b.com')).toBe(
      'HTTPS://example.com/a',
    )
  })

  test('没有网址时返回空串', () => {
    expect(extractUrl('读一下今天安排')).toBe('')
    expect(extractUrl('')).toBe('')
    expect(extractUrl(null)).toBe('')
  })
})

describe('wantsToRead', () => {
  test('接受明确的读网页意图和简短命令', () => {
    for (const text of [
      '读一下',
      '帮我读一下',
      '请念一下这个',
      '读给我听',
      '读一下这个网页',
      '看看这个链接',
      '朗读剪贴板里的网址',
    ]) {
      expect(wantsToRead(text), text).toBe(true)
    }
  })

  test('不把日程、屏幕等其他阅读指令误判为读网址', () => {
    for (const text of [
      '读一下今天安排',
      '读一下明天的日程',
      '读屏幕',
      '读一下天气',
      '提醒我读一下书',
    ]) {
      expect(wantsToRead(text), text).toBe(false)
    }
  })
})

describe('LLM 重点标记', () => {
  test('气泡文本去掉【】', () => {
    expect(stripMarkers('明天【上午十点】开会')).toBe('明天上午十点开会')
    expect(stripMarkers(null)).toBe('')
  })

  test('播报文本把右括号转成停顿逗号', () => {
    expect(markersToSpeech('明天【上午十点】开会')).toBe('明天上午十点，开会')
  })
})

describe('splitSentences', () => {
  test('空文本返回空数组', () => {
    expect(splitSentences('')).toEqual([])
    expect(splitSentences('   \n')).toEqual([])
    expect(splitSentences(null)).toEqual([])
  })

  test('短句保持完整', () => {
    expect(splitSentences('你好。')).toEqual(['你好。'])
  })

  test('中文长句只有末尾句号时也会在逗号处拆分，且不丢字', () => {
    const text = '今天天气不错，适合出门散步，记得带伞，下午可能会下雨，气温大约二十五度，早晚温差大注意添衣。'
    const parts = splitSentences(text)
    expect(parts.length).toBeGreaterThan(1)
    expect(parts[0].length).toBeLessThanOrEqual(20)
    expect(parts.join('')).toBe(text)
  })

  test('无标点超长文本也会断句，且不丢内容', () => {
    const text = '这'.repeat(105)
    const parts = splitSentences(text)
    expect(parts.length).toBeGreaterThan(1)
    expect(parts.every(Boolean)).toBe(true)
    expect(parts.join('')).toBe(text)
  })

  test('连续空白会归一化为单个空格', () => {
    expect(splitSentences('你好   世界。')).toEqual(['你好 世界。'])
  })
})

describe('decodePct', () => {
  test('只解码合法的百分号编码', () => {
    expect(decodePct('武汉%2CWHN')).toBe('武汉,WHN')
    expect(decodePct('进度80%')).toBe('进度80%')
  })
})
