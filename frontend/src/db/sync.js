import { getAllEvents } from '@/api'
import { calendarDB } from './index'

/** 在线合并同步：后端数据按 updated_at 合并入本地，本地较新的不被覆盖 */
export async function syncFromBackend() {
  try {
    const res = await getAllEvents()
    const remote = (res.data || []).map(normalizeRemote)   // 0/1→bool、补 user_id
    const localCount = await calendarDB.count()

    if (localCount === 0) {
      // 首次种子：本地空，直接灌入
      if (remote.length) await calendarDB.bulkUpsert(remote)
      return { success: true, count: remote.length, mode: 'seed' }
    }
    // 已有本地数据：逐条按 updated_at 合并
    await calendarDB.bulkMerge(remote)
    return { success: true, count: remote.length, mode: 'merge' }
  } catch (err) {
    console.error('[sync] 同步失败：', err)
    return { success: false, count: 0, error: err }
  }
}

/** 后端字段 → 前端模型：0/1 转 boolean，补 user_id */
function normalizeRemote(e) {
  return {
    ...e,
    id: String(e.id),                       // 兼容：后端整数 id 转字符串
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
