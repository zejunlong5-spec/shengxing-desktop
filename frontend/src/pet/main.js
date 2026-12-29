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
import { createPinia, setActivePinia } from 'pinia'
import { useSettingsStore, speechVolumeScale } from '../stores/settings'
import { parseModeCommand, MODE_VOICE_REPLY } from '../utils/modeVoiceCommand'
import { getUserMediaWithPreferredMic } from '../utils/micDevice'
import { useWakeWord } from '../composables/useWakeWord'
import { usePageReader } from '../composables/usePageReader'
import { wgs84ToGcj02 } from '../utils/geo'
import {
  stripUrls, decodePct, stripMarkers, markersToSpeech, humanReadableText,
  extractUrl, wantsToRead, splitSentences,
} from '../utils/text'
import { applyEventChanges } from '../utils/eventChanges'
import {
  stripTrailingStopPhrase, updateStopConfirmation,
  isWakeWordOnly, isRepeatedShortUtterance, isInvalidVoiceCommandText, isExitControlText,
  isAffirmativeConfirmation, isNegativeConfirmation,
} from './stopPhrases'
import { createEnergyVad } from './energyVad'
import { createPartialActivityGuard } from './partialActivity'
import { createPetHoverReporter } from './pointerState'
import { createBriefingScheduler, todayKey, isBriefingCommand } from './briefingScheduler'
import { createNewsScheduler } from './newsScheduler'
import { consumeAgentChatStream } from './chatStream'
import {
  parseScreenCommand, parseOpAnswer, parseScopeAnswer, nextScreenVoiceStep,
} from '../utils/screenCommands'
import { runComputerAction } from '../utils/computerAction'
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
const API = String(import.meta.env.VITE_API_BASE || '').replace(/\/+$/, '')
  || ((typeof location !== 'undefined' && location.protocol === 'file:')
    ? 'http://127.0.0.1:8000/api' : '/api')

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
let bubbleTimer = null, blinkTimer = null, bubbleWatchdogTimer = null
let bubbleSeq = 0          // 每次显示气泡递增，供延迟隐藏判断是否已被新内容替换
let activeBubbleToken = null  // 主窗口朗读代次；只有同一次朗读结束才能收起它
let bubbleHovering = false
const BUBBLE_IDLE_TTL_MS = 20000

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
let rafId = null, currentAudio = null, currentSpeechGain = null
let resolveCurrentAudioEnd = null // cleanupMedia/取消时立即结束 playWithEnergy 的等待
let briefingGen = 0   // 简报播报代次：取消后旧 Promise 的 finally 不得清掉新一轮语音状态
let speechGen = 0     // 所有桌宠播报的统一代次：主窗口抢占后旧分句/预取/NVDA等待全部失效
let speechRequestSeq = 0
let currentSpeechRequest = 0
const petSpeechRequests = new Set()
let speechAbort = null

function currentSpeechVolume(){
  return speechVolumeScale(settings.speechVolume)
}
function applyCurrentSpeechVolume(){
  const value = currentSpeechVolume()
  // 接入 WebAudio 后只由 GainNode 衰减，避免 audio.volume 与增益重复相乘。
  try { if(currentAudio) currentAudio.volume = currentSpeechGain ? 1 : value } catch(_) {}
  try { if(currentSpeechGain?.gain) currentSpeechGain.gain.value = value } catch(_) {}
}
if (typeof window !== 'undefined') {
  window.addEventListener('sx-speech-volume', applyCurrentSpeechVolume)
}

