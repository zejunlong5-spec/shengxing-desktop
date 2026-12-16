import dayjs from 'dayjs'
import { onBeforeUnmount, onMounted } from 'vue'

/**
 * 跨午夜/系统休眠恢复后的日期核对。
 * check 会在挂载、定时到期、窗口重新可见时执行；调用方自行判断日期是否真的变化。
 */
export function useCalendarDay(check) {
  let timer = null
  let disposed = false

  function clearTimer() {
    if (timer) { clearTimeout(timer); timer = null }
  }

  function scheduleNext() {
    clearTimer()
    if (disposed) return
    const now = dayjs()
    const nextMidnight = now.startOf('day').add(1, 'day')
    // 最多 6 小时核对一次，兼顾系统时钟被手动调整、休眠后 setTimeout 延迟触发。
    const delay = Math.min(6 * 60 * 60 * 1000, Math.max(1000, nextMidnight.diff(now) + 250))
    timer = setTimeout(async () => {
      timer = null
      await runCheck()
      scheduleNext()
    }, delay)
  }

  async function runCheck() {
    try { await check?.(dayjs().format('YYYY-MM-DD')) } catch { /* 日期刷新失败不能影响定时器 */ }
  }

  function onVisible() {
    if (document.visibilityState === 'visible') {
      runCheck()
      scheduleNext()
    }
  }

  function onFocus() { runCheck() }

  onMounted(() => {
    runCheck()
    scheduleNext()
    document.addEventListener('visibilitychange', onVisible)
    window.addEventListener('focus', onFocus)
  })

  onBeforeUnmount(() => {
    disposed = true
    clearTimer()
    document.removeEventListener('visibilitychange', onVisible)
    window.removeEventListener('focus', onFocus)
  })

  return { refreshToday: runCheck, scheduleNext }
}
