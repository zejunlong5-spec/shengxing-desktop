/**
 * 本地 IndexedDB 日程数据库（前端侧）
 *
 * 与后端 SQLite `events` 表结构一一对应。
 * 前端通过本模块直接遍历/查询本地数据库，无需反复请求后端。
 *
 * 使用方式：
 *   import { calendarDB } from '@/db'
 *   const events = await calendarDB.getEventsByDate('2026-06-01')
 */

import Dexie from 'dexie'

// ─── 数据库定义 ────────────────────────────────────────────────
class CalendarDatabase extends Dexie {
  constructor() {
    super('CalendarDB')

    this.version(1).stores({
      // `&id` = 主键（与后端 id 一致）
      // 复合索引用于高效查询
      events:
        '&id, event_date, [event_date+event_time], category, [reminder+reminded+event_date+event_time]',
    })

    /** @type {Dexie.Table} */
    this.events = this.table('events')
  }

  // ─── 遍历 / 查询方法 ────────────────────────────────────────

  /** 获取所有事件（按日期+时间排序） */
  async getAllEvents() {
    return this.events.orderBy('event_date').toArray()
  }

  /** 按 ID 获取单个事件 */
  async getEventById(id) {
    return this.events.get(id)
  }

  /** 查某天的事件（按时间排序） */
  async getEventsByDate(dateStr) {
    return this.events
      .where('event_date')
      .equals(dateStr)
      .sortBy('event_time')
  }

  /** 查某月的事件（日历圆点用） */
  async getEventsByMonth(year, month) {
    const prefix = `${year}-${String(month).padStart(2, '0')}`
    return this.events
      .where('event_date')
      .between(
        `${prefix}-01`,
        `${prefix}-31`,
        true, // include lower
        true  // include upper
      )
      .toArray()
  }

  /** 搜索事件（按标题关键词，可选限定日期） */
  async searchEvents(keyword, dateStr) {
    let collection = this.events.orderBy('event_date')
    if (dateStr) {
      collection = collection.filter(
        (e) =>
          e.event_date === dateStr &&
          e.title.toLowerCase().includes(keyword.toLowerCase())
      )
    } else {
      collection = collection.filter((e) =>
        e.title.toLowerCase().includes(keyword.toLowerCase())
      )
    }
    return collection.toArray()
  }

  /** 某天是否有事件（快速判断） */
  async hasEventsOnDate(dateStr) {
    const count = await this.events.where('event_date').equals(dateStr).count()
    return count > 0
  }

  /** 统计每天事件数（用于日历圆点） */
  async getEventCountMap(year, month) {
    const prefix = `${year}-${String(month).padStart(2, '0')}`
    const events = await this.events
      .where('event_date')
      .between(`${prefix}-01`, `${prefix}-31`, true, true)
      .toArray()

    const map = {}
    for (const e of events) {
      map[e.event_date] = (map[e.event_date] || 0) + 1
    }
    return map
  }

  /** 按分类筛选 */
  async getEventsByCategory(category) {
    return this.events.where('category').equals(category).toArray()
  }

  // ─── 写入方法（供 sync 模块使用） ──────────────────────────

  /** 批量写入/更新事件（以 id 为键 upsert） */
  async bulkUpsert(events) {
    if (!events || events.length === 0) return
    return this.events.bulkPut(events)
  }

  /** 插入或更新单条事件 */
  async putEvent(event) {
    return this.events.put(event)
  }

  /** 删除单条事件 */
  async removeEvent(id) {
    return this.events.delete(id)
  }

  /** 按 updated_at 合并：仅当远端更新时间更晚才覆盖本地 */
  async bulkMerge(remoteEvents) {
    if (!remoteEvents?.length) return
    await this.transaction('rw', this.events, async () => {
      for (const r of remoteEvents) {
        const local = await this.events.get(r.id)
        if (!local || (r.updated_at || '') > (local.updated_at || '')) {
          await this.events.put(r)
        }
      }
    })
  }

  /** 清空事件表 */
  async clearAll() {
    return this.events.clear()
  }

  /** 获取本地事件总数 */
  async count() {
    return this.events.count()
  }
}

// ─── 单例导出 ──────────────────────────────────────────────────
export const calendarDB = new CalendarDatabase()
