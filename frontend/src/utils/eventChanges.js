/**
 * agent 日程写操作 → 前端 IndexedDB 回写。
 *
 * 背景：agent 的 create/update/delete 直接操作后端 SQLite，而日历唯一真相源是
 * 浏览器 IndexedDB；两边 id 命名空间不同（SQLite 自增整数 vs 前端 UUID）。
 * 若不回写，语音/桌宠新建的日程在主日历不可见，日程分析却从 SQLite 读到它，
 * 造成「没有日程却显示有安排」。本模块把 agent 返回的 event_changes 精确落到本地。
 *
 * 匹配策略：优先 backend_id；否则用修改前/当前的「标题 + 原日期 + 原时间」匹配。
 */
import { calendarDB } from '@/db'

export const EVENTS_CHANGED_CHANNEL = 'shengxing-events-changed'

let _channel = null
function channel() {
  if (_channel) return _channel
  try {
    if (typeof BroadcastChannel !== 'undefined') {
      _channel = new BroadcastChannel(EVENTS_CHANGED_CHANNEL)
    }
  } catch { /* 不支持时退化为仅当前窗口 */ }
  return _channel
}

/** 通知其他窗口（桌宠与主窗口是两个 renderer）日历数据已变化。 */
export function notifyEventsChanged(detail = {}) {
  const payload = { type: 'events-changed', ...detail }
  try { channel()?.postMessage(payload) } catch { /* ignore */ }
  // Electron file:// 下 BroadcastChannel 可能不互通，IPC 兜底
  try {
    if (detail.changes?.length) window.electron?.eventsChanged?.({ changes: detail.changes, batchId: detail.batchId })
  } catch { /* ignore */ }
  try { window.dispatchEvent(new CustomEvent(EVENTS_CHANGED_CHANNEL, { detail: payload })) } catch { /* ignore */ }
}

function normTime(t) {
  return String(t || '').slice(0, 5)
}

function normalizeAgentEvent(ev) {
  if (!ev || !ev.event_date || !ev.event_time) return null
  return {
    title: ev.title || '',
    description: ev.description || '',
    event_date: ev.event_date,
    event_time: normTime(ev.event_time),
    category: ev.category || 'default',
    reminder: !!ev.reminder,
    reminded: !!ev.reminded,
  }
}

async function findLocalMatch(ev, before) {
  // 1) 已建立过后端 id 映射
  if (ev?.id != null) {
    const all = await calendarDB.getAllEvents()
    const byBackend = all.find(e => e.backend_id != null && String(e.backend_id) === String(ev.id))
    if (byBackend) return byBackend
  }
  // 2) 修改：用修改前的标题/日期/时间定位旧记录
  const source = before || ev
  if (source) {
    const date = source.event_date
    const time = normTime(source.event_time)
    const title = source.title || ''
    const sameDay = await calendarDB.getEventsByDate(date)
    const exact = sameDay.find(e => normTime(e.event_time) === time && (e.title || '') === title)
    if (exact) return exact
    // 标题被模型改写/时间微调时，同日同时段仍可认为是同一条（避免重复创建）
    if (before) {
      const sameSlot = sameDay.find(e => normTime(e.event_time) === time)
      if (sameSlot) return sameSlot
    }
  }
  return null
}

/**
 * 应用一批 event_changes。
 * @param {Array} changes
 * @param {{silent?: boolean, batchId?: string}} opts silent=true 时只落库、不再广播（用于远端转发）
 * @returns {Promise<boolean>} 是否有实际写入
 */
export async function applyEventChanges(changes, opts = {}) {
  if (!Array.isArray(changes) || !changes.length) return false
  let changed = false
  for (const ch of changes) {
    if (!ch || !ch.action) continue
    const ev = ch.event || {}
    try {
      if (ch.action === 'delete') {
        const local = await findLocalMatch(ev, ch.before)
        if (local) {
          await calendarDB.removeEvent(local.id)
          changed = true
        }
      } else if (ch.action === 'update') {
        const local = await findLocalMatch(ev, ch.before)
        const fields = normalizeAgentEvent(ev)
        if (!fields) continue
        if (local) {
          await calendarDB.putEvent({
            ...local,
            ...fields,
            backend_id: ev.id ?? local.backend_id,
            updated_at: new Date().toISOString(),
          })
        } else {
          // 本地没有对应记录（例如在别的会话创建）：补一条，保证日历可见
          await calendarDB.putEvent({
            ...fields,
            id: (crypto.randomUUID && crypto.randomUUID()) || `local-${Date.now()}-${Math.random()}`,
            user_id: 'local',
            created_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
            backend_id: ev.id,
          })
        }
        changed = true
      } else if (ch.action === 'create') {
        const fields = normalizeAgentEvent(ev)
        if (!fields) continue
        const existing = await findLocalMatch(ev, null)
        if (existing) {
          // 已存在（例如前端先建过、agent 又建）：只补 backend_id，不重复插入
          if (ev.id != null && existing.backend_id == null) {
            await calendarDB.putEvent({ ...existing, backend_id: ev.id })
            changed = true
          }
          continue
        }
        await calendarDB.putEvent({
          ...fields,
          id: (crypto.randomUUID && crypto.randomUUID()) || `local-${Date.now()}-${Math.random()}`,
          user_id: 'local',
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          backend_id: ev.id,
        })
        changed = true
      }
    } catch (err) {
      console.error('[eventChanges] 回写失败', ch, err)
    }
  }
  if (changed && !opts.silent) {
    notifyEventsChanged({
      source: 'agent',
      changes,
      batchId: opts.batchId || (crypto.randomUUID && crypto.randomUUID()) || `b-${Date.now()}`,
    })
  }
  return changed
}

const _seenBatches = new Set()

/**
 * 订阅其他窗口的变更；返回取消订阅函数。
 * 收到带 changes 的远端消息时，把变更也回写到本窗口 IndexedDB（两个 renderer
 * 的存储可能因 file:// 分区而不共享），然后回调通知 store 刷新。
 */
export function onEventsChanged(cb) {
  const ch = channel()

  async function handle(data) {
    if (!data || data.type !== 'events-changed') return
    if (data.batchId) {
      if (_seenBatches.has(data.batchId)) return
      _seenBatches.add(data.batchId)
      if (_seenBatches.size > 100) _seenBatches.clear()
    }
    if (data.changes?.length) {
      // 远端窗口的变更：落本窗口库，但不再广播，避免 A→B→A 循环。
      await applyEventChanges(data.changes, { silent: true })
    }
    cb(data)
  }

  const onMsg = (e) => { handle(e?.data).catch(() => {}) }
  const onWin = (e) => {
    // 本窗口自己发出的 CustomEvent：仅刷新，不再回写
    if (e?.detail?.source === 'agent') cb(e.detail)
  }
  try {
    window.electron?.onEventsChangedIpc?.((p) => {
      handle({ type: 'events-changed', ...p }).catch(() => {})
    })
  } catch { /* 非 Electron 环境 */ }

  ch?.addEventListener?.('message', onMsg)
  try { window.addEventListener(EVENTS_CHANGED_CHANNEL, onWin) } catch { /* ignore */ }
  return () => {
    ch?.removeEventListener?.('message', onMsg)
    try { window.removeEventListener(EVENTS_CHANGED_CHANNEL, onWin) } catch { /* ignore */ }
    // preload 的 onEventsChangedIpc 未提供退订句柄，IPC 监听随窗口生命周期结束
  }
}
