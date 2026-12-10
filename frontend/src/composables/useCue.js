// composables/useCue.js —— 短促操作提示音（Web Audio 现场合成，无需音频文件）。
// 用于「操作听觉反馈」：点击、页面切换、成功、失败、新消息到达等。
let ctx = null
function getCtx() {
  if (typeof window === 'undefined') return null
  if (!ctx) {
    const AC = window.AudioContext || window.webkitAudioContext
    if (!AC) return null
    try { ctx = new AC() } catch { return null }
  }
  if (ctx.state === 'suspended') ctx.resume().catch(() => {})
  return ctx
}
function tone(freq, dur, type = 'sine', gain = 0.07, when = 0) {
  const c = getCtx()
  if (!c) return
  const t0 = c.currentTime + when
  const osc = c.createOscillator()
  const g = c.createGain()
  osc.type = type
  osc.frequency.setValueAtTime(freq, t0)
  g.gain.setValueAtTime(0.0001, t0)
  g.gain.linearRampToValueAtTime(gain, t0 + 0.012)
  g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur)
  osc.connect(g)
  g.connect(c.destination)
  osc.start(t0)
  osc.stop(t0 + dur + 0.03)
}

export function useCue() {
  return {
    tick() { tone(880, 0.06, 'sine', 0.05) },                          // 轻点 / 切换
    success() { tone(660, 0.08, 'sine', 0.06); tone(990, 0.1, 'sine', 0.06, 0.08) },
    fail() { tone(200, 0.2, 'triangle', 0.07) },
    arrive() { tone(523, 0.07, 'sine', 0.06); tone(784, 0.09, 'sine', 0.06, 0.07) }, // 新回复到达
  }
}
