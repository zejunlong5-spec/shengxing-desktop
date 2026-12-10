// 录音结束短语：必须出现在转写文本末尾，避免「我说完了演讲」这类内容误触发。
// 想加新短语直接往 STOP_PHRASES 里追加即可（自动取最长命中）。
export const STOP_PHRASES = [
  '我说完了', '说完了', '我讲完了', '讲完了',
  '就这些', '就这些吧', '没别的了', '没有别的了',
  '好了就这样', '就这样吧', '就这样', '可以了就这些',
]

export function normTail(s) {
  return String(s || '').replace(/[\s，。！？、,.!?~～…]+$/u, '')
}

// 返回命中的结束短语（取最长匹配），未命中返回 null
export function matchStopPhrase(text) {
  const t = normTail(text)
  if (!t) return null
  let best = null
  for (const p of STOP_PHRASES) {
    if (t.endsWith(p) && (!best || p.length > best.length)) best = p
  }
  return best
}

// 剥掉文本末尾的结束短语（控制信号，不是内容）；最多剥 3 层防重复。
// 必须先归一化再切片，否则末尾标点会让长度与匹配位置不一致。
export function stripTrailingStopPhrase(text) {
  let t = normTail(String(text || ''))
  for (let i = 0; i < 3; i++) {
    const p = matchStopPhrase(t)
    if (!p) break
    t = normTail(t.slice(0, t.length - p.length))
  }
  return t.trim()
}
