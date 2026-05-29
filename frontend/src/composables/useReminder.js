// composables/useReminder.js
// 接收 /sse/reminders 的提醒推送 → 系统通知 + 应用内通知 + 浏览器播报 → 刷新列表。
import { onMounted, onUnmounted } from 'vue'
import { ElNotification } from 'element-plus'
import dayjs from 'dayjs'
import { useCalendarStore } from '@/stores/calendar'
import { useSpeech } from '@/composables/useSpeech'

export function useReminder() {
  const store = useCalendarStore()
  const { speak } = useSpeech()

  let source = null
  let closedByUs = false

  function notify(ev) {
    const title = '⏰ 事件提醒'
    const body = `${ev.event_time} ${ev.title}`

    // ① 系统通知（已授权时），失败降级到应用内通知
    if ('Notification' in window && Notification.permission === 'granted') {
      try { new Notification(title, { body }) } catch { /* 忽略 */ }
    }
    // ② 应用内通知：duration:0 常驻，避免用户错过
    ElNotification({ title, message: body, type: 'warning', duration: 0 })
    // ③ 浏览器播报（服务端 pyttsx3 用户听不到，见 useSpeech）
    speak(`提醒您：${ev.title}`)
    // ④ 记入历史 + 刷新（事件已被后端置 reminded=1，铃铛/圆点状态要同步）
    store.pushReminder(ev)
    if (ev.event_date === store.selectedDate) {
      store.fetchDayEvents(store.selectedDate)
    }
    const d = dayjs(ev.event_date)
    if (d.year() === store.viewYear && d.month() + 1 === store.viewMonth) {
      store.fetchMonthEvents()
    }
  }

  function connect() {
    // 经 Vite /sse 代理转发到后端（Day2 的 vite.config.js 已配）
    source = new EventSource('/sse/reminders')

    source.addEventListener('open', () => console.debug('[SSE] connected'))
    source.addEventListener('reminder', (e) => {
      try { notify(JSON.parse(e.data).event) } catch (err) { console.error(err) }
    })
    source.addEventListener('ping', () => { /* 心跳，忽略即可 */ })

    source.onerror = () => {
      // EventSource 默认会自动重连；仅在彻底 CLOSED 时手动兜底
      if (!closedByUs && source.readyState === EventSource.CLOSED) {
        setTimeout(connect, 3000)
      }
    }
  }

  onMounted(connect)
  onUnmounted(() => {
    closedByUs = true
    if (source) source.close()
  })
}
