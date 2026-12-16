// @vitest-environment happy-dom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { mergeHistoryWithLocal, useConversationsStore } from './conversations'

const api = vi.hoisted(() => ({
  listAgentSessions: vi.fn(),
  getAgentMessages: vi.fn(),
  createAgentSession: vi.fn(),
  deleteAgentSession: vi.fn(),
}))

vi.mock('@/api', () => api)

function electronStub() {
  return {
    chatGetActiveSession: vi.fn(async () => 'default'),
    chatSetActiveSession: vi.fn(),
    chatAppendMessage: vi.fn(),
    chatSessionsChanged: vi.fn(),
  }
}

describe('history/local bubble merging', () => {
  const local = (id, role, text) => ({ id, role, text, steps: [] })

  it('keeps a streaming prefix even when an older long reply starts with it', () => {
    const history = [
      { id: 1, role: 'assistant', text: '好的，我来帮你查询明天武汉到贵阳的火车票和具体车次。' },
    ]
    const result = mergeHistoryWithLocal(history, [
      local('m_stream', 'assistant', '好的，我来帮你查询明天'),
    ])
    expect(result).toHaveLength(2)
    expect(result[1].id).toBe('m_stream')
  })

  it('deduplicates only exact role/text pairs and consumes each history row once', () => {
    const history = [{ id: 1, role: 'assistant', text: '（已停止生成）' }]
    const result = mergeHistoryWithLocal(history, [
      local('m_a', 'assistant', '（已停止生成）'),
      local('m_b', 'assistant', '（已停止生成）'),
    ])
    expect(result).toHaveLength(2)
    expect(result[0].id).toBe(1)
    expect(result[1].id).toBe('m_b')
  })

  it('does not merge local messages when they belong to another session', () => {
    const history = [{ id: 1, role: 'user', text: '新会话问题' }]
    const result = mergeHistoryWithLocal(history, [
      local('m_old', 'user', '旧会话问题'),
    ], false)
    expect(result).toBe(history)
  })
})

