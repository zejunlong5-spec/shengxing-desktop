import { getAllEvents } from '@/api'
import { calendarDB } from './index'

/**
 * 关合并版：后端只当「算力服务 + 只写备份」。
 * - 本地已有数据 → 直接不动本地，绝不把后端数据合并进来
 *   （后端整数 id 与前端 UUID 是两套命名空间，合并会复制/复活事件）。
 * - 本地为空（首启 / 清过数据）→ 从后端种子一次，当作恢复。
 */
export async function syncFromBackend() {
  try {
    const localCount = await calendarDB.count()
    if (localCount > 0) {
      // 本地为唯一真相：不拉、不合并
      return { success: true, count: localCount, mode: 'local-only' }
    }
    // 仅本地为空时才种子
    const res = await getAllEvents()
    const remote = (res.data || []).map(normalizeRemote)
    for (const ev of remote) {
      await calendarDB.putEvent(ev)   // putEvent 确定已有，避免依赖 bulkUpsert
    }
    return { success: true, count: remote.length, mode: 'seed' }
  } catch (err) {
    console.error('[sync] 种子同步失败：', err)
    return { success: false, count: 0, error: err }
  }
}

/** 后端字段 → 前端模型：0/1 转 boolean，补 user_id */
function normalizeRemote(e) {
  return {
    ...e,
    id: String(e.id),
    user_id: e.user_id || 'local',
    reminder: !!e.reminder,
    reminded: !!e.reminded,
    updated_at: e.updated_at || e.created_at || new Date(0).toISOString(),
  }
}

export async function getDbStatus() {
  const count = await calendarDB.count()
  return { count, dbName: 'CalendarDB' }
}
