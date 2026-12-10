// 桌宠「小伴」渲染入口：2.5D 形象 + 鼠标交互 + 气泡 + 桌面语音全流程 + 音频能量驱动动画
import idle from '../assets/pet/idle.png'
import listening from '../assets/pet/listening.png'
import speaking from '../assets/pet/speaking.png'
import confirm from '../assets/pet/confirm.png'
import gesture from '../assets/pet/gesture.png'
import puzzled from '../assets/pet/puzzled.png'
import recording from '../assets/pet/recording.png'
import thinking from '../assets/pet/thinking.png'
import welcome from '../assets/pet/welcome.png'
import reminder from '../assets/pet/reminder.png'
import navigate from '../assets/pet/navigate.png'
import located from '../assets/pet/located.png'
import error from '../assets/pet/error.png'
import goodbye from '../assets/pet/goodbye.png'
import hover from '../assets/pet/hover.png'
import dragging from '../assets/pet/dragging.png'
import { watch } from 'vue'
import { useWakeWord } from '../composables/useWakeWord'
import { usePageReader } from '../composables/usePageReader'
import { wgs84ToGcj02 } from '../utils/geo'
import { stripUrls, decodePct } from '../utils/text'
import { applyEventChanges } from '../utils/eventChanges'
import { matchStopPhrase, stripTrailingStopPhrase } from './stopPhrases'
import { createPinia, setActivePinia } from 'pinia'
import { useSettingsStore } from '../stores/settings'
import { createBriefingScheduler, todayKey, isBriefingCommand } from './briefingScheduler'
import { calendarDB } from '../db'

// 桌宠是独立 renderer，没有 createApp；手动激活 Pinia 以共享同一份本地设置。
setActivePinia(createPinia())
const settings = useSettingsStore()
try {
  window.electron?.onSettingsChanged?.((payload) => settings.syncFromRemote(payload))
  // 主窗口是设置权威；桌宠只请求/接收，避免两个窗口同时响应启动请求而互相覆盖。
  window.electron?.settingsRequest?.()
} catch (_) { /* 非 Electron 环境 */ }

const IMGS = { idle, listening, speaking, confirm, gesture, puzzled,
  recording, thinking, welcome, reminder, navigate, located, error, goodbye, hover, dragging }
const VALID = new Set(Object.keys(IMGS))
// 所有动画 class，切换状态时统一清理，避免残留
const ALL_ANIM = ['anim-breathe','anim-talk','anim-sway','anim-tilt','anim-nod',
  'anim-hover','anim-drag','anim-pulse','anim-think','anim-wave','anim-ring','anim-point','anim-droop']

// 打包(file://)直连本地后端；dev 走 vite 代理
const API = (typeof location !== 'undefined' && location.protocol === 'file:')
  ? 'http://127.0.0.1:8000/api' : '/api'

// 各状态对应的 CSS 微动效（speaking 由真实音频能量驱动，不用固定正弦）
const STATE_ANIM = {
  idle: 'anim-breathe',
  listening: 'anim-sway',
  confirm: 'anim-nod',
  gesture: 'anim-sway',
  puzzled: 'anim-tilt',
  recording: 'anim-pulse',     // 录音：声波脉动
  thinking: 'anim-think',      // 思考：轻晃
  welcome: 'anim-wave',        // 欢迎：挥手
  reminder: 'anim-ring',       // 提醒：铃铛轻振
  navigate: 'anim-point',      // 引路：前倾指向
  located: 'anim-breathe',     // 定位成功：平稳
  error: 'anim-droop',         // 出错：低头下沉
  goodbye: 'anim-wave',        // 道别：挥手
  hover: 'anim-hover',         // 悬停：上浮轻摇
  dragging: 'anim-drag',       // 拖动：被拎起
}

let avatar, curImg, bubbleEl, menuEl
let wake = null            // 唤醒监听（放桌宠，常驻桌面不依赖主窗口）
let currentState = 'idle'
let bubbleTimer = null, blinkTimer = null

// 桌面语音流程状态
let voiceBusy = false
let pendingPrefix = ''   // 菜单「记一句话」等场景给识别文本加前缀
let inRecording = false  // 正在录音
let stopRecordingFn = null
let cancelRequested = false   // 录音/思考/播报中再点一下 = 取消本轮，回到待机（不识别、不重听）
let mediaRecorder = null, audioChunks = []
let lastStopPhrase = null   // 本轮录音是否被「结束短语」提前终止（命中的短语），用于日志与最终文本清洗
// 项3：ASR 置信度低于此值 → 反问「你说的是『XX』吗？」再确认
// （whisper 置信度 = exp(avg_logprob)，干净音频通常 0.7+；调低可减少误触发反问）
const ASR_CONFIRM_THRESHOLD = 0.5
let audioCtx = null, energyActive = false
let rafId = null, currentAudio = null
let briefingGen = 0   // 简报播报代次：取消后旧 Promise 的 finally 不得清掉新一轮语音状态

// 网页阅读器：与 AgentChat 同能力，桌宠语音触发也能读网页；播报走桌宠 TTS，气泡显示文本
const pageReader = usePageReader({
  speak: (text, _voice, onEnd) => { speakOut(text).then(() => { onEnd && onEnd() }).catch(() => { onEnd && onEnd() }) },
  stop: () => { cancelRequested = true; if (currentAudio) { try { currentAudio.pause() } catch (_) {} currentAudio = null }; try { if (typeof window !== 'undefined' && window.speechSynthesis) window.speechSynthesis.cancel() } catch (_) {} },
  pushMsg: (_role, text) => { showBubble(stripMarkers(text), 0) }
})

// 每日简报调度器：常驻桌宠渲染层，30s 检查一次；设置走共享 settings store，
// 主窗口设置页改动会经 IPC 同步。默认关闭、08:30、当天自动一次。
const briefingScheduler = createBriefingScheduler({
  getSettings: async () => ({
    enabled: settings.briefingEnabled === true,
    time: settings.briefingTime || '08:30',
    lastAutoDate: settings.briefingLastAutoDate || null,
  }),
  saveState: async (next) => {
    settings.setBriefing({
      enabled: next.enabled,
      time: next.time,
      lastAutoDate: next.lastAutoDate,
    })
  },
  fetchBriefing: fetchDailyBriefing,
  speak: speakBriefingText,
  isBusy: () => {
    // 用户在取数期间单击取消：第二次忙碌检查据此放弃播报，避免取消后又突然开口。
    if (briefingActive && briefingWasCancelled()) return true
    if (briefingActive) {
      // 自己已持有 voiceBusy（或外层 startVoiceFlow 持有），不能把自己判忙。
      return Boolean(inRecording || navigating || pageReader.isActive())
    }
    return Boolean(voiceBusy || inRecording || navigating || pageReader.isActive())
  },
  onReady: async () => {
    briefingActive = true
    briefingRunEpoch = briefingEpoch
    briefingRunFromVoice = briefingFromVoice
    if (briefingRunFromVoice) return   // 语音指令路径由 startVoiceFlow 持锁
    if (voiceBusy) {
      const err = new Error('voice became busy before briefing lock')
      err.code = 'BRIEFING_CANCELLED'
      throw err
    }
    briefingOwnsVoice = true
    voiceBusy = true
    cancelRequested = false
    clearTimeout(continueTimer)
    if (wake) { try { wake.pause() } catch (_) {} }
  },
  onEnd: async () => {
    briefingActive = false
    // 取消时 cancelVoiceFlow 会把所有权置 false；此后旧请求的 onEnd 不得
    // 再 cleanupMedia/清 voiceBusy，否则会杀掉用户新发起的一轮语音。
    if (briefingRunFromVoice || !briefingOwnsVoice) return
    briefingOwnsVoice = false
    voiceBusy = false
    if (!navigating && !pageReader.isActive()) cleanupMedia()
    finishVoiceRound()
  },
  speakError: async (message, context) => {
    // 取消后由网络错误等触发的提示也必须静默，不能在用户已开始新任务时补播。
    if (briefingActive && briefingWasCancelled()) return
    // 自动轮询失败不反复出声（后端没起时每 30s 一次会骚扰）；限频气泡提示。
    if (context && context.manual) { await speakBriefingText(message); return }
    const now = Date.now()
    if (now - _lastAutoBriefErrorAt > 10 * 60 * 1000) {
      _lastAutoBriefErrorAt = now
      showBubble(message, 3500)
    }
    log('auto briefing error:', message, context && context.stage)
  },
})
let _lastAutoBriefErrorAt = 0
let briefingFromVoice = false     // 触发前的来源标记（语音指令时外层 startVoiceFlow 已持锁）
let briefingRunFromVoice = false  // 本次 onReady 固定下来的来源，避免下一次触发改写影响释放
let briefingOwnsVoice = false     // 自动/菜单简报通过 onReady 自己持有 voiceBusy；取消后立即失效
let briefingActive = false      // 本次简报从 onReady 到 onEnd 都为 true，取消后仍用于阻止旧请求继续播报
let briefingEpoch = 0           // 每次取消递增；旧简报即使遇到新一轮 cancelRequested=false 也保持失效
let briefingRunEpoch = 0
function briefingWasCancelled(){
  return cancelRequested || briefingEpoch !== briefingRunEpoch
}
function cancelledBriefingError(){
  const err = new Error('briefing cancelled')
  err.code = 'BRIEFING_CANCELLED'
  return err
}

// ── 项3/项2 测试支撑（仅 DevTools / 自检用，正常用户零影响）─────────
let _injectedAsr = []        // 免麦注入的 ASR 结果队列，doAsr 依次消费
let _injectNextBlob = false  // 录音中注入：让 onstop 解析出假 blob 走注入流程
const _testEvents = []       // 测试事件日志（带时间戳），供 selfTest 断言
function _tlog(...a){
  const m = a.map(x => (x && typeof x === 'object') ? JSON.stringify(x) : String(x)).join(' ')
  console.log('[test]', m)
  _testEvents.push({ t: Date.now(), m })
}

function log(...a){ console.log('[pet]', ...a) }
function el(id){ return document.getElementById(id) }

