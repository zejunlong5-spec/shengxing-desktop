'use strict'

// 后端崩溃重启策略。只决定“何时允许重启”，进程创建/清理仍由 main.cjs 负责。
// 不使用定时器轮询：由 backendProc 的 exit 事件和对话前 ensure 触发。
function createBackendSupervisor(options = {}) {
  const windowMs = options.windowMs || 60000
  const maxRestarts = options.maxRestarts || 3
  const now = options.now || Date.now
  const setTimeoutFn = options.setTimeoutFn || setTimeout
  const clearTimeoutFn = options.clearTimeoutFn || clearTimeout
  let restartTimes = []
  let restartTimer = null
  let starting = null
  let startingGeneration = 0

  function canRestart() {
    const at = now()
    restartTimes = restartTimes.filter(t => at - t < windowMs)
    return restartTimes.length < maxRestarts
  }

  function clearScheduled() {
    if (restartTimer) {
      clearTimeoutFn(restartTimer)
      restartTimer = null
    }
  }

  function recordStart() {
    restartTimes.push(now())
  }

  function scheduleRestart(delayMs, restart) {
    if (restartTimer || !canRestart()) return false
    restartTimer = setTimeoutFn(() => {
      restartTimer = null
      if (!canRestart()) return
      // 与手动 ensure 共用 starting；定时器触发时若已有启动链，只等待它。
      ensure(restart, async () => false).catch(() => false)
    }, delayMs)
    return true
  }

  function resetFailures() {
    restartTimes = []
    clearScheduled()
  }

  // 进程已退出时，旧健康等待不能继续占用 starting；下一次定时/手动恢复应重新启动。
  function invalidateStarting() {
    startingGeneration += 1
    starting = null
  }

  // start 返回 true 表示健康可用；并发 ensure 共用同一个 Promise。
  async function ensure(start, health) {
    if (starting) return starting
    const generation = ++startingGeneration
    const promise = (async () => {
      if (await health()) {
        resetFailures()
        return true
      }
      if (!canRestart()) return false
      let ok = false
      try {
        ok = !!(await start())
      } finally {
        if (ok) resetFailures()
        else recordStart()
      }
      return ok
    })()
    starting = promise
    try {
      return await promise
    } finally {
      if (startingGeneration === generation && starting === promise) starting = null
    }
  }

  return {
    canRestart, recordStart, scheduleRestart, resetFailures, ensure,
    clearScheduled, invalidateStarting,
  }
}

module.exports = { createBackendSupervisor }
