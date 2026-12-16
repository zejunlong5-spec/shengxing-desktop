import { describe, expect, test } from 'vitest'

import {
  decodePct,
  extractUrl,
  wantsToRead,
  needsPreciseLocation,
  stripMarkers,
  markersToSpeech,
  splitSentences,
  stripMarkdownLinkTargets,
  stripUrls,
  humanReadableText,
  extractUrls,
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

describe('needsPreciseLocation', () => {
  test('导航、附近和路线规划需要定位', () => {
    for (const text of ['导航到武汉站', '附近有什么餐厅', '从我这里怎么走', '帮我规划去北京的行程']) {
      expect(needsPreciseLocation(text), text).toBe(true)
    }
  })

  test('日程、火车票和普通问答不等待 GPS', () => {
    for (const text of ['查询我今天的日程', '明天武汉到北京的火车', '我确认删除', '讲个笑话', '查一下航班动态']) {
      expect(needsPreciseLocation(text), text).toBe(false)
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

  test('数量标记与量词之间不加停顿逗号', () => {
    const raw = '明天有【1】项日程：\n1. 07:00 【起床】'
    expect(markersToSpeech(raw)).toBe('明天有1项日程：\n1. 07:00 起床')
    expect(markersToSpeech('找到【3】个相关地点')).toBe('找到3个相关地点')
    expect(markersToSpeech('【G81】次列车')).toBe('G81次列车')
  })

  test('行末或原有标点前的标记不追加逗号', () => {
    expect(markersToSpeech('明天有【1】项日程：\n1. 07:00 【起床】')).not.toContain('起床，')
    expect(markersToSpeech('【准点】，可以候车了')).toBe('准点，可以候车了')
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

describe('Markdown 链接正文净化', () => {
  test('完整链接和空链接都只保留可读文字，不留下空括号', () => {
    const full = '[12306购票链接](https://kyfw.12306.cn/otn/leftTicket/init?a=1&b=2)'
    expect(stripMarkdownLinkTargets(full)).toBe('12306购票链接')
    expect(stripMarkdownLinkTargets('[携程链接]()')).toBe('携程链接')
    expect(stripUrls(stripMarkdownLinkTargets(full))).toBe('12306购票链接')
  })

  test('普通括号文本不被误删', () => {
    expect(stripMarkdownLinkTargets('商务座（有票）和无座（无票）')).toBe('商务座（有票）和无座（无票）')
  })
})

describe('导航长链接正文净化', () => {
  const reply = '好的，已为你生成步行导航链接。\n' +
    'https://uri.amap.com/navigation?to=114.29,30.57,%E6%B1%9F%E6%B1%89%E8%B7%AF' +
    '&mode=walk&from=114.39,30.49,%E6%AD%A6%E6%B1%89%E5%B7%A5%E7%A8%8B%E5%A4%A7%E5%AD%A6%28%E5%8D%97%E9%97%A8%29' +
    '&from_coordinate=gaode'

  test('百分号编码括号不会让 )&from_coordinate=gaode 残留', () => {
    const visible = humanReadableText(reply)
    expect(visible).toBe('好的，已为你生成步行导航链接。\n')
    expect(visible).not.toContain('from_coordinate')
    expect(visible).not.toContain(')&')
  })

  test('链接卡片仍保留完整原始 URL 供打开', () => {
    const urls = extractUrls(reply)
    expect(urls).toHaveLength(1)
    expect(urls[0]).toContain('%28%E5%8D%97%E9%97%A8%29')
    expect(urls[0].endsWith('&from_coordinate=gaode')).toBe(true)
  })

  test('未编码的一层括号和 Markdown 链接也不会留下参数尾巴', () => {
    const raw = '导航 https://uri.amap.com/navigation?from=武汉(南门)&from_coordinate=gaode（无需复制）'
    expect(humanReadableText(raw)).toBe('导航 （无需复制）')
    const markdown = '[导航](https://uri.amap.com/navigation?from=武汉(南门)&from_coordinate=gaode)'
    expect(humanReadableText(markdown)).toBe('导航')
    expect(extractUrls('（https://example.com/a）')).toEqual(['https://example.com/a'])
  })

  test('普通正文中的百分号编码地名仍会解码', () => {
    expect(humanReadableText('从武汉%2CWHN出发')).toBe('从武汉,WHN出发')
  })
})

describe('decodePct', () => {
  test('只解码合法的百分号编码', () => {
    expect(decodePct('武汉%2CWHN')).toBe('武汉,WHN')
    expect(decodePct('进度80%')).toBe('进度80%')
  })
})
