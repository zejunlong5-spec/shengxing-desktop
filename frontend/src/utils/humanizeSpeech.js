// utils/humanizeSpeech.js —— 把文本里的时间 / 日期 / 金额 / 车次转成更自然的中文读法，再喂给 TTS。
// 仅在「人话化朗读」开关开启时使用。不处理 URL（调用方在朗读前通常已剥离链接）。
const DIGITS = '零一二三四五六七八九'
// 0-99 转中文口语（时间、日期场景够用）
function numToZh(n) {
  n = parseInt(n, 10)
  if (isNaN(n) || n < 0) return ''
  if (n < 10) return DIGITS[n]
  if (n < 20) return '十' + (n % 10 ? DIGITS[n % 10] : '')
  const tens = Math.floor(n / 10)
  const ones = n % 10
  return DIGITS[tens] + '十' + (ones ? DIGITS[ones] : '')
}
// 逐位念数字（车次号场景：2368 → 二三六八）
function spellDigits(s) {
  return String(s).split('').map(ch => /\d/.test(ch) ? DIGITS[+ch] : ch).join('')
}
const TRAIN_PREFIX = { G: '高', D: '动', C: '城', Z: '直', T: '特', K: '快', L: '临', Y: '游', S: '市郊' }

export function humanizeSpeech(text) {
  if (typeof text !== 'string' || !text) return text
  let out = text

  // 1) 时间 HH:MM / H:MM → X点Y分（整点 → X点整）
  out = out.replace(/(\d{1,2}):(\d{2})(?!\d)/g, (m, h, mm) => {
    const H = parseInt(h, 10)
    const M = parseInt(mm, 10)
    if (H > 23 || M > 59) return m
    return M === 0 ? `${numToZh(H)}点整` : `${numToZh(H)}点${numToZh(M)}分`
  })

  // 2) 金额符号 ¥ / ￥ 去掉（TTS 直接念数字即可；数字本身它能读）
  out = out.replace(/[¥￥]\s*/g, '')

  // 3) 日期 YYYY-MM-DD / YYYY/MM/DD → X月X号
  out = out.replace(/(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})/g, (m, y, mo, d) => {
    const M = parseInt(mo, 10)
    const D = parseInt(d, 10)
    if (M < 1 || M > 12 || D < 1 || D > 31) return m
    return `${numToZh(M)}月${numToZh(D)}号`
  })

  // 4) 无年份日期 MM-DD / MM/DD（前后不能是数字，避免误伤 2026-12-11 已被上一步吃掉）
  out = out.replace(/(^|[^\d])(\d{1,2})[-/.](\d{1,2})([^\d]|$)/g, (m, pre, mo, d, post) => {
    const M = parseInt(mo, 10)
    const D = parseInt(d, 10)
    if (M < 1 || M > 12 || D < 1 || D > 31) return m
    return `${pre}${numToZh(M)}月${numToZh(D)}号${post}`
  })

  // 5) 车次号 G123 / D3016 → 高二三次 / 动三零一六次（仅常见火车前缀 + 1~4 位数字；
  //    若原文已带「次」则一并吃掉，避免变成「次次」）
  out = out.replace(/([GDCZTKLYS])(\d{1,4})(次)?(?!\d)/g, (m, p, num) => {
    const prefix = TRAIN_PREFIX[p]
    if (!prefix) return m
    return `${prefix}${spellDigits(num)}次`
  })

  return out
}
