// 飞常准返回的行李说明可能是整段 JSON，包含国内/国际、多家航司和不同舱位的通用规则。
// 卡片只展示与当前国内行程直接可识别的额度；无法确定时不猜，完整原文放入展开区域。

function cleanRule(value) {
  return String(value == null ? '' : value)
    .replace(/\s+/g, ' ')
    .replace(/\s+([，。；：、,.;:])/g, '$1')
    .trim()
}

function asRuleList(value) {
  if (Array.isArray(value)) return value.map(cleanRule).filter(Boolean)
  const text = cleanRule(value)
  return text ? [text] : []
}

function parseBaggage(raw) {
  if (raw == null || raw === '') return null
  if (typeof raw === 'object') return raw
  let text = cleanRule(raw).replace(/^行李\s*/, '')
  if (!text) return null
  if ((text.startsWith('{') && text.endsWith('}')) || (text.includes('{') && text.includes('}'))) {
    const start = text.indexOf('{')
    const end = text.lastIndexOf('}')
    try {
      return JSON.parse(text.slice(start, end + 1))
    } catch {
      // 非标准 JSON 按普通文本处理，绝不用 eval 解析接口内容。
    }
  }
  return text
}

function firstMatch(rules, pattern) {
  for (const rule of rules) {
    const match = rule.match(pattern)
    if (match?.[1]) return cleanRule(match[1]).replace(/[；;，,]\s*$/, '')
  }
  return ''
}

function domesticAllowances(rules) {
  const values = []
  for (const rule of rules) {
    for (const match of rule.matchAll(/国内航线\s*[：:]\s*([^；;]+)/g)) {
      const allowance = cleanRule(match[1])
        .split(/国际航线|地区航线|三边限制/)[0]
        .replace(/[，,；;:"“”'\s]+$/, '')
      // 只归纳简短的重量/件数额度；长句或混合说明留给详细规则，避免误读。
      if (!allowance || allowance.length > 24 || /[。]/.test(allowance)) continue
      if (!values.includes(allowance)) values.push(allowance)
    }
  }
  return values
}

export function summarizeBaggage(raw) {
  const parsed = parseBaggage(raw)
  if (parsed == null) {
    return { available: false, summary: '', groups: [], expandable: false }
  }

  if (typeof parsed !== 'object') {
    const text = cleanRule(parsed)
    return {
      available: true,
      summary: text.length > 48 ? '规定较长，请查看详细说明' : text,
      groups: [{ label: '行李规定', items: [text] }],
      expandable: text.length > 48,
    }
  }

  const groupDefinitions = [
    { label: '手提', keys: ['手提', '手提行李', 'carryOn', 'carry_on', 'handBaggage'] },
    { label: '托运', keys: ['托运', '托运行李', 'checked', 'checkedBaggage', 'luggage'] },
  ]
  const groups = []
  for (const definition of groupDefinitions) {
    let rules = []
    for (const key of definition.keys) {
      if (parsed[key] != null) rules = asRuleList(parsed[key])
      if (rules.length) break
    }
    if (rules.length) groups.push({ label: definition.label, items: rules })
  }

  // 未知字段也保留在详细说明中，避免静默丢失信息。
  const knownKeys = new Set(groupDefinitions.flatMap(g => g.keys))
  for (const [key, value] of Object.entries(parsed)) {
    if (knownKeys.has(key) || value == null) continue
    const items = asRuleList(value)
    if (items.length) groups.push({ label: key, items })
  }

  const carry = groups.find(g => g.label === '手提')?.items || []
  const checked = groups.find(g => g.label === '托运')?.items || []
  const carryAllowance = firstMatch(carry, /^(?:ALL|国内航线)?\s*[：:]?\s*([^；;]+)/i)
    .split(/三边限制|国际航线|国内航线/)[0]
    .replace(/[，,]\s*$/, '')
  const domesticChecked = domesticAllowances(checked)

  const parts = []
  if (carryAllowance && carryAllowance.length <= 30) parts.push(`手提 ${carryAllowance}`)
  if (domesticChecked.length) {
    const varies = domesticChecked.length > 1 ? '，不同舱位不同' : ''
    parts.push(`国内托运 ${domesticChecked.join(' / ')}${varies}`)
  }
  if (!parts.length) parts.push('规定因航线和舱位不同，请查看详细说明')

  const sourceText = JSON.stringify(parsed)
  const expandable = sourceText.length > 100 || groups.some(g => g.items.some(item => item.length > 70))
  return {
    available: groups.length > 0,
    summary: parts.join('；'),
    groups,
    expandable,
  }
}

export function compactAirlineName(value, flightNo = '') {
  const text = cleanRule(value)
  if (!text) return ''
  return text
    .replace(/^(中国国际航空|中国南方航空|中国东方航空|海南航空|厦门航空|深圳航空|山东航空|四川航空|春秋航空|吉祥航空)/, match => {
      const short = {
        中国国际航空: '国航', 中国南方航空: '南航', 中国东方航空: '东航',
        海南航空: '海航', 厦门航空: '厦航', 深圳航空: '深航',
        山东航空: '山航', 四川航空: '川航', 春秋航空: '春秋航空', 吉祥航空: '吉祥航空',
      }
      return short[match] || match
    })
    .replace(/股份有限公司|有限责任公司|有限公司$|航空股份$/, '')
    .trim() || String(flightNo || '').slice(0, 2)
}

export function compactStatusText(value) {
  if (value == null || value === '') return ''
  if (typeof value === 'object') {
    const text = value.text || value.value || value.name || value.status || value.desc
    return cleanRule(text)
  }
  return cleanRule(value)
}
