'use strict'

// 只记录“当前声音属于哪个窗口”，不保存文本，也不控制录音/页面导航。
// token 单调递增：旧 renderer 的 release 不能误清掉新播报。
function createSpeechArbiter() {
  let sequence = 0
  let current = null

  function claim(owner, kind = 'answer', requestId = 0) {
    // 2026-12-29：加入 vision（视觉识别独立窗口）。之前只认 main/pet，
    // 识物/表情/手势在独立窗口里调 speak() 时 claim 被拒 → 只有气泡/结果，没有语音。
    if ((owner !== 'main' && owner !== 'pet' && owner !== 'vision')
      || !Number.isSafeInteger(requestId) || requestId <= 0) {
      return { granted: false, token: null, preemptOwner: null }
    }
    if (kind === 'context' && current) {
      return { granted: false, token: null, preemptOwner: null, currentOwner: current.owner }
    }
    const previous = current
    const token = ++sequence
    current = {
      token,
      requestId,
      owner,
      kind: kind === 'context' ? 'context' : 'answer',
    }
    return {
      granted: true,
      token,
      // 同窗口内部由 speakToken/桌宠 generation 接管；只通知另一个 renderer 停声。
      preemptOwner: previous && previous.owner !== owner ? previous.owner : null,
      preemptedRequestId: previous && previous.owner !== owner ? previous.requestId : null,
    }
  }

  function release(owner, requestId) {
    if (!current || current.owner !== owner || current.requestId !== requestId) return false
    current = null
    return true
  }

  function releaseOwner(owner) {
    if (current?.owner === owner) current = null
  }

  function snapshot() {
    return current ? { ...current } : null
  }

  return { claim, release, releaseOwner, snapshot }
}

module.exports = { createSpeechArbiter }
