// composables/useReminder.js
// 本地定时扫描：打开 app 后每分钟扫一遍 IndexedDB，
// 找到"到点且未提醒"的事件 → 应用内通知 + 播报 + 置 reminded=true。
// 不依赖后端，不建 SSE 连接（符合"纯展示、打开看一眼"架构）。
import { onMounted, onUnmounted } from 'vue'
import { ElNotification } from 'element-plus'
import dayjs from 'dayjs'
import { calendarDB } from '@/db'
import { useCalendarStore } from '@/stores/calendar'
import { useSpeech } from '@/composables/useSpeech'

const SCAN_INTERVAL = 60_000   // 每分钟扫一次
const LEAD_MINUTES   = 0       // 提前量：0=到点提醒；可调成提前 5 分钟等

export function useReminder() {
  const store = useCalendarStore()
  const { speak } = useSpeech()
  let timer = null

  async function fireReminder(ev) {
    const title = '⏰ 事件提醒'
    const body = `${ev.event_time} ${ev.title}`
    if ('Notification' in window && Notification.permission === 'granted') {
      try { new Notification(title, { body }) } catch { /* 忽略 */ }
    }
    ElNotification({ title, message: body, type: 'warning', duration: 0 })
    // 桌宠切「提醒」形象，8 秒后回待机
    try { window.electron?.petSetState?.('reminder') } catch { /* ignore */ }
    setTimeout(() => { try { window.electron?.petSetState?.('idle') } catch { /* ignore */ } }, 8000)
    speak(`提醒您：${ev.title}`)
    store.pushReminder(ev)

    // 本地置 reminded=true（替代原"后端置 reminded=1"）
    await calendarDB.putEvent({ ...ev, reminded: true, updated_at: new Date().toISOString() })

    // 刷新当前视图的铃铛/圆点
    if (ev.event_date === store.selectedDate) store.fetchDayEvents(store.selectedDate)
    const d = dayjs(ev.event_date)
    if (d.year() === store.viewYear && d.month() + 1 === store.viewMonth) store.fetchMonthEvents()
  }

  async function scan() {
    const now = dayjs()
    const today = now.format('YYYY-MM-DD')
    let events = []
    try { events = await calendarDB.getEventsByDate(today) } catch { return }
    for (const ev of events) {
      if (!ev.reminder || ev.reminded) continue
      const t = dayjs(`${ev.event_date} ${ev.event_time}`)
      // 到点（含提前量）且尚未过去太久（24h 内）→ 触发
      const diffMin = t.diff(now, 'minute')
      if (diffMin <= LEAD_MINUTES && t.diff(now, 'hour') > -24) {
        await fireReminder(ev)
      }
    }
  }

  onMounted(() => {
    scan()                              // 打开即扫一次（"看一眼"的核心）
    timer = setInterval(scan, SCAN_INTERVAL)
    // 回到前台时补扫一次（手机锁屏后定时器会被节流）
    document.addEventListener('visibilitychange', onVisible)
  })
  onUnmounted(() => {
    if (timer) clearInterval(timer)
    document.removeEventListener('visibilitychange', onVisible)
  })
  function onVisible() { if (document.visibilityState === 'visible') scan() }
}