function injectStyles(){
  const s = document.createElement('style')
  s.textContent = `
    @keyframes floaty  { 0%,100%{transform:translateY(0)} 50%{transform:translateY(-5px)} }
    @keyframes breathe { 0%,100%{transform:scale(1)} 50%{transform:scale(1.035)} }
    @keyframes talk    { 0%,100%{transform:scale(1) rotate(0)} 50%{transform:scale(1.05) rotate(-1deg)} }
    @keyframes sway    { 0%,100%{transform:rotate(-2.5deg)} 50%{transform:rotate(2.5deg)} }
    @keyframes tilt    { 0%,100%{transform:rotate(-4deg)} 50%{transform:rotate(4deg)} }
    @keyframes nod     { 0%,100%{transform:translateY(0) scale(1)} 30%{transform:translateY(5px) scale(.98)} 60%{transform:translateY(-2px) scale(1.02)} }
    @keyframes pop     { 0%{transform:scale(.82);opacity:.2} 60%{transform:scale(1.06);opacity:1} 100%{transform:scale(1);opacity:1} }
    @keyframes blink   { 0%,100%{transform:scaleY(1)} 45%{transform:scaleY(1)} 50%{transform:scaleY(.12)} 55%{transform:scaleY(1)} }
    #avatar{ animation: floaty 4.2s ease-in-out infinite; }
    .anim-breathe{ animation: breathe 3.2s ease-in-out infinite; }
    .anim-talk   { animation: talk .9s ease-in-out infinite; }
    .anim-sway   { animation: sway 2.4s ease-in-out infinite; }
    .anim-tilt   { animation: tilt 2.0s ease-in-out infinite; }
    .anim-nod    { animation: nod 1.1s ease-in-out 2; }
    .anim-pulse  { animation: pulse 1.1s ease-in-out infinite; }
    .anim-think  { animation: think 1.8s ease-in-out infinite; }
    .anim-wave   { animation: wave 1.0s ease-in-out infinite; }
    .anim-ring   { animation: ring .9s ease-in-out infinite; }
    .anim-point  { animation: point 1.6s ease-in-out infinite; }
    .anim-droop  { animation: droop 2.2s ease-in-out infinite; }
    .anim-hover  { animation: hoverA 1.5s ease-in-out infinite; }
    .anim-drag   { animation: dragA .8s ease-in-out infinite; }
    .pet-img.blink{ animation: blink .18s ease-in-out; }
    @keyframes pulse { 0%,100%{transform:scale(1)} 50%{transform:scale(1.045)} }
    @keyframes think { 0%,100%{transform:rotate(-2deg)} 50%{transform:rotate(2deg)} }
    @keyframes wave  { 0%,100%{transform:rotate(-3deg) translateY(0)} 50%{transform:rotate(3deg) translateY(-3px)} }
    @keyframes ring  { 0%,100%{transform:translateY(0) rotate(0)} 25%{transform:translateY(-2px) rotate(-2deg)} 75%{transform:translateY(-2px) rotate(2deg)} }
    @keyframes point { 0%,100%{transform:translateY(0) scale(1)} 50%{transform:translateY(-2px) scale(1.02)} }
    @keyframes droop { 0%,100%{transform:translateY(2px) scale(.985)} 50%{transform:translateY(3px) scale(.98)} }
    @keyframes hoverA{ 0%,100%{transform:translateY(-4px) rotate(-2deg)} 50%{transform:translateY(-8px) rotate(2deg)} }
    @keyframes dragA { 0%,100%{transform:translateY(-10px) rotate(-1deg)} 50%{transform:translateY(-12px) rotate(1deg)} }
    /* 悬停：持续上下浮动 + 左右轻摇，比静止放大更有生气 */
    #avatar.hover .pet-img{ animation: hoverWiggle 1.5s ease-in-out infinite !important; }
    @keyframes hoverWiggle {
      0%,100%{ transform: translateY(-4px) scale(1.05) rotate(-2deg); }
      50%    { transform: translateY(-9px) scale(1.09) rotate(2deg); }
    }
    .pop{ animation: pop .32s cubic-bezier(.2,1.4,.4,1) !important; }
  `
  document.head.appendChild(s)
}

// 唤醒命中：直接开桌面语音流程（桌宠内闭环，不依赖主窗口）
function onWake(){
  if(voiceBusy) return
  log('onWake 触发，启动桌面语音流程')
  startVoiceFlow()
}

// 快捷键/托盘把桌宠召唤出来时：挥手 + 气泡打招呼，再回待机（不打断正在进行的语音）
function greetSummon(){
  if(voiceBusy) return
  hideMenu()
  setState('welcome')
  showBubble('我在这儿呢～', 1800)
  setTimeout(()=>{ if(currentState === 'welcome') setState('idle') }, 1800)
}

// 主进程检测到剪贴板出现新网址：桌宠主动语音提醒，把「记得先复制」的负担降到最低。
// 正在交互（voiceBusy）时不打断——剪贴板还在，他之后说「读一下」即可。
function onClipboardUrlDetected({ url } = {}){
  if(!url || voiceBusy) return
  if(document.visibilityState !== 'visible') return
  hideMenu()
  const tip = '检测到一个网址，说读一下，我就读给你听。'
  showBubble('检测到一个网址，说「读一下」我就读给你听', 4500)
  ;(async () => {
    try {
      setState('speaking')
      await speakOut(tip, false)
    } catch (_) {}
    finally { if(!voiceBusy) setState('idle') }
  })()
}

function init(){
  injectStyles()
  avatar = el('avatar'); bubbleEl = el('bubble'); menuEl = el('menu')
  if(!avatar){ console.error('[pet] #avatar missing'); return }
  curImg = document.createElement('img')
  curImg.className = 'pet-img ' + (STATE_ANIM.idle || '')
  curImg.draggable = false
  avatar.appendChild(curImg)
  setState('idle')
  // 开场：先挥手打招呼，再回到待机
  setState('welcome')
  showBubble('你好，我是小伴', 1800)
  setTimeout(()=>{ if(currentState === 'welcome') setState('idle') }, 1800)
  scheduleBlink()
  bindMouse()
  buildMenu()

  // 唤醒监听放桌宠：桌宠常驻桌面，主窗口关闭/隐藏/切页都不影响喊「小伴」
  wake = useWakeWord()
  wake.start('小伴', onWake)
  watch(wake.state, (s) => window.electron?.petWakeState?.(s))   // 状态同步给主窗口显示
  window.electron?.onPetWakePause?.(() => wake.pause())          // 主窗口录音时让麦
  window.electron?.onPetWakeResume?.(() => wake.resume())

  // 主窗口语音状态 → 切形象
  window.electron?.onSetState?.((s)=>{ setState(s) })
  // 主窗口聊天朗读 → 同步气泡到桌宠头顶
  window.electron?.onPetBubble?.((t)=>{ showBubble(t, 6000) })
  // 主窗口唤醒 → 桌宠开始桌面语音流程（不打开聊天页）
  window.electron?.onPetStartVoice?.(()=>{ startVoiceFlow() })
  // 进入 12306 / 携程 / 高德等服务页 → 主进程通知：自动问候 + 进入持续听指令模式
  window.electron?.onPageEntered?.((p)=>{ onPageEntered(p) })
  // 被快捷键 / 托盘召唤显示出来 → 挥手打个招呼
  window.electron?.onPetShown?.(() => greetSummon())
  // 主进程检测到点到窗口外 → 关闭右键菜单（桌宠 focusable:false，不依赖 window.blur）
  window.electron?.onPetHideMenu?.(() => hideMenu())
  // 主进程检测到剪贴板出现新网址 → 主动提醒盲人说「读一下」（降低复制门槛）
  window.electron?.onClipboardUrl?.((p) => onClipboardUrlDetected(p))

  // 统一会话：拉取当前活跃会话 id（与智能助手共用），并跟随其在助手页的切换
  ;(async () => {
    try { activeSessionId = await window.electron?.chatGetActiveSession?.() } catch(_){}
    window.electron?.onChatActiveSessionChanged?.((id) => { if(id) activeSessionId = id })
  })()
  setupTestHarness()   // 项3/项2 测试入口（控制台调用 + 环境变量自启自检，正常用户零影响）

  // 主动简报常驻调度：默认关闭；到点后若忙碌会在下个 30s 轮询重试，当天成功后去重。
  try { briefingScheduler.start() } catch (e) { log('briefing scheduler start failed', e) }
}

// ── 状态切换 ────────────────────────────────────────────
function setState(name){
  if(!curImg || !VALID.has(name)) return
  if(curImg.dataset.state === name) return
  currentState = name
  curImg.src = IMGS[name]
  curImg.dataset.state = name
  curImg.classList.remove(...ALL_ANIM)
  const anim = STATE_ANIM[name]
  if(anim) curImg.classList.add(anim)
  else if(name === 'speaking' && !energyActive) curImg.classList.add('anim-talk')
  // 重播 pop 回弹
  curImg.classList.remove('pop')
  void curImg.offsetWidth
  curImg.classList.add('pop')
}

// ── 定时眨眼（仅 idle 时，避免死板） ───────────────────
function scheduleBlink(){
  clearTimeout(blinkTimer)
  blinkTimer = setTimeout(()=>{
    if(currentState === 'idle' && curImg){
      curImg.classList.remove('blink'); void curImg.offsetWidth; curImg.classList.add('blink')
    }
    scheduleBlink()
  }, 2500 + Math.random()*3000)
}

// ── 气泡 ───────────────────────────────────────────────
function showBubble(text, ms){
  if(!bubbleEl || text == null || text === '') return
  text = decodePct(text)   // 气泡展示前解码百分号编码，避免界面显示「武汉%2CWHN」
  bubbleEl.textContent = String(text)
  bubbleEl.classList.add('show')
  clearTimeout(bubbleTimer)
  if(ms && ms > 0) bubbleTimer = setTimeout(()=> hideBubble(), ms)
}
function hideBubble(){ if(bubbleEl){ bubbleEl.classList.remove('show','expand'); window.electron?.petBubbleHover?.(false) } }
function resetImgStyle(){ if(curImg){ curImg.style.transform=''; curImg.style.animation='' } }

