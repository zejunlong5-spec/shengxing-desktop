// partial ASR 文本增长守卫：能量 VAD 已准备停录时，给「用户还在说，
// 只是能量降低 / 识别结果尚未返回」一个短暂缓冲。
//
// 该守卫只推迟同一次停顿的停录，不负责结束短语；相同文本、空文本和
// 识别失败不会续期，且每次停录有最长宽限，避免噪声反复变化拖到 MAX。

function normalizeText(text) {
  return String(text || '').replace(/[\s，。！？、,.!?~～…]+/gu, '')
}

/** 计算 previous 的后缀与 current 的前缀最长重叠，适应 4 秒滑动窗口。 */
function overlapLength(previous, current) {
  const max = Math.min(previous.length, current.length)
  for (let k = max; k > 0; k -= 1) {
    if (previous.slice(-k) === current.slice(0, k)) return k
  }
  return 0
}

export function createPartialActivityGuard(options = {}) {
  const cfg = {
    minNewChars: 2,
    recentGrowthMs: 900,
    stableMs: 1800,            // 至少这么久没有足够新文本才允许辅助端点
    freshResultMs: 4000,       // 最近一次成功 partial 结果不能太旧
    waitMs: 1600,
    maxHoldMs: 5000,
    ...options,
  }

  let lastText = ''
  let lastGrowthAt = Number.NEGATIVE_INFINITY
  let hasObserved = false
  let holdSilenceStart = 0
  let holdStartedAt = 0
  let holdUntil = 0
  let holdExtendedAt = 0

  function observe(text, now) {
    const current = normalizeText(text)
    const previous = lastText
    let grew = false
    let newChars = 0

    if (current && hasObserved && current !== previous) {
      const overlap = overlapLength(previous, current)
      const appended = current.slice(overlap)
      newChars = appended.length
      // 滑动窗口会同时丢旧前缀、加新后缀；长度不一定净增长，因此既看
      // 新增后缀，也看明显的净长度增长。
      grew = newChars >= cfg.minNewChars
        || current.length >= previous.length + cfg.minNewChars
    }

    // 第一次有效转写也代表此前确实有语音内容，给后续能量停录一个参考；
    // 否则 lastGrowthAt=-Infinity 会让首轮 partial 完全失去保护资格。
    if (!hasObserved && current.length >= cfg.minNewChars) {
      grew = true
      newChars = current.length
    }

    if (grew) {
      lastGrowthAt = now
      if (holdSilenceStart && now <= holdUntil
        && now - holdStartedAt < cfg.maxHoldMs) {
        holdUntil = Math.min(holdStartedAt + cfg.maxHoldMs, now + cfg.waitMs)
        holdExtendedAt = now
      }
    }

    if (current) {
      lastText = current
      hasObserved = true
    }
    return { grew, newChars, lastGrowthAt }
  }

  /**
   * 能量状态机返回 over 时调用。true 表示本轮先不停，继续采集。
   * silenceStart 标识同一次停顿；用户重新开口后它会变化/清零。
   */
  function shouldHoldStop({
    now, silenceStart = 0, partialInFlight = false, confirmAsr = false,
  }) {
    if (!silenceStart) return false

    if (holdSilenceStart !== silenceStart) {
      const recentGrowth = lastGrowthAt >= silenceStart - cfg.recentGrowthMs
      // ASR 辅助端点第一次触发时，即使当前没有在途请求，也再等一轮识别，
      // 避免用户恰好在文本稳定后重新开口却被 900ms 能量窗口切断。
      if (!recentGrowth && !partialInFlight && !confirmAsr) return false
      holdSilenceStart = silenceStart
      holdStartedAt = now
      holdUntil = now + cfg.waitMs
      holdExtendedAt = now
    }

    if (now - holdStartedAt >= cfg.maxHoldMs) return false
    return now < holdUntil
  }

  /** 文本是否已稳定且最近的识别链路仍有成功结果。 */
  function isStable({ now, lastResultAt = 0 }) {
    if (!hasObserved || !lastText || !Number.isFinite(lastGrowthAt)) return false
    if (now - lastGrowthAt < cfg.stableMs) return false
    if (!lastResultAt || now - lastResultAt > cfg.freshResultMs) return false
    return true
  }

  function reset() {
    lastText = ''
    lastGrowthAt = Number.NEGATIVE_INFINITY
    hasObserved = false
    holdSilenceStart = 0
    holdStartedAt = 0
    holdUntil = 0
    holdExtendedAt = 0
  }

  function getState() {
    return {
      lastText,
      lastGrowthAt,
      holdSilenceStart,
      holdStartedAt,
      holdUntil,
      holdExtendedAt,
    }
  }

  return { observe, shouldHoldStop, isStable, reset, getState }
}
