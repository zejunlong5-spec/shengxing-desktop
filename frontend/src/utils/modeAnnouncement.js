// 同一次模式切换可能同时触发“已切换到安心模式”和 contextVoice 的位置介绍。
// 用一次性标记合并这两条自动播报；不放进 Pinia，避免 IPC 同步到其它窗口。
let skipContextForMode = null

export function skipNextContextForMode(mode) {
  if (mode === 'standard' || mode === 'care') skipContextForMode = mode
}

export function consumeContextSkipForMode(mode) {
  if (!skipContextForMode) return false
  const matched = skipContextForMode === mode
  // 即使设置监听器因模式未变化而没有触发，也不能让旧标记影响以后的切页。
  skipContextForMode = null
  return matched
}