// ── 右键菜单 ───────────────────────────────────────────
const MENU_ITEMS = [
  { label:'今天有什么安排',  action:'today',   state:'reminder' },
  { label:'听今日简报',      action:'daily-briefing', state:'speaking' },
  { label:'今天天气怎么样',  action:'weather', state:'thinking' },
  { label:'附近有什么好吃的', action:'food',    state:'located' },
  { label:'帮我订火车票/机票', action:'ticket', state:'navigate' },
  { label:'给我讲个笑话',    action:'joke',    state:'welcome' },
  { label:'读取屏幕信息',    action:'read-screen', state:'thinking' },
  { label:'朗读剪贴板网址',  action:'read-clipboard', state:'thinking' },
  { sep:true },
  { label:'快速记一句话',    action:'note',    state:'recording' },
  { label:'打开声行主界面',  action:'open-main', state:'gesture' },
  { sep:true },
  { label:'隐藏桌宠',        action:'hide-pet', state:'idle' },
  { sep:true },
  { label:'退出声行',        action:'quit',    state:'goodbye' },
]
function buildMenu(){
  menuEl.innerHTML = ''
  MENU_ITEMS.forEach((it)=>{
    if(it.sep){ const sep=document.createElement('div'); sep.className='sep'; menuEl.appendChild(sep); return }
    const d = document.createElement('div'); d.className='item'; d.textContent = it.label
    d.addEventListener('click', (e)=>{ e.stopPropagation(); onMenuAction(it.action, it.state) })
    menuEl.appendChild(d)
  })
}
// 上报头像/气泡/菜单的矩形（CSS px 相对窗口客户区）给主进程，主进程用全局鼠标位置轮询命中，
// 不依赖渲染层 forward 的 mousemove——控制中心等系统浮层出现后转发事件会停摆，主进程轮询可自愈。
function reportHitRects(){
  const rects = []
  const push = (el) => {
    if(!el) return
    const r = el.getBoundingClientRect()
    if(r.width > 0 && r.height > 0) rects.push({ x: r.x, y: r.y, width: r.width, height: r.height })
  }
  push(avatar); push(bubbleEl)
  if(menuEl && menuEl.classList.contains('show')) push(menuEl)
  window.electron?.petRects?.(rects)
}
function showMenu(){
  menuEl.classList.add('show')
  document.body.classList.add('menu-open')   // 窗口内空白临时接收点击，便于点空白关菜单
  window.electron?.petMenuShown?.()           // 主进程开始监视「点窗口外」
  reportHitRects()                            // 菜单出现 → 交互区变大，重报矩形
}
function hideMenu(){
  if(!menuEl.classList.contains('show')) return
  menuEl.classList.remove('show')
  document.body.classList.remove('menu-open')
  window.electron?.petMenuHidden?.()
  reportHitRects()                            // 菜单消失 → 重报矩形
}
function onMenuAction(action, state){
  hideMenu()
  if(state) setState(state)
  if(action === 'open-main'){ window.electron?.petOpenMain?.(); return }
  if(action === 'hide-pet'){ window.electron?.petHide?.(); return }
  if(action === 'quit'){ setTimeout(()=>{ window.electron?.petQuit?.() }, 350); return }
  if(action === 'today'){ answerQuestion('今天有什么安排？'); return }
  if(action === 'daily-briefing'){ answerDailyBriefing(); return }
  if(action === 'weather'){ answerQuestion('今天天气怎么样？'); return }
  if(action === 'food'){ answerQuestion('附近有什么好吃的？'); return }
  if(action === 'ticket'){ answerQuestion('帮我订一张火车票'); return }
  if(action === 'joke'){ answerQuestion('给我讲个笑话吧'); return }
  if(action === 'read-screen'){ answerReadScreen(); return }
  if(action === 'read-clipboard'){ answerReadClipboard(); return }
  if(action === 'note'){ pendingPrefix = '帮我记一下：'; startVoiceFlow(); return }
  window.electron?.petOpenMain?.()
}

// ── 鼠标交互：悬停 / 点击 / 右键 ────────────────────────
function bindMouse(){
  const root = document.body
  // 鼠标穿透：主进程默认让整窗穿透到桌面（透明区不挡控制中心/任务栏），
  // 这里用 elementFromPoint 检测鼠标是否落在小伴交互区，落在则通知主进程切回接收鼠标。
  // setIgnoreMouseEvents({forward:true}) 下 mousemove 仍会送达页面，elementFromPoint 可正确命中元素。
  let _overPet = false
  document.addEventListener('mousemove', (e) => {
    const el = document.elementFromPoint(e.clientX, e.clientY)
    const over = !!el && (
      (avatar && avatar.contains(el)) ||
      (bubbleEl && bubbleEl.contains(el)) ||
      (menuEl && menuEl.contains(el))
    )
    if (over !== _overPet) {
      _overPet = over
      window.electron?.petMouseOver?.(over)
      // 穿透态下元素 mouseenter/mouseleave 可能不触发，这里兜底切换悬停形象
      if (over) { if (!voiceBusy && currentState === 'idle') setState('hover') }
      else if (!voiceBusy && currentState === 'hover') setState('idle')
    }
  })
  // 气泡悬停 → 主进程把窗口向上加高看长文；离开缩回
  if(bubbleEl){
    let hoverTimer = null
    const doExpand = ()=>{
      // 只有内容确实溢出（还有下文被截断）时才展开，短气泡不折腾
      if(bubbleEl.scrollHeight > bubbleEl.clientHeight){
        bubbleEl.classList.add('expand')
        window.electron?.petBubbleHover?.(true)
        reportHitRects(); setTimeout(reportHitRects, 260)   // 主进程加高窗口后矩形会变，延迟再报一次
      }
    }
    bubbleEl.addEventListener('mouseenter', ()=>{
      clearTimeout(hoverTimer)
      hoverTimer = setTimeout(doExpand, 160)   // 防抖：稳定悬停才展开，避免边缘抖动反复伸缩窗口
    })
    bubbleEl.addEventListener('mouseleave', ()=>{
      clearTimeout(hoverTimer)
      bubbleEl.classList.remove('expand')
      window.electron?.petBubbleHover?.(false)
      reportHitRects(); setTimeout(reportHitRects, 260)
    })
  }
  // 只在头像上响应悬停/点击/右键（透明区已 pointer-events:none 穿透到桌面）
  avatar.addEventListener('mouseenter', ()=>{
    if(voiceBusy) return
    setState('hover')   // 悬停 → 切换到 hover 形象（上浮）
    if(curImg){ curImg.classList.remove('blink'); void curImg.offsetWidth; curImg.classList.add('blink') }
  })
  avatar.addEventListener('mouseleave', ()=>{
    if(!voiceBusy && currentState === 'hover') setState('idle')
  })
  // 左键：JS 统一控制——拖动=IPC 移动窗口，双击=开始录音，单击(录音中)=停止（不再用 CSS app-region，避免拖动误触）
  let sx=0, sy=0, lastX=0, lastY=0, dt=0, down=false, dragged=false
  let lastDownTime = 0
  const DOUBLE_CLICK_MS = 400
  let pendingDx=0, pendingDy=0, rafScheduled=false
  function flushMove(){
    rafScheduled = false
    if(pendingDx || pendingDy){
      window.electron?.petMove?.(pendingDx, pendingDy)
      pendingDx = 0; pendingDy = 0
    }
  }
  function onMove(ev){
    if(!down) return
    pendingDx += ev.screenX - lastX
    pendingDy += ev.screenY - lastY
    lastX = ev.screenX; lastY = ev.screenY
    if(!dragged && Math.hypot(lastX - sx, lastY - sy) > 6){
      dragged = true
      setState('dragging')   // 拖动中：被拎起的形象
    }
    if(dragged && !rafScheduled){ rafScheduled = true; requestAnimationFrame(flushMove) }
  }
  function onUp(ev){
    if(ev.button !== 0 || !down) return
    down = false
    window.electron?.petDragEnd?.()
    document.removeEventListener('mousemove', onMove)
    document.removeEventListener('mouseup', onUp)
    if(rafScheduled) cancelAnimationFrame(rafScheduled)
    flushMove()
    hideMenu()
    // 单击（非拖动）：页面/导航模式下 = 退出页面模式停止续听（视障说"停"之外的鼠标退出手段）
    if(!dragged && (pageActive || navigating) && !voiceBusy){ exitPageMode(); return }
    // 单击（非拖动）：空闲时不开始录音（录音靠双击），仅复位形象
    setState(avatar.matches(':hover') ? 'hover' : 'idle')
  }
  avatar.addEventListener('mousedown', (e)=>{
    if(bubbleEl && bubbleEl.contains(e.target)) return   // 点/滚动气泡不触发语音、不拖动
    if(e.button !== 0) return
    const now = Date.now()
    if(voiceBusy){  // 录音/思考/播报中：单击 = 停止取消本轮，回到待机
      cancelVoiceFlow()
      lastDownTime = now
      return
    }
    if(now - lastDownTime < DOUBLE_CLICK_MS){  // 双击 = 开始录音（空闲时）
      lastDownTime = 0
      setState('confirm')
      if(wake) wake.pause()
      startVoiceFlow()
      return
    }
    lastDownTime = now
    sx = lastX = e.screenX; sy = lastY = e.screenY; dt = now
    down = true; dragged = false; pendingDx = 0; pendingDy = 0
    window.electron?.petDragStart?.()   // 主进程拖动期间强制不穿透，避免光标移出头像时拖动中断
    document.addEventListener('mousemove', onMove)
    document.addEventListener('mouseup', onUp)
  })
  // 右键 → 快捷菜单（再次右键则关闭，切换式）；只在头像上弹，透明区右键穿透到桌面
  avatar.addEventListener('contextmenu', (e)=>{
    if(bubbleEl && bubbleEl.contains(e.target)) return   // 气泡上右键不弹菜单，便于交互
    e.preventDefault()
    e.stopPropagation()
    if(menuEl.classList.contains('show')) hideMenu()
    else showMenu()
  })
  // 点菜单外任意处关闭：drag 区域会吞掉 click，所以用 mousedown（在拖动拦截前触发）
  document.addEventListener('mousedown', (e)=>{
    if(menuEl.classList.contains('show') && !menuEl.contains(e.target)) hideMenu()
  })
  // 点到其他窗口 / 按 Esc 也关闭
  window.addEventListener('blur', hideMenu)
  document.addEventListener('keydown', (e)=>{ if(e.key === 'Escape') hideMenu() })
  // 初始上报交互区矩形 + 窗口尺寸变化时重报（气泡展开会让主进程改窗口高度）
  reportHitRects()
  setTimeout(reportHitRects, 400)
  window.addEventListener('resize', reportHitRects)
}

// ════════════════════════════════════════════════════════
//  页面模式：进入 12306 / 携程 / 高德等服务页后，桌宠持续听指令，不用反复喊唤醒词
// ════════════════════════════════════════════════════════
let pageActive = false       // 正在外部服务页
let navigating = false       // 正在高德导航（持续态，不被打断/重置）
let continueTimer = null
let continueRetries = 0
let silentRounds = 0   // 页面模式下连续空转（没说话）的轮数，达 2 自动退出
const _openedLinks = new Set()

function onPageEntered(p){
  if(!p) return
  if(p.navigating) navigating = true
  if(p.page) pageActive = true
  // 正忙不打断：pageActive 已置位，当前轮播完会自动续听
  if(p.greeting && !voiceBusy) greetPage(p.greeting, !!p.navigating)
}
async function greetPage(text, nav){
  if(voiceBusy) return
  voiceBusy = true
  hideMenu()
  if(avatar) avatar.classList.remove('hover')
  try{
    setState(nav ? 'navigate' : 'welcome')
    showBubble(text, 0)
    setState('speaking')
    await speakOut(text, true)   // 非主流程：自行暂停/恢复唤醒
  }catch(err){ log('greet error', err) }
  finally{
    setState(nav ? 'navigate' : 'idle')
    hideBubble()
    voiceBusy = false
    if(pageActive || navigating) scheduleContinue()
  }
}
// 页面/导航模式下，播完 650ms 自动开下一轮录音（盲人无需再喊「小伴」）
function scheduleContinue(){
  clearTimeout(continueTimer)
  continueTimer = setTimeout(()=>{
    if(!(pageActive || navigating)){ window.electron?.petVoiceEnd?.(); return }
    if(voiceBusy){
      if(++continueRetries < 10){ scheduleContinue() }
      else { window.electron?.petVoiceEnd?.() }   // 卡住兜底：恢复唤醒
      return
    }
    continueRetries = 0
    startVoiceFlow()
  }, 650)
}
function finishVoiceRound(){
  clearTimeout(continueTimer)
  if(pageActive || navigating) scheduleContinue()
  else if(wake) wake.resume()   // 非页面模式：桌宠自己恢复唤醒监听
}
// 项3：低置信度反问后的「是/否」确认（只判短句，长句默认按原文本继续，避免误拦）
function isConfirmYes(text){
  const t = String(text || '').trim()
  if(!t || t.length > 10) return false
  return /^(对|是的|嗯|没错|就是|正确|可以|行|好|好的|对的|确认|是)$|对的|没错|是的/.test(t)
}
function isConfirmNo(text){
  const t = String(text || '').trim()
  if(!t || t.length > 10) return false
  return /不是|不对|错了|错|没有|没说|别|否|重说|再说/.test(t)
}
// 短句退出（长句里出现「谢谢」不算，避免误退）
function isExitPhrase(text){
  if(!text) return false
  const t = String(text).trim()
  if(t.length > 12) return false
  return /不用了|不需要|不用谢|谢谢|感谢|没事了?|没别的|就这样吧?|退出|退下|关掉|关闭|结束导航|导航结束|停止导航|不用导航|不导了|别听了|^停$|闭嘴|安静|别说了|不聊了|先这样|好了好了|别再说了/.test(t)
}

