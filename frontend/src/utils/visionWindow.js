// 视觉识别（手语 / 表情 / 扫码）窗口打开策略。
// 桌面端（Electron 预加载桥）→ 打开独立窗口 vision.html：不占主窗口、关掉也不影响主程序；
// 浏览器 / 开发调试没有桥接时 → 退回主窗口内悬浮弹窗（fallback）。
export const VISION_TABS = ['sign', 'face', 'qr']

export function normalizeVisionTab(tab) {
  return VISION_TABS.includes(tab) ? tab : 'sign'
}

export function openVisionWindow(tab, fallback, electron = typeof window !== 'undefined' ? window.electron : null) {
  const wanted = normalizeVisionTab(tab)
  const openWin = electron?.openVisionWindow
  if (typeof openWin === 'function') {
    try {
      const r = openWin(wanted)
      if (r && typeof r.catch === 'function') r.catch(() => {})
      return true
    } catch { /* 桥接异常 → 回退弹窗，不能点了没反应 */ }
  }
  try { fallback?.(wanted) } catch { /* ignore */ }
  return false
}