/**
 * 数据库同步服务
 *
 * 负责将后端 SQLite 数据库同步到前端 IndexedDB。
 * - 全量同步：拉取后端全部事件 → 写入本地 IndexedDB
 * - 增量同步（预留）：按 updated_at 字段增量拉取
 *
 * 使用方式：
 *   import { syncFromBackend } from '@/db/sync'
 *   await syncFromBackend()
 */

import { getAllEvents } from '@/api'
import { calendarDB } from './index'

/** 全量同步：从后端拉取全部事件写入本地数据库 */
export async function syncFromBackend() {
  try {
    const res = await getAllEvents()
    const events = res.data || []

    // 先清空再全量写入（全量同步策略）
    await calendarDB.clearAll()
    if (events.length > 0) {
      await calendarDB.bulkUpsert(events)
    }

    console.log(
      `[sync] 同步完成：${events.length} 条事件已写入本地 IndexedDB`
    )
    return { success: true, count: events.length }
  } catch (err) {
    console.error('[sync] 同步失败：', err)
    return { success: false, count: 0, error: err }
  }
}

/** 获取本地数据库状态 */
export async function getDbStatus() {
  const count = await calendarDB.count()
  return { count, dbName: 'CalendarDB' }
}