// 网页阅读器：与 AgentChat 同能力，桌宠语音触发也能读网页；播报走桌宠 TTS，气泡显示文本
const pageReader = usePageReader({
  speak: async (text, _voice, onEnd) => {
    try {
      const before = speechGen
      await speakOut(text)
      // speakOut 正常完成只递增一次；额外的代次推进来自抢占/新播报。
      onEnd?.({ interrupted: speechGen > before + 1 })
    } catch (_) {
      onEnd?.({ interrupted: true, reason: 'error' })
    }
  },
  stop: () => {
    cancelRequested = true
    try { window.dispatchEvent(new Event('sx-news-cancel')) } catch (_) {}
    cleanupMedia()
  },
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
      // 另一个主动任务持锁时仍必须让路。
      if (proactiveSpeechOwner && proactiveSpeechOwner !== 'briefing') return true
      return Boolean(inRecording || navigating || pageReader.isActive())
    }
    return Boolean(voiceBusy || inRecording || navigating || pageReader.isActive()
      || (newsScheduler?.isRunning?.() && proactiveSpeechOwner === 'news'))
  },
  onReady: async () => {
    briefingActive = true
    briefingRunEpoch = briefingEpoch
    briefingRunFromVoice = briefingFromVoice
    if (briefingRunFromVoice) {
      proactiveSpeechOwner = 'briefing'
      return   // 语音指令路径由 startVoiceFlow 持锁
    }
    if (voiceBusy || (proactiveSpeechOwner && proactiveSpeechOwner !== 'briefing')) {
      const err = new Error('voice became busy before briefing lock')
      err.code = 'BRIEFING_CANCELLED'
      throw err
    }
    proactiveSpeechOwner = 'briefing'
    briefingOwnsVoice = true
    voiceBusy = true
    cancelRequested = false
    clearContinueTimer()
    if (wake) { try { wake.pause() } catch (_) {} }
  },
  onEnd: async () => {
    briefingActive = false
    // 取消时 cancelVoiceFlow 会把所有权置 false；此后旧请求的 onEnd 不得
    // 再 cleanupMedia/清 voiceBusy，否则会杀掉用户新发起的一轮语音。
    if (proactiveSpeechOwner === 'briefing') proactiveSpeechOwner = null
    if (briefingRunFromVoice || !briefingOwnsVoice) return
    briefingOwnsVoice = false
    voiceBusy = false
    if (!navigating && !pageReader.isActive()) cleanupMedia()
    finishVoiceRound({ cancelled: cancelRequested })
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
let proactiveSpeechOwner = null // 'briefing' | 'news'：两个主动调度器互斥，避免同时开口
let newsScheduler = null        // 定义在简报锁之后，供统一忙碌判断读取
let lastAutoNewsErrorAt = 0
let newsRunEpoch = 0
let newsRunCancelled = false
let newsOwnsVoice = false
let externalMainBusy = false   // 主窗口录音/聊天/朗读通过既有 wake-pause 通道让桌宠避让
let suppressContinueOnce = false // 被主窗口抢占的这一轮不得把“中断”当成正常播完而自动续听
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

function releasePetSpeechClaim(requestId = currentSpeechRequest){
  if(!requestId) return
  try { window.electron?.speechRelease?.(requestId) } catch (_) {}
  if(currentSpeechRequest === requestId) currentSpeechRequest = 0
}

// 只停止声音及其后续分句，不调用 cancelVoiceFlow：页面阅读/导航/日程任务仍可保留，
// 等当前网络请求返回或用户下一条指令继续。旧 speakOut 的 finally 不得释放新请求。
function stopPetSpeechMedia(){
  cancelAnimationFrame(rafId)
  try { resolveCurrentAudioEnd?.({ interrupted: true }) } catch(_) {}
  resolveCurrentAudioEnd = null
  if(currentAudio){
    const audio = currentAudio
    currentAudio = null
    try { audio.pause() } catch(_) {}
  }
  currentSpeechGain = null
  try { window.speechSynthesis?.cancel() } catch(_) {}
  energyActive = false
}

function preemptPetSpeech(reason = 'external', requestId = null){
  // 主进程转发可能晚于新一次本地播报；只处理最新请求，旧请求已由新播报入口停声。
  if(requestId != null && requestId !== speechRequestSeq) return
  const hadSpeech = petSpeechRequests.size > 0 || speechAbort || currentAudio
  speechGen++
  speechRequestSeq++   // 同时作废正在等待 IPC 认领、尚未开始播放的请求
  if(speechAbort && !speechAbort.signal.aborted){
    try { speechAbort.abort(new Error(reason)) } catch (_) {}
  }
  speechAbort = null
  clearContinueTimer()
  if(voiceBusy) suppressContinueOnce = true
  if(proactiveSpeechOwner === 'news' && newsOwnsVoice){
    newsRunCancelled = true
    newsRunEpoch++
  }
  if(proactiveSpeechOwner === 'briefing' || briefingActive) briefingGen++
  try { window.dispatchEvent(new Event('sx-news-cancel')) } catch (_) {}
  for(const pendingId of petSpeechRequests) releasePetSpeechClaim(pendingId)
  petSpeechRequests.clear()
  currentSpeechRequest = 0
  try { stopPetSpeechMedia() } catch (_) {}
  if(hadSpeech) log('[speech] 桌宠播报被抢占:', reason, 'gen=', speechGen)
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
function onWake(noiseBaseline = 0){
  if(voiceBusy) return
  const scaled = Number.isFinite(noiseBaseline) ? noiseBaseline * 2 : 0
  log(`onWake 触发，启动桌面语音流程 preRollFloor=${scaled.toFixed(4)}`)
  startVoiceFlow({ initialNoiseFloor: scaled })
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
      await speakOut(tip, true)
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
  // 开场：先挥手 + 等后端 ready 再气泡+语音同步
  setState('welcome')
  // 等后端 ready（最多等 12s），气泡和语音同步出现
  ;(async () => {
    for(let i = 0; i < 10; i++){
      try{
        const h = await fetch(API + '/health', { signal: AbortSignal.timeout(1500) })
        if(h.ok){
          // 后端 ready → 气泡 + 语音 同步触发（跳过 NVDA 探测省 774ms）
          const text = '你好，我是小伴，有什么可以帮你的？'
          const seq = showBubble(text, 0)
          await speakOut(text, true, true)
          if(currentState === 'welcome') setState('idle')
          scheduleBubbleHide(seq, 400, 'idle')
          return
        }
      }catch(_){}
      await new Promise(r => setTimeout(r, 1200))
    }
    // 后端一直没 ready → 保底 showBubble 但不播语音
    showBubble('你好，我是小伴', 2500)
    if(currentState === 'welcome') setTimeout(() => setState('idle'), 2500)
  })()
  scheduleBlink()
  bindMouse()
  buildMenu()

  // 唤醒监听放桌宠：桌宠常驻桌面，主窗口关闭/隐藏/切页都不影响喊「小伴」
  wake = useWakeWord()
  wake.start('小伴', onWake, () => {
    log('[voice] 播报中收到停止词，取消本轮并退出持续对话')
    clearContinueTimer()
    pageActive = false
    navigating = false
    cancelVoiceFlow()
  })
  watch(wake.state, (s) => window.electron?.petWakeState?.(s))   // 状态同步给主窗口显示
  window.electron?.onPetWakePause?.(() => {
    externalMainBusy = true
    // 主窗口主动朗读/录音优先；取消新闻但不标记成功，下个补播窗口可重试。
    if (proactiveSpeechOwner === 'news' && newsOwnsVoice) {
      newsRunCancelled = true
      newsRunEpoch++
      try { window.dispatchEvent(new Event('sx-news-cancel')) } catch (_) {}
    }
    // wake-pause 也可能仅由录音触发。若主窗口确实开始 TTS，speech:preempt-pet
    // 会额外停掉普通回答/简报；这里的 cleanup 只由抢占事件执行，避免录音时误停。
    wake.pause()
  })
  window.electron?.onPetSpeechPreempt?.((requestId) => {
    preemptPetSpeech('main', requestId)
  })
  window.electron?.onPetWakeResume?.(() => {
    externalMainBusy = false
    // 主窗口 TTS/状态回到 idle 时会发恢复；若桌宠自己正在录音、识别或播报，
    // 不能把麦克风重新打开，否则两条采集链会互相抢麦并污染识别。
    if (voiceBusy || inRecording || petSpeechRequests.size > 0) {
      log('[wake] 跳过外部 resume：桌宠语音轮次仍忙')
      return
    }
    wake.resume()
  })

  // 主窗口语音状态 → 切形象
  window.electron?.onSetState?.((s)=>{ setState(s) })
  // 主窗口聊天朗读 → 同步气泡到桌宠头顶；等这次朗读真正结束再由 hide 事件收起
  window.electron?.onPetBubble?.((t, token)=>{ showBubble(t, 0, null, token) })
  window.electron?.onPetHideBubble?.((token)=>{
    if(activeBubbleToken != null && token === activeBubbleToken){
      scheduleBubbleHide(bubbleSeq, 800)   // 播完后再停留片刻；期间有新气泡会自动取消该定时
    }
  })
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
  try {
    newsScheduler = createNewsRuntimeScheduler()
    newsScheduler.start()
  } catch (e) { log('news scheduler start failed', e) }
}

// ── 状态切换 ────────────────────────────────────────────
function setState(name){
  if(!curImg || !VALID.has(name)) return
  if(curImg.dataset.state === name) return
  currentState = name
  curImg.src = IMGS[name]
  curImg.dataset.state = name
  // 通知主进程当前 state，动态 clamp 用精确 padding 补偿
  window.electronAPI?.sendPetState?.(name) || window.ipcRenderer?.send?.('pet:set-state', name)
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
function showBubble(text, ms, sources = null, token = null){
  if(!bubbleEl || text == null || text === '') return null
  text = humanReadableText(text)   // 先剥离 URL 再解码，避免链接括号片段残留
  const seq = ++bubbleSeq
  activeBubbleToken = token ?? null
  // 新回复不得继承上一条长文的滚动位置或悬停展开状态。
  bubbleEl.classList.remove('expand')
  bubbleEl.scrollTop = 0
  bubbleEl.replaceChildren()
  const textNode = document.createElement('div')
  textNode.className = 'bubble-text'
  textNode.textContent = String(text)
  // 关闭按钮在 replaceChildren 后重建，避免被正文清掉。
  const closeButton = document.createElement('button')
  closeButton.id = 'bubble-close'
  closeButton.type = 'button'
  closeButton.title = '关闭气泡'
  closeButton.setAttribute('aria-label', '关闭气泡')
  closeButton.textContent = '×'
  closeButton.addEventListener('click', (event) => {
    event.preventDefault()
    event.stopPropagation()
    hideBubble(seq)
  })
  bubbleEl.appendChild(textNode)
  bubbleEl.appendChild(closeButton)
  if (Array.isArray(sources) && sources.length) {
    const links = document.createElement('div')
    links.className = 'news-bubble-sources'
    sources.slice(0, 3).forEach((item, index) => {
      const button = document.createElement('button')
      button.type = 'button'
      button.textContent = `来源${index + 1}：${item.source_name || item.media || '打开'}`
      button.title = item.source_title || item.title || item.url
      button.addEventListener('click', (event) => {
        event.preventDefault()
        event.stopPropagation()
        if (/^https?:\/\//i.test(item.url)) window.electron?.openExternalUrl?.(item.url)
      })
      links.appendChild(button)
    })
    bubbleEl.appendChild(links)
  }
  bubbleEl.classList.add('show')
  bubbleEl.scrollTop = 0
  window.electron?.petBubbleShow?.(true)   // 通知主进程：气泡显示，调整 clamp 留空间防溢出
  clearTimeout(bubbleTimer)
  clearTimeout(bubbleWatchdogTimer)
  if(ms && ms > 0) bubbleTimer = setTimeout(()=>{ if(seq === bubbleSeq) hideBubble() }, ms)
  // 最终兜底：即使朗读/IPC 的结束事件丢失，也不能让气泡永久挡住桌面。
  // 悬停阅读或仍有任务时顺延；真正繁忙的新状态会不断续期，不打断当前回复。
  const watchdog = () => {
    if(seq !== bubbleSeq) return
    if(bubbleHovering || voiceBusy || externalMainBusy || pageReader.isActive()){
      bubbleWatchdogTimer = setTimeout(watchdog, 3000)
      return
    }
    hideBubble(seq)
  }
  bubbleWatchdogTimer = setTimeout(watchdog, BUBBLE_IDLE_TTL_MS)
  return seq
}
// 流式回复：只就地替换气泡正文（不新开气泡、不重播出现动画、不重置关闭计时/看门狗/seq）。
// 用于大模型边生成边显示：首字到达即把「想一下…」换成正在生成的正文，缩短干等感。
function updateBubbleText(seq, text){
  if(!bubbleEl || seq == null || seq !== bubbleSeq || text == null) return false
  const node = bubbleEl.querySelector('.bubble-text')
  if(!node) return false
  const value = String(text)
  if(node.textContent === value) return true
  node.textContent = value
  return true
}
// seq 非空时只隐藏仍属于该次显示的气泡，避免上一轮播报收尾时关掉新内容。
function hideBubble(seq = null){
  if(seq != null && seq !== bubbleSeq) return
  clearTimeout(bubbleTimer)
  clearTimeout(bubbleWatchdogTimer)
  activeBubbleToken = null
  bubbleHovering = false
  if(bubbleEl){ bubbleEl.classList.remove('show','expand'); bubbleEl.scrollTop = 0; window.electron?.petBubbleHover?.(false) }
  window.electron?.petBubbleShow?.(false)   // 气泡隐藏，clamp 恢复允许 avatar 到屏顶
}
// 播报结束后短暂保留气泡；若期间已有新回复/新朗读，则旧定时器不得干预。
function scheduleBubbleHide(seq, delay = 800, finalState = null){
  clearTimeout(bubbleTimer)
  bubbleTimer = setTimeout(()=>{
    if(seq !== bubbleSeq) return
    if(finalState) setState(finalState)
    hideBubble(seq)
  }, delay)
}
function resetImgStyle(){ if(curImg){ curImg.style.transform=''; curImg.style.animation='' } }

// ── 右键菜单 ───────────────────────────────────────────
const MENU_ITEMS = [
  { label:'打开微信',        action:'open-wechat', state:'gesture' },
  { label:'打开QQ',          action:'open-qq', state:'gesture' },
  { label:'打开浏览器',      action:'open-browser', state:'gesture' },
  { label:'打开记事本',      action:'open-notepad', state:'gesture' },
  { label:'打开计算器',      action:'open-calculator', state:'gesture' },
  { label:'打开文件管理器',  action:'open-explorer', state:'gesture' },
  { sep:true },
  { label:'🔊 调大音量',     action:'vol-up', state:'gesture' },
  { label:'🔉 调小音量',     action:'vol-down', state:'gesture' },
  { label:'🔇 静音/取消静音',action:'vol-mute', state:'gesture' },
  { sep:true },
  { label:'▶️ 播放/暂停',    action:'media-play', state:'gesture' },
  { label:'⏭️ 下一首',       action:'media-next', state:'gesture' },
  { label:'⏮️ 上一首',       action:'media-prev', state:'gesture' },
  { sep:true },
  { label:'截屏（全屏或窗口）', action:'screenshot', state:'thinking' },
  { label:'录屏（全屏或窗口）', action:'start-screen-record', state:'recording' },
  { label:'停止录屏',        action:'stop-screen-record', state:'idle' },
  { sep:true },
  { label:'今天有什么安排',  action:'today',   state:'reminder' },
  { label:'听今日简报',      action:'daily-briefing', state:'speaking' },
  { label:'听今日时事热点',  action:'news-hotspots', state:'speaking' },
  { label:'今天天气怎么样',  action:'weather', state:'thinking' },
  { label:'附近有什么好吃的', action:'food',    state:'located' },
  { label:'帮我订火车票/机票', action:'ticket', state:'navigate' },
  { label:'给我讲个笑话',    action:'joke',    state:'welcome' },
  { label:'读屏（念屏幕上的文字）', action:'read-screen', state:'thinking' },
  { label:'识屏（看看屏幕上是什么）', action:'recognize-screen', state:'thinking' },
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
// 【关键设计】avatar 的 hit rect 用 shrink 收缩 20px：让鼠标只有真的贴到头像主体才会触发不穿透，
// 窗口透明区域（哪怕就在头像旁边 10px）都穿透到桌面，绝不挡其他软件。
function reportHitRects(){
  const rects = []
  const push = (el, shrinkX = 0, shrinkY = 0) => {
    if(!el) return
    const r = el.getBoundingClientRect()
    if(r.width > 0 && r.height > 0){
      // shrink：从四边各收一点（avatar 要收，bubble/menu 不收）
      const sx = Math.min(shrinkX, r.width / 3)
      const sy = Math.min(shrinkY, r.height / 3)
      rects.push({ x: r.x + sx, y: r.y + sy, width: r.width - 2*sx, height: r.height - 2*sy })
    }
  }
  push(avatar, 10, 10)       // avatar hit 收缩 10px → 150×150 实际命中 130×130，头像边缘也能按住拖动
  push(bubbleEl)              // bubble 不收缩（气泡点击区本来就小）
  if(menuEl && menuEl.classList.contains('show')) push(menuEl)
  window.electron?.petRects?.(rects)
}
function showMenu(){
  menuEl.scrollTop = 0   // 新增的微信/QQ固定在顶部；重新打开时不沿用上次滚动位置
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
const MENU_APP_ACTIONS = Object.freeze({
  'open-wechat':    { appId: 'wechat',    label: '微信' },
  'open-qq':        { appId: 'qq',        label: 'QQ' },
  'open-browser':   { appId: 'browser',    label: '浏览器' },
  'open-notepad':   { appId: 'notepad',    label: '记事本' },
  'open-calculator':{ appId: 'calculator', label: '计算器' },
  'open-explorer':  { appId: 'explorer',  label: '文件管理器' },
})
async function openAppFromMenu(action){
  const target = MENU_APP_ACTIONS[action]
  if(!target) return
  const seq = showBubble(`正在打开${target.label}…`, 0)
  const result = await runComputerAction(
    { action: 'open_app', appId: target.appId },
    window.electron,
  )
  const reply = result.ok
    ? (result.reply || `已打开${target.label}。`)
    : (result.reply || `没有打开${target.label}。`)
  // ═══ 关键：加 speakOut！之前只 showBubble 不播语音！═══
  setState('speaking')
  await speakOut(reply, false)
  if(seq == null || seq !== bubbleSeq || !bubbleEl?.classList.contains('show')) return
  const replySeq = showBubble(reply, 0)
  if(replySeq == null) return
  setState(result.ok ? 'confirm' : 'puzzled')
  scheduleBubbleHide(replySeq, result.ok ? 2600 : 4200, 'idle')
}
function onMenuAction(action, state){
  hideMenu()
  if(state) setState(state)
  if(action === 'open-main'){ window.electron?.petOpenMain?.(); return }
  if(action === 'hide-pet'){
    speakOut('好的，我先躲起来了。', false).catch(()=>{})
    setTimeout(()=>{ window.electron?.petHide?.() }, 800)
    return
  }
  if(action === 'quit'){ setTimeout(()=>{ window.electron?.petQuit?.() }, 350); return }
  if(voiceBusy){
    showBubble('上一条还在处理，点一下小伴可以停止。', 2200)
    return
  }
  if(MENU_APP_ACTIONS[action]){ openAppFromMenu(action); return }

  // ── 音量 / 媒体控制（走 computerAction，完成后 speakOut 播报）──
  const VOLUME_MAP = {
    'vol-up':   { electron: 'volume_up',   label: '已调高音量' },
    'vol-down': { electron: 'volume_down', label: '已调低音量' },
    'vol-mute': { electron: 'volume_mute', label: '已切换静音' },
  }
  const MEDIA_MAP = {
    'media-play': { electron: 'media_play_pause', label: '已切换播放或暂停' },
    'media-next': { electron: 'media_next',       label: '已切换到下一首' },
    'media-prev': { electron: 'media_previous',   label: '已切换到上一首' },
  }

  const volCmd = VOLUME_MAP[action]
  if(volCmd){
    setState('thinking')
    showBubble(volCmd.label + '…', 1500)
    window.electron?.computerAction?.({ action: volCmd.electron })
      .then(async r => {
        const reply = r?.ok ? (r?.message || volCmd.label) : (r?.error || volCmd.label + '失败')
        showBubble(reply, 2000)
        setState('speaking')
        await speakOut(reply, false)
        scheduleBubbleHide(null, 2000, 'idle')
      })
      .catch(async e => {
        const reply = volCmd.label + '失败：' + (e?.message || e)
        showBubble(reply, 2200)
        setState('speaking')
        await speakOut(reply, false)
        scheduleBubbleHide(null, 2200, 'idle')
      })
    return
  }

  const mediaCmd = MEDIA_MAP[action]
  if(mediaCmd){
    setState('thinking')
    showBubble(mediaCmd.label + '…', 1500)
    window.electron?.computerAction?.({ action: mediaCmd.electron })
      .then(async r => {
        const reply = r?.ok ? (r?.message || mediaCmd.label) : (r?.error || mediaCmd.label + '失败')
        showBubble(reply, 2000)
        setState('speaking')
        await speakOut(reply, false)
        scheduleBubbleHide(null, 2000, 'idle')
      })
      .catch(async e => {
        const reply = mediaCmd.label + '失败：' + (e?.message || e)
        showBubble(reply, 2200)
        setState('speaking')
        await speakOut(reply, false)
        scheduleBubbleHide(null, 2200, 'idle')
      })
    return
  }

  // 截屏 / 录屏：不论从菜单还是语音来，先弹选屏器选“全屏 / 某个屏幕 / 某个窗口”再执行
  if(action === 'screenshot' || action === 'start-screen-record'){
    screenMenuFlow(action === 'screenshot' ? 'screenshot' : 'record_start')
    return
  }
  if(action === 'stop-screen-record'){
    setState('thinking')
    showBubble('正在停止录屏...', 1500)
    window.electron?.computerAction?.({ action: 'stop_screen_record' })
      .then(async r => {
        const ok = !!r?.ok
        const reply = ok ? '录屏已保存到视频文件夹。' : (r?.error || '停止录屏失败')
        showBubble(reply, 2500)
        setState('speaking')
        await speakOut(reply, false)
        scheduleBubbleHide(null, 2500, 'idle')
      })
      .catch(async e => {
        const reply = '停止录屏失败：' + (e?.message || e)
        showBubble(reply, 2200)
        setState('speaking')
        await speakOut(reply, false)
        scheduleBubbleHide(null, 2200, 'idle')
      })
    return
  }
  if(action === 'today'){ answerQuestion('今天有什么安排？'); return }
  if(action === 'daily-briefing'){ answerDailyBriefing(); return }
  if(action === 'news-hotspots'){ answerNewsHotspots(); return }
  if(action === 'weather'){ answerQuestion('今天天气怎么样？'); return }
  if(action === 'food'){ answerQuestion('附近有什么好吃的？'); return }
  if(action === 'ticket'){ answerQuestion('帮我订一张火车票'); return }
  if(action === 'joke'){ answerQuestion('给我讲个笑话吧'); return }
  if(action === 'read-screen'){ answerReadScreen(); return }
  if(action === 'recognize-screen'){ answerRecognizeScreen(); return }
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
  const hoverReporter = createPetHoverReporter(over => {
    window.electron?.petMouseOver?.(over)
  })
  const resetHover = () => {
    hoverReporter.reset()
    if (!voiceBusy && currentState === 'hover') setState('idle')
  }
  document.addEventListener('mouseleave', resetHover)
  window.addEventListener('mouseleave', resetHover)
  document.addEventListener('mousemove', (e) => {
    // avatar 命中用收缩后的矩形（四边各收 20px），鼠标只有真的贴到头像中心才命中；
    // bubble / menu 保持 contains，点击区本来就小。
    let over = false
    const insideEl = (el, shrink = 0) => {
      if (!el) return false
      const r = el.getBoundingClientRect()
      const sx = Math.min(shrink, r.width / 3)
      const sy = Math.min(shrink, r.height / 3)
      return e.clientX >= r.x + sx && e.clientX < r.x + r.width - sx &&
             e.clientY >= r.y + sy && e.clientY < r.y + r.height - sy
    }
    if (insideEl(avatar, 10)) over = true
    else if (bubbleEl && bubbleEl.contains(e.target)) over = true
    else if (menuEl && menuEl.contains(e.target)) over = true
    if (hoverReporter.update(over)) {
      // 穿透态下元素 mouseenter/mouseleave 可能不触发，这里兜底切换悬停形象
      if (over) { if (!voiceBusy && currentState === 'idle') setState('hover') }
      else if (!voiceBusy && currentState === 'hover') setState('idle')
    }
  })
  // 气泡悬停 → 主进程把窗口向上加高看长文；离开缩回
  if(bubbleEl){
    let hoverTimer = null
    let scrollSnapTimer = null
    const doExpand = ()=>{
      // 溢出检测只量内容，不能直接比 bubbleEl.scrollHeight/clientHeight：
      // 气泡小尾巴 ::after 向下探出约 7px，会让「好的」这种单行短气泡也被判为溢出，
      // 悬停时窗口无故加高、文字跳动。分两部分：
      //   1. 正文本身（textEl）被 max-height:108px 截断
      //   2. 来源按钮（.news-bubble-sources）超出气泡可视区下边界（textEl 检测不到）
      const textEl = bubbleEl.querySelector('.bubble-text')
      const textOverflowing = textEl && textEl.scrollHeight > textEl.clientHeight + 1
      const sourcesEl = bubbleEl.querySelector('.news-bubble-sources')
      let sourcesOverflowing = false
      if(sourcesEl){
        const bubbleRect = bubbleEl.getBoundingClientRect()
        // #bubble 下边框是 6px 透明 border，滚动区可视下边界取 border 内侧
        const visibleBottom = bubbleRect.bottom - 6
        sourcesOverflowing = sourcesEl.getBoundingClientRect().bottom > visibleBottom + 1
      }
      const overflowing = textOverflowing || sourcesOverflowing
      if(overflowing){
        bubbleHovering = true
        bubbleEl.classList.add('expand')
        window.electron?.petBubbleHover?.(true)
        reportHitRects(); setTimeout(reportHitRects, 260)   // 主进程加高窗口后矩形会变，延迟再报一次
      }
    }
    bubbleEl.addEventListener('mouseenter', ()=>{
      bubbleHovering = true
      clearTimeout(hoverTimer)
      hoverTimer = setTimeout(doExpand, 160)   // 防抖：稳定悬停才展开，避免边缘抖动反复伸缩窗口
    })
    bubbleEl.addEventListener('mouseleave', ()=>{
      bubbleHovering = false
      clearTimeout(hoverTimer)
      clearTimeout(scrollSnapTimer)
      bubbleEl.classList.remove('expand')
      window.electron?.petBubbleHover?.(false)
      reportHitRects(); setTimeout(reportHitRects, 260)
    })
    // 自由滚动可能停在半行，视觉上像文字被削掉。停止滚动后吸附到 18px 行高，
    // 上下 transparent border 已把裁切边对齐行盒，吸附后不会再露出半行。
    bubbleEl.addEventListener('scroll', ()=>{
      if(!bubbleEl.classList.contains('expand')) return
      clearTimeout(scrollSnapTimer)
      scrollSnapTimer = setTimeout(()=>{
        if(!bubbleEl.classList.contains('expand')) return
        const lineHeight = parseFloat(getComputedStyle(bubbleEl).lineHeight) || 18
        const maxScrollTop = Math.max(0, bubbleEl.scrollHeight - bubbleEl.clientHeight)
        const snapped = Math.max(0, Math.min(maxScrollTop,
          Math.round(bubbleEl.scrollTop / lineHeight) * lineHeight))
        if(Math.abs(snapped - bubbleEl.scrollTop) > 0.5) bubbleEl.scrollTop = snapped
      }, 90)
    }, { passive:true })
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
    const stepX = ev.screenX - lastX
    const stepY = ev.screenY - lastY
    // 丢失 mouseup 后收到的陈旧/合成事件可能从屏幕另一端给出上千像素增量，
    // 不把这种跳变直接施加到窗口。正常高频率拖动单步远小于该阈值。
    if (Number.isFinite(stepX) && Number.isFinite(stepY) && Math.hypot(stepX, stepY) <= 250) {
      pendingDx += stepX
      pendingDy += stepY
    }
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
  const resetInteractionAfterShow = () => {
    // hide() 时页面收不到 mouseup/mouseleave；若保留上一轮状态，重新显示后
    // _overPet=true 会阻止 mousemove 再次上报，主进程便一直整窗穿透、无法拖动。
    down = false
    dragged = false
    pendingDx = 0
    pendingDy = 0
    if (rafScheduled) cancelAnimationFrame(rafScheduled)
    rafScheduled = false
    document.removeEventListener('mousemove', onMove)
    document.removeEventListener('mouseup', onUp)
    window.electron?.petDragEnd?.()
    resetHover()
    hideMenu()
    reportHitRects()
    setTimeout(reportHitRects, 120)
    setTimeout(reportHitRects, 450)
  }
  window.electron?.onPetShown?.(resetInteractionAfterShow)
  window.electron?.onPetInteractionReset?.(() => {
    down = false
    dragged = false
    resetHover()
    hideMenu()
  })
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') resetInteractionAfterShow()
    else resetHover()
  })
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
    // 上一次 mouseup 若落在窗口外或隐藏期间丢失，不能再叠加一组 document
    // 监听；否则一次 mousemove 会被多个闭包重复累加，造成窗口突然跳走。
    if (down) {
      document.removeEventListener('mousemove', onMove)
      document.removeEventListener('mouseup', onUp)
      if (rafScheduled) cancelAnimationFrame(rafScheduled)
      rafScheduled = false
      pendingDx = 0; pendingDy = 0
    }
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
  cancelRequested = false   // 新的页面问候不继承上一轮“停”的取消标记
  clearContinueTimer()
  hideMenu()
  if(avatar) avatar.classList.remove('hover')
  try{
    setState(nav ? 'navigate' : 'welcome')
    showBubble(text, 0)
    setState('speaking')
    await speakOut(text, true)   // 非主流程：自行暂停/恢复唤醒
  }catch(err){ log('greet error', err) }
  finally{
    const wasCancelled = cancelRequested
    setState(nav ? 'navigate' : 'idle')
    hideBubble()
    voiceBusy = false
    // 用户在问候中说停/点停后，不得因问候 finally 再建立续听定时器。
    finishVoiceRound({ cancelled: wasCancelled })
  }
}
// 页面/导航模式下，播完 650ms 自动开下一轮录音（盲人无需再喊「小伴」）
function clearContinueTimer(){
  if(continueTimer){ clearTimeout(continueTimer); continueTimer = null }
}
function scheduleContinue(){
  clearContinueTimer()
  continueTimer = setTimeout(()=>{
    continueTimer = null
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
function finishVoiceRound({ cancelled = false } = {}){
  clearContinueTimer()
  const interruptedByMain = suppressContinueOnce
  suppressContinueOnce = false
  if (externalMainBusy) return   // 主窗口录音/TTS 仍占用麦克风，等 pet:wake-resume 再恢复
  if(!cancelled && !interruptedByMain && (pageActive || navigating)) scheduleContinue()
  else if(wake) wake.resume()   // 取消/被抢占/非页面模式：只恢复唤醒，不自动续听
}
// 项3：低置信度反问后的「是/否」确认；无法判断时不执行原指令。
const isConfirmYes = isAffirmativeConfirmation
const isConfirmNo = isNegativeConfirmation
// 短句退出（长句里出现「谢谢」不算，避免误退）
function isExitPhrase(text){
  if(!text) return false
  const t = String(text).trim()
  if(t.length > 12) return false
  return /不用了|不需要|不用谢|谢谢|感谢|没事了?|没别的|就这样吧?|退出|退下|关掉|关闭|结束导航|导航结束|停止导航|不用导航|不导了|别听了|^停$|闭嘴|安静|别说了|不聊了|先这样|好了好了|别再说了/.test(t)
}

// ── 结束短语检测（录音中途说一句即停录开始思考）──────────────────────────
// 纯函数在 ./stopPhrases.js，便于 Node 自动回归；这里只保留调用：
//   ① 后缀匹配 + 常见误听近似，避免 Vosk 把「我说完了」听成「我是晚了」就失效；
//   ② 支持停顿、连续两次命中、后续无新增内容三种确认，不单独依赖高底噪下的 VAD 静音；
//   ③ 最终文本只剥离明确控制短语，近似词不误删正常内容。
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
  clearContinueTimer()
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
  const openedUrls = new Set()
  for(const u of urls){
    if(n >= 2) break
    if(openedUrls.has(u)) continue
    if(/12306|ctrip|amap|uri\.amap|fliggy|qunar|travel|weather|airchina|ceair|csair|hainanairlines|xiamenair|shenzhenairlines|sichuanair|shandongair|ch\.com|juneyaoair|flychinaunited|cdal|loongair|9air|donghaiair|chongqingairlines|hbhk|qdairlines|okair|westair|tianjin-air|variflight/i.test(u)){
      openedUrls.add(u)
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
// 文本标记、网址提取、阅读意图与分句逻辑统一来自 utils/text.js（有 Vitest 回归覆盖）。

// ── 网页阅读：盲人不用念网址，从剪贴板取 ─────────────────────────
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
  if (proactiveSpeechOwner === 'news') newsRunCancelled = true
  newsRunEpoch++
  try { window.dispatchEvent(new Event('sx-news-cancel')) } catch (_) {}
  const releasedBriefing = briefingOwnsVoice
  briefingOwnsVoice = false   // 旧简报请求的 onEnd 此后变为 no-op
  if (proactiveSpeechOwner === 'briefing') proactiveSpeechOwner = null
  if (proactiveSpeechOwner === 'news') {
    // 阻止旧新闻请求在取消后继续播报或记成功；onEnd 只在仍持所有权时清理。
    proactiveSpeechOwner = null
    newsOwnsVoice = false
    voiceBusy = false
  }
  if (releasedBriefing) voiceBusy = false
  clearContinueTimer()   // 停掉续听计时，避免取消后 650ms 反弹又开始听
  pageActive = false            // 单击取消即退出页面/导航模式，用户明确想停
  navigating = false
  log('cancelVoiceFlow 触发 inRecording=', inRecording, 'voiceBusy=', voiceBusy)
  if(inRecording && stopRecordingFn){ try{ stopRecordingFn() }catch(_){} }
  // 正在等大模型回复时取消：立刻中断 SSE 连接（后端 finally 会取消任务并释放会话锁），
  // 不再白等整段生成，也省掉无意义的 token 消耗。
  try{ activeChatAbort?.abort() }catch(_){}
  cleanupMedia()
  hideBubble()
  resetImgStyle()
  setState('idle')
  // 问候、网址提醒等独立播报不持有 voiceBusy，没有主流程 finally 负责恢复 wake。
  // 主对话/录音仍由各自 finally 收尾，避免这里提前开麦与尚未释放的麦克风打架。
  if (!voiceBusy && !inRecording && !externalMainBusy) {
    finishVoiceRound({ cancelled: true })
  }
  // 兜底：若录音 Promise 因异常未 resolve 导致 voiceBusy 卡死（表现为拖不动+唤不醒），
  // 1s 后强制复位并恢复唤醒。正常情况下 startVoiceFlow 的 finally 已把 voiceBusy 置 false，此分支不触发。
  setTimeout(()=>{
    // 新一轮语音会把 cancelRequested 重置为 false；旧取消的延时兜底
    // 不得把新轮次误判为卡死并强制收尾。
    if(voiceBusy && cancelRequested){
      log('cancelVoiceFlow 兜底：voiceBusy 仍为 true，强制复位并恢复唤醒')
      voiceBusy = false
      finishVoiceRound({ cancelled: true })
    }
  }, 1000)
}

async function startVoiceFlow(options = {}){
  if(voiceBusy) return
  voiceBusy = true
  const initialNoiseFloor = Number(options.initialNoiseFloor) || 0
  cancelRequested = false
  if(wake) wake.pause()   // 释放唤醒占的麦克风，给桌宠录音
  hideMenu()
  avatar.classList.remove('hover')
  try{
    // 1. 录音（VAD：静音 2.5s 或最长 15s 自动停）
    setState('recording')   // 正在录音采集
    showBubble('在听…', 0)
    const blob = await recordUntilSilence({ initialNoiseFloor })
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
    if (isExitControlText(text)) {
      log('[voice] 录音识别到明确停止/退出命令，取消本轮并退出持续对话')
      pageActive = false
      navigating = false
      cancelVoiceFlow()
      return
    }
    // 剥掉末尾的结束短语（「我说完了」等是控制信号，不是内容），再走后续流程
    const cleaned = stripTrailingStopPhrase(text)
    if(cleaned !== text){ log('剥掉结束短语:', JSON.stringify(text), '→', JSON.stringify(cleaned)); text = cleaned }
    if(text && (isWakeWordOnly(text) || isRepeatedShortUtterance(text) || isInvalidVoiceCommandText(text))){
      log('丢弃唤醒词/重复/无效短指令文本:', JSON.stringify(text), 'confidence=', asr.confidence)
      text = ''
    }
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
      const casr = cblob ? await doAsr(cblob) : { text: '', confidence: 0 }
      log('确认 asr:', JSON.stringify(casr.text), 'conf=', casr.confidence)
      _tlog('项3 确认录音结果 text=', casr.text, 'isYes=', isConfirmYes(casr.text), 'isNo=', isConfirmNo(casr.text))
      if(!isConfirmYes(casr.text)){
        // 否定、空录音、空识别或无法判断都不再默认执行原文：
        // 低置信度长句很可能是噪声幻觉，宁可请用户重说，也不能误办事。
        log('低置信度指令未获明确确认，放弃执行:', JSON.stringify(text), '确认结果=', JSON.stringify(casr.text))
        showBubble(isConfirmNo(casr.text) ? '好的，那请再说一次' : '没听清你的确认，请重新说一次', 2600)
        setState('puzzled')
        setTimeout(()=>{ if(currentState==='puzzled') setState('idle') }, 2600)
        return
      }
    }

    showBubble('你：' + text, 0)

    // 退出页面模式 / 结束导航：说完道别即收尾，恢复唤醒；同时清除后端任务上下文。
    if(isExitPhrase(text)){
      pageActive = false
      navigating = false   // 明确退出后不再 scheduleContinue；仍保留一次简短道别
      try {
        await fetch(API + '/agent/clear-task', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: (await ensureSessionId()) || 'pet' }),
        })
      } catch (_) { /* 后端不可达时仍退出页面模式 */ }
      await endPageMode()
      return
    }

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
      if(!cancelRequested) scheduleBubbleHide(bubbleSeq, 800, 'idle')
      return   // finally 收尾：voiceBusy=false + finishVoiceRound
    }
    // 屏幕类指令（读屏 / 识屏 / 截屏 / 录屏 / 停止录屏）：本地处理，先追问缺项或复述确认后才执行，不走 agent
    const screenIntent = parseScreenCommand(finalText)
    if(screenIntent){
      await handleScreenVoiceIntent(screenIntent)
      return   // finally 收尾
    }
    await runReply(finalText)
  }catch(err){
    log('voice flow error', err)
    showBubble('出了点小问题，再说一次？', 2500)
    resetImgStyle()
    setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800)
  }finally{
    const wasCancelled = cancelRequested
    voiceBusy = false
    cleanupMedia()
    finishVoiceRound({ cancelled: wasCancelled })   // 正常轮次可续听；取消轮次不得重建持续对话
  }
}

// ── 屏幕类操作：读屏 / 识屏 / 截屏 / 录屏（全屏或窗口先选、语音先确认）──────
// 读屏 = 把屏幕/窗口上的文字完整读一遍；识屏 = 说清屏幕上是什么软件/界面/东西。
function screenOpLabel(op){
  return op === 'read' ? '读屏' : op === 'recognize' ? '识屏' : op === 'screenshot' ? '截图' : op === 'record_start' ? '录屏' : '录屏'
}
async function pickScreenFor(purpose){
  if(!window.electron?.pickCaptureSource) return { id: '', name: '主屏幕', kind: 'screen' }
  try{
    setState('thinking')
    showBubble(`请选择要${purpose}的屏幕或窗口……`, 0)
    await speakOut(`请在弹出的窗口里点一下要${purpose}的屏幕或窗口。`, false)
    if(cancelRequested) return null
    const r = await window.electron.pickCaptureSource(purpose)
    if(!r || !r.ok) return null
    const src = r.source || {}
    log('[screen] 已选择来源:', purpose, JSON.stringify({ id: src.id, kind: src.kind, name: src.name }))
    return { id: String(src.id || ''), name: String(src.name || '所选窗口'), kind: String(src.kind || 'screen') }
  }catch(e){
    log('[screen] pickCaptureSource err', e)
    return null
  }
}
async function screenSayReply(text, ms = 2200){
  const seq = showBubble(text, 0)
  setState('speaking')
  await speakOut(text, false)
  if(cancelRequested || seq == null) return
  setState('confirm')
  scheduleBubbleHide(seq, ms, 'idle')
}
async function screenAskAndListen(question){
  showBubble(question, 0)
  setState('speaking')
  await speakOut(question, false)
  if(cancelRequested) return null
  setState('recording')
  showBubble('在听…', 0)
  const blob = await recordUntilSilence()
  hideBubble()
  if(cancelRequested) return null
  if(!blob) return ''
  const asr = await doAsr(blob)
  if(cancelRequested) return null
  const text = String(asr?.text || '').trim()
  log('[screen] 追问回答:', JSON.stringify(question), '→', JSON.stringify(text), 'conf=', asr?.confidence)
  return text
}
// 语音触发：没说清楚先追问（缺操作问操作、缺范围问全屏还是窗口），说清楚也要复述确认一次才执行
async function handleScreenVoiceIntent(intent){
  let op = intent && intent.op ? intent.op : null
  let scope = intent && intent.scope ? intent.scope : null
  let ambiguous = !!(intent && intent.ambiguous)
  let retries = 0
  while(retries < 3){
    const step = nextScreenVoiceStep({ op, scope, ambiguous })
    if(step.step === 'execute'){
      await stopScreenRecordPet()
      return
    }
    const needConfirm = step.step === 'confirm'
    const question = (!needConfirm && retries > 0) ? ('没听清，' + step.question) : step.question
    const answer = await screenAskAndListen(question)
    if(cancelRequested) return
    if(answer == null) return
    if(!answer){
      await screenSayReply('没听到回答，先不做屏幕操作。', 2400)
      return
    }
    if(isConfirmNo(answer) || isExitControlText(answer)){
      await screenSayReply('好的，那先不做。', 1800)
      return
    }
    if(needConfirm){
      if(isConfirmYes(answer)){
        await runConfirmedScreenOp(op, scope)
      }else{
        await screenSayReply('没听清你的确认，先不做，需要时再叫我。', 2400)
      }
      return
    }
    retries++
    if(step.step === 'op'){
      const parsedOp = parseOpAnswer(answer)
      if(parsedOp){
        op = parsedOp
        ambiguous = false
        if(scope == null){
          const parsed = parseScreenCommand(answer)
          scope = (parsed && parsed.scope) || parseScopeAnswer(answer) || null
        }
      }else{
        ambiguous = false
      }
    }else{
      const parsedScope = parseScopeAnswer(answer)
      if(parsedScope) scope = parsedScope
    }
  }
  await screenSayReply('没听清你的选择，先不操作屏幕了。需要时再说“读屏”或“识屏”。', 2800)
}
// 用户确认之后才走到这里：全屏直接做；窗口先弹选屏器让用户点要处理的窗口
async function runConfirmedScreenOp(op, scope){
  if(op === 'record_stop'){ await stopScreenRecordPet(); return }
  if(op === 'read' || op === 'recognize'){
    let src = null
    if(scope === 'window'){
      src = await pickScreenFor(screenOpLabel(op))
      if(!src){ await screenSayReply(`好的，已取消${screenOpLabel(op)}。`, 1800); return }
    }
    if(op === 'read') await doReadScreenPet('读屏', { sourceId: src?.id || '', sourceName: src?.name || '全屏' })
    else await doRecognizeScreenPet('识屏', { sourceId: src?.id || '', sourceName: src?.name || '全屏' })
    return
  }
  if(op === 'screenshot' || op === 'record_start'){
    let src = null
    if(scope === 'window'){
      src = await pickScreenFor(screenOpLabel(op))
      if(!src){ await screenSayReply(`好的，已取消${screenOpLabel(op)}。`, 1800); return }
    }
    if(op === 'screenshot') await doScreenshotWithSource(src)
    else await doRecordWithSource(src)
    return
  }
}
async function screenMenuFlow(op){
  try{
    const purpose = screenOpLabel(op)
    const src = await pickScreenFor(purpose)
    if(!src){ await screenSayReply(`好的，已取消${purpose}。`, 1800); return }
    if(op === 'screenshot') await doScreenshotWithSource(src)
    else if(op === 'record_start') await doRecordWithSource(src)
    else if(op === 'read') await doReadScreenPet('读屏', { sourceId: src.id, sourceName: src.name })
    else await doRecognizeScreenPet('识屏', { sourceId: src.id, sourceName: src.name })
  }catch(err){
    log('[screen] menu flow error', err)
    showBubble(`${screenOpLabel(op)}时出了点小问题，稍后再试试`, 2400)
    setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800)
  }
}
async function doScreenshotWithSource(src){
  setState('thinking')
  showBubble('正在截取屏幕……', 0)
  try{
    const api = window.electron
    if(!api){ showBubble('当前环境不支持截图', 2200); setState('error'); return }
    let r
    if(typeof api.screenScreenshot === 'function') r = await api.screenScreenshot(src && src.id ? { sourceId: src.id } : {})
    else r = await api.computerAction?.({ action: 'screenshot' })
    const ok = !!r?.ok
    const reply = ok ? (r?.message || '截图已保存到图片文件夹。') : (r?.error || '截图失败')
    log('[screen] screenshot', ok ? 'ok' : 'fail', JSON.stringify(src?.name || '全屏'))
    await screenSayReply(reply, 2500)
  }catch(e){
    log('[screen] screenshot err', e)
    await screenSayReply('截图失败：' + (e?.message || e), 2400)
  }
}
async function doRecordWithSource(src){
  setState('thinking')
  showBubble('正在开始录屏……', 0)
  try{
    const api = window.electron
    if(!api){ showBubble('当前环境不支持录屏', 2200); setState('error'); return }
    let r
    if(typeof api.startScreenRecordSelected === 'function') r = await api.startScreenRecordSelected(src && src.id ? { sourceId: src.id } : {})
    else r = await api.computerAction?.({ action: 'start_screen_record' })
    const ok = !!r?.ok
    const reply = ok ? (r?.message || '录屏已开始，说“停止录屏”或点右键菜单可停止。') : (r?.error || '开始录屏失败')
    log('[screen] record-start', ok ? 'ok' : 'fail', JSON.stringify(src?.name || '全屏'))
    const seq = showBubble(reply, 0)
    setState('speaking')
    await speakOut(reply, false)
    if(cancelRequested || seq == null) return
    if(ok){
      setState('recording')
      scheduleBubbleHide(seq, 2600, 'recording')
    }else{
      setState('confirm')
      scheduleBubbleHide(seq, 2600, 'idle')
    }
  }catch(e){
    log('[screen] record-start err', e)
    await screenSayReply('开始录屏失败：' + (e?.message || e), 2400)
  }
}
async function stopScreenRecordPet(){
  setState('thinking')
  showBubble('正在停止录屏……', 0)
  try{
    const r = await window.electron?.computerAction?.({ action: 'stop_screen_record' })
    const ok = !!r?.ok
    const reply = ok ? (r?.message || '录屏已保存到视频文件夹。') : (r?.error || '停止录屏失败')
    log('[screen] record-stop', ok ? 'ok' : 'fail')
    await screenSayReply(reply, 2500)
  }catch(e){
    log('[screen] record-stop err', e)
    await screenSayReply('停止录屏失败：' + (e?.message || e), 2400)
  }
}
// 读屏：截屏（主屏或选中的窗口）→ 后端完整读出屏幕文字（mode:'full'，不概括）→ 气泡显示 + 完整播报
async function doReadScreenPet(userText, opts = {}){
  try{
    setState('thinking')
    showBubble(opts.sourceId ? `好的，我把「${opts.sourceName || '所选窗口'}」上的文字读一遍……` : '好的，我把屏幕上的文字读一遍……', 0)
    if(!window.electron?.screenCapture){
      showBubble('当前环境不支持读取屏幕', 2500); setState('error')
      setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800); return
    }
    const cap = await window.electron.screenCapture(opts.sourceId ? { sourceId: opts.sourceId } : {})
    if(!cap || !cap.ok){
      showBubble((cap && cap.error) || '截屏失败了', 2500); setState('error')
      setTimeout(()=>{ if(currentState==='error' || currentState==='thinking') setState('idle') }, 1800); return
    }
    const sid = await ensureSessionId()
    broadcastChatMsg({ role: 'user', text: userText, steps: [] }, sid)
    const ctrl = new AbortController()
    const t = setTimeout(()=> ctrl.abort(), 60000)
    let text = ''
    try{
      const r = await fetch(API + '/vision/read-screen', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ image: cap.image, provider: 'zhipu', mode: 'full' }),
        signal: ctrl.signal,
      })
      const j = await r.json().catch(()=>({}))
      text = ((j && j.data && j.data.text) || '').trim()
    }catch(e){ log('read-screen err', e) }
    finally{ clearTimeout(t) }
    if(!text) text = '没看清屏幕上有什么。'
    log('[screen] read-screen ok chars=', text.length, 'source=', JSON.stringify(opts.sourceName || '全屏'))
    if(cancelRequested) return
    broadcastChatMsg({ role: 'assistant', text, steps: [] }, sid)
    const seq = showBubble(stripMarkers(text), 0)
    setState('speaking')
    await speakOut(markersToSpeech(text), false)
    if(cancelRequested || seq == null) return
    setState('confirm')
    scheduleBubbleHide(seq, 800, 'idle')
  }catch(err){
    log('read screen flow error', err)
    showBubble('读取屏幕时出了点问题，再说一次？', 2500)
    setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800)
  }
}
// 识屏：截屏（主屏或选中的窗口）→ 后端说清屏幕上是什么软件/界面/东西 → 气泡显示 + 播报
async function doRecognizeScreenPet(userText, opts = {}){
  try{
    setState('thinking')
    showBubble(opts.sourceId ? `好的，我看看「${opts.sourceName || '所选窗口'}」上是什么……` : '好的，我看看屏幕上是什么……', 0)
    if(!window.electron?.screenCapture){
      showBubble('当前环境不支持识屏', 2500); setState('error')
      setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800); return
    }
    const cap = await window.electron.screenCapture(opts.sourceId ? { sourceId: opts.sourceId } : {})
    if(!cap || !cap.ok){
      showBubble((cap && cap.error) || '截屏失败了', 2500); setState('error')
      setTimeout(()=>{ if(currentState==='error' || currentState==='thinking') setState('idle') }, 1800); return
    }
    const sid = await ensureSessionId()
    broadcastChatMsg({ role: 'user', text: userText, steps: [] }, sid)
    const ctrl = new AbortController()
    const t = setTimeout(()=> ctrl.abort(), 45000)
    let text = ''
    try{
      const r = await fetch(API + '/vision/recognize-screen', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ image: cap.image, provider: 'zhipu' }),
        signal: ctrl.signal,
      })
      const j = await r.json().catch(()=>({}))
      text = ((j && j.data && j.data.text) || '').trim()
    }catch(e){ log('recognize-screen err', e) }
    finally{ clearTimeout(t) }
    if(!text) text = '没认出屏幕上是什么。'
    log('[screen] recognize-screen ok chars=', text.length, 'source=', JSON.stringify(opts.sourceName || '全屏'))
    if(cancelRequested) return
    broadcastChatMsg({ role: 'assistant', text, steps: [] }, sid)
    const seq = showBubble(stripMarkers(text), 0)
    setState('speaking')
    await speakOut(markersToSpeech(text), false)
    if(cancelRequested || seq == null) return
    setState('confirm')
    scheduleBubbleHide(seq, 800, 'idle')
  }catch(err){
    log('recognize screen flow error', err)
    showBubble('识屏时出了点问题，再说一次？', 2500)
    setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800)
  }
}

