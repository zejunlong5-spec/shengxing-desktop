// 声行 preload：向渲染进程暴露受控的主进程能力
// 🛠️ DEBUG 诊断日志 — 如果 DevTools Console 没看到这条，说明 preload 根本没加载
console.error('🟦 [PRELOAD] 脚本开始执行')
const { contextBridge, ipcRenderer } = require('electron')
console.error('🟦 [PRELOAD] require 成功, contextBridge=' + !!contextBridge)

contextBridge.exposeInMainWorld('electron', {
  /** 对话前按需恢复本地后端；状态只读，不接受命令或路径。 */
  ensureBackendReady: () => ipcRenderer.invoke('backend:ensure-ready'),
  backendStatus: () => ipcRenderer.invoke('backend:status'),
  /** 在应用内打开携程航班列表子窗口（航线 + 日期预填） */
  openCtripWindow: (payload) => ipcRenderer.invoke('open-ctrip-window', payload),
  /** 在应用内打开航司官网并填写出发/到达/日期；不会自动提交或接触订单信息 */
  openAirlineBooking: (payload) => ipcRenderer.invoke('open-airline-booking', payload),
  /** 用系统默认浏览器打开任意外链（12306/携程/高德导航等，盲人友好：无需复制链接） */
  openExternalUrl: (url) => ipcRenderer.invoke('open-external-url', url),

  // ── 网页阅读器（读任意网页给盲人听）────────────────────────────────
  /** 在应用内打开 url 并提取正文首段 → {ok,title,segment,total} 或 {ok:false,error} */
  readPage: (url) => ipcRenderer.invoke('read:load', url),
  /** 取下一段正文 → {ok,segment,index,total,hasMore} 或 {ok:false,error} */
  readNextSegment: () => ipcRenderer.invoke('read:next'),
  /** 关闭阅读器窗口 */
  closeReader: () => ipcRenderer.invoke('read:close'),

  // ── 视觉识别独立窗口（手语识别 / 表情识别，独立窗口不挡主界面）────────
  /** 打开视觉识别独立窗口并切到指定页签：'sign' 手语 | 'face' 表情 | 'qr' 扫码 → {ok} */
  openVisionWindow: (tab) => ipcRenderer.invoke('vision:open', ['sign', 'face', 'qr'].includes(tab) ? tab : 'sign'),
  /** 关闭视觉识别独立窗口（不影响声行主程序）→ {ok} */
  closeVisionWindow: () => ipcRenderer.invoke('vision:close'),
  /** 视觉窗口监听：主窗口再次点菜单要求切换页签；返回取消监听函数 */
  onVisionTab: (cb) => {
    const handler = (_e, tab) => { try { cb(tab) } catch { /* renderer callback */ } }
    ipcRenderer.on('vision:switch-tab', handler)
    return () => { try { ipcRenderer.removeListener('vision:switch-tab', handler) } catch { /* ignore */ } }
  },

  // ── 听障实时字幕独立窗口（点开始才采集声音，不影响主程序）────────────
  /** 打开实时字幕独立窗口 → {ok} */
  openCaptionsWindow: () => ipcRenderer.invoke('captions:open'),
  /** 关闭实时字幕独立窗口（不影响声行主程序）→ {ok} */
  closeCaptionsWindow: () => ipcRenderer.invoke('captions:close'),
  /** 实时字幕窗口置顶开关 → {ok, pinned} */
  setCaptionsPin: (on) => ipcRenderer.invoke('captions:pin', !!on),

  // ── 屏幕读取 / 选屏器（截图、录屏、读屏、识屏统一先选全屏或窗口）────
  /** 截取屏幕：不传参截主屏；传 {sourceId} 截指定屏幕/窗口 → {ok, image(base64), width, height, name?} */
  screenCapture: (options) => ipcRenderer.invoke('screen:capture', options && typeof options === 'object' ? options : {}),
  /** 弹出“选择屏幕或窗口”选择器 → {ok:true, source:{id,name,kind}} 或 {ok:false, cancelled:true} */
  pickCaptureSource: (purpose) => ipcRenderer.invoke('screen:pick-source', String(purpose || '')),
  /** 选屏器窗口：读取待选屏幕/窗口列表（含缩略图） */
  pickerListSources: () => ipcRenderer.invoke('picker:list-sources'),
  /** 选屏器窗口：确认选中某一来源 */
  pickerSelect: (id) => ipcRenderer.invoke('picker:select', String(id || '')),
  /** 选屏器窗口：取消关闭 */
  pickerCancel: () => ipcRenderer.send('picker:cancel'),
  /** 截取所选来源（{sourceId} 或 {scope:'primary'}）并保存截图文件 */
  screenScreenshot: (options) => ipcRenderer.invoke('screen:screenshot', options && typeof options === 'object' ? options : {}),
  /** 按所选来源开始录屏（{sourceId} 录窗口；{scope:'primary'} 或空录主屏） */
  startScreenRecordSelected: (options) => ipcRenderer.invoke('screen:record-start', options && typeof options === 'object' ? options : {}),
  /** 安全电脑控制：只接受 {action, appId?} 白名单动作，不接受命令、路径或参数 */
  computerAction: (payload) => ipcRenderer.invoke('computer:action', payload),
  /** 当前实际生效的全局快捷键（如 Control+Shift+H）→ {ok,hotkey} */
  getActiveHotkey: () => ipcRenderer.invoke('app:get-hotkey'),
  /** 读系统剪贴板文本（盲人复制网址后朗读用）→ {ok,text} 或 {ok:false,error} */
  readClipboardText: () => ipcRenderer.invoke('clipboard:read-text'),
  /** 桌宠监听：主进程检测到剪贴板出现新网址 → 主动提醒盲人说「读一下」→ {url} */
  onClipboardUrl: (cb) => ipcRenderer.on('pet:clipboard-url', (_e, p) => cb(p)),

  // ── 桌宠「小伴」──────────────────────────────────────────────
  /** 主窗口 → 桌宠：把语音状态（idle/listening/speaking/...）同步给形象 */
  petSetState: (state) => ipcRenderer.send('pet:set-state', state),
  /** 主窗口监听：桌宠被点击了，应触发语音唤醒 */
  onPetWake: (cb) => ipcRenderer.on('pet:wake', () => cb()),
  /** 桌宠窗口监听：收到要切换的形象状态 */
  onSetState: (cb) => ipcRenderer.on('pet:state', (_e, state) => cb(state)),
  /** 桌宠窗口 → 主进程：我被点击了 */
  petClicked: () => ipcRenderer.send('pet:clicked'),
  /** 桌宠窗口 → 主进程：拖动窗口（dx/dy 为屏幕坐标增量） */
  petMove: (dx, dy) => ipcRenderer.send('pet:move', dx, dy),

  // ── 桌宠增强：气泡 / 桌面语音流程 / 右键菜单 ─────────────────
  /** 主窗口 → 桌宠：聊天朗读时把文本推给桌宠显示气泡；token 标识本次朗读 */
  petShowBubble: (text, token) => ipcRenderer.send('pet:show-bubble', text, token),
  /** 主窗口 → 桌宠：本次朗读真正结束/停止，可收起对应气泡 */
  petHideBubble: (token) => ipcRenderer.send('pet:hide-bubble', token),
  /** 桌宠窗口监听：收到要显示的气泡文本 */
  onPetBubble: (cb) => ipcRenderer.on('pet:bubble', (_e, text, token) => cb(text, token)),
  /** 桌宠窗口监听：收到朗读结束通知；token 不匹配时不得关闭新气泡 */
  onPetHideBubble: (cb) => ipcRenderer.on('pet:bubble-hide', (_e, token) => cb(token)),
  /** 主窗口 → 桌宠：语音唤醒了，让桌宠开始录音办事（不打开聊天页） */
  petStartVoice: () => ipcRenderer.send('pet:start-voice'),
  /** 桌宠窗口监听：收到开始语音流程指令 */
  onPetStartVoice: (cb) => ipcRenderer.on('pet:start-voice', () => cb()),
  /** 桌宠 → 主窗口：右键菜单选了某项 */
  petMenuAction: (action) => ipcRenderer.send('pet:menu-action', action),
  /** 主窗口监听：桌宠右键菜单动作 */
  onPetMenuAction: (cb) => ipcRenderer.on('pet:menu-action', (_e, action) => cb(action)),
  /** 桌宠 → 主窗口：桌宠语音流程结束，恢复唤醒监听 */
  petVoiceEnd: () => ipcRenderer.send('pet:voice-end'),
  /** 主窗口监听：桌宠语音结束 */
  onPetVoiceEnd: (cb) => ipcRenderer.on('pet:voice-end', () => cb()),
  /** 桌宠 → 主窗口：请求显示并聚焦主窗口 */
  petOpenMain: () => ipcRenderer.send('pet:open-main'),
  /** 桌宠 → 主进程：退出整个应用 */
  petQuit: () => ipcRenderer.send('pet:quit'),
  /** 桌宠 → 主进程：隐藏桌宠（右键菜单「隐藏桌宠」） */
  petHide: () => ipcRenderer.send('pet:hide'),
  /** 桌宠窗口监听：被快捷键/托盘召唤重新显示时，打个招呼（挥挥手） */
  onPetShown: (cb) => ipcRenderer.on('pet:shown', () => cb()),
  /** 桌宠隐藏时清理悬停/拖动状态，避免下次显示后旧状态阻止鼠标恢复 */
  onPetInteractionReset: (cb) => ipcRenderer.on('pet:interaction-reset', () => cb()),
  /** 桌宠 → 主进程：右键菜单已显示，开始监视「点窗口外」以自动关闭 */
  petMenuShown: () => ipcRenderer.send('pet:menu-shown'),
  /** 桌宠 → 主进程：右键菜单已关闭，停止监视 */
  petMenuHidden: () => ipcRenderer.send('pet:menu-hidden'),
  /** 桌宠监听：主进程检测到点到窗口外，要求关闭右键菜单 */
  onPetHideMenu: (cb) => ipcRenderer.on('pet:hide-menu', () => cb()),
  /** 桌宠 → 主进程：气泡悬停看长文时把窗口向上临时加高，离开缩回（底部锚定，头像不动） */
  petBubbleHover: (active) => ipcRenderer.send('pet:bubble-hover', !!active),
  /** 桌宠 → 主进程：气泡显示/隐藏，调整 clamp 留空间防溢出屏幕顶部 */
  petBubbleShow: (active) => ipcRenderer.send('pet:bubble-show', !!active),
  /** 桌宠 → 主进程：鼠标是否悬停在小伴交互区（头像/气泡/菜单）→ 切换整窗鼠标穿透（快速通道） */
  petMouseOver: (over) => ipcRenderer.send('pet:mouse-over', !!over),
  /** 桌宠 → 主进程：上报交互区矩形（头像/气泡/菜单），主进程全局鼠标轮询据此判定穿透（不依赖转发事件） */
  petRects: (rects) => ipcRenderer.send('pet:rects', rects),
  /** 桌宠 → 主进程：开始拖动窗口（拖动期间强制不穿透，防光标移出头像时拖动中断） */
  petDragStart: () => ipcRenderer.send('pet:drag-start'),
  /** 桌宠 → 主进程：结束拖动窗口 */
  petDragEnd: () => ipcRenderer.send('pet:drag-end'),
  /** 桌宠 → 主进程：诊断日志（绕开 console-message 直接写 crash.log） */
  petDiag: (msg) => ipcRenderer.send('pet:diag', String(msg)),
  /** 桌宠 → 主进程：用系统播放器静默播放 base64 音频（绕开渲染进程音频栈） */
  petPlayAudio: (base64, ext) => ipcRenderer.invoke('pet:play-audio', base64, ext || 'mp3'),

  // ── 跨窗口播报仲裁：只传递请求序号和类型，不传递朗读文本 ──
  /** 开始一段播报；context 为可跳过的页面位置介绍，answer 为主动回复/手动朗读。 */
  speechClaim: (requestId, kind) => ipcRenderer.invoke('speech:claim', requestId, kind),
  /** 播报结束/被取代；旧 requestId 不会清掉新播报的所有权。 */
  speechRelease: (requestId) => ipcRenderer.send('speech:release', requestId),
  /** 主窗口监听：桌宠开始新播报，应停止主窗口旧朗读。 */
  onMainSpeechPreempt: (cb) => ipcRenderer.on('speech:preempt-main', (_evt, requestId) => cb(requestId)),
  /** 桌宠监听：主窗口开始新播报，应停止桌宠旧朗读及后续分句。 */
  onPetSpeechPreempt: (cb) => ipcRenderer.on('speech:preempt-pet', (_evt, requestId) => cb(requestId)),

  // ── 唤醒（已移到桌宠窗口）：状态同步给主窗口显示 / 主窗口控制暂停恢复 ──
  /** 桌宠 → 主窗口：唤醒状态变化 */
  petWakeState: (state) => ipcRenderer.send('pet:wake-state', state),
  /** 主窗口监听：桌宠唤醒状态变化 */
  onPetWakeState: (cb) => ipcRenderer.on('pet:wake-state', (_e, s) => cb(s)),
  /** 主窗口 → 桌宠：暂停唤醒（让麦） */
  petWakePause: () => ipcRenderer.send('pet:wake-pause'),
  /** 桌宠监听：暂停唤醒 */
  onPetWakePause: (cb) => ipcRenderer.on('pet:wake-pause', () => cb()),
  /** 主窗口 → 桌宠：恢复唤醒 */
  petWakeResume: () => ipcRenderer.send('pet:wake-resume'),
  /** 桌宠监听：恢复唤醒 */
  onPetWakeResume: (cb) => ipcRenderer.on('pet:wake-resume', () => cb()),
  /** 仅隔离 UAT/开发显式开启测试探针；正式环境不暴露 window.__petTest。 */
  petTestApiEnabled: () => process.env.VOICE_CALENDAR_TEST_API === '1',
  /** 测试：启动时设 VOICE_CALENDAR_SELFTEST=1 → 桌宠自动跑项3/项2 自检（结果进 crash.log） */
  petSelfTestEnabled: () => !!process.env.VOICE_CALENDAR_SELFTEST,
  /** 测试：主进程通知桌宠跑自检（VOICE_CALENDAR_SELFTEST=1 时由主进程经 IPC 下发，绕开沙箱 env） */
  onPetRunSelfTest: (cb) => ipcRenderer.on('pet:run-selftest', () => cb()),

  // ── 页面感知：进入 12306 / 携程 / 高德 等服务页时主进程主动通知桌宠 ──
  /** 桌宠窗口监听：进入某服务页（自动问候 + 进入页面模式持续听指令） */
  onPageEntered: (cb) => ipcRenderer.on('pet:page-entered', (_e, payload) => cb(payload)),

  // ── 智能助手会话跨窗口同步（桌宠/助手共用同一 active 会话）──────────
  /** 取主进程持有的当前活跃会话 id（首次会从后端取最近会话或新建默认） */
  chatGetActiveSession: () => ipcRenderer.invoke('chat:get-active-session'),
  /** 设当前活跃会话（主进程广播给所有窗口） */
  chatSetActiveSession: (id) => ipcRenderer.send('chat:set-active-session', id),
  /** 一端 append 消息 → 广播给其它窗口实时显示（message 带 id 用于去重） */
  chatAppendMessage: (sessionId, message) => ipcRenderer.send('chat:append-message', { sessionId, message }),
  /** 会话列表变化（新建/删除/重命名）→ 通知其它窗口刷新 */
  chatSessionsChanged: () => ipcRenderer.send('chat:sessions-changed'),
  /** 监听：当前活跃会话被另一端切换 */
  onChatActiveSessionChanged: (cb) => ipcRenderer.on('chat:active-session-changed', (_e, id) => cb(id)),
  /** 监听：另一端 append 了消息 → { sessionId, message } */
  onChatMessageAppended: (cb) => ipcRenderer.on('chat:message-appended', (_e, p) => cb(p)),
  /** 监听：另一端改了会话列表 → 刷新 */
  onChatSessionsChanged: (cb) => ipcRenderer.on('chat:sessions-changed', () => cb()),

  // ── 日程跨窗口同步（agent 在桌宠/助手窗口写库后，通知主窗口回写并刷新）──
  /** 把 agent 日程变更转发给其它窗口 */
  eventsChanged: (payload) => ipcRenderer.send('events:changed', payload),
  /** 监听其它窗口的 agent 日程变更 */
  onEventsChangedIpc: (cb) => ipcRenderer.on('events:changed', (_e, payload) => cb(payload)),

  // ── 无障碍设置跨窗口同步（语音切换标准 / 安心模式）──
  settingsChanged: (settings) => ipcRenderer.send('settings:changed', settings),
  onSettingsChanged: (cb) => ipcRenderer.on('settings:changed', (_e, settings) => cb(settings)),
  settingsRequest: () => ipcRenderer.send('settings:request'),
  onSettingsRequest: (cb) => ipcRenderer.on('settings:request', () => cb()),
})