// ── 结束短语检测（录音中途说一句即停录开始思考）──────────────────────────
// 纯函数在 ./stopPhrases.js，便于 Node 自动回归；这里只保留调用：
//   ① 后缀匹配，避免「我说完了演讲」误触发；
//   ② 停顿确认由 recordUntilSilence 的 VAD 负责；
//   ③ 命中后剥掉末尾短语，不作为内容送给大模型。
async function endPageMode(){
  const wasNav = navigating
  pageActive = false
  navigating = false
  const bye = wasNav ? '好的，已为你结束导航。有需要再叫我。' : '好的，有需要再叫我小伴。'
  showBubble(bye, 0)
  setState('speaking')
  await speakOut(bye)   // 主流程内（wake 已暂停），不接管唤醒
  hideBubble()
}
// 单击 / 空转退出页面模式：停止续听，恢复唤醒监听，播报一句道别（视障可感知）
function exitPageMode(){
  if(voiceBusy) return
  clearTimeout(continueTimer)
  const wasNav = navigating
  pageActive = false
  navigating = false
  silentRounds = 0
  voiceBusy = true   // 播报期间加锁，防止续听/录音抢入
  const bye = wasNav ? '好的，已为你结束导航。有需要再叫我。' : '好的，先到这儿，有需要再叫我小伴。'
  showBubble(bye, 0)
  setState('speaking')
  // 项2：道别播报期间暂停唤醒，播完再恢复（避免被自己的道别声吵醒）
  speakOut(bye, true)
    .catch(()=>{}).finally(()=>{ setState('idle'); hideBubble(); voiceBusy = false })
}
// 从回复里提取订票/导航链接并自动打开（盲人无需复制）；识别导航链接 → 进入导航态
function openBookingLinks(text){
  if(!text) return false
  const urls = text.match(/https?:\/\/[^\s，。、）)\]]+/g) || []
  let opened = false, n = 0
  for(const u of urls){
    if(n >= 2) break
    if(_openedLinks.has(u)) continue
    if(/12306|ctrip|amap|uri\.amap|fliggy|qunar|travel|weather|airchina|ceair|csair|hainanairlines|xiamenair|shenzhenairlines|sichuanair|shandongair|ch\.com|juneyaoair|flychinaunited|cdal|loongair|9air|donghaiair|chongqingairlines|hbhk|qdairlines|okair|westair|tianjin-air|variflight/i.test(u)){
      _openedLinks.add(u)
      window.electron?.openExternalUrl?.(u)
      opened = true; n++
      // 天气是单次查询，链接照开但不进入持续对话；订票/导航/12306 等才需要连续下指令
      if(!/weather/i.test(u)){
        pageActive = true
        if(/uri\.amap\.com\/navigation|amap/i.test(u)){ navigating = true; setState('navigate') }
      }
    }
  }
  return opened
}
// 【】是后端 LLM 标注的关键数据：气泡显示去掉括号，朗读时 】→ 短停顿以示强调
function stripMarkers(text){ return (text || '').replace(/[【】]/g, '') }
function markersToSpeech(text){ return (text || '').replace(/】/g, '，').replace(/【/g, '') }

// ── 网页阅读：盲人不用念网址，从剪贴板取 ─────────────────────────
// 从文本提取第一个 http(s) 网址（去掉尾随标点/括号）
function extractUrl(text){
  if(!text) return ''
  const m = String(text).match(/https?:\/\/[^\s"'<>，。、）)\]]+/i)
  return m ? m[0].replace(/[。，、）)\]]+$/,'') : ''
}
// 检测「想读网页」意图：容错，盲人说「读一下」即可；但不误伤「读一下今天安排」
function wantsToRead(text){
  if(!text) return false
  const t = String(text)
  if(/网页|页面|网址|链接|剪贴板/.test(t) && /读|念|看|朗读/.test(t)) return true
  if(t.length <= 10 && /^(帮我|请|给我)?(读|念|朗读|看看?)/.test(t)) return true
  return false
}
// 读系统剪贴板文本（主进程 IPC），失败返回空串不阻塞
async function readClipboardTextSafe(){
  try{
    const r = await window.electron?.readClipboardText?.()
    if(r && r.ok) return r.text || ''
  }catch(_){}
  return ''
}

// ── 定位（WGS84 → 高德 GCJ02），发请求时带上，导航/附近搜索才准确 ──
let userLocation = null
let _geoUnavailable = false
function getLocation(){
  return new Promise((resolve)=>{
    if(_geoUnavailable || !navigator.geolocation) return resolve(null)
    if(userLocation && Date.now() - (userLocation.ts||0) < 120000) return resolve(userLocation)
    const timer = setTimeout(()=>{ _geoUnavailable = true; resolve(userLocation) }, 6000)
    navigator.geolocation.getCurrentPosition(
      (pos)=>{
        clearTimeout(timer)
        const gcj = wgs84ToGcj02(pos.coords.longitude, pos.coords.latitude)
        userLocation = { lat: gcj.lat, lon: gcj.lon, ts: Date.now() }
        resolve(userLocation)
      },
      ()=>{ clearTimeout(timer); _geoUnavailable = true; resolve(userLocation) },
      { enableHighAccuracy: true, timeout: 6000, maximumAge: 0 }
    )
  })
}

// ════════════════════════════════════════════════════════
//  桌面语音全流程：录音 → ASR → 助手对话 → TTS → 能量驱动播报
// ════════════════════════════════════════════════════════
// 录音/思考/播报中再点一下：取消本轮语音，立刻回到待机并恢复唤醒监听（不识别、不重听）
function cancelVoiceFlow(){
  cancelRequested = true
  briefingEpoch++   // 旧简报请求永久失效（即使紧接着开始新一轮语音、cancelRequested 被重置）
  briefingGen++   // 使进行中的简报播报 finally 失效，避免清掉取消后的待机/新轮次状态
  const releasedBriefing = briefingOwnsVoice
  briefingOwnsVoice = false   // 旧简报请求的 onEnd 此后变为 no-op
  if (releasedBriefing) voiceBusy = false
  clearTimeout(continueTimer)   // 停掉续听计时，避免取消后 650ms 反弹又开始听
  pageActive = false            // 单击取消即退出页面/导航模式，用户明确想停
  navigating = false
  log('cancelVoiceFlow 触发 inRecording=', inRecording, 'voiceBusy=', voiceBusy)
  if(inRecording && stopRecordingFn){ try{ stopRecordingFn() }catch(_){} }
  cleanupMedia()
  hideBubble()
  resetImgStyle()
  setState('idle')
  // 兜底：若录音 Promise 因异常未 resolve 导致 voiceBusy 卡死（表现为拖不动+唤不醒），
  // 1s 后强制复位并恢复唤醒。正常情况下 startVoiceFlow 的 finally 已把 voiceBusy 置 false，此分支不触发。
  setTimeout(()=>{
    if(voiceBusy){
      log('cancelVoiceFlow 兜底：voiceBusy 仍为 true，强制复位并恢复唤醒')
      voiceBusy = false
      finishVoiceRound()
    }
  }, 1000)
}

async function startVoiceFlow(){
  if(voiceBusy) return
  voiceBusy = true
  cancelRequested = false
  if(wake) wake.pause()   // 释放唤醒占的麦克风，给桌宠录音
  hideMenu()
  avatar.classList.remove('hover')
  try{
    // 1. 录音（VAD：静音 2.5s 或最长 15s 自动停）
    setState('recording')   // 正在录音采集
    showBubble('在听…', 0)
    const blob = await recordUntilSilence()
    hideBubble()
    if(cancelRequested){ return }   // 用户点了取消：不报错、不重听，直接收尾
    if(!blob){
      showBubble('没听到声音呢', 2200); setState('puzzled')
      setTimeout(()=>{ if(currentState==='puzzled') setState('idle') }, 2200)
      // 页面模式下连续 2 轮没说话 → 自动退出，避免一直空听骚扰
      if(pageActive || navigating){
        silentRounds++
        if(silentRounds >= 2){
          log('页面模式连续空转，自动退出')
          pageActive = false; navigating = false   // finally 的 finishVoiceRound 会走 wake.resume，不续听
        }
      }
      return
    }
    silentRounds = 0   // 有声音，重置空转计数

    // 2. 语音识别
    setState('thinking')
    showBubble('识别中…', 0)
    const asr = await doAsr(blob)
    let text = asr.text
    log('asr 转写结果:', JSON.stringify(text), 'confidence=', asr.confidence, '短语停录=', lastStopPhrase)
    if(cancelRequested){ return }
    // 剥掉末尾的结束短语（「我说完了」等是控制信号，不是内容），再走后续流程
    const cleaned = stripTrailingStopPhrase(text)
    if(cleaned !== text){ log('剥掉结束短语:', JSON.stringify(text), '→', JSON.stringify(cleaned)); text = cleaned }
    if(!text){ showBubble('没听清，再说一次？', 2200); setState('puzzled'); setTimeout(()=>{ if(currentState==='puzzled') setState('idle') }, 2200); return }

    // 项3：低置信度 → 反问「你说的是『XX』吗？」再听一轮确认
    if(asr.confidence < ASR_CONFIRM_THRESHOLD){
      _tlog('项3 触发低置信度反问 text=', text, 'conf=', asr.confidence, '阈值=', ASR_CONFIRM_THRESHOLD)
      const confirmSay = `你说的是「${text}」吗？`
      showBubble(confirmSay, 0)
      setState('speaking')
      await speakOut(confirmSay)   // 主流程已暂停唤醒，speakOut 不再接管
      if(cancelRequested){ return }
      setState('recording'); showBubble('在听…', 0)
      const cblob = await recordUntilSilence()
      hideBubble()
      if(cancelRequested){ return }
      if(cblob){
        const casr = await doAsr(cblob)
        log('确认 asr:', JSON.stringify(casr.text), 'conf=', casr.confidence)
        _tlog('项3 确认录音结果 text=', casr.text, 'isYes=', isConfirmYes(casr.text), 'isNo=', isConfirmNo(casr.text))
        if(isConfirmNo(casr.text)){
          showBubble('好的，那请再说一次', 2200); setState('puzzled')
          setTimeout(()=>{ if(currentState==='puzzled') setState('idle') }, 2200)
          return
        }
        // isConfirmYes 或没听清 → 默认按原文本继续（不阻塞主流程）
      }
    }

    showBubble('你：' + text, 0)

    // 退出页面模式 / 结束导航：说完道别即收尾，恢复唤醒
    if(isExitPhrase(text)){ await endPageMode(); return }

    // 3/4. 助手对话（可调用项目工具办事）→ TTS 能量驱动播报
    const finalText = (pendingPrefix || '') + text
    pendingPrefix = ''
    // 「今日简报」是本地确定性子任务：直接取日程/简报并朗读，不走通用 LLM
    if(isBriefingCommand(finalText)){
      await answerDailyBriefing({ fromVoice: true })
      return   // finally 收尾：voiceBusy=false + finishVoiceRound
    }
    // 阅读器激活时，「继续/不念了/再读一遍」本地处理，不走 agent
    if(pageReader.tryHandleCommand(finalText)){
      setState('speaking')
      await pageReader.flush().catch(()=>{})   // 等本地指令触发的播报完成
      return   // finally 收尾：voiceBusy=false + finishVoiceRound
    }
    // 屏幕读取：读屏幕/念一下这个页面 → 截图给视觉模型，不走 agent、不打开聊天页
    if(_isScreenReadCmd(finalText)){
      await doReadScreenPet(finalText)
      return   // finally 收尾
    }
    await runReply(finalText)
  }catch(err){
    log('voice flow error', err)
    showBubble('出了点小问题，再说一次？', 2500)
    resetImgStyle()
    setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800)
  }finally{
    voiceBusy = false
    cleanupMedia()
    finishVoiceRound()   // 页面/导航模式自动续听，否则恢复唤醒监听
  }
}