describe('conversations startup recovery', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    api.getAgentMessages.mockResolvedValue({
      data: [{ id: 'm1', role: 'user', text: '昨天的日程' }],
    })
    api.listAgentSessions.mockResolvedValue({
      data: [{ id: 'default', title: '默认会话' }],
    })
    window.electron = electronStub()
  })

  it('does not clear a valid active session when the session list request fails', async () => {
    api.listAgentSessions.mockRejectedValue(new Error('backend starting'))
    const store = useConversationsStore()

    await store.init()

    expect(store.activeId).toBe('default')
    expect(store.messages).toHaveLength(1)
    expect(store.messages[0].text).toBe('昨天的日程')
    expect(store._initialized).toBe(false)
  })

  it('shares an in-flight initialization with callers that await it', async () => {
    let resolveMessages
    api.getAgentMessages.mockImplementation(() => new Promise((resolve) => {
      resolveMessages = resolve
    }))
    const store = useConversationsStore()

    const first = store.init()
    await vi.waitFor(() => expect(api.getAgentMessages).toHaveBeenCalledOnce())

    let secondFinished = false
    const second = store.init().then(() => { secondFinished = true })
    await Promise.resolve()
    expect(secondFinished).toBe(false)

    resolveMessages({ data: [] })
    await Promise.all([first, second])
    expect(secondFinished).toBe(true)
    expect(window.electron.chatGetActiveSession).toHaveBeenCalledTimes(1)
  })

  it('allows a later init attempt after backend startup left the store unready', async () => {
    vi.useFakeTimers()
    window.electron.chatGetActiveSession.mockResolvedValue(null)
    api.listAgentSessions.mockRejectedValue(new Error('backend unavailable'))
    const store = useConversationsStore()

    const first = store.init()
    await vi.advanceTimersByTimeAsync(2000)
    await first
    expect(store.activeId).toBeNull()
    expect(store._initialized).toBe(false)

    window.electron.chatGetActiveSession.mockResolvedValue('default')
    api.listAgentSessions.mockResolvedValue({
      data: [{ id: 'default', title: '默认会话' }],
    })
    const second = store.init()
    await vi.runAllTimersAsync()
    await second

    expect(api.listAgentSessions).toHaveBeenCalledTimes(2)
    expect(store.activeId).toBe('default')
    expect(store.messages).toHaveLength(1)
    expect(store._initialized).toBe(true)
    vi.useRealTimers()
  })

  it('keeps manual session creation and switching errors visible to the interceptor', async () => {
    const store = useConversationsStore()
    api.createAgentSession.mockResolvedValue({ data: { id: 'new-session' } })
    api.getAgentMessages.mockResolvedValue({ data: [] })
    store.sessions = [{ id: 'default', title: '默认会话' }]

    await store.newSession()
    await store.switchSession('default')

    expect(api.createAgentSession).toHaveBeenCalledWith('新对话', { silent: false })
    expect(api.getAgentMessages).toHaveBeenCalledWith('default', { silent: false })
  })

  it('does not duplicate startup history while initialization is in flight', async () => {
    let resolveMessages
    api.getAgentMessages.mockImplementation(() => new Promise((resolve) => {
      resolveMessages = resolve
    }))
    const store = useConversationsStore()
    store.activeId = 'default'

    const initializing = store.init()
    await vi.waitFor(() => expect(api.getAgentMessages).toHaveBeenCalledOnce())
    const broadcast = store.onRemoteActiveChanged('default')
    resolveMessages({ data: [] })
    await Promise.all([initializing, broadcast])

    expect(api.getAgentMessages).toHaveBeenCalledTimes(1)
  })

  it('keeps a session in the list when the delete request fails', async () => {
    const store = useConversationsStore()
    store.sessions = [{ id: 'default', title: '默认会话' }]
    store.activeId = 'default'
    api.deleteAgentSession.mockRejectedValue(new Error('backend unavailable'))

    const deleted = await store.deleteSession('default')

    expect(deleted).toBe(false)
    expect(store.sessions).toHaveLength(1)
    expect(store.activeId).toBe('default')
    expect(api.createAgentSession).not.toHaveBeenCalled()
  })

  it('drops tool-call intermediate history but keeps the final assistant reply', async () => {
    const store = useConversationsStore()
    store.activeId = 'default'
    store._loadedSessionId = 'default'
    store._messagesOwnerId = 'default'
    api.getAgentMessages.mockResolvedValue({
      data: [
        { id: 'u1', role: 'user', text: '打开QQ' },
        {
          id: 'a-tool', role: 'assistant', text: '好的，打开。{"finish_reason":"tool_calls"}',
          tool_calls: [{ id: 'call-1', function: { name: 'read_webpage' } }],
        },
        { id: 'a-final', role: 'assistant', text: '已经打开QQ。' },
      ],
    })

    await store.loadMessages('default')

    expect(store.messages.map(m => m.id)).toEqual(['u1', 'a-final'])
  })

  it('preserves visible messages when a refresh request fails', async () => {
    const store = useConversationsStore()
    store.activeId = 'default'
    store._loadedSessionId = 'default'
    store.messages = [{ id: 'm1', role: 'user', text: '保留这条历史' }]
    api.getAgentMessages.mockRejectedValue(new Error('timeout'))

    await store.loadMessages('default')

    expect(store.messages).toHaveLength(1)
    expect(store.messages[0].text).toBe('保留这条历史')
  })

  it('does not clear active history when a successful refresh returns an empty list', async () => {
    const store = useConversationsStore()
    store.activeId = 'default'
    store._loadedSessionId = 'default'
    store.sessions = [{ id: 'default', title: '默认会话' }]
    store.messages = [{ id: 'm1', role: 'user', text: '必须保留这条历史' }]
    api.listAgentSessions.mockResolvedValue({ data: [] })

    await store.refreshSessions()

    expect(store.sessions).toEqual([])
    expect(store.activeId).toBe('default')
    expect(store.messages).toHaveLength(1)
    expect(store.messages[0].text).toBe('必须保留这条历史')
    expect(window.electron.chatSetActiveSession).not.toHaveBeenCalled()
    expect(api.getAgentMessages).not.toHaveBeenCalled()
    expect(api.createAgentSession).not.toHaveBeenCalled()
  })

  it('keeps in-flight voice user and assistant bubbles when an older history snapshot arrives', async () => {
    const store = useConversationsStore()
    store.activeId = 'default'
    store._loadedSessionId = 'default'
    store._messagesOwnerId = 'default'
    store.messages = [{ id: 'db-old', role: 'user', text: '上一问' }]

    const user = store.appendUser('语音刚问的问题', 'default')
    const assistant = store.appendLocalOnly('assistant', '正在输出的部分回复', [], 'default')
    api.getAgentMessages.mockResolvedValue({
      data: [{ id: 'db-old', role: 'user', text: '上一问' }],
    })

    await store.loadMessages('default')

    expect(store.messages.map(m => m.id)).toEqual(['db-old', user.id, assistant.id])
    expect(store.messages.at(-1).text).toBe('正在输出的部分回复')
  })

  it('deduplicates a local user bubble once history contains the persisted message', async () => {
    const store = useConversationsStore()
    store.activeId = 'default'
    store._messagesOwnerId = 'default'
    const user = store.appendUser('你好', 'default')
    api.getAgentMessages.mockResolvedValue({
      data: [
        { id: 'db-user', role: 'user', text: '你好' },
        { id: 'db-assistant', role: 'assistant', text: '你好，我在' },
      ],
    })

    await store.loadMessages('default')

    expect(store.messages.some(m => m.id === user.id)).toBe(false)
    expect(store.messages.filter(m => m.text === '你好')).toHaveLength(1)
    expect(store.messages.at(-1).id).toBe('db-assistant')
  })

  it('does not merge old-session local bubbles into a newly selected session', async () => {
    const store = useConversationsStore()
    store.activeId = 'new-session'
    store._messagesOwnerId = null
    store.messages = [{ id: 'm_old', role: 'user', text: '旧会话未完成消息' }]
    api.getAgentMessages.mockResolvedValue({ data: [] })

    await store.loadMessages('new-session')

    expect(store.messages).toEqual([])
  })

  it('allows init retry after history loading fails without clearing old messages', async () => {
    const store = useConversationsStore()
    api.getAgentMessages.mockRejectedValueOnce(new Error('database busy'))

    await store.init()
    expect(store._initialized).toBe(false)
    expect(store._initPromise).toBeNull()

    await store.init()
    expect(store._initialized).toBe(true)
    expect(store.activeId).toBe('default')
    expect(store._loadedSessionId).toBe('default')
    expect(api.getAgentMessages).toHaveBeenCalledTimes(2)
  })

  it('reloads history for a late authoritative event even when the active id is unchanged', async () => {
    const store = useConversationsStore()
    store.activeId = 'default'
    store._loadedSessionId = null

    await store.onRemoteActiveChanged('default')

    expect(api.getAgentMessages).toHaveBeenCalledWith('default', { silent: true })
    expect(store.messages).toHaveLength(1)
  })

  it('ignores an old session-list snapshot after a new conversation is selected', async () => {
    let resolveOldList
    api.listAgentSessions.mockImplementation(() => {
      if (!resolveOldList) {
        return new Promise(resolve => { resolveOldList = resolve })
      }
      return Promise.resolve({ data: [{ id: 'new-session', title: '新对话' }] })
    })
    api.createAgentSession.mockResolvedValue({ data: { id: 'new-session', title: '新对话' } })
    const store = useConversationsStore()
    store.activeId = 'old-session'
    store.sessions = [{ id: 'old-session', title: '旧会话' }]

    const refreshing = store.refreshSessions()
    await store.newSession()
    resolveOldList({ data: [{ id: 'old-session', title: '旧会话' }] })
    await refreshing

    expect(store.activeId).toBe('new-session')
    expect(window.electron.chatSetActiveSession).toHaveBeenCalledWith('new-session')
    expect(window.electron.chatSetActiveSession).not.toHaveBeenCalledWith('old-session')
  })

  it('creates the first conversation when a fresh database has an empty session list', async () => {
    window.electron.chatGetActiveSession.mockResolvedValue(null)
    api.listAgentSessions.mockResolvedValue({ data: [] })
    api.createAgentSession.mockResolvedValue({ data: { id: 'first-session', title: '新对话' } })
    const store = useConversationsStore()

    await store.init()

    expect(api.createAgentSession).toHaveBeenCalledTimes(1)
    expect(api.createAgentSession).toHaveBeenCalledWith('新对话', { silent: true })
    expect(store.activeId).toBe('first-session')
    expect(store._loadedSessionId).toBe('first-session')
    expect(store._initialized).toBe(true)
    expect(window.electron.chatSetActiveSession).toHaveBeenCalledWith('first-session')
  })

  it('does not append a late reply from another session into the visible conversation', async () => {
    const store = useConversationsStore()
    store.activeId = 'new-session'
    store.messages = []

    const appended = store.appendAssistant(
      { reply: '原会话的迟到回复', steps: [] }, 'original-session')

    expect(appended).toBeTruthy()
    expect(store.messages).toHaveLength(0)
    expect(window.electron.chatAppendMessage).toHaveBeenCalledWith(
      'original-session', expect.objectContaining({ text: '原会话的迟到回复' }))
  })
})
