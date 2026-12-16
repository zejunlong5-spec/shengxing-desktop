import { describe, expect, it } from 'vitest'
import { summarizeBaggage, compactStatusText, compactAirlineName } from './flightStatusDisplay'

// 2026-12-14 CZ6105 状态接口实际返回结构（长文本有删减，保留关键格式）。
const czBaggage = JSON.stringify({
  手提: ['ALL：1件，5KG/件；三边限制：A+B+C≤115CM'],
  托运: [
    '国内航线：20KG,"国际航线：2件，23KG/件；三边限制：A+B+C≤158cm；涉及日本、美洲、澳新、俄罗斯、迪拜的航程",',
    '国际航线：1件，32KG/件；三边限制：A+B+C≤158cm；涉及中西亚航线',
    '国际航线：1件，23KG/件；除日本、美洲、澳新、俄罗斯、迪拜、内罗毕、中西亚以外的国际/地区航程；',
  ],
})

describe('flight status baggage display', () => {
  it('shows only concise carry-on and domestic allowance by default', () => {
    const result = summarizeBaggage(`行李 ${czBaggage}`)
    expect(result.available).toBe(true)
    expect(result.summary).toContain('手提 1件，5KG/件')
    expect(result.summary).not.toContain('件 ，')
    expect(result.summary).toContain('国内托运 20KG')
    expect(result.summary).not.toContain('国际航线')
    expect(result.summary).not.toContain('A+B+C')
    expect(result.expandable).toBe(true)
  })

  it('keeps all original rule groups available for intentional expansion', () => {
    const result = summarizeBaggage(czBaggage)
    expect(result.groups.map(g => g.label)).toEqual(['手提', '托运'])
    expect(result.groups[1].items).toHaveLength(3)
    expect(result.groups[1].items[1]).toContain('国际航线')
  })

  it('shows multiple domestic cabin allowances without choosing one arbitrarily', () => {
    const result = summarizeBaggage({
      手提: ['ALL：1件，5KG/件；三边限制：A+B+C≤115CM'],
      托运: ['国内航线：30KG', '国内航线：20KG', '国际航线：2件，23KG/件'],
    })
    expect(result.summary).toContain('国内托运 30KG / 20KG，不同舱位不同')
  })

  it('does not invent a domestic allowance when only generic or international rules exist', () => {
    const result = summarizeBaggage({ 托运: ['国际航线：2件，23KG/件'] })
    expect(result.summary).toContain('规定因航线和舱位不同')
    expect(result.summary).not.toContain('20KG')
  })

  it('handles plain text, empty values and malformed JSON safely', () => {
    expect(summarizeBaggage('').available).toBe(false)
    expect(summarizeBaggage(null).available).toBe(false)
    expect(summarizeBaggage({ bad: '{not json' }).groups[0].items).toEqual(['{not json'])
    const plain = summarizeBaggage('国内航线托运20KG')
    expect(plain.summary).toBe('国内航线托运20KG')
    expect(() => summarizeBaggage('{"unclosed":')).not.toThrow()
  })

  it('shortens legal airline names without inventing a missing airline', () => {
    expect(compactAirlineName('中国南方航空股份有限公司', 'CZ6105')).toBe('南航')
    expect(compactAirlineName('中国国际航空股份有限公司', 'CA1234')).toBe('国航')
    expect(compactAirlineName('', 'CZ6105')).toBe('')
  })

  it('compacts object-valued meal/seat fields instead of rendering JSON', () => {
    expect(compactStatusText({ value: '无餐食' })).toBe('无餐食')
    expect(compactStatusText({ text: '狭窄' })).toBe('狭窄')
    expect(compactStatusText(' 100% ')).toBe('100%')
    expect(compactStatusText(null)).toBe('')
  })
})