// 屏幕读取触发词（与智能助手页 AgentChat 保持一致）
function _isScreenReadCmd(text){
  return /(读|念|看).{0,3}(屏幕|画面|当前页面|这个页面|页面内容)|屏幕上.{0,4}(什么|内容|有啥|显示)|读取屏幕/.test(text || '')
}

// 截主屏 → 后端视觉模型提取关键信息 → 气泡显示 + TTS 朗读（桌宠语音唤醒触发，不打开聊天页）
async function doReadScreenPet(userText){
  setState('thinking')
  showBubble('好的，我看一下屏幕……', 0)
  try{
    if(!window.electron?.screenCapture){
      showBubble('当前环境不支持读取屏幕', 2500); setState('error')
      setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800); return
    }
    const cap = await window.electron.screenCapture()
    if(!cap || !cap.ok){
      showBubble('截屏失败了', 2500); setState('error')
      setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800); return
    }
    const sid = await ensureSessionId()
    broadcastChatMsg({ role: 'user', text: userText, steps: [] }, sid)   // 同步到助手页留痕
    const ctrl = new AbortController()
    const t = setTimeout(()=> ctrl.abort(), 50000)
    let text = ''
    try{
      const r = await fetch(API + '/vision/read-screen', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ image: cap.image, provider: 'zhipu' }),
        signal: ctrl.signal,
      })
      const j = await r.json().catch(()=>({}))
      text = ((j && j.data && j.data.text) || '').trim()
    }catch(e){ log('read-screen err', e) }
    finally{ clearTimeout(t) }
    if(!text) text = '没看清屏幕上有什么。'
    broadcastChatMsg({ role: 'assistant', text, steps: [] }, sid)   // 助手页同步展示（不重复播报）
    showBubble(stripMarkers(text), 0)
    setState('speaking')
    await speakOut(markersToSpeech(text))   // 主流程内 wake 已暂停，manageWake 默认 false
    setState('confirm')
    setTimeout(()=>{ setState('idle'); hideBubble() }, 800)
  }catch(err){
    log('read screen flow error', err)
    showBubble('读取屏幕时出了点问题，再说一次？', 2500)
    setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800)
  }
}

// 对话 → 气泡 + TTS 播报（菜单快捷问答复用，跳过录音）
async function runReply(userText){
  setState('thinking')   // 大模型思考中
  showBubble('想一下…', 0)
  const sid = await ensureSessionId()   // 本轮固定一个会话：广播与后端请求共用同一 id，避免切换竞态岔开
  // 盲人友好：想读网页但没说网址 → 自动从剪贴板取 URL 拼给后端，不用念网址
  let sendText = userText
  if(wantsToRead(userText) && !extractUrl(userText)){
    const cbUrl = extractUrl(await readClipboardTextSafe())
    if(cbUrl){ sendText = userText + ' ' + cbUrl }
    else{
      // 消息和剪贴板都没网址 → 即时语音提示，不让盲人空等后端
      showBubble('请先在浏览器地址栏复制网址，再说「读一下」', 0)
      setState('speaking')
      await speakOut('请先在浏览器地址栏复制网址，再说读一下。')
      setState('confirm'); setTimeout(()=>{ setState('idle'); hideBubble() }, 800)
      return
    }
  }
  broadcastChatMsg({ role: 'user', text: sendText, steps: [] }, sid)   // 实时同步到智能助手页
  const result = await doChat(sendText, sid)
  _tlog('runReply 完成 reply=', ((result && result.reply) || '').slice(0, 50), 'read_pages=', JSON.stringify((result && result.read_pages) || []))
  if(cancelRequested){ return }
  if(!result || !result.reply){ showBubble('我卡住了，稍后再试试', 2500); setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800); return }
  const reply = result.reply
  broadcastChatMsg({ role: 'assistant', text: reply, steps: [] }, sid)   // 回复也实时同步（助手页仅展示，不重复播报）
  // 网页阅读器：agent 标记了要读的页面 → 阅读器接管（打开页面→抓重点→朗读），不再播报 reply
  if(result.read_pages && result.read_pages.length){
    showBubble(stripMarkers(reply), 0)
    setState('speaking')
    try { await pageReader.handleReadPages(result.read_pages) } catch(e){ log('reader handle err', e) }
    if(!cancelRequested){ await pageReader.flush().catch(()=>{}) }   // 等总结+提示播完
    if(cancelRequested){ return }
    setState(navigating ? 'navigate' : 'confirm')
    setTimeout(()=>{ setState(navigating ? 'navigate' : 'idle'); hideBubble() }, 800)
    return
  }
  // 打开订票/导航链接（盲人无需复制）；识别到高德导航链接 → 进入持续导航态
  const wasPage = pageActive, wasNav = navigating
  const opened = openBookingLinks(reply)
  showBubble(stripMarkers(reply), 0)   // 气泡显示去掉【】括号（链接保留，明眼人可看）
  setState('speaking')
  let say = markersToSpeech(stripUrls(reply))   // 语音不读字母，关键数据处短停顿强调
  if(opened) say += '。已为你打开。'   // 只提示一次，不与正文重复
  // 新进入页面/导航模式：补一句状态说明，让视障用户知道在连续对话、如何退出
  if((pageActive && !wasPage) || (navigating && !wasNav)){
    say += navigating
      ? '。正在导航，我会持续听你指令，说停或点我一下可退出。'
      : '。已进入连续对话，直接说指令就行，想停就说停或点我一下。'
  }
  if(cancelRequested){ return }
  // speakOut 内部分句后立即并发合成前几句，第一句优先开口，与气泡显示基本同步
  await speakOut(say, false)   // 主流程内：wake 已由 startVoiceFlow 暂停
  if(cancelRequested){ return }
  // 播报结束：导航中保持「引路」形象，否则竖拇指确认一下再回待机
  setState(navigating ? 'navigate' : 'confirm')
  setTimeout(()=>{ setState(navigating ? 'navigate' : 'idle'); hideBubble() }, 800)
}

// 右键菜单直接问答（不录音、不开聊天页）
async function answerQuestion(q){
  if(voiceBusy) return
  voiceBusy = true
  cancelRequested = false
  hideMenu()
  avatar.classList.remove('hover')
  try{
    await runReply(q)
  }catch(err){
    log('answer error', err)
    showBubble('出了点小问题，稍后再试试', 2500)
    resetImgStyle()
    setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800)
  }finally{
    voiceBusy = false
    cleanupMedia()
    finishVoiceRound()   // 页面/导航模式自动续听，否则恢复唤醒监听
  }
}

// ── 每日简报：取真实本地日程 → 后端生成简报 → 气泡 + TTS ──────────────
async function fetchDailyBriefing(){
  const today = todayKey()
  let events = null   // null=读取失败/未知，请求时不传，允许后端用 SQLite 兜底；[] 才是真实的零日程
  try {
    events = (await calendarDB.getAllEvents())
      .filter(ev => ev && ev.event_date === today)
  } catch (e) {
    log('briefing: read IndexedDB failed', e)
  }
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), 20000)
  try {
    const r = await fetch(API + '/agenda/analyze', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        start_date: today,
        end_date: today,
        ...(events ? { events } : {}),   // 成功读到（含空数组）才显式传，避免后端旧副本污染
        sections: ['briefing'],
      }),
      signal: ctrl.signal,
    })
    let payload = null
    try { payload = await r.json() } catch (_) { /* 非 JSON 错误页 */ }
    if (!r.ok) {
      const msg = payload?.detail?.message || payload?.message || `HTTP ${r.status}`
      const err = new Error(msg)
      err.status = r.status
      throw err
    }
    return payload
  } finally {
    clearTimeout(timer)
  }
}

async function speakBriefingText(text){
  if (briefingWasCancelled()) throw cancelledBriefingError()
  const gen = ++briefingGen
  const manageWake = !briefingRunFromVoice   // 语音指令路径由 startVoiceFlow 统一暂停/恢复
  if (manageWake && wake) { try { wake.pause() } catch (_) {} }
  showBubble(text, 0)
  setState('speaking')
  try {
    await speakOut(text)
    // 中途被取消：不能让调度器把这次简报记为「今日已成功」。
    if (briefingWasCancelled() || gen !== briefingGen) throw cancelledBriefingError()
  } finally {
    if (gen === briefingGen) {
      hideBubble()
      setState('idle')
      if (manageWake && wake) { try { wake.resume() } catch (_) {} }
    }
  }
}

// 菜单/手动指令：与 answerQuestion 相同的锁与收尾。
// fromVoice=true 时外层 startVoiceFlow 已持有 voiceBusy，不能重复加锁。
async function answerDailyBriefing({ fromVoice = false } = {}){
  if (!fromVoice && voiceBusy) return
  // 自动/上一次简报仍在取数或播报：不要改写全局来源标记，直接提示稍后再试。
  if (briefingScheduler.getState().running) {
    if (!fromVoice) showBubble('今日简报正在播报中，请稍等', 2500)
    return
  }
  if (navigating || pageReader.isActive()) {
    if (!fromVoice) showBubble('请先结束当前页面朗读或导航，再听今日简报', 2600)
    return
  }
  briefingFromVoice = fromVoice
  hideMenu()
  avatar.classList.remove('hover')
  try {
    const result = await briefingScheduler.triggerManual()
    if (result?.status === 'busy' && !fromVoice) {
      showBubble('我现在有点忙，稍后再试', 2500)
    }
  } catch (e) {
    log('manual briefing error', e)
    showBubble('今日简报暂时不可用，请稍后再试', 3000)
    setState('error')
    setTimeout(() => { if (currentState === 'error') setState('idle') }, 1800)
  } finally {
    // 菜单/自动路径的 voiceBusy 与唤醒由调度器 onEnd 统一释放；
    // fromVoice 路径仍由 startVoiceFlow 的 finally 负责。
    briefingFromVoice = false
  }
}

