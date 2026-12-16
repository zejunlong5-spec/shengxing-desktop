// 跨 renderer 播报的纯规则。真正的 IPC 转发在 electron/main.cjs。
// kind: answer=用户回复/手动朗读；context=页面位置自动介绍。
export function shouldStartSpeech({ kind = 'answer', owner = null } = {}) {
  if (kind !== 'context') return true
  // 自动位置介绍不能打断用户回复、简报或新闻；手动“念日程”使用 answer，不受此限。
  return owner == null
}

export function nextSpeechRequest(previous = 0) {
  return Number.isSafeInteger(previous) && previous >= 0 ? previous + 1 : 1
}
