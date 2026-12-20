// 浏览器预览用的最小 Electron API mock（仅供 /preview.html）。
// 目的：让渲染层在没有 preload 的普通浏览器里完成布局与交互检查，
// 不涉及主进程真实能力，也不修改任何业务代码。
const noop = () => {}
const ok = async () => ({ ok: true })
const fail = (error) => async () => ({ ok: false, error })
const listen = () => noop

// 模拟主进程持有的会话：与 mock API 的会话 id 对应
const ACTIVE_SESSION = 's1'

window.electron = {
  // ── 后端守护 ──────────────────────────────────────────────
  ensureBackendReady: async () => ({ ok: true, status: 'ready' }),
  backendStatus: async () => ({ ok: true, status: 'ready' }),

  // ── 外链 / 应用内窗口 ────────────────────────────────────
  openExternalUrl: async (url) => {
    // 预览时不真的跳转，避免离开当前页面
    console.info('[preview] openExternalUrl:', url)
    return { ok: true }
  },
  openCtripWindow: fail('预览模式不打开携程窗口'),
  openAirlineBooking: fail('预览模式不打开航司页面'),

  // ── 网页阅读 / 截屏 / 电脑控制 ─────────────────────────
  readPage: fail('预览模式不支持网页阅读'),
  readNextSegment: fail('预览模式不支持网页阅读'),
  closeReader: noop,
  screenCapture: fail('预览模式不支持截屏'),
  computerAction: fail('预览模式不支持电脑控制'),
  getActiveHotkey: async () => ({ ok: true, hotkey: 'Control+Shift+H' }),
  readClipboardText: async () => ({ ok: true, text: '' }),
  onClipboardUrl: listen,

  // ── 桌宠「小伴」：全部为无副作用空实现 ─────────────────
  petSetState: noop,
  onPetWake: listen,
  onSetState: listen,
  petClicked: noop,
  petMove: noop,
  petShowBubble: noop,
  petHideBubble: noop,
  onPetBubble: listen,
  onPetHideBubble: listen,
  petStartVoice: noop,
  onPetStartVoice: listen,
  petMenuAction: noop,
  onPetMenuAction: listen,
  petVoiceEnd: noop,
  onPetVoiceEnd: listen,
  petOpenMain: noop,
  petQuit: noop,
  petHide: noop,
  onPetShown: listen,
  onPetInteractionReset: listen,
  petMenuShown: noop,
  petMenuHidden: noop,
  onPetHideMenu: listen,
  petBubbleHover: noop,
  petBubbleShow: noop,
  petMouseOver: noop,
  petRects: noop,
  petDragStart: noop,
  petDragEnd: noop,

  // ── 播报仲裁 ─────────────────────────────────────────────
  speechClaim: async () => ({ granted: true }),
  speechRelease: noop,
  onMainSpeechPreempt: listen,
  onPetSpeechPreempt: listen,

  // ── 唤醒状态 ─────────────────────────────────────────────
  petWakeState: noop,
  onPetWakeState: listen,
  petWakePause: noop,
  onPetWakePause: listen,
  petWakeResume: noop,
  onPetWakeResume: listen,
  petTestApiEnabled: () => false,
  petSelfTestEnabled: () => false,
  onPetRunSelfTest: listen,
  onPageEntered: listen,

  // ── 助手会话跨窗口同步：只返回 mock 会话，广播为空实现 ──
  chatGetActiveSession: async () => ACTIVE_SESSION,
  chatSetActiveSession: noop,
  chatAppendMessage: noop,
  chatSessionsChanged: noop,
  onChatActiveSessionChanged: listen,
  onChatMessageAppended: listen,
  onChatSessionsChanged: listen,

  // ── 日程 / 设置跨窗口同步 ───────────────────────────────
  eventsChanged: noop,
  onEventsChangedIpc: listen,
  settingsChanged: noop,
  onSettingsChanged: listen,
  settingsRequest: noop,
  onSettingsRequest: listen,

  // 预览标记，便于在控制台确认 mock 已生效
  __previewMock: true,
}

console.info('[preview] Electron API mock 已注入')