// 对话 → 气泡 + TTS 播报（菜单快捷问答复用，跳过录音）
async function runReply(userText){
  // 模式切换是本地设置指令：不请求大模型、不写日程，立即确认并朗读。
  const modeCmd = parseModeCommand(userText)
  if (modeCmd) {
    const target = modeCmd === 'toggle' ? (settings.isCare ? 'standard' : 'care') : modeCmd
    settings.setMode(target)
    const reply = MODE_VOICE_REPLY[target]
    const seq = showBubble(reply, 0)
    setState('speaking')
    await speakOut(reply, false)
    if(cancelRequested || seq == null) return
    setState('confirm')
    scheduleBubbleHide(seq, 800, 'idle')
    return
  }
  setState('thinking')   // 大模型思考中
  showBubble('想一下…', 0)
  // 流式显示用：首字到达前保持「想一下…」；正文边生成边就地刷新气泡（节流约 80ms），
  // 最终仍以 done 帧清洗后的权威 reply 整段重显，再交给 TTS 播报。
  const thinkT0 = Date.now()
  let firstDeltaMs = -1
  let liveSeq = null
  let liveShown = ''
  let liveLastAt = 0
  const sid = await ensureSessionId()   // 本轮固定一个会话：广播与后端请求共用同一 id，避免切换竞态岔开
  // 盲人友好：想读网页但没说网址 → 自动从剪贴板取 URL 拼给后端，不用念网址
  let sendText = userText
  if(wantsToRead(userText) && !extractUrl(userText)){
    const cbUrl = extractUrl(await readClipboardTextSafe())
    if(cbUrl){ sendText = userText + ' ' + cbUrl }
    else{
      // 消息和剪贴板都没网址 → 即时语音提示，不让盲人空等后端
      const seq = showBubble('请先在浏览器地址栏复制网址，再说「读一下」', 0)
      setState('speaking')
      await speakOut('请先在浏览器地址栏复制网址，再说读一下。')
      if(cancelRequested || seq == null) return
      setState('confirm')
      scheduleBubbleHide(seq, 800, 'idle')
      return
    }
  }
  broadcastChatMsg({ role: 'user', text: sendText, steps: [] }, sid)   // 实时同步到智能助手页
  const result = await doChat(sendText, sid, {
    onFirstDelta(){
      firstDeltaMs = Date.now() - thinkT0
      log('[diag] 思考首字 ms=', firstDeltaMs)
    },
    onProgress(partial){
      if(cancelRequested) return
      const clean = stripMarkers(humanReadableText(partial)).trimEnd()
      if(!clean || clean === liveShown) return
      const now = Date.now()
      if(liveSeq == null){
        // 第一段可见正文：把「想一下…」直接换成正在生成的回复
        liveSeq = showBubble(clean, 0)
        liveShown = clean
        liveLastAt = now
        return
      }
      if(now - liveLastAt < 80) return
      if(updateBubbleText(liveSeq, clean)){ liveShown = clean; liveLastAt = now }
    },
  })
  log('[diag] 思考完成 ms=', Date.now() - thinkT0, '首字 ms=', firstDeltaMs, '回复字数=', ((result && result.reply) || '').length)
  _tlog('runReply 完成 reply=', ((result && result.reply) || '').slice(0, 50), 'read_pages=', JSON.stringify((result && result.read_pages) || []))
  if(cancelRequested){ return }
  if(!result || !result.reply){ showBubble('我卡住了，稍后再试试', 2500); setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800); return }
  const reply = result.reply
  // 电脑控制：先执行白名单动作，再用真实执行结果替换“我来操作”的反馈。
  if (result.computer_action) {
    const controlled = await runComputerAction(result.computer_action)
    result.reply = controlled.reply
    const seq = showBubble(controlled.reply, 0)
    broadcastChatMsg({ role: 'assistant', text: controlled.reply, steps: [] }, sid)
    setState('speaking')
    await speakOut(controlled.reply, false)
    if(cancelRequested || seq == null) return
    setState('confirm')
    scheduleBubbleHide(seq, 800, 'idle')
    return
  }
  broadcastChatMsg({ role: 'assistant', text: reply, steps: [] }, sid)   // 回复也实时同步（助手页仅展示，不重复播报）
  // 网页阅读器：agent 标记了要读的页面 → 阅读器接管（打开页面→抓重点→朗读），不再播报 reply
  if(result.read_pages && result.read_pages.length){
    showBubble(stripMarkers(reply), 0)
    setState('speaking')
    try { await pageReader.handleReadPages(result.read_pages) } catch(e){ log('reader handle err', e) }
    if(!cancelRequested){ await pageReader.flush().catch(()=>{}) }   // 等总结+提示播完
    if(cancelRequested){ return }
    setState(navigating ? 'navigate' : 'confirm')
    // 阅读器每段要点都会更新气泡，因此以 flush 结束时的最新一代为准
    scheduleBubbleHide(bubbleSeq, 800, navigating ? 'navigate' : 'idle')
    return
  }
  // 打开订票/导航链接（盲人无需复制）；识别到高德导航链接 → 进入持续导航态
  const wasPage = pageActive, wasNav = navigating
  const opened = openBookingLinks(reply)
  const replySeq = showBubble(stripMarkers(humanReadableText(reply)), 0)   // 气泡只显示正文，链接自动打开
  setState('speaking')
  let say = markersToSpeech(humanReadableText(reply))   // 语音不读字母，关键数据处短停顿强调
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
  if(replySeq == null) return
  setState(navigating ? 'navigate' : 'confirm')
  scheduleBubbleHide(replySeq, 800, navigating ? 'navigate' : 'idle')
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
    const wasCancelled = cancelRequested
    voiceBusy = false
    cleanupMedia()
    finishVoiceRound({ cancelled: wasCancelled })   // 取消后不得重新进入持续对话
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
// ── 每日时事热点：真实联网搜索 → 来源约束摘要 → 气泡 + TTS ──────────────
async function fetchNewsHotspots(){
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), 55000)
  try {
    const response = await fetch(`${API}/news/hotspots`, { signal: ctrl.signal })
    let payload = null
    try { payload = await response.json() } catch (_) { /* 非 JSON 错误页 */ }
    if (!response.ok || payload?.status === 'error') {
      const err = new Error(payload?.detail?.message || payload?.message || `HTTP ${response.status}`)
      err.status = response.status
      throw err
    }
    return payload
  } finally {
    clearTimeout(timer)
  }
}

