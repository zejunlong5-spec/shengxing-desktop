"""桌宠事件触发器（petTrigger.js）

订阅后端推送事件（SSE/IPC/window events），自动切换桌宠状态。
不碰 main.js 任何现有逻辑，只加 window.addEventListener。

触发来源：
- SSE /sse 端点推送的日程提醒事件
- Electron IPC 推送的系统事件（日程创建/删除、Agent 工具调用结果）
- window.customEvents（main.js 内部 dispatch 的事件）

可扩展：
- 加更多事件类型：网络断开 → droop，CPU 高负载 → thinking
- 加自定义持续时间：事件结束后自动回 idle
"""

// ── 事件 → 桌宠状态映射 ──
const EVENT_STATE_MAP = {
  // 日程提醒到达 → reminder（铃铛动画）
  'sx-reminder-incoming': {
    state: 'reminder',
    duration: 5000,  // 5 秒后回 idle
  },
  // Agent 调工具成功 → confirm（点头）
  'sx-tool-success': {
    state: 'confirm',
    duration: 1500,
  },
  // Agent 调工具失败 → error（低头）
  'sx-tool-fail': {
    state: 'error',
    duration: 2000,
  },
  // 新建日程 → welcome（挥手/开心）
  'sx-event-created': {
    state: 'welcome',
    duration: 2500,
  },
  // 日程删除 → goodbye（道别）
  'sx-event-deleted': {
    state: 'goodbye',
    duration: 2500,
  },
  // 导航开始 → navigate（指向）
  'sx-navigate-start': {
    state: 'navigate',
    duration: 0,  // 保持到导航结束
  },
  // 导航结束 → located（平稳）
  'sx-navigate-end': {
    state: 'located',
    duration: 3000,
  },
  // 定位成功 → located
  'sx-located': {
    state: 'located',
    duration: 2000,
  },
  // 网络异常 → error
  'sx-network-offline': {
    state: 'error',
    duration: 0,  // 保持到恢复
  },
  // 网络恢复 → gesture（挥手表示"好了"）
  'sx-network-online': {
    state: 'gesture',
    duration: 2000,
  },
}

// 防止短时间内被多个事件来回打断的简单防抖
let _pendingTimers = new Map()

function setPetState(newState) {
  // main.js 暴露在 window 的 setState 函数
  if (typeof window.setPetState === 'function') {
    window.setPetState(newState)
  }
}

function applyTrigger(eventName, payload) {
  const config = EVENT_STATE_MAP[eventName]
  if (!config) return

  // 清旧 timer（同事件连续来只保留最后一次）
  if (_pendingTimers.has(eventName)) {
    clearTimeout(_pendingTimers.get(eventName))
    _pendingTimers.delete(eventName)
  }

  setPetState(config.state)

  if (config.duration > 0) {
    const t = setTimeout(() => {
      setPetState('idle')
      _pendingTimers.delete(eventName)
    }, config.duration)
    _pendingTimers.set(eventName, t)
  }
}

// ── 订阅所有事件 ──
export function initPetTriggers() {
  for (const eventName of Object.keys(EVENT_STATE_MAP)) {
    window.addEventListener(eventName, (e) => {
      applyTrigger(eventName, e.detail)
    })
  }

  // SSE: 后端 /sse 端点推送的日程提醒
  // main.js 里已有 SSE 监听，这里只监听 main.js dispatch 的事件
  //   window.dispatchEvent(new CustomEvent('sx-reminder-incoming', { detail: {...} }))

  // Electron IPC: 系统事件
  try {
    window.electron?.onEventCreated?.((payload) => {
      window.dispatchEvent(new CustomEvent('sx-event-created', { detail: payload }))
    })
    window.electron?.onEventDeleted?.((payload) => {
      window.dispatchEvent(new CustomEvent('sx-event-deleted', { detail: payload }))
    })
    window.electron?.onReminder?.((payload) => {
      window.dispatchEvent(new CustomEvent('sx-reminder-incoming', { detail: payload }))
    })
  } catch (_) { /* 非 Electron 环境 */ }

  // 网络状态
  window.addEventListener('offline', () => {
    window.dispatchEvent(new CustomEvent('sx-network-offline'))
  })
  window.addEventListener('online', () => {
    window.dispatchEvent(new CustomEvent('sx-network-online'))
  })

  console.log(`[petTrigger] 已注册 ${Object.keys(EVENT_STATE_MAP).length} 个事件触发器`)
}

// ── 单元测试导出 ──
export { EVENT_STATE_MAP, applyTrigger }

// 自动初始化（main.js 通过 import 触发）
if (typeof window !== 'undefined') {
  // 等 DOM 就绪再 init，确保 main.js 先注册好 window.setPetState
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initPetTriggers, { once: true })
  } else {
    initPetTriggers()
  }
}
