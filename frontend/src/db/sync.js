import { getAllEvents } from '@/api'
import { calendarDB } from './index'

const SEED_FLAG = 'shengxing.calendar.seeded.v1'
// 用户对某一批后端备份选择「暂不恢复」后，记录其指纹，避免每次启动重复询问。
const RESTORE_DISMISS_KEY = 'shengxing.calendar.restore-dismissed.v1'

function hasSeededFlag() {
  try { return localStorage.getItem(SEED_FLAG) === '1' } catch { return false }
}
function markSeeded() {
  try { localStorage.setItem(SEED_FLAG, '1') } catch { /* 隐私模式等失败忽略 */ }
}

/** 备份指纹：事件 id + 更新时间。后端备份发生变化（新增/修改）时指纹随之变化，会再次询问。 */
function backupFingerprint(remote) {
  try {
    return remote
      .map(e => `${e.id}:${e.updated_at || ''}`)
      .sort()
      .join('|')
  } catch { return String(remote.length) }
}

function getDismissedFingerprint() {
  try { return localStorage.getItem(RESTORE_DISMISS_KEY) } catch { return null }
}
function dismissRestore(fingerprint) {
  try { localStorage.setItem(RESTORE_DISMISS_KEY, fingerprint) } catch { /* ignore */ }
}

/** 把后端备份写回本地（用户确认恢复后调用）。 */
export async function restoreRemoteEvents(remote) {
  const list = Array.isArray(remote) ? remote : []
  if (list.length) await calendarDB.bulkUpsert(list)
  markSeeded()
  try { localStorage.removeItem(RESTORE_DISMISS_KEY) } catch { /* ignore */ }
  return list.length
}

/**
 * 本地为唯一真相；后端只当「算力服务 + 只写备份」。
 * - 本地有数据 → 不拉、不合并（后端整数 id 与前端 UUID 是两套命名空间）。
 * - 本地为空且从未初始化过 → 从后端种子一次（首启/换设备）。
 * - 已初始化过但本地为空 → 不自动复活（尊重用户主动删光）；但若后端仍有备份，
 *   返回 needs-restore-confirm，由 UI 询问用户是否恢复。用户对同一批备份选择
 *   「暂不恢复」后不再重复询问；备份有新增/修改（指纹变化）时会再次提示。
 *   这样既不会让主动删除的日程悄悄复活，也能在 IndexedDB 意外丢失后一键找回。
 */
export async function syncFromBackend() {
  try {
    const localCount = await calendarDB.count()
    if (localCount > 0) {
      markSeeded()   // 老版本用户：有本地数据即视为已初始化，防止以后删空被重复种子
      return { success: true, count: localCount, mode: 'local-only' }
    }

    // 本地为空：拉一次后端备份（silent，失败不打扰，本地照常用）
    const res = await getAllEvents()
    const remote = (res.data || []).map(normalizeRemote)

    if (!hasSeededFlag()) {
      // 仅「首次初始化」且本地为空时自动种子
      await calendarDB.bulkUpsert(remote)   // 批量写入（单事务），替代逐条 putEvent
      markSeeded()                          // 即使远端为空也标记，之后以本地为准
      try { localStorage.removeItem(RESTORE_DISMISS_KEY) } catch { /* ignore */ }
      return { success: true, count: remote.length, mode: 'seed' }
    }

    if (remote.length > 0) {
      const fingerprint = backupFingerprint(remote)
      if (getDismissedFingerprint() === fingerprint) {
        return { success: true, count: 0, mode: 'restore-dismissed' }
      }
      return {
        success: true,
        count: 0,
        mode: 'needs-restore-confirm',
        remote,
        fingerprint,
        dismiss: () => dismissRestore(fingerprint),
      }
    }
    return { success: true, count: 0, mode: 'seed-skipped-empty' }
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