// 右键菜单「读取屏幕信息」：截屏 → 视觉模型 → 朗读（不录音、不开聊天页）
async function answerReadScreen(){
  if(voiceBusy) return
  voiceBusy = true
  cancelRequested = false
  hideMenu()
  avatar.classList.remove('hover')
  try{
    await doReadScreenPet('读取屏幕信息')
  }catch(err){
    log('read-screen menu error', err)
    showBubble('读取屏幕时出了点小问题，稍后再试试', 2500)
    resetImgStyle()
    setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800)
  }finally{
    voiceBusy = false
    cleanupMedia()
    finishVoiceRound()   // 恢复唤醒监听
  }
}

// 右键菜单「朗读剪贴板网址」：盲人语音触发为主，按钮备用。有 URL → 走阅读器；无 URL → 即时提示。
async function answerReadClipboard(){
  if(voiceBusy) return
  voiceBusy = true
  cancelRequested = false
  hideMenu()
  avatar.classList.remove('hover')
  try{
    setState('thinking')
    showBubble('看一下剪贴板……', 0)
    const cbUrl = extractUrl(await readClipboardTextSafe())
    if(cbUrl){
      await runReply('读一下 ' + cbUrl)   // 复用对话流程：LLM 识别 → read_webpage → 阅读器朗读
    }else{
      const tip = '剪贴板里没有网址，请先在浏览器地址栏复制网址，然后再说读一下或点这个按钮。'
      showBubble('剪贴板里没有网址，请先在浏览器复制网址', 0)
      setState('speaking')
      await speakOut(tip, false)
      setState('confirm'); setTimeout(()=>{ setState('idle'); hideBubble() }, 800)
    }
  }catch(err){
    log('read-clipboard menu error', err)
    showBubble('读取剪贴板时出了点小问题，稍后再试试', 2500)
    resetImgStyle()
    setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800)
  }finally{
    voiceBusy = false
    cleanupMedia()
    finishVoiceRound()   // 恢复唤醒监听
  }
}

function recordUntilSilence(){
  return new Promise(async (resolve)=>{
    lastStopPhrase = null   // 重置：本轮是否被结束短语提前终止
    // 测试：有待注入 ASR → 免麦，直接给一个假 blob（不碰麦克风）
    if(_injectedAsr.length){ resolve(new Blob(['x'], { type: 'audio/webm' })); return }
    let stream
    let partialTimer = null, sp = null   // 结束短语检测：轮询定时器 + PCM 采集节点，onstop 统一清理
    try{
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true },
      })
    }catch(e){ log('getUserMedia fail', e); resolve(null); return }

    ensureAudioCtx()
    // 前置放大 + 软限幅：离麦远时抬升低电平便于 VAD 触发；
    // 关键是 tanh 软限幅防止大声说话时放大后硬削波（峰值顶到 1.0 → 波形失真 →
    // Vosk 把「小伴」听成「小范」、「北京」听成「武汉」）。后端 _normalize_pcm 只放大不削波的安静音频。
    // 实测部分麦克风电平极低（说话 rms 仅 0.015），2 倍增益不够 VAD 听见，故提到 4 倍；
    // 有 tanh 限幅兜底，大声不会削波失真。
    const src = audioCtx.createMediaStreamSource(stream)
    const gain = audioCtx.createGain()
    gain.gain.value = 4.0
    const limiter = audioCtx.createWaveShaper()
    limiter.curve = (() => {
      const n = 1024, curve = new Float32Array(n)
      for (let i = 0; i < n; i++) { const x = (i / (n - 1)) * 2 - 1; curve[i] = Math.tanh(x) }
      return curve
    })()
    const an = audioCtx.createAnalyser(); an.fftSize = 512
    const dest = audioCtx.createMediaStreamDestination()
    src.connect(gain); gain.connect(limiter); limiter.connect(an); limiter.connect(dest)
    const recStream = dest.stream

    audioChunks = []
    const mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : 'audio/webm'
    try{
      mediaRecorder = new MediaRecorder(recStream, mime ? { mimeType: mime } : undefined)
    }catch{
      mediaRecorder = new MediaRecorder(recStream)
    }
    mediaRecorder.ondataavailable = (e)=>{ if(e.data && e.data.size > 0) audioChunks.push(e.data) }
    mediaRecorder.onstop = ()=>{
      inRecording = false
      stopRecordingFn = null
      cancelAnimationFrame(rafId)
      if(partialTimer){ clearInterval(partialTimer); partialTimer = null }
      try{ if(sp){ sp.disconnect() } }catch(_){}
      const blob = new Blob(audioChunks, { type: 'audio/webm' })
      log(`[vad] 录音结束 时长=${Date.now()-t0}ms blob=${blob.size}B 取消=${cancelRequested}`)
      try{ stream.getTracks().forEach(t=>t.stop()) }catch(_){}
      try{ recStream.getTracks().forEach(t=>t.stop()) }catch(_){}
      const fakeInject = _injectNextBlob; _injectNextBlob = false
      resolve(cancelRequested ? null : (fakeInject ? new Blob(['x'], { type: 'audio/webm' }) : (blob.size > 500 ? blob : null)))   // 取消时丢弃；测试注入走假 blob
    }
    const buf = new Uint8Array(an.fftSize)
    let silenceStart = 0, started = false, voiced = false, voiceStart = 0
    // 自适应底噪（最小跟随器）+ 滞回阈值：实测部分麦克风说话 rms 仅 ~0.015、环境底噪 ~0.012，
    // 固定阈值要么听不见（0.04 太高）要么把环境噪声当说话（0.010 太低）。
    // 用最小跟随器稳定跟踪真实环境底噪（向下快捕获、向上极慢释放），再用「开口阈值」与「静音释放
    // 阈值」分离的滞回：开口阈值保证说话能被听见，静音释放在能量回到基线附近时尽早结束。
    // 注意：低信噪比麦克风（轻声说话与环境底噪能量重叠）无法靠能量可靠判停，此时 MAX_MS 兜底，
    // 宁可多录几秒也绝不截断——这是「话没说完就停」问题的安全解。
    let noiseFloor = 0          // 0 = 未初始化，首帧播种
    let energyAvg = 0           // 平滑能量，抗单帧抖动
    let speechFrames = 0        // 连续高于开口阈值的帧数，累计到门限才算真正开口（滤除噪声尖峰）
    const SPEECH_CONFIRM = 5    // 约 5 帧（~80ms）连续高能量确认开口
    const MAX_MS = 15000, SILENCE_MS = 2500, MIN_VOICE_MS = 1000   // 开口至少 1s 才允许静音停；静音 2.5s 判结束；最长 15s 兜底
    const t0 = Date.now()
    log(`[vad] 录音开始 t0=${t0} MAX=${MAX_MS} SILENCE=${SILENCE_MS}`)
    mediaRecorder.start()
    inRecording = true
    stopRecordingFn = () => { try{ if(mediaRecorder && mediaRecorder.state !== 'inactive') mediaRecorder.stop() }catch(_){} }
    if(cancelRequested){ try{ mediaRecorder.stop() }catch(_){} resolve(null); return }   // 启动前已被取消：必须 resolve，否则 Promise 永不结束 → voiceBusy 卡死 → 拖不动/唤不醒

    // ── 结束短语部分转写检测 ──
    // 每 0.8s 把最近 4s 音频重采样为 16kHz/16bit/单声道 WAV，发给后端 /voice/asr-partial
    // （本地 Vosk，离线低延迟）拿当前转写文本；命中结束短语 + VAD 已检测到停顿 → 立即停录。
    const PCM_SR = 16000
    const PARTIAL_WINDOW_MS = 4000
    const PARTIAL_POLL_MS = 800
    const RING_MAX = PCM_SR * 6            // 环形缓冲最近 6s 的 int16 样本
    const pcmRing = []
    const inRate = audioCtx.sampleRate || 48000
    sp = audioCtx.createScriptProcessor(4096, 1, 1)
    sp.onaudioprocess = (e) => {
      const input = e.inputBuffer.getChannelData(0)
      const ratio = inRate / PCM_SR
      const outLen = Math.floor(input.length / ratio)
      for(let i = 0; i < outLen; i++){
        const srcIdx = i * ratio
        const i0 = Math.floor(srcIdx), frac = srcIdx - i0
        const s0 = input[i0] || 0, s1 = (i0 + 1 < input.length) ? input[i0 + 1] : s0
        let v = s0 + (s1 - s0) * frac
        if(v > 1) v = 1; else if(v < -1) v = -1
        pcmRing.push(v < 0 ? (v * 32768) | 0 : (v * 32767) | 0)
      }
      if(pcmRing.length > RING_MAX) pcmRing.splice(0, pcmRing.length - RING_MAX)
    }
    // 接增益 0 的 sink 到 destination，ScriptProcessor 才会持续处理（不发声、不回声）
    const _silent = audioCtx.createGain(); _silent.gain.value = 0
    limiter.connect(sp); sp.connect(_silent); _silent.connect(audioCtx.destination)

    const _buildWav = (samples) => {
      const n = samples.length
      const buf = new ArrayBuffer(44 + n * 2)
      const dv = new DataView(buf)
      const ws = (o, s) => { for(let i = 0; i < s.length; i++) dv.setUint8(o + i, s.charCodeAt(i)) }
      ws(0, 'RIFF'); dv.setUint32(4, 36 + n * 2, true); ws(8, 'WAVE')
      ws(12, 'fmt '); dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, 1, true)
      dv.setUint32(24, PCM_SR, true); dv.setUint32(28, PCM_SR * 2, true); dv.setUint16(32, 2, true); dv.setUint16(34, 16, true)
      ws(36, 'data'); dv.setUint32(40, n * 2, true)
      let off = 44
      for(let i = 0; i < n; i++){ dv.setInt16(off, samples[i], true); off += 2 }
      return new Blob([buf], { type: 'audio/wav' })
    }
    let _partialInFlight = false
    const _pollPartial = async () => {
      if(_partialInFlight || cancelRequested) return
      if(!started || !voiced || (Date.now() - voiceStart) < 800) return   // 还没真正开口，不检测
      if(pcmRing.length < PCM_SR) return                                    // 至少 1s 数据
      _partialInFlight = true
      try{
        const win = pcmRing.slice(-PCM_SR * (PARTIAL_WINDOW_MS / 1000))
        const fd = new FormData(); fd.append('file', _buildWav(win), 'partial.wav')
        const r = await fetch(API + '/voice/asr-partial', { method: 'POST', body: fd })
        const j = await r.json().catch(() => ({}))
        const text = (((j && j.data) || {}).text || '').trim()
        if(cancelRequested) return
        const p = matchStopPhrase(text)
        if(p){
          // 防误触关键：仅当 VAD 同时检测到能量回落的停顿（silenceStart 已置位且 >400ms）才停。
          // 「我说完了演讲」时能量高 → silenceStart=0 → 不停；真正说完闭嘴才停。
          if(silenceStart && (Date.now() - silenceStart) > 400){
            log(`[vad] 命中结束短语『${p}』停录 partial=${JSON.stringify(text)}`)
            lastStopPhrase = p
            try{ mediaRecorder.stop() }catch(_){}
            return
          }
        }
      }catch(_){}
      finally{ _partialInFlight = false }
    }
    partialTimer = setInterval(_pollPartial, PARTIAL_POLL_MS)

    const vad = ()=>{
      if(cancelRequested){ try{ mediaRecorder.stop() }catch(_){ resolve(null) } return }
      // 测试：录音中途注入了 ASR → 立即结束本轮录音，交给注入结果
      if(_injectedAsr.length){ _injectNextBlob = true; try{ mediaRecorder.stop() }catch(_){} return }
      an.getByteTimeDomainData(buf)
      let sum = 0
      for(let i=0;i<buf.length;i++){ const v=(buf[i]-128)/128; sum += v*v }
      const rms = Math.sqrt(sum / buf.length)
      const now = Date.now()
      // 平滑能量：开口快速跟上、停顿较快回落，避免单帧尖峰/跌落误判
      energyAvg = energyAvg === 0 ? rms : energyAvg * 0.55 + rms * 0.45
      // 最小跟随器跟踪环境底噪：碰到更低能量立即捕获（fast attack），高于底噪时极慢上抬（slow release），
      // 使底噪稳定代表真实环境噪声。跳过近零异常帧（设备瞬断），并限幅防止被拉到 0。
      if(noiseFloor === 0){ noiseFloor = rms }
      else if(rms < 0.001){ /* 近零异常帧，不更新 */ }
      else if(rms < noiseFloor){ noiseFloor = rms }
      else { noiseFloor += (rms - noiseFloor) * 0.002 }
      noiseFloor = Math.min(Math.max(noiseFloor, 0.006), 0.06)
      // 滞回：开口阈值 = 底噪+0.004（保证环境噪声本身不会触发说话）；
      // 静音释放阈值 = 底噪+0.0015（停顿时能量回到基线附近才判静音，与开口阈值拉开差距防抖）。
      const speakThr = Math.max(noiseFloor + 0.004, 0.010)
      const silenceThr = noiseFloor + 0.0015
      const speaking = energyAvg > speakThr
      if(speaking){
        if(++speechFrames >= SPEECH_CONFIRM){
          voiced = true; silenceStart = 0
          if(!started){ started = true; voiceStart = now }
        }
      } else {
        speechFrames = 0
        // 已开口后，能量跌回静音释放阈值以下才开始计静音（真正停顿才停录，环境噪声不会误触发）
        if(started && !silenceStart && energyAvg < silenceThr) silenceStart = now
      }
      const over = (started && voiced && silenceStart && (now - silenceStart > SILENCE_MS) && (now - voiceStart > MIN_VOICE_MS)) || (now - t0 > MAX_MS)
      if(over){
        const reason = (now - t0 > MAX_MS) ? '超时MAX' : '静音SILENCE'
        log(`[vad] 停止原因=${reason} avg=${energyAvg.toFixed(4)} spkThr=${speakThr.toFixed(4)} silThr=${silenceThr.toFixed(4)} silenceDur=${silenceStart?now-silenceStart:0} voiceDur=${started?now-voiceStart:0} 总时长=${now-t0}`)
        try{ mediaRecorder.stop() }catch(_){} return
      }
      rafId = requestAnimationFrame(vad)
    }
    rafId = requestAnimationFrame(vad)
  })
}