function newsBubbleText(text, items){
  const titles = (items || []).slice(0, 3).map((item) => item.title).filter(Boolean)
  return titles.length ? `时事热点：${titles.join('；')}${items.length > 3 ? '等' : ''}` : text
}

async function speakNews(text, context = {}){
  if (newsRunCancelled || cancelRequested) {
    const err = new Error('news cancelled')
    err.code = 'BRIEFING_CANCELLED'
    throw err
  }
  const epoch = newsRunEpoch
  // 取消/主窗口让麦时立即停止新闻音频；speakOut 自身会吞播放异常，
  // 因此通过 epoch + 取消标记在其返回后再次判定，绝不把取消记为成功。
  const cancelListener = () => {
    if (epoch !== newsRunEpoch) return
    newsRunCancelled = true
    try { cleanupMedia() } catch (_) {}
  }
  window.addEventListener('sx-news-cancel', cancelListener)
  if (wake) { try { wake.pause() } catch (_) {} }
  showBubble(newsBubbleText(text, context.items), 0, context.items)
  setState('speaking')
  try {
    await speakOut(text)
    if (newsRunCancelled || cancelRequested || epoch !== newsRunEpoch) {
      const err = new Error('news cancelled')
      err.code = 'BRIEFING_CANCELLED'
      throw err
    }
  } finally {
    window.removeEventListener('sx-news-cancel', cancelListener)
    if (epoch === newsRunEpoch) {
      hideBubble()
      setState('idle')
      if (wake) { try { wake.resume() } catch (_) {} }
    }
  }
}

