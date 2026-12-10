// stores/conversations.js —— 智能助手会话的单一数据源（主窗口）。
// 会话与消息持久化在后端 SQLite；桌宠窗口经主进程 IPC 与本 store 实时同步，
// 两边共用同一个 activeSessionId，对话不再各算各的。
import { defineStore } from 'pinia'
import {
  listAgentSessions,
  getAgentMessages,
  createAgentSession,
  deleteAgentSession,
} from '@/api'

const E = () => (typeof window !== 'undefined' ? window.electron : null)

export function genMsgId() {
  return 'm_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 8)
}

function normalize(m) {
  const role = m.role
  const text = m.text ?? m.content ?? ''
  // tool 原始结果、只有 tool_calls 的空 assistant 中间消息只供模型使用，
  // 不能作为聊天气泡展示（否则会出现大段 JSON 和空气泡）。
  if (role !== 'user' && role !== 'assistant') return null
  if (role === 'assistant' && !String(text).trim()) return null
  return {
    id: m.id || genMsgId(),
    role,
    text,
    steps: m.steps || [],
  }
}

export const useConversationsStore = defineStore('conversations', {
  state: () => ({
    sessions: [],        // [{id,title,created_at,updated_at,last_message_at}]
    activeId: null,
    messages: [],        // 当前会话消息（UI 渲染用）
    _initialized: false,
  }),
  getters: {
    activeSession: (s) => s.sessions.find((x) => x.id === s.activeId) || null,
  },
  actions: {
    /** 启动时拉取当前活跃会话 + 列表 + 消息（幂等）。 */
    async init() {
      if (this._initialized) return
      this._initialized = true
      try {
        // 后端冷启动可能尚未就绪：主进程 ensureActiveSession 已内置重试，这里再补一层，避免过早拿到 null 后误选最新会话。
        let id = null
        for (let attempt = 0; attempt < 4; attempt++) {
          id = (await E()?.chatGetActiveSession?.()) || null
          if (id) break
          if (attempt < 3) await new Promise((r) => setTimeout(r, 400))
        }
        if (id) this.activeId = id
      } catch {}
      await this.refreshSessions()
      // 主进程始终没给出活跃会话（后端长时间不可用）才退而取列表第一项；主进程就绪后会通过
      // chat:active-session-changed 广播纠正为权威 id，避免界面长期停在错误的最新会话上。
      if (!this.activeId && this.sessions.length) this.activeId = this.sessions[0].id
      if (this.activeId) await this.loadMessages(this.activeId)
    },

    async refreshSessions() {
      try {
        const res = await listAgentSessions()
        this.sessions = (res && res.data) || []
      } catch {
        this.sessions = []
      }
      if (this.activeId && !this.sessions.some((s) => s.id === this.activeId)) {
        // 当前活跃会话被另一端删掉了 → 切到列表第一项，加载其消息并同步给桌宠
        const next = this.sessions.length ? this.sessions[0].id : null
        this.activeId = next
        if (!next) { this.messages = [] }
        else {
          this.loadMessages(next)
          try { E()?.chatSetActiveSession?.(next) } catch { /* ignore */ }
        }
      }
    },

    async loadMessages(id) {
      if (!id) { this.messages = []; return }
      try {
        const res = await getAgentMessages(id)
        if (id === this.activeId) {
          this.messages = ((res && res.data) || []).map(normalize).filter(Boolean)
        }
      } catch {
        if (id === this.activeId) this.messages = []
      }
    },

    async switchSession(id) {
      if (!id || id === this.activeId) return
      this.activeId = id
      try { E()?.chatSetActiveSession?.(id) } catch { /* ignore */ }
      await this.loadMessages(id)
    },

    async newSession() {
      try {
        const res = await createAgentSession('新对话')
        const sess = res && res.data
        if (sess && sess.id) {
          this.activeId = sess.id
          this.messages = []
          try { E()?.chatSetActiveSession?.(sess.id) } catch { /* ignore */ }
          await this.refreshSessions()
          try { E()?.chatSessionsChanged?.() } catch { /* ignore */ }
          return sess.id
        }
      } catch { /* ignore */ }
      return null
    },

    async deleteSession(id) {
      if (!id) return
      try { await deleteAgentSession(id) } catch { /* ignore */ }
      this.sessions = this.sessions.filter((s) => s.id !== id)
      try { E()?.chatSessionsChanged?.() } catch { /* ignore */ }
      if (id === this.activeId) {
        if (this.sessions.length) await this.switchSession(this.sessions[0].id)
        else await this.newSession()
      }
    },

    _pushUnique(msg) {
      if (!msg || !msg.id) return
      if (this.messages.some((m) => m.id === msg.id)) return   // IPC 去重
      this.messages.push(msg)
    },

    /** 本端用户发了一条 → 进列表 + 广播给桌宠。 */
    appendUser(text) {
      const msg = { id: genMsgId(), role: 'user', text, steps: [] }
      this._pushUnique(msg)
      try { E()?.chatAppendMessage?.(this.activeId, msg) } catch { /* ignore */ }
      return msg
    },

    /** 本端收到助手回复 → 进列表 + 广播 + 刷列表（标题/时间可能变）。 */
    appendAssistant({ reply, steps }) {
      const msg = { id: genMsgId(), role: 'assistant', text: reply || '（没有回复）', steps: steps || [] }
      this._pushUnique(msg)
      try { E()?.chatAppendMessage?.(this.activeId, msg) } catch { /* ignore */ }
      this.refreshSessions().then(() => { try { E()?.chatSessionsChanged?.() } catch { /* ignore */ } })
      return msg
    },

    /** 出错兜底提示 → 进列表 + 广播（让桌宠也能看到失败）。 */
    appendError(text) {
      const msg = { id: genMsgId(), role: 'assistant', text, steps: [] }
      this._pushUnique(msg)
      try { E()?.chatAppendMessage?.(this.activeId, msg) } catch { /* ignore */ }
      return msg
    },

    /** 仅本地显示、不广播不持久化（如阅读器状态注入）。 */
    appendLocalOnly(role, text, steps = []) {
      this._pushUnique({ id: genMsgId(), role, text, steps })
    },

    // ── 接收桌宠（或另一端）广播 ────────────────────────────────────
    onRemoteMessage(payload) {
      if (!payload || !payload.message) return
      const { sessionId, message } = payload
      if (sessionId && sessionId !== this.activeId) {
        // 其它会话有新动静 → 刷列表让它冒上来，但不打断当前会话
        this.refreshSessions()
        return
      }
      this._pushUnique(normalize(message))
    },
    onRemoteActiveChanged(id) {
      if (!id || id === this.activeId) return
      this.activeId = id
      this.loadMessages(id)
    },
    onRemoteSessionsChanged() {
      this.refreshSessions()
    },
  },
})