function ensureAudioCtx(){
  if(!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)()
  if(audioCtx.state === 'suspended') audioCtx.resume()
}

async function doAsr(blob){
  // 测试：有待注入的 ASR → 免麦直接返回（不请求后端）
  if(_injectedAsr.length){ const o = _injectedAsr.shift(); _tlog('doAsr 免麦注入:', o); return o }
  const fd = new FormData()
  fd.append('file', blob, 'wake.webm')
  try{
    const r = await fetch(API + '/voice/asr', { method: 'POST', body: fd })
    const j = await r.json().catch(()=>({}))
    const d = (j && j.data) || {}
    const text = (d.text || '').trim()
    // 项3：带回真实置信度（后端 whisper exp(avg_logprob)）；拿不到时给默认值不阻塞
    const confidence = typeof d.confidence === 'number' ? d.confidence : (text ? 1 : 0)
    return { text, confidence }
  }catch(e){ log('asr err', e); return { text: '', confidence: 0 } }
}

// ── 统一会话：桌宠与智能助手共用主进程持有的 activeSessionId ──────────────
let activeSessionId = null
function genMsgId(){ return 'm_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2,8) }
// 把桌宠这端的消息广播给主窗口智能助手（实时同步进消息流；主端按 id 去重避免回显）
function broadcastChatMsg(msg, sid){
  sid = sid || activeSessionId
  if(!sid) return
  try { window.electron?.chatAppendMessage?.(sid, { ...msg, id: msg.id || genMsgId() }) } catch(_){}
}
async function ensureSessionId(){
  if(!activeSessionId){ try { activeSessionId = await window.electron?.chatGetActiveSession?.() } catch(_){} }
  return activeSessionId
}

async function doChat(text, sid){
  // 带上定位（高德 GCJ02），导航 / 附近搜索才准确；拿不到就不带（后端会降级）
  sid = sid || (await ensureSessionId()) || 'pet'   // 兜底：主进程异常时退化为独立 pet 会话
  const loc = await getLocation()
  const body = { message: text, session_id: sid }
  if(loc){ body.lat = loc.lat; body.lon = loc.lon }
  log('chat 请求 message:', JSON.stringify(text), 'loc=', loc ? (loc.lat+','+loc.lon) : 'none')
  const ctrl = new AbortController()
  const t = setTimeout(()=> ctrl.abort(), 90000)
  try{
    const r = await fetch(API + '/agent/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: ctrl.signal,
    })
    const j = await r.json().catch(()=>({}))
    const data = (j && j.data) || {}
    const reply = ((data.reply || data.text) || '').trim()
    // 语音建/改/删日程：回写 IndexedDB（主窗口通过 BroadcastChannel 收到后刷新日历）
    if (data.event_changes?.length) {
      try { await applyEventChanges(data.event_changes) } catch (e) { log('event_changes 回写失败', e) }
    }
    log('chat 回复:', JSON.stringify(reply), 'read_pages=', JSON.stringify(data.read_pages || []))
    return { reply, read_pages: data.read_pages || [], steps: data.steps || [], highlights: data.highlights || [] }
  }catch(e){ log('chat err', e); return '' }
  finally{ clearTimeout(t) }
}

async function doTts(text){
  try{
    const r = await fetch(API + '/voice/synthesize', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    })
    if(!r.ok) return null
    return await r.blob()
  }catch(e){ log('tts err', e); return null }
}

// NVDA 可用性缓存：null=未知 / true=可用 / false=不可用。
// 没装 NVDA 的用户每轮都探测会白白多等一次 HTTP（后端首次还要起 PowerShell 查进程），
// 故探测到不可用后短时缓存，期间直接走自有 TTS；缓存到期再允许重新探测，以便用户中途启动 NVDA 后能切回。
let _nvdaState = null, _nvdaProbeAt = 0
const NVDA_CACHE_MS = 60000
const TTS_PREFETCH_WINDOW = 3   // 流式播放时同时在后台合成的句子数

// 把整段文本切成适合逐句合成的片段：句末标点强断；逗号处累积够长就断；超长硬切。
// 中文回复常一整段只有末尾一个句号、中间全是逗号，若只按句号切就等于没切 →
// 首句必须短，才能合成快、开口早；后续句在播放期间后台排队，气泡与开口更同步。
function splitSentences(text){
  if(!text) return []
  const t = String(text).replace(/\s+/g, ' ').trim()
  if(!t) return []
  const END = new Set(['。','！','？','!','?','；',';','\n'])
  const SOFT = new Set(['，',',','、'])
  const MIN_SEG = 10   // 逗号处断句的最小长度，避免碎句
  const MAX_SEG = 40   // 强制断句上限，兜底保证单句合成不致太慢
  const out = []
  let buf = ''
  const flush = () => { const s = buf.trim(); if(s) out.push(s); buf = '' }
  for(const ch of t){
    buf += ch
    if(END.has(ch)){ flush(); continue }
    if(SOFT.has(ch) && buf.length >= MIN_SEG){ flush(); continue }
    if(buf.length >= MAX_SEG) flush()
  }
  flush()
  // 合并过短的尾部片段（<6 字）到前一句，避免单字/太短导致合成空音频或节奏碎
  for(let i = out.length - 1; i > 0; i--){
    if(out[i].length < 6){ out[i-1] += out[i]; out.splice(i, 1) }
  }
  return out.length ? out : [t]
}

// 某句合成失败时的兜底：浏览器自带语音，不阻塞整体播报（可能音色机械，但能出声）
function _fallbackSpeak(text){
  return new Promise(resolve=>{
    try{
      if(!text || typeof window === 'undefined' || !('speechSynthesis' in window)){ resolve(); return }
      const u = new SpeechSynthesisUtterance(text); u.lang = 'zh-CN'; u.rate = 1
      const done = ()=>resolve()
      u.onend = done; u.onerror = done
      window.speechSynthesis.speak(u)
      setTimeout(done, 15000)   // 兜底：onend 极端不触发时也放行，避免 voiceBusy 卡死
    }catch(_){ resolve() }
  })
}

// NVDA 探测（带可用性缓存）：可用则让 NVDA 朗读并返回 true；不可用返回 false
async function _tryNvda(text){
  const now = Date.now()
  if(_nvdaState === false && (now - _nvdaProbeAt) < NVDA_CACHE_MS) return false
  try{
    const r = await fetch(API + '/voice/nvda-speak', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    })
    const j = await r.json().catch(()=>({}))
    const d = (j && j.data) || {}
    if(d.spoken){ _nvdaState = true; _nvdaProbeAt = now; return true }
    _nvdaState = d.nvda_available ? null : false   // 报告可用但没读出来 → 不缓存，下次重试
    _nvdaProbeAt = now
    return false
  }catch(_){ _nvdaState = false; _nvdaProbeAt = now; return false }
}