function createNewsRuntimeScheduler(){
  return createNewsScheduler({
    getSettings: async () => ({
      enabled: settings.newsEnabled === true,
      times: settings.newsTimes,
      played: settings.newsPlayed,
    }),
    saveState: async (next) => {
      settings.setNews({ enabled: next.enabled, times: next.times, played: next.played })
    },
    fetchNews: fetchNewsHotspots,
    speak: speakNews,
    isBusy: () => {
      // newsRunCancelled 只属于当前轮；新一轮 onReady 会清除。
      // 这里不能用全局 cancelRequested 永久拦截，因为普通语音取消后它也可能保持 true。
      if (newsRunCancelled) return true
      // 自己持锁时只检查其他人工/页面任务；另一主动任务由 owner 拦截。
      if (proactiveSpeechOwner === 'news') {
        return Boolean(inRecording || navigating || pageReader.isActive() || externalMainBusy
          || (briefingScheduler.getState().running && proactiveSpeechOwner === 'briefing'))
      }
      return Boolean(voiceBusy || inRecording || navigating || pageReader.isActive() || externalMainBusy
        || briefingScheduler.getState().running || proactiveSpeechOwner)
    },
    onReady: async (_manual) => {
      if (voiceBusy || externalMainBusy || (proactiveSpeechOwner && proactiveSpeechOwner !== 'news')
          || briefingScheduler.getState().running) {
        const err = new Error('voice busy before news lock')
        err.code = 'BRIEFING_CANCELLED'
        throw err
      }
      proactiveSpeechOwner = 'news'
      newsOwnsVoice = true
      newsRunCancelled = false
      newsRunEpoch += 1
      voiceBusy = true
      // 仅在确认没有人工/主窗口任务后清除旧的普通语音取消标记，
      // 让本轮新闻可以开始；用户随后取消仍会把它置回 true。
      cancelRequested = false
      clearContinueTimer()
      if (wake) { try { wake.pause() } catch (_) {} }
    },
    onEnd: async () => {
      if (proactiveSpeechOwner === 'news') proactiveSpeechOwner = null
      // 即使本轮在 onReady 前就失败/忙碌，也不能把陈旧取消标记带到下一轮；
      // 但正在进行的其他语音轮次由其所有者负责，不能在这里清 cancelRequested。
      newsRunCancelled = false
      if (!newsOwnsVoice) return
      newsOwnsVoice = false
      voiceBusy = false
      if (!navigating && !pageReader.isActive()) cleanupMedia()
      finishVoiceRound({ cancelled: cancelRequested })
    },
    speakError: async (message, context) => {
      if (newsRunCancelled || cancelRequested) return
      if (context?.manual) {
        showBubble(message, 4000)
        return
      }
      const now = Date.now()
      if (now - lastAutoNewsErrorAt > 10 * 60 * 1000) {
        lastAutoNewsErrorAt = now
        showBubble(message, 4200)
      }
      log('auto news error:', context?.stage, context?.error?.message || '')
    },
  })
}

