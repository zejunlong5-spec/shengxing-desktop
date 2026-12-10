import { getAllEvents } from '@/api'
import { calendarDB } from './index'

const SEED_FLAG = 'shengxing.calendar.seeded.v1'

function hasSeededFlag() {
  try { return localStorage.getItem(SEED_FLAG) === '1' } catch { return false }
}
function markSeeded() {
  try { localStorage.setItem(SEED_FLAG, '1') } catch { /* 隐私模式等失败忽略 */ }
}

/**
 * 本地为唯一真相；后端只当「算力服务 + 只写备份」。
 * - 本地有数据 → 不拉、不合并（后端整数 id 与前端 UUID 是两套命名空间）。
 * - 本地为空且从未初始化过 → 从后端种子一次（首启/恢复）。
 * - 已初始化过但本地被删空 → 保持空，绝不再从后端复活已删除的事件。
 *   （否则用户删光后下次启动，后端残留副本会被重新拉回日历。）
 */
export async function syncFromBackend() {
  try {
    const localCount = await calendarDB.count()
    if (localCount > 0) {
      markSeeded()   // 老版本用户：有本地数据即视为已初始化，防止以后删空被重复种子
      return { success: true, count: localCount, mode: 'local-only' }
    }
    if (hasSeededFlag()) {
      return { success: true, count: 0, mode: 'seed-skipped-empty' }
    }
    // 仅「首次初始化」且本地为空时种子
    const res = await getAllEvents()
    const remote = (res.data || []).map(normalizeRemote)
    await calendarDB.bulkUpsert(remote)   // 批量写入（单事务），替代逐条 putEvent
    markSeeded()                          // 即使远端为空也标记，之后以本地为准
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