// 分句流式播放：立即并发合成前 WINDOW 句，第一句合成好就开口，后续句在播放期间补预取，无缝衔接
async function _speakStreaming(text){
  const sentences = splitSentences(text)
  if(!sentences.length){ await sleep(1200); return }
  const prefetch = new Map()
  const ensure = (i) => { if(i < sentences.length && !prefetch.has(i)) prefetch.set(i, doTts(sentences[i])) }
  for(let i = 0; i < Math.min(TTS_PREFETCH_WINDOW, sentences.length); i++) ensure(i)
  for(let i = 0; i < sentences.length; i++){
    if(cancelRequested) return
    ensure(i + TTS_PREFETCH_WINDOW)
    const blob = await (prefetch.get(i) || doTts(sentences[i]))
    prefetch.delete(i)
    if(cancelRequested) return
    if(blob){ await playWithEnergy(blob) }
    else { await _fallbackSpeak(sentences[i]) }
    if(cancelRequested) return
  }
}

// 统一播报：项4 优先让 NVDA 朗读（沿用盲人熟悉的声音），否则走自有 TTS 分句流式播放。
// manageWake=true（非主流程，如问候/道别）时自行暂停/恢复唤醒；主流程内传 false。
async function speakOut(text, manageWake=false){
  if(!text) return
  text = decodePct(text)   // 统一兜底解码，覆盖桌宠朗读（NVDA + 自有 TTS）与气泡
  const nvdaSpoken = await _tryNvda(text)
  if(nvdaSpoken){
    // NVDA 异步朗读：按字数估时长，等它大致读完再继续流程，
    // 避免主流程立刻进入下一轮录音、盖住 NVDA 正在说的话
    const hold = Math.min(15000, Math.max(1500, text.length * 220 + 600))
    if(manageWake && wake) wake.pause()
    await sleep(hold)
    if(manageWake && wake){ try{ wake.resume() }catch(_){} }
    return
  }
  if(manageWake && wake) wake.pause()
  try{
    await _speakStreaming(text)
  }catch(e){ log('speakOut err', e) }
  finally {
    if(manageWake && wake){ try{ wake.resume() }catch(_){} }
  }
}

// 用真实音频能量驱动形象动作（比固定正弦自然得多）
async function playWithEnergy(blob){
  ensureAudioCtx()
  const url = URL.createObjectURL(blob)
  currentAudio = new Audio(url)
  currentAudio.volume = 1
  let src, an, ct = null
  try{
    src = audioCtx.createMediaElementSource(currentAudio)
    an = audioCtx.createAnalyser(); an.fftSize = 256
    src.connect(an); an.connect(audioCtx.destination)
    const data = new Uint8Array(an.fftSize)
    energyActive = true
    // 接管 transform：暂停 CSS 说话动画，由音量包络驱动
    if(curImg){ curImg.classList.remove('anim-talk'); curImg.style.animation = 'none' }
    let smooth = 0
    const loop = ()=>{
      an.getByteTimeDomainData(data)
      let sum = 0
      for(let i=0;i<data.length;i++){ const v=(data[i]-128)/128; sum += v*v }
      let rms = Math.sqrt(sum / data.length)
      rms = Math.min(1, rms * 2.4)
      smooth = smooth * 0.55 + rms * 0.45            // 低通，避免抖动
      const scale = 1 + smooth * 0.13
      const ty = -smooth * 5
      if(curImg) curImg.style.transform = `translateY(${ty}px) scale(${scale})`
      rafId = requestAnimationFrame(loop)
    }
    loop()
    await new Promise((resolve, reject)=>{
      currentAudio.onended = resolve
      currentAudio.onerror = reject
      currentAudio.play().catch(reject)
      // 取消时立即结束播报，不再等音频自然播完
      ct = setInterval(()=>{ if(cancelRequested){ try{ currentAudio.pause() }catch(_){} resolve() } }, 120)
    })
  }finally{
    if(ct) clearInterval(ct)
    energyActive = false
    cancelAnimationFrame(rafId)
    resetImgStyle()
    URL.revokeObjectURL(url)
    currentAudio = null
  }
}

function cleanupMedia(){
  cancelAnimationFrame(rafId)
  try{ if(mediaRecorder && mediaRecorder.state !== 'inactive') mediaRecorder.stop() }catch(_){}
  if(currentAudio){ try{ currentAudio.pause() }catch(_){} currentAudio = null }
  try{ if(typeof window !== 'undefined' && window.speechSynthesis) window.speechSynthesis.cancel() }catch(_){}
  energyActive = false
}

function sleep(ms){ return new Promise(r=>setTimeout(r, ms)) }

// ── 项3/项2 测试入口 ───────────────────────────────────────────────
// 正常使用完全不触发；仅在桌宠窗口 DevTools Console 调用 window.__petTest.xxx，
// 或启动时设环境变量 VOICE_CALENDAR_SELFTEST=1 自动跑。
// 桌宠 console 会被主进程转发到 crash.log，所以结果不开 DevTools 也能看。
function setupTestHarness(){
  // 观测唤醒暂停/恢复（项2 断言用）：包装一层打日志，不改变行为
  if(wake){
    const _p = wake.pause.bind(wake), _r = wake.resume.bind(wake)
    wake.pause = function(){ _tlog('wake.pause() 调用'); return _p() }
    wake.resume = function(){ _tlog('wake.resume() 调用'); return _r() }
  }
  const waitFor = (pred, timeout = 20000, interval = 120) => new Promise((res) => {
    const t0 = Date.now()
    const tick = () => { try { if (pred()) return res(true) } catch (_) {} if (Date.now() - t0 > timeout) return res(false); setTimeout(tick, interval) }
    tick()
  })
  const evText = () => _testEvents.map(e => e.m).join(' || ')

  window.__petTest = {
    events: () => _testEvents.slice(),
    clear: () => { _testEvents.length = 0 },

    /** 项3：免麦注入一条低置信度(0.2) ASR，真实触发反问流程；随后用 answerConfirm 回应 */
    lowConf(text){
      _testEvents.length = 0
      if (voiceBusy) { _tlog('项3 lowConf SKIP：voiceBusy=true，请先回到空闲态'); return false }
      _injectedAsr = [{ text: String(text || '测试'), confidence: 0.2 }]
      _tlog('项3 注入低置信度 ASR 并启动语音流程 text=', text)
      startVoiceFlow()
      return true
    },
    /** 项3：在反问后的确认环节提交应答（'是'继续 / '不是'取消） */
    answerConfirm(ans){ _injectedAsr.push({ text: String(ans || ''), confidence: 0.95 }); _tlog('项3 提交确认应答:', ans) },

    /** 项2：走 IPC 全链路（preload→main→pet）暂停/恢复唤醒，断言状态变化 */
    async ipcWake(){
      if (!window.electron?.petWakePause) { _tlog('项2 FAIL：window.electron.petWakePause 缺失'); return false }
      try { if (wake) wake.resume() } catch (_) {}
      await waitFor(() => wake && wake.state && wake.state.value === 'listening', 1500)
      _tlog('项2 调用 petWakePause（IPC 全链路）')
      window.electron.petWakePause()
      const paused = await waitFor(() => wake && wake.state && wake.state.value === 'idle', 2500)
      _tlog('项2 暂停后 wake.state=', wake && wake.state && wake.state.value, 'paused=', paused)
      window.electron.petWakeResume()
      const resumed = await waitFor(() => wake && wake.state && wake.state.value === 'listening', 2500)
      _tlog('项2 恢复后 wake.state=', wake && wake.state && wake.state.value, 'resumed=', resumed)
      return !!(paused && resumed)
    },

    /** 项2：播报期间唤醒应被压住（speakOut manageWake 路径：pause→播→resume） */
    async wakeSpeak(text){
      if (voiceBusy) { _tlog('项2 wakeSpeak SKIP：voiceBusy=true'); return false }
      const t0 = _testEvents.length
      _tlog('项2 speakOut(manageWake=true) 开始')
      try { await speakOut(String(text || '声行自检播报，期间唤醒应被压住'), true) }
      catch (e) { _tlog('项2 speakOut 异常:', e && e.message) }
      const seg = _testEvents.slice(t0).map(e => e.m).join(' || ')
      const hasPause = /wake\.pause\(\) 调用/.test(seg)
      const hasResume = /wake\.resume\(\) 调用/.test(seg)
      _tlog('项2 speakOut 结束 hasPause=', hasPause, 'hasResume=', hasResume)
      return !!(hasPause && hasResume)
    },

    /** 一键自检：项2(ipcWake+wakeSpeak) + 项3(低置信度反问→确认是→得到回复)，打印 PASS/FAIL */
    async selfTest(){
      _tlog('========== 项3/项2 自检开始 ==========')
      const R = {}
      try { if (wake) wake.resume() } catch (_) {}
      await waitFor(() => wake && wake.state && wake.state.value === 'listening', 1500)
      R.项2_ipcWake = await window.__petTest.ipcWake()
      await new Promise(r => setTimeout(r, 300))
      R.项2_wakeSpeak = await window.__petTest.wakeSpeak('声行自检，播报期间唤醒应被压住，播完自动恢复')
      await new Promise(r => setTimeout(r, 600))
      const started = window.__petTest.lowConf('明天的日程')
      if (started) {
        R.项3_reAsk = await waitFor(() => /项3 触发低置信度反问/.test(evText()), 15000)
        if (R.项3_reAsk) {
          window.__petTest.answerConfirm('是')
          R.项3_confirm = await waitFor(() => /项3 确认录音结果 text= 是/.test(evText()), 15000)
          R.项3_gotReply = await waitFor(() => /runReply 完成/.test(evText()), 20000)
        } else { R.项3_confirm = false; R.项3_gotReply = false }
      } else { R.项3_reAsk = 'SKIP(voiceBusy)'; R.项3_confirm = false; R.项3_gotReply = false }
      const allPass = Object.values(R).every(v => v === true)
      _tlog('自检明细:', JSON.stringify(R))
      _tlog('========== 自检结果: ' + (allPass ? 'PASS' : 'FAIL') + ' ==========')
      return allPass
    },
  }

  // 启动自检触发（两个来源，去重只跑一趟，避免并发 voiceBusy 撞车）：
  //  a) 主进程读 env（非沙箱，可靠）→ 经 IPC pet:run-selftest 下发（打包环境用这个）
  //  b) 渲染进程直接读到 env（非沙箱场景）也兼容
  let _selftestScheduled = false
  const scheduleSelfTest = (delay, why) => {
    if (_selftestScheduled) { _tlog('自检已排期，跳过重复触发'); return }
    _selftestScheduled = true
    _tlog(why)
    setTimeout(() => { try { window.__petTest.selfTest() } catch (e) { _tlog('自检异常:', e && e.message) } }, delay)
  }
  try {
    if (window.electron?.onPetRunSelfTest) {
      window.electron.onPetRunSelfTest(() => scheduleSelfTest(2000, '收到主进程 run-selftest，2 秒后跑项3/项2 自检（请保持桌宠空闲、勿操作）'))
    }
    const enabled = window.electron?.petSelfTestEnabled ? window.electron.petSelfTestEnabled() : false
    if (enabled) scheduleSelfTest(6000, '检测到 VOICE_CALENDAR_SELFTEST=1，6 秒后自动跑项3/项2 自检（请保持桌宠空闲、勿操作）')
  } catch (_) {}
}

if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init)
else init()