async function answerNewsHotspots(){
  if (voiceBusy || briefingScheduler.getState().running || newsScheduler?.isRunning?.()) return
  hideMenu()
  avatar.classList.remove('hover')
  // 取数前先给用户视觉反馈，避免"点了没反应"
  setState('thinking')
  showBubble('查一下今天的热点…', 0)
  try {
    const result = await newsScheduler.triggerManual()
    if (result?.status === 'busy') showBubble('我现在有点忙，稍后再试', 2500)
    // 忙碌/取数失败时没有播报流程负责收尾，避免形象一直停在 thinking
    if (currentState === 'thinking') setState('idle')
  } catch (error) {
    log('manual news error', error)
    showBubble('时事热点暂时不可用，请稍后再试', 3200)
    if (currentState === 'thinking') setState('idle')
  }
}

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
  // 取数前先给用户视觉反馈（从语音进来的路径已有上游 setState，跳过避免双闪）
  if (!fromVoice) {
    setState('thinking')
    showBubble('整理一下今天的安排…', 0)
  }
  try {
    const result = await briefingScheduler.triggerManual()
    if (result?.status === 'busy' && !fromVoice) {
      showBubble('我现在有点忙，稍后再试', 2500)
    }
    // 忙碌/取消时没有播报流程负责收尾，避免形象一直停在 thinking
    if (!fromVoice && currentState === 'thinking') setState('idle')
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

// 右键菜单「读屏」：先弹选屏器选全屏/某个屏幕/某个窗口 → 完整读出文字 → 播报（不录音、不开聊天页）
async function answerReadScreen(){
  if(voiceBusy) return
  voiceBusy = true
  cancelRequested = false
  hideMenu()
  avatar.classList.remove('hover')
  try{
    await screenMenuFlow('read')
  }catch(err){
    log('read-screen menu error', err)
    showBubble('读取屏幕时出了点小问题，稍后再试试', 2500)
    resetImgStyle()
    setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800)
  }finally{
    const wasCancelled = cancelRequested
    voiceBusy = false
    cleanupMedia()
    finishVoiceRound({ cancelled: wasCancelled })   // 取消后不得重新进入持续对话
  }
}

// 右键菜单「识屏」：先弹选屏器 → 说清屏幕上是什么软件/界面/东西 → 播报
async function answerRecognizeScreen(){
  if(voiceBusy) return
  voiceBusy = true
  cancelRequested = false
  hideMenu()
  avatar.classList.remove('hover')
  try{
    await screenMenuFlow('recognize')
  }catch(err){
    log('recognize-screen menu error', err)
    showBubble('识屏时出了点小问题，稍后再试试', 2500)
    resetImgStyle()
    setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800)
  }finally{
    const wasCancelled = cancelRequested
    voiceBusy = false
    cleanupMedia()
    finishVoiceRound({ cancelled: wasCancelled })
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
      const seq = showBubble('剪贴板里没有网址，请先在浏览器复制网址', 0)
      setState('speaking')
      await speakOut(tip, false)
      if(cancelRequested || seq == null) return
      setState('confirm')
      scheduleBubbleHide(seq, 800, 'idle')
    }
  }catch(err){
    log('read-clipboard menu error', err)
    showBubble('读取剪贴板时出了点小问题，稍后再试试', 2500)
    resetImgStyle()
    setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800)
  }finally{
    const wasCancelled = cancelRequested
    voiceBusy = false
    cleanupMedia()
    finishVoiceRound({ cancelled: wasCancelled })   // 取消后不得重新进入持续对话
  }
}

