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

function messageKey(role, text) {
  return `${role}\u0000${String(text || '').trim()}`
}

/**
 * 历史快照可能在本轮流式输出期间发出，返回时还没有当前用户/助手消息。
 * 不能整表替换掉这些本地气泡；等后续历史包含同一内容时再用持久化版本去重。
 */
export function mergeHistoryWithLocal(history, local, sessionOwnsMessages = true) {
  if (!sessionOwnsMessages || !Array.isArray(local) || !local.length) return history
  const used = new Set()
  const unmatched = []
  for (const msg of local) {
    if (!msg || !String(msg.id || '').startsWith('m_')) continue
    const matchIndex = history.findIndex((h, i) => !used.has(i)
      && messageKey(h.role, h.text) === messageKey(msg.role, msg.text))
    // 不做“历史长回复以当前分片为前缀”的模糊合并：上一轮回复也可能拥有相同
    // 前缀，误并会删掉本轮正在生成的气泡。未精确匹配的本地消息先保留，
    // 等最终文本一致或下次进入会话时再去重。
    if (matchIndex >= 0) {
      used.add(matchIndex)
      continue
    }
    unmatched.push(msg)
  }
  return unmatched.length ? [...history, ...unmatched] : history
}

function normalize(m) {
  const role = m.role
  const text = m.text ?? m.content ?? ''
  // tool 原始结果、只有 tool_calls 的空 assistant 中间消息只供模型使用，
  // 不能作为聊天气泡展示（否则会出现大段 JSON 和空气泡）。
  if (role !== 'user' && role !== 'assistant') return null
  if (role === 'assistant' && !String(text).trim()) return null
  // meta.tool_calls 已展开到消息上；带工具调用的是中间消息，不是最终回答。
  if (role === 'assistant' && Array.isArray(m.tool_calls) && m.tool_calls.length) return null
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
    _initPromise: null,
    _loadedSessionId: null,
    _messagesOwnerId: null,  // 当前 messages 原属于哪个会话，防止跨会话合并旧气泡
    _sessionsRequestId: 0,
    _messagesRequestId: 0,
  }),
  getters: {
    activeSession: (s) => s.sessions.find((x) => x.id === s.activeId) || null,
  },
  actions: {
    /** 启动时拉取当前活跃会话 + 列表 + 消息；并发调用共用同一个 Promise。 */
    async init() {
      if (this._initialized) return
      if (this._initPromise) return this._initPromise
      this._initPromise = this._initOnce()
      try {
        await this._initPromise
      } finally {
        this._initPromise = null
      }
    },

    async _initOnce() {
      let authoritativeId = null
      try {
        // 后端冷启动可能尚未就绪：主进程 ensureActiveSession 已内置重试，这里再补一层，避免过早拿到 null 后误选最新会话。
        for (let attempt = 0; attempt < 4; attempt++) {
          authoritativeId = (await E()?.chatGetActiveSession?.()) || null
          if (authoritativeId) break
          if (attempt < 3) await new Promise((r) => setTimeout(r, 400))
        }
        // 广播可能先于监听注册到达；初始化期间收到的 id 不能被旧的 null 覆盖。
        if (authoritativeId && !this.activeId) this.activeId = authoritativeId
      } catch {}
      const listed = await this.refreshSessions()
      if (authoritativeId && !this.activeId) this.activeId = authoritativeId
      // 只有列表确认成功后才允许选择/创建；后端不可用时不能伪造“无会话”状态。
      if (!this.activeId && listed && this.sessions.length) this.activeId = this.sessions[0].id
      if (!this.activeId && listed && !this.sessions.length) {
        // 全新数据库或主进程 ensure 尚未成功时，前端兜底创建唯一首个会话。
        // newSession 会使旧列表/消息世代失效，避免迟到响应反切。
        await this.newSession({ reuseAuthoritative: true, silent: true })
      }
      if (!this.activeId && authoritativeId) this.activeId = authoritativeId
      const messagesLoaded = this.activeId
        ? await this.loadMessages(this.activeId, { silent: true })
        : false
      // 列表或消息失败时保持未就绪，允许 AgentChat 再次调用 init；成功后不重复拉取。
      this._initialized = listed && messagesLoaded && !!this.activeId
        && this._loadedSessionId === this.activeId
    },

    /** 返回列表是否成功；网络失败不等于当前会话已被删除。 */
    async refreshSessions() {
      const requestId = ++this._sessionsRequestId
      const activeAtStart = this.activeId
      let listed = false
      let sessions = []
      try {
        const res = await listAgentSessions()
        listed = true
        sessions = (res && res.data) || []
      } catch {
        // 保留旧列表，尤其不能把后端瞬时不可用当成“所有会话已删除”。
        return false
      }
      // 期间新建/切换过会话：旧快照不能覆盖新列表，更不能把新 active 误判为已删除。
      if (requestId !== this._sessionsRequestId || this.activeId !== activeAtStart) {
        return listed
      }
      this.sessions = sessions
      // 列表中暂时缺少 active 不等于删除：可能是列表副本滞后、另一端新建，
      // 或存储异常被旧后端转换成空数组。保留当前选择和可见历史；
      // 只有用户在本窗口显式删除当前会话时才切换/新建。
      return true
    },

    async loadMessages(id, { silent = false } = {}) {
      const requestId = ++this._messagesRequestId
      if (!id) {
        if (requestId === this._messagesRequestId) {
          this.messages = []
          this._loadedSessionId = null
          this._messagesOwnerId = null
        }
        return false
      }
      try {
        const res = await getAgentMessages(id, { silent })
        if (id === this.activeId && requestId === this._messagesRequestId) {
          const history = ((res && res.data) || []).map(normalize).filter(Boolean)
          const sameOwner = this._messagesOwnerId === id
            || (this._loadedSessionId === id && this._messagesOwnerId == null)
          this.messages = mergeHistoryWithLocal(history, this.messages, sameOwner)
          this._loadedSessionId = id
          this._messagesOwnerId = id
        }
        return true
      } catch {
        // 只清理本次仍在等待的目标；过期失败请求不能清空新会话消息。
        if (id === this.activeId && requestId === this._messagesRequestId
            && this._loadedSessionId !== id) this.messages = []
        return false
      }
    },

    async switchSession(id) {
      if (!id) return
      if (id === this.activeId && this._loadedSessionId === id) return
      if (id !== this.activeId) {
        this.activeId = id
        this._loadedSessionId = null
        this._messagesOwnerId = null
        try { E()?.chatSetActiveSession?.(id) } catch { /* ignore */ }
      }
      await this.loadMessages(id)
    },

    async newSession({ reuseAuthoritative = false, silent = false } = {}) {
      try {
        let sess = null
        if (reuseAuthoritative) {
          // 初始化时主进程可能已创建首个会话；复用它，避免两个启动链各建一个。
          const existing = await E()?.chatGetActiveSession?.()
          if (existing) sess = { id: existing }
        }
        const res = sess ? null : await createAgentSession('新对话', { silent })
        sess = sess || (res && res.data)
        if (sess && sess.id) {
          // 使仍在途的旧列表/旧消息请求失效，防止它们撤销这次新选择。
          this._sessionsRequestId += 1
          this._messagesRequestId += 1
          this.activeId = sess.id
          this.messages = []
          this._loadedSessionId = sess.id
          this._messagesOwnerId = sess.id
          try { E()?.chatSetActiveSession?.(sess.id) } catch { /* ignore */ }
          await this.refreshSessions()
          try { E()?.chatSessionsChanged?.() } catch { /* ignore */ }
          return sess.id
        }
      } catch { /* ignore */ }
      return null
    },

    async deleteSession(id) {
      if (!id) return false
      try {
        await deleteAgentSession(id)
      } catch {
        // 后端删除失败时保留列表和当前会话，不能只在本窗口制造“已删除”的假象。
        return false
      }
      this.sessions = this.sessions.filter((s) => s.id !== id)
      try { E()?.chatSessionsChanged?.() } catch { /* ignore */ }
      if (id === this.activeId) {
        if (this.sessions.length) await this.switchSession(this.sessions[0].id)
        else await this.newSession()
      }
      return true
    },

    /** 一键清空全部历史对话：逐个删除（SQLite 串行写更稳），全删完自动新建空会话。 */
    async clearAllSessions() {
      const ids = this.sessions.map((s) => s.id)
      let allOk = true
      for (const id of ids) {
        try { await deleteAgentSession(id) } catch { allOk = false }
      }
      // 批量删除后统一失效旧请求世代，防止过期的列表/消息响应回写
      this._sessionsRequestId += 1
      this._messagesRequestId += 1
      const listed = await this.refreshSessions()
      if (listed && !this.sessions.length) {
        this.activeId = null
        this.messages = []
        this._loadedSessionId = null
        this._messagesOwnerId = null
        await this.newSession()
      } else if (this.activeId && !this.sessions.some((s) => s.id === this.activeId)) {
        // 部分删除失败且当前会话已被删：切到剩余第一个
        if (this.sessions.length) await this.switchSession(this.sessions[0].id)
      }
      try { E()?.chatSessionsChanged?.() } catch { /* ignore */ }
      return allOk
    },

    _pushUnique(msg, sessionId = this.activeId) {
      if (!msg || !msg.id || sessionId !== this.activeId) return false
      if (this.messages.some((m) => m.id === msg.id)) return false   // IPC 去重
      this.messages.push(msg)
      return true
    },

    /** 本端用户消息固定写入发送时的会话，绝不读取之后可能变化的 activeId。 */
    appendUser(text, sessionId = this.activeId) {
      if (!sessionId) return null
      const msg = { id: genMsgId(), role: 'user', text, steps: [] }
      this._pushUnique(msg, sessionId)
      try { E()?.chatAppendMessage?.(sessionId, msg) } catch { /* ignore */ }
      return msg
    },

    /** 本端回复固定归属 requestSessionId；非当前会话只广播，不写入当前消息列表。 */
    appendAssistant({ reply, steps }, sessionId = this.activeId) {
      if (!sessionId) return null
      const msg = { id: genMsgId(), role: 'assistant', text: reply || '（没有回复）', steps: steps || [] }
      this._pushUnique(msg, sessionId)
      try { E()?.chatAppendMessage?.(sessionId, msg) } catch { /* ignore */ }
      this.refreshSessions().then(() => { try { E()?.chatSessionsChanged?.() } catch { /* ignore */ } })
      return msg
    },

    /** 出错提示同样绑定原请求会话。 */
    appendError(text, sessionId = this.activeId) {
      if (!sessionId) return null
      const msg = { id: genMsgId(), role: 'assistant', text, steps: [] }
      this._pushUnique(msg, sessionId)
      try { E()?.chatAppendMessage?.(sessionId, msg) } catch { /* ignore */ }
      return msg
    },

    /** 仅本地显示、不广播不持久化（如阅读器状态注入）。 */
    appendLocalOnly(role, text, steps = [], sessionId = this.activeId) {
      if (!sessionId) return null
      const msg = { id: genMsgId(), role, text, steps }
      this._pushUnique(msg, sessionId)
      return msg
    },

    /** 流式高频更新：仅改当前会话指定消息，不广播不刷新列表（避免每个 delta 都刷）。 */
    patchMessage(id, patch) {
      if (!id) return false
      const msg = this.messages.find((m) => m.id === id)
      if (!msg) return false
      if (patch.text !== undefined) msg.text = patch.text
      if (patch.steps !== undefined) msg.steps = patch.steps
      return true
    },

    /** 流式结束：用最终文本回填占位消息，并广播一次 + 刷新会话（等同 appendAssistant 的副作用）。 */
    commitStreamedMessage(id, { reply, steps }, sessionId = this.activeId) {
      const msg = this.messages.find((m) => m.id === id)
      if (!msg) return null
      msg.text = reply || '（没有回复）'
      msg.steps = steps || []
      if (sessionId === this.activeId) {
        try { E()?.chatAppendMessage?.(sessionId, msg) } catch { /* ignore */ }
      }
      this.refreshSessions().then(() => { try { E()?.chatSessionsChanged?.() } catch { /* ignore */ } })
      return msg
    },

    /** 移除一条本地消息（流式失败时清理占位气泡）。 */
    removeMessage(id) {
      const i = this.messages.findIndex((m) => m.id === id)
      if (i !== -1) this.messages.splice(i, 1)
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
    async onRemoteActiveChanged(id) {
      if (!id) return
      // init 正在拉取同一历史时，启动广播复用它，避免两个相同的 GET 并发。
      if (id === this.activeId && this._initPromise) {
        await this._initPromise
        return
      }
      const changed = id !== this.activeId
      if (changed) {
        this.activeId = id
        this._loadedSessionId = null
        this._messagesOwnerId = null
      }
      // 即使 id 没变，启动时若消息尚未成功加载，权威广播也是一次可靠的重试信号。
      if (changed || this._loadedSessionId !== id) {
        await this.loadMessages(id, { silent: true })
      }
    },
    onRemoteSessionsChanged() {
      this.refreshSessions()
    },
  },
})
