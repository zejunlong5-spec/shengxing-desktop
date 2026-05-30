import dayjs from 'dayjs'
import { computed } from 'vue'
import { useCalendarStore } from '@/stores/calendar'

export function useCalendar() {
  const store = useCalendarStore()

  /**
   * 生成 42 个日期格子。
   *
   * 算法：
   * 1. 算出本月 1 号是周几（0=周日，1=周一...）
   * 2. 往前补到周一（中国习惯周一开头）
   * 3. 从这个起始日连续填 42 天
   *
   * 每个格子的数据结构：
   * {
   *   date: "2026-06-01",   → 用于查询和 key
   *   day: 1,               → 格子上显示的数字
   *   isCurrentMonth: true, → 灰色 or 正常色
   *   isToday: false,       → 今天高亮
   *   isSelected: false,    → 选中态
   *   eventCount: 0,        → 圆点数量
   * }
   */
  const cells = computed(() => {
    const year = store.viewYear
    const month = store.viewMonth
    const enrich = store.enrichment

    // 本月 1 号
    const firstDay = dayjs(`${year}-${String(month).padStart(2, '0')}-01`)
    // 周几（dayjs: 0=周日，转换为 0=周一 方便计算）
    let weekday = firstDay.day() // 0-6, 0=Sunday
    weekday = weekday === 0 ? 6 : weekday - 1 // 转为 0=Mon

    // 日历起始日 = 1号往前推 weekday 天
    const startDate = firstDay.subtract(weekday, 'day')

    const result = []
    for (let i = 0; i < 42; i++) {
      const d = startDate.add(i, 'day')
      const dateStr = d.format('YYYY-MM-DD')
      const info = enrich[dateStr] || {}
      result.push({
        date: dateStr,
        day: d.date(),
        isCurrentMonth: d.month() + 1 === month,
        isToday: dateStr === store.today,
        isSelected: dateStr === store.selectedDate,
        eventCount: store.eventCountMap[dateStr] || 0,
        // 富化数据
        lunar: info.lunar || '',
        term: info.term || null,
        holiday: info.holiday || null,
        highlight: info.highlight || false,
        weekend: info.weekend || false,
      })
    }
    return result
  })

  /** 星期表头 */
  const weekHeaders = ['一', '二', '三', '四', '五', '六', '日']

  return { cells, weekHeaders }
}