function recordUntilSilence(options = {}){
  return new Promise(async (resolve)=>{
    lastStopPhrase = null   // 重置：本轮是否被结束短语提前终止
    // 测试：有待注入 ASR → 免麦，直接给一个假 blob（不碰麦克风）
    if(_injectedAsr.length){ resolve(new Blob(['x'], { type: 'audio/webm' })); return }
    let stream
    let partialTimer = null, sp = null   // 结束短语检测：轮询定时器 + PCM 采集节点，onstop 统一清理
    try{
      stream = await getUserMediaWithPreferredMic({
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
    // 能量 VAD：按毫秒平滑/确认，近期语音电平 + 底噪双门限；同一次停顿
    // 冻结判停门限，避免底噪学习自我抬升。partial 文本仍在增长时可短暂
    // 暂缓能量停录；低信噪比、无法区分语音与噪声时由 MAX_MS 兜底。
    const vadState = createEnergyVad()
    const partialGuard = createPartialActivityGuard()
    const VAD_CFG = vadState.thresholds()
    const MAX_MS = VAD_CFG.maxMs
    const SILENCE_MS = VAD_CFG.silenceMs
    const t0 = Date.now()
    vadState.start(t0, Number(options.initialNoiseFloor) || 0)
    partialGuard.reset()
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
    let _lastPartialResultAt = 0
    let _holdLoggedFor = 0
    let _stopConfirm = null
    const _silenceMs = () => vadState.getState().silenceStart
      ? Math.max(0, Date.now() - vadState.getState().silenceStart)
      : 0
    const _vadStarted = () => vadState.getState().started
    const _vadVoiced = () => vadState.getState().voiced
    const _vadVoiceStart = () => vadState.getState().voiceStart
    const _tryStopByPhrase = (text, now, fromVad=false, grammar={}) => {
      const result = updateStopConfirmation(_stopConfirm, {
        text, now, silenceMs: _silenceMs(),
        grammarText: grammar.text || '',
        grammarConfidence: grammar.confidence || 0,
      })
      _stopConfirm = result.state
      if(result.canceled) log('[vad] 结束短语后仍有新内容，取消停录候选')
      if(!result.shouldStop) return false
      const p = result.state?.signal?.phrase || '结束短语'
      log(`[vad] 命中结束短语『${p}』停录 reason=${result.reason} fromVad=${fromVad}`)
      lastStopPhrase = p
      // 明确反馈“已经听见并停止录音”，区分未命中与 Whisper 识别等待。
      showBubble('已听到结束指令，正在处理…', 0)
      setState('thinking')
      try{ mediaRecorder.stop() }catch(_){}
      return true
    }
    const _pollPartial = async () => {
      if(_partialInFlight || cancelRequested) return
      if(!_vadStarted() || !_vadVoiced() || (Date.now() - _vadVoiceStart()) < 800) return   // 还没真正开口，不检测
      if(pcmRing.length < PCM_SR) return                                    // 至少 1s 数据
      _partialInFlight = true
      try{
        const win = pcmRing.slice(-PCM_SR * (PARTIAL_WINDOW_MS / 1000))
        const fd = new FormData(); fd.append('file', _buildWav(win), 'partial.wav')
        const r = await fetch(API + '/voice/asr-partial?detect_stop=1', { method: 'POST', body: fd })
        const j = await r.json().catch(() => ({}))
        const data = (j && j.data) || {}
        const text = (data.text || '').trim()
        const grammar = {
          text: (data.stop_text || '').trim(),
          confidence: Number(data.stop_confidence || 0),
        }
        if(grammar.text && grammar.text !== '[unk]'){
          log(`[vad] 结束短语专用语法 candidate=${grammar.text} conf=${grammar.confidence}`)
        }
        if(cancelRequested) return
        const observed = partialGuard.observe(text, Date.now())
        _lastPartialResultAt = Date.now()
        if(observed.grew && observed.newChars >= 2){
          vadState.notifySpeechActivity(_lastPartialResultAt)
        }
        _tryStopByPhrase(text, Date.now(), false, grammar)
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
      const asrStable = partialGuard.isStable({ now, lastResultAt: _lastPartialResultAt })
      vadState.setAsrStable(asrStable)
      const st = vadState.update(rms, now)
      // 注意：结束短语的宽限计时只在新的 partial 结果到达时推进，不能用空文本逐帧推进，
      // 否则用户继续说话但下一次识别尚未返回时，可能被误判为“没有新增内容”而提前停录。
      if(st.over){
        const hold = st.reason === '静音SILENCE' && partialGuard.shouldHoldStop({
          now,
          silenceStart: st.silenceStart,
          partialInFlight: _partialInFlight,
          confirmAsr: st.pauseAsrAssisted,
        })
        if(hold){
          if(_holdLoggedFor !== st.silenceStart){
            _holdLoggedFor = st.silenceStart
            log(`[vad] partial 仍有新内容/请求，暂缓能量停录 silenceDur=${st.silenceDur}`)
          }
          rafId = requestAnimationFrame(vad)
          return
        }
        const q = vadState.recentRawStats()
        const pg = partialGuard.getState()
        log(`[vad] 停止原因=${st.reason} avg=${st.energyAvg.toFixed(4)} spkThr=${st.speakThr.toFixed(4)} silThr=${st.silenceThr.toFixed(4)} floor=${st.noiseFloor.toFixed(4)} voiceRef=${st.voiceRef.toFixed(4)} silenceDur=${st.silenceDur} maxSilence=${Math.round(st.maxSilenceDur || 0)} pauses=${st.pauseCount} asrAssisted=${st.pauseAsrAssisted} partialInFlight=${_partialInFlight} lastGrowthAgo=${Number.isFinite(pg.lastGrowthAt) ? now-pg.lastGrowthAt : -1} raw5s(p50/p90/max)=${q.p50.toFixed(4)}/${q.p90.toFixed(4)}/${q.max.toFixed(4)} voiceDur=${st.voiceDur} 总时长=${now-t0}`)
        try{ mediaRecorder.stop() }catch(_){} return
      }
      rafId = requestAnimationFrame(vad)
    }
    rafId = requestAnimationFrame(vad)
  })
}

function ensureAudioCtx(){
  if(!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)()
  if(audioCtx.state === 'suspended'){
    // resume() 是异步的；不等待就把 MediaElementSource 接进去，可能出现「进度在走但没声音」。
    audioCtx.resume().catch(e => log('[audio] resume 失败:', e?.message || e))
  }
  return audioCtx
}

async function doAsr(blob){
  // 测试：有待注入的 ASR → 免麦直接返回（不请求后端）
  if(_injectedAsr.length){ const o = _injectedAsr.shift(); _tlog('doAsr 免麦注入:', o); return o }
  const fd = new FormData()
  fd.append('file', blob, 'wake.webm')
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), 30000)   // 30s timeout，后端重启恢复也够
  try{
    const r = await fetch(API + '/voice/asr', { method: 'POST', body: fd, signal: ctrl.signal })
    const j = await r.json().catch(()=>({}))
    const d = (j && j.data) || {}
    const text = (d.text || '').trim()
    // 项3：带回真实置信度（后端 whisper exp(avg_logprob)）；拿不到时给默认值不阻塞
    const confidence = typeof d.confidence === 'number' ? d.confidence : (text ? 1 : 0)
    return { text, confidence }
  }catch(e){ log('asr err', e); return { text: '', confidence: 0 } }
  finally{ clearTimeout(timer) }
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

// 正在等回复的对话请求：语音取消（cancelVoiceFlow）时立刻 abort，后端 SSE finally 会取消任务。
let activeChatAbort = null

async function doChat(text, sid, opts = {}){
  // 带上定位（高德 GCJ02），导航 / 附近搜索才准确；拿不到就不带（后端会降级）
  sid = sid || (await ensureSessionId()) || 'pet'   // 兜底：主进程异常时退化为独立 pet 会话
  const loc = await getLocation()
  const body = { message: text, session_id: sid }
  if(loc){ body.lat = loc.lat; body.lon = loc.lon }
  log('chat 请求 message:', JSON.stringify(text), 'loc=', loc ? (loc.lat+','+loc.lon) : 'none')
  const ctrl = new AbortController()
  activeChatAbort = ctrl
  const t = setTimeout(()=> ctrl.abort(), 90000)
  let streamed = ''
  let sawDelta = false
  const onDelta = (piece) => {
    if(typeof piece !== 'string' || !piece) return
    if(!sawDelta){ sawDelta = true; try { opts.onFirstDelta?.() } catch (_) {} }
    streamed += piece
    try { opts.onProgress?.(streamed) } catch (_) {}
  }
  try{
    let data = null
    try{
      // 优先走 SSE 流式：正文边生成边刷气泡（与主窗口助手页同一条 /agent/chat/stream 通道）
      const done = await consumeAgentChatStream({ apiBase: API, body, signal: ctrl.signal, onDelta })
      data = (done && typeof done === 'object' && done.data && !('reply' in done)) ? done.data : (done || {})
    }catch(e){
      // 用户取消或 90s 超时：不重试，避免用户已叫停又偷偷重发（重复生成/重复扣费）
      if(cancelRequested || ctrl.signal.aborted){
        log('chat 流式请求中止:', e?.name || '', e?.message || e)
        return ''
      }
      // 已经吐出部分正文 = agent 本轮（含可能的工具写入）已执行过，绝不自动重发；
      // 把已生成的部分作为回复，避免重复建日程/重复查票。
      if(sawDelta && streamed.trim()){
        log('chat 流式中断，保留已生成部分:', e?.message || e, 'len=', streamed.length)
        return { reply: streamed.trim(), read_pages: [], steps: [], highlights: [], computer_action: null }
      }
      // 只有「连接没建立起来」的失败才回退非流式：HTTP 非 2xx（code=http）或网络层失败（fetch TypeError）。
      // 服务端已开流后又报错（code=server_error/incomplete）不回退，防止工具副作用重复执行。
      const safeToFallback = e?.name === 'TypeError' || (e?.name === 'AgentStreamError' && e?.code === 'http')
      if(!safeToFallback){
        log('chat 流式失败（不重试）:', e?.name || '', e?.message || e)
        return ''
      }
      log('chat 流式不可用，回退非流式 /agent/chat:', e?.name || '', e?.message || e)
      const r = await fetch(API + '/agent/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal: ctrl.signal,
      })
      const j = await r.json().catch(()=>({}))
      data = (j && j.data) || {}
    }
    const reply = ((data.reply || data.text) || '').trim()
    // 语音建/改/删日程：回写 IndexedDB（主窗口通过 BroadcastChannel 收到后刷新日历）
    if (data.event_changes?.length) {
      try { await applyEventChanges(data.event_changes) } catch (e) { log('event_changes 回写失败', e) }
    }
    log('chat 回复:', JSON.stringify(reply), 'read_pages=', JSON.stringify(data.read_pages || []))
    return { reply, read_pages: data.read_pages || [], steps: data.steps || [], highlights: data.highlights || [], computer_action: data.computer_action || null }
  }catch(e){ log('chat err', e); return '' }
  finally{
    clearTimeout(t)
    if(activeChatAbort === ctrl) activeChatAbort = null
  }
}

async function doTts(text, options = {}){
  const ctrl = new AbortController()
  const timeout = setTimeout(() => ctrl.abort(new Error('tts timeout')), options.timeoutMs || 25000)
  const onAbort = () => ctrl.abort(new Error('tts cancelled'))
  if (options.signal) {
    if (options.signal.aborted) ctrl.abort(options.signal.reason)
    else options.signal.addEventListener('abort', onAbort, { once: true })
  }
  try{
    const r = await fetch(API + '/voice/synthesize', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
      signal: ctrl.signal,
    })
    if(!r.ok){
      // 400 多为「只有标点/符号，无可朗读内容」；429/500 为服务异常。记录状态便于排查。
      log(`[tts] 合成失败 HTTP ${r.status} text=${JSON.stringify(String(text).slice(0, 40))}`)
      return null
    }
    const blob = await r.blob()
    // SAPI 空 WAV 只有 46 字节 WAV 头；这类 blob 播放出来是静音，按失败处理走浏览器兜底。
    if(!blob || blob.size <= 1024 || (blob.type && !blob.type.startsWith('audio'))){
      log(`[tts] 无效音频 blob size=${blob?.size} type=${blob?.type} text=${JSON.stringify(String(text).slice(0, 40))}`)
      return null
    }
    return blob
  }catch(e){
    if (options.signal?.aborted || e?.name === 'AbortError') return null
    log('tts err', e)
    return null
  }finally{
    clearTimeout(timeout)
    options.signal?.removeEventListener?.('abort', onAbort)
  }
}

// NVDA 可用性缓存：null=未知 / true=可用 / false=不可用。
// 没装 NVDA 的用户每轮都探测会白白多等一次 HTTP（后端首次还要起 PowerShell 查进程），
// 故探测到不可用后短时缓存，期间直接走自有 TTS；缓存到期再允许重新探测，以便用户中途启动 NVDA 后能切回。
let _nvdaState = null, _nvdaProbeAt = 0
const NVDA_CACHE_MS = 60000
const TTS_PREFETCH_WINDOW = 3   // 流式播放时同时在后台合成的句子数

// 某句合成失败时的兜底：浏览器自带语音，不阻塞整体播报（可能音色机械，但能出声）
function _fallbackSpeak(text){
  return new Promise(resolve=>{
    try{
      if(!text || typeof window === 'undefined' || !('speechSynthesis' in window)){ resolve(); return }
      // 纯标点/符号没有可发音内容，浏览器语音也只会静默或卡住，直接跳过
      if(!/[\p{L}\p{N}]/u.test(String(text))){ resolve(); return }
      const u = new SpeechSynthesisUtterance(text); u.lang = 'zh-CN'; u.rate = 1
      u.volume = currentSpeechVolume()
      const done = ()=>resolve()
      u.onend = done; u.onerror = done
      window.speechSynthesis.speak(u)
      setTimeout(done, 15000)   // 兜底：onend 极端不触发时也放行，避免 voiceBusy 卡死
    }catch(_){ resolve() }
  })
}

// NVDA 探测（带可用性缓存）：可用则让 NVDA 朗读并返回 true；不可用返回 false
async function _tryNvda(text, requestId = null){
  const now = Date.now()
  if(_nvdaState === false && (now - _nvdaProbeAt) < NVDA_CACHE_MS) return false
  try{
    const r = await fetch(API + '/voice/nvda-speak', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, owner: 'pet', ...(requestId ? { request_id: requestId } : {}) }),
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
async function _speakStreaming(text, speakGenAtStart = speechGen){
  const sentences = splitSentences(text)
  if(!sentences.length){ await sleep(1200); return }
  const newsEpochAtStart = proactiveSpeechOwner === 'news' ? newsRunEpoch : null
  const runAbort = new AbortController()
  if(speechAbort && !speechAbort.signal.aborted) speechAbort.abort(new Error('new pet speech'))
  speechAbort = runAbort
  const cancelled = () => Boolean(cancelRequested
    || speakGenAtStart !== speechGen
    || (newsEpochAtStart !== null && (newsRunCancelled || newsEpochAtStart !== newsRunEpoch)))
  const prefetch = new Map()
  const ensure = (i) => {
    if (cancelled()) {
      if (!runAbort.signal.aborted) runAbort.abort(new Error('speech cancelled'))
      return
    }
    if(i < sentences.length && !prefetch.has(i)) {
      prefetch.set(i, doTts(sentences[i], { signal: runAbort.signal }))
    }
  }
  const onCancel = () => {
    if (cancelled() && !runAbort.signal.aborted) runAbort.abort(new Error('speech cancelled'))
  }
  window.addEventListener('sx-news-cancel', onCancel)
  for(let i = 0; i < Math.min(TTS_PREFETCH_WINDOW, sentences.length); i++) ensure(i)
  try {
  for(let i = 0; i < sentences.length; i++){
    if(cancelled()) return
    ensure(i + TTS_PREFETCH_WINDOW)
    const blob = await (prefetch.get(i) || doTts(sentences[i]))
    prefetch.delete(i)
    if(cancelled()) return
    if(blob){
      try{
        await playWithEnergy(blob, () => !cancelled())
      }catch(e){
        // 抢占/新播报造成的中止不能再启动浏览器兜底，否则旧声音会重新开口。
        if(cancelled()) return
        // 单句解码/播放失败不能中断整段：记录原因后用浏览器语音兜底该句，继续后面的句子
        log(`[tts] 播放失败，降级浏览器语音: ${e?.name || ''} ${e?.message || e}`)
        await _fallbackSpeak(sentences[i])
      }
    }
    else { await _fallbackSpeak(sentences[i]) }
    if(cancelled()) return
  }
  } finally {
    window.removeEventListener('sx-news-cancel', onCancel)
    if (cancelled() && !runAbort.signal.aborted) runAbort.abort(new Error('speech ended'))
  }
}

// 统一播报：项4 优先让 NVDA 朗读（沿用盲人熟悉的声音），否则走自有 TTS 分句流式播放。
// manageWake=true（非主流程，如问候/道别）时自行暂停/恢复唤醒；主流程内传 false。
// skipNvda=true 跳过 NVDA 探测（启动问候/菜单等确定不走盲人屏幕阅读器的场景）
async function speakOut(text, manageWake=false, skipNvda=false){
  if(!text) return
  window.electron?.petDiag?.('speakOut ENTER text=' + text.slice(0, 60))
  text = humanReadableText(text)   // 先剥离 URL 再解码，避免读出 from_coordinate 等尾巴
  const requestId = ++speechRequestSeq
  const gen = ++speechGen
  petSpeechRequests.add(requestId)
  let claimed = true
  try {
    const result = await window.electron?.speechClaim?.(requestId, 'answer')
    claimed = result?.granted !== false
  } catch (_) { claimed = true }
  if (!claimed || gen !== speechGen || requestId !== speechRequestSeq || !petSpeechRequests.has(requestId)) {
    if (claimed) releasePetSpeechClaim(requestId)
    petSpeechRequests.delete(requestId)
    return
  }
  // 同窗口新播报也必须立即停掉旧句和旧预取；不能只等代次检查而让当前音频继续播。
  for(const oldId of petSpeechRequests){
    if(oldId === requestId) continue
    releasePetSpeechClaim(oldId)
    petSpeechRequests.delete(oldId)
  }
  if(speechAbort && !speechAbort.signal.aborted){
    try { speechAbort.abort(new Error('new pet speech')) } catch (_) {}
  }
  stopPetSpeechMedia()
  currentSpeechRequest = requestId
  // TTS 期间 KWS 已暂停；在实际开始播放前切换为仅停止词监听。
  // 只接受明确停止命令，其他语音/自我播报不会进入 Agent。
  if (!externalMainBusy && wake) {
    try { wake.resume('stop-only') } catch (_) {}
  }
  const isCurrent = () => gen === speechGen && requestId === speechRequestSeq
  let nvdaSpoken = false
  try {
    if(skipNvda){
      nvdaSpoken = false
      _nvdaState = false   // 顺便缓存，后续 60s 内不再探测
    } else {
      nvdaSpoken = await _tryNvda(text, requestId)
    }
    log(`[diag] speakOut nvdaSpoken=${nvdaSpoken} ctx=$r()?.state}`)
    if(nvdaSpoken && !isCurrent()){
      // 请求返回前已被停止/抢占，不能让迟到的 NVDA 朗读继续播放。
      try { fetch(API + '/voice/nvda-cancel', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({owner:'pet',request_id:requestId}) }).catch(()=>{}) } catch(_) {}
    }
    if(!isCurrent()) return
    if(nvdaSpoken){
      // NVDA 异步朗读：按字数估时长，等它大致读完再继续流程，
      // 避免主流程立刻进入下一轮录音、盖住 NVDA 正在说的话
      const hold = Math.min(15000, Math.max(1500, text.length * 220 + 600))
      const isNews = proactiveSpeechOwner === 'news'
      const startedEpoch = newsRunEpoch
      const startedAt = Date.now()
      while (Date.now() - startedAt < hold) {
        if (!isCurrent() || cancelRequested || (isNews && (newsRunCancelled || startedEpoch !== newsRunEpoch))) return
        await sleep(120)
      }
      return
    }
    await _speakStreaming(text, gen)
  }catch(e){ if(isCurrent()) log('speakOut err', e) }
  finally {
    const wasCurrent = isCurrent()
    if (nvdaSpoken) {
      const releaseOnly = wasCurrent && !cancelRequested
      try { fetch(API + '/voice/nvda-cancel', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({owner:'pet',request_id:requestId,release_only:releaseOnly}) }).catch(()=>{}) } catch(_) {}
    }
    if (petSpeechRequests.has(requestId)) {
      releasePetSpeechClaim(requestId)
      petSpeechRequests.delete(requestId)
    }
    if(currentSpeechRequest === requestId) currentSpeechRequest = 0
    if (wasCurrent) {
      // 播报结束后先收回停止词麦克风；是否恢复正常唤醒由外层 voiceBusy/finishVoiceRound 决定。
      if (wake && wake.mode === 'stop-only') {
        try { wake.pause() } catch (_) {}
      }
      if(manageWake && wake){ try{ wake.resume() }catch(_){} }
      if(speechAbort?.signal?.aborted) speechAbort = null
    }
  }
}

