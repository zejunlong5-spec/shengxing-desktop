// composables/useReminder.js
// 本地定时扫描：打开 app 后每分钟扫一遍 IndexedDB，
// 找到"到点且未提醒"的事件 → 应用内通知 + 播报 + 置 reminded=true。
// 安心模式下（reminderRepeat 开）：提醒需应答才停，没听见每隔几分钟再响。
import { onMounted, onUnmounted } from 'vue'
import { ElNotification } from 'element-plus'
import dayjs from 'dayjs'
import { calendarDB } from '@/db'
import { useCalendarStore } from '@/stores/calendar'
import { useSettingsStore } from '@/stores/settings'
import { useSpeech } from '@/composables/useSpeech'

const SCAN_INTERVAL = 60_000   // 每分钟扫一次
const LEAD_MINUTES   = 0       // 提前量：0=到点提醒
const REPEAT_EVERY_MS = 180_000   // 安心模式：没应答则每 3 分钟再响
const REPEAT_MAX = 20              // 最多重复约 1 小时，防止永久响

// 模块级：正在重复播报的提醒（event.id → 定时器），供外部应答时统一停止
const repeatTimers = new Map()

/** 应答所有正在重复的提醒（用户点通知 / 发消息 → 停止重复播报）。 */
export function acknowledgeReminders() {
  repeatTimers.forEach(id => clearInterval(id))
  repeatTimers.clear()
  try { ElNotification.closeAll() } catch { /* ignore */ }
}

export function useReminder() {
  const store = useCalendarStore()
  const { speak } = useSpeech()
  let timer = null
  let curNotification = null   // 当前这一轮的通知实例（点击即应答）

  function getSettings() { try { return useSettingsStore() } catch { return null } }

  async function fireReminder(ev) {
    const st = getSettings()
    const repeat = !!(st && st.reminderRepeat)
    const title = '⏰ 事件提醒'
    const body = `${ev.event_time} ${ev.title}`

    const ackAndClose = () => {
      acknowledgeReminders()
      if (curNotification) { try { curNotification.close() } catch { /* ignore */ } }
    }

    if ('Notification' in window && Notification.permission === 'granted') {
      try { new Notification(title, { body }) } catch { /* 忽略 */ }
    }
    curNotification = ElNotification({
      title,
      message: repeat ? `${body}（点此停止提醒）` : body,
      type: 'warning',
      duration: 0,
      onClick: ackAndClose,
    })
    // 桌宠切「提醒」形象，8 秒后回待机
    try { window.electron?.petSetState?.('reminder') } catch { /* ignore */ }
    setTimeout(() => { try { window.electron?.petSetState?.('idle') } catch { /* ignore */ } }, 8000)

    const spoken = repeat
      ? `提醒您：${ev.title}。点一下通知，或者跟我说句话，我就不响了。`
      : `提醒您：${ev.title}`
    speak(spoken)
    store.pushReminder(ev)

    // 本地置 reminded=true（避免每分钟扫描重复触发；安心模式的重复由下面定时器负责）
    await calendarDB.putEvent({ ...ev, reminded: true, updated_at: new Date().toISOString() })
    if (ev.event_date === store.selectedDate) store.fetchDayEvents(store.selectedDate)
    const d = dayjs(ev.event_date)
    if (d.year() === store.viewYear && d.month() + 1 === store.viewMonth) store.fetchMonthEvents()

    // 安心模式：没应答则每隔几分钟再播报一次
    if (repeat) {
      const id = setInterval(() => speak(spoken), REPEAT_EVERY_MS)
      repeatTimers.set(ev.id, id)
      setTimeout(() => {
        if (repeatTimers.has(ev.id)) { clearInterval(repeatTimers.get(ev.id)); repeatTimers.delete(ev.id) }
      }, REPEAT_EVERY_MS * REPEAT_MAX)
    }
  }

  async function scan() {
    const now = dayjs()
    const today = now.format('YYYY-MM-DD')
    let events = []
    try { events = await calendarDB.getEventsByDate(today) } catch { return }
    for (const ev of events) {
      if (!ev.reminder || ev.reminded) continue
      const t = dayjs(`${ev.event_date} ${ev.event_time}`)
      const diffMin = t.diff(now, 'minute')
      if (diffMin <= LEAD_MINUTES && t.diff(now, 'hour') > -24) {
        await fireReminder(ev)
      }
    }
  }

  onMounted(() => {
    scan()
    timer = setInterval(scan, SCAN_INTERVAL)
    document.addEventListener('visibilitychange', onVisible)
  })
  onUnmounted(() => {
    if (timer) clearInterval(timer)
    repeatTimers.forEach(id => clearInterval(id))
    repeatTimers.clear()
    document.removeEventListener('visibilitychange', onVisible)
  })
  function onVisible() { if (document.visibilityState === 'visible') scan() }
}