// 用真实音频能量驱动形象动作（比固定正弦自然得多）
async function playWithEnergy(blob, isCurrent = () => true){
  // ═══ 渲染进程侧：正常播放 + WebAudio 能量驱动口型 ═══
  const ctx = ensureAudioCtx()
  if(ctx && ctx.state === 'suspended'){
    await Promise.race([
      ctx.resume().catch(()=>{}),
      new Promise(r => setTimeout(r, 600)),
    ])
  }
  if(!isCurrent()) throw Object.assign(new Error('speech superseded'), { name: 'AbortError' })
  const useWebAudio = !!ctx && ctx.state === 'running'
  const url = URL.createObjectURL(blob)
  const audio = new Audio(url)
  currentAudio = audio
  audio.muted = false   // 渲染进程直接播放（不再静音）
  audio.volume = 1
  currentSpeechGain = null
  let src, an, speechGain, ct = null
  let frameId = 0
  let disposed = false
  try{
    // ═══ 双通道：audio 元素自己直接播（系统默认输出=Senary Audio 扬声器）+
    //     同时 createMediaElementSource 接 AnalyserNode 驱动口型，但不连 destination
    //     关键：Chrome 的 createMediaElementSource 会劫持 audio 元素的默认输出，
    //     所以必须手动把 WebAudio 图也连到 destination，并 setSinkId('') 确保走系统默认。
    //     之前无声就是因为 sinkId 还指向 ToDesk 虚拟声卡！
    window.electron?.petDiag?.('playWithEnergy DUAL-PATH blob='+blob.size)
    if(useWebAudio){
      window.electron?.petDiag?.('playWithEnergy useWebAudio=true ctx.state='+ctx?.state+' blob='+blob.size)
      src = ctx.createMediaElementSource(currentAudio)
      speechGain = ctx.createGain()
      speechGain.gain.value = 1
      currentSpeechGain = speechGain
      an = ctx.createAnalyser(); an.fftSize = 256
      src.connect(speechGain); speechGain.connect(an); an.connect(ctx.destination)
      // 强制 sinkId 重置到系统默认（用户已改成 Senary Audio 扬声器）
      try { await ctx.setSinkId(''); window.electron?.petDiag?.('sinkId reset ok') } catch(_) { window.electron?.petDiag?.('sinkId reset fail') }
    } else {
      window.electron?.petDiag?.('playWithEnergy NO-WEBAUDIO ctx.state='+ctx?.state+' blob='+blob.size)
    }
    const data = an ? new Uint8Array(an.fftSize) : null
    energyActive = true
    // 接管 transform：WebAudio 可用时暂停 CSS 说话动画，由音量包络驱动；
    // WebAudio 不可用时保留原有 CSS 说话动画（state=speaking 已添加），只是没有能量驱动。
    if(curImg && an){ curImg.classList.remove('anim-talk'); curImg.style.animation = 'none' }
    let smooth = 0
    let silentFrames = 0
    let warnedSilent = false
    const loop = ()=>{
      if(!an || disposed) return
      an.getByteTimeDomainData(data)
      let sum = 0
      for(let i=0;i<data.length;i++){ const v=(data[i]-128)/128; sum += v*v }
      let rms = Math.sqrt(sum / data.length)
      rms = Math.min(1, rms * 2.4)
      if(rms < 0.01){ silentFrames++ } else { silentFrames = 0 }
      // 约 1.5s 持续零能量：多半是输出设备/音频路由异常，落日志便于远程定位
      if(!warnedSilent && silentFrames > 90 && !audio.paused){
        warnedSilent = true
        log(`[audio] 播放中持续无音频能量 ctx=${ctx.state} dev=${ctx.sinkId || 'default'} duration=${audio.duration}`)
      }
      smooth = smooth * 0.55 + rms * 0.45            // 低通，避免抖动
      const scale = 1 + smooth * 0.13
      const ty = -smooth * 5
      if(curImg) curImg.style.transform = `translateY(${ty}px) scale(${scale})`
      frameId = requestAnimationFrame(loop)
      rafId = frameId
    }
    loop()
    await new Promise((resolve, reject)=>{
      let settled = false
      const done = () => {
        if (settled) return
        settled = true
        if (resolveCurrentAudioEnd === done) resolveCurrentAudioEnd = null
        resolve()
      }
      resolveCurrentAudioEnd = done
      audio.onended = done
      audio.onerror = () => {
        if (settled) return
        settled = true
        window.electron?.petDiag?.('audio.onerror code='+audio.error?.code+' msg='+audio.error?.message)
        if (resolveCurrentAudioEnd === done) resolveCurrentAudioEnd = null
        reject(audio.error || new Error('audio element error'))
      }
      window.electron?.petDiag?.('audio.play() called paused='+audio.paused+' muted='+audio.muted+' volume='+audio.volume+' duration='+audio.duration)
      audio.play().then(() => {
        window.electron?.petDiag?.('audio.play() RESOLVED paused='+audio.paused+' currentTime='+audio.currentTime)
      }).catch(e => { window.electron?.petDiag?.('audio.play() REJECTED '+e?.name+' '+e?.message); reject(e) })
      setTimeout(() => {
        window.electron?.petDiag?.('play 100ms后 paused='+audio.paused+' currentTime='+audio.currentTime+' ended='+audio.ended)
      }, 1500)
      // 全局取消或当前新闻轮次取消时立即结束，不再等音频自然播完。
      ct = setInterval(()=>{
        if(cancelRequested || (proactiveSpeechOwner === 'news' && newsRunCancelled)){
          try{ audio.pause() }catch(_){}
          done()
        }
      }, 120)
    })
  }finally{
    if(ct) clearInterval(ct)
    disposed = true
    cancelAnimationFrame(frameId)
    // 旧句被新播报替换时，不得复位新句形象或清空新 audio 句柄。
    if(currentAudio === audio){
      energyActive = false
      resetImgStyle()
      currentAudio = null
      currentSpeechGain = null
    }
    try { src?.disconnect() } catch(_) {}
    try { speechGain?.disconnect() } catch(_) {}
    try { an?.disconnect() } catch(_) {}
    URL.revokeObjectURL(url)
  }
}

function cleanupMedia(){
  cancelAnimationFrame(rafId)
  // 先释放等待中的 playWithEnergy，避免 currentAudio 被置空后 onended 永远不来。
  try { resolveCurrentAudioEnd?.() } catch(_) {}
  resolveCurrentAudioEnd = null
  try{ if(mediaRecorder && mediaRecorder.state !== 'inactive') mediaRecorder.stop() }catch(_){}
  if(currentAudio){ try{ currentAudio.pause() }catch(_){} currentAudio = null }
  currentSpeechGain = null
  try{ if(typeof window !== 'undefined' && window.speechSynthesis) window.speechSynthesis.cancel() }catch(_){}
  energyActive = false
}

function sleep(ms){ return new Promise(r=>setTimeout(r, ms)) }

// ── 项3/项2 测试入口（仅开发模式或 VOICE_CALENDAR_TEST_API=1）────────
// 自测自动运行另需 VOICE_CALENDAR_SELFTEST=1；普通正式构建不安装 window.__petTest。
// 桌宠 console 会被主进程转发到 crash.log，所以结果不开 DevTools 也能看。
function setupTestHarness(){
  // 正式安装包默认不暴露可注入 ASR、驱动页面状态或操作 TTS 的 window.__petTest。
  // Vite 开发模式保留；独立 UAT 必须显式设置 VOICE_CALENDAR_TEST_API=1。
  const testApiEnabled = import.meta.env.DEV ||
    (window.electron?.petTestApiEnabled ? window.electron.petTestApiEnabled() : false)
  if(!testApiEnabled) return
  // 观测唤醒暂停/恢复（项2 断言用）：包装一层打日志，不改变行为
  if(wake){
    const _p = wake.pause.bind(wake), _r = wake.resume.bind(wake)
    wake.pause = function(){ _tlog('wake.pause() 调用 mode=', wake.mode); return _p() }
    wake.resume = function(mode){ _tlog('wake.resume() 调用 mode=', mode || 'wake'); return _r(mode) }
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
    pageState: () => ({ pageActive, navigating, voiceBusy, inRecording, externalMainBusy, continuePending: !!continueTimer, wakeMode: wake?.mode, wakeState: wake?.state?.value }),
    showBubble: (text) => showBubble(text, 0),
    hideBubble: () => hideBubble(),
    enterTestPage: () => onPageEntered({ page: 'train12306', greeting: '', navigating: false }),
    finishTestRound: () => finishVoiceRound(),
    cancel: () => cancelVoiceFlow(),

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
    /** 测试：免麦注入一条高置信度 ASR 并走完整语音流程（配合 CDP mock fetch 验证流式气泡/取消，不调真实付费 LLM） */
    injectText(text){
      _testEvents.length = 0
      if (voiceBusy) { _tlog('injectText SKIP：voiceBusy=true'); return false }
      _injectedAsr = [{ text: String(text || '测试'), confidence: 0.95 }]
      _tlog('注入 ASR(高置信度) 并启动语音流程 text=', text)
      startVoiceFlow()
      return true
    },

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

    /** 播报期间仅监听停止词，结束后恢复正常唤醒。 */
    async wakeSpeak(text){
      if (voiceBusy) { _tlog('项2 wakeSpeak SKIP：voiceBusy=true'); return false }
      cancelRequested = false   // 独立播报探针不继承上一轮人工取消标记
      const t0 = _testEvents.length
      let stopModeObserved = false
      const observer = setInterval(() => {
        if (wake?.mode === 'stop-only') stopModeObserved = true
      }, 40)
      _tlog('项2 speakOut(manageWake=true) 开始')
      try { await speakOut(String(text || '声行自检播报，期间只监听停止词'), true) }
      catch (e) { _tlog('项2 speakOut 异常:', e && e.message) }
      finally { clearInterval(observer) }
      const resumedWake = wake?.mode === 'wake' && wake?.state?.value === 'listening'
      _tlog('项2 speakOut 结束 stopModeObserved=', stopModeObserved, 'resumedWake=', resumedWake)
      return !!(stopModeObserved && resumedWake)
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
