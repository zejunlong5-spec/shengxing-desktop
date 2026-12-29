// composables/useSpeech.js
// 优先播放后端 TTS（DashScope qwen3-tts）音频；失败时回退浏览器语音合成。
// Electron 在 Windows 上 speechSynthesis 常拿不到中文音色，所以后端音频是主路径。
import { synthesizeSpeech, tryNvdaSpeak, cancelNvdaSpeech } from '../api'
import { useSettingsStore, speechVolumeScale } from '../stores/settings'
import { humanizeSpeech } from '../utils/humanizeSpeech'
import { decodePct, stripMarkdownLinkTargets, stripUrls, stripMarkers, humanReadableText } from '../utils/text'
import { ref } from 'vue'

let currentAudio = null
let currentUrl = null
// 当前实际播放/等待中的结束结算。替换或停止时必须恰好调用一次，
// 否则网页朗读的串行 Promise 会永久 pending。
let activeEnd = null
let activeTimer = null
// 朗读代次：连点/并发调用 speak 时，后端 TTS 有几百毫秒 await 窗口，
// 期间 currentAudio 还是 null，入口 stopAudio() 拦不住第二次调用，
// 会导致两个音频同时播放（重音）。每次 speak 递增代次，旧调用在
// await 之后发现自己已不是最新代次就丢弃结果、不再播放。
let speakToken = 0
// IPC 认领阶段的请求代次：旧请求即使在 await speechClaim，也不能在新请求之后开口。
let speechRequestSeq = 0
let latestAnswerRequest = 0
let latestContextRequest = 0
let speechCancelSeq = 0
const speechClaims = new Map()
const activeAnswerRequests = new Set()
const mainSpeechRequests = new Set()
let latestMainSpeechRequest = 0
const installedPreemptApis = new WeakSet()
// 合成等待、音频播放和浏览器兜底期间均为 true；供停止口令判断是否在朗读。
const speaking = ref(false)

function releaseSpeechClaim(requestId) {
  if (!requestId) return
  try { window.electron?.speechRelease?.(requestId) } catch { /* ignore */ }
}

function installPreemptListener() {
  const api = typeof window !== 'undefined' ? window.electron : null
  if (!api?.onMainSpeechPreempt || installedPreemptApis.has(api)) return
  installedPreemptApis.add(api)
  api.onMainSpeechPreempt((requestId) => {
    // 只处理最新且仍在等待认领/合成/播放的请求；旧通知不能停掉后发起的新回复。
    if (requestId != null && (requestId !== latestMainSpeechRequest || !mainSpeechRequests.has(requestId))) return
    latestMainSpeechRequest = 0
    const previousToken = speakToken
    ++speakToken
    ++speechRequestSeq
    ++speechCancelSeq
    latestAnswerRequest = 0
    latestContextRequest = 0
    speaking.value = false
    if (previousToken > 0) notifyPetBubbleHide(previousToken)
    try { window.speechSynthesis?.cancel() } catch { /* ignore */ }
    // 发一次 wake-resume 清除桌宠的 externalMainBusy；桌宠收到时若仍在播报/录音，
    // 会自行跳过开麦，等本轮 finishVoiceRound 再恢复，不会与自己的声音重叠。
    wakeHeld = true
    stopAudio(true, true, 'external')
    for (const [token, claim] of speechClaims) {
      releaseSpeechClaim(claim.requestId)
      speechClaims.delete(token)
    }
    for (const pendingId of mainSpeechRequests) releaseSpeechClaim(pendingId)
    mainSpeechRequests.clear()
    activeAnswerRequests.clear()
  })
}

async function claimSpeech(requestId, kind) {
  try {
    const result = await window.electron?.speechClaim?.(requestId, kind)
    return { granted: result?.granted !== false }
  } catch {
    // 浏览器/旧主进程没有仲裁通道时，仍保留 renderer 内的代次互斥。
    return { granted: true }
  }
}

function getSpeechVolume() {
  try { return speechVolumeScale(useSettingsStore().speechVolume) } catch { return 1 }
}

// 设置滑块拖动时，无需等下一句即可听到当前音量变化。
if (typeof window !== 'undefined') {
  window.addEventListener('sx-speech-volume', (event) => {
    if (currentAudio) currentAudio.volume = getSpeechVolume()
  })
}

// 项2：任何 TTS 播报期间暂停桌宠唤醒，防止「小伴」被自己的声音吵醒。
// 用模块级状态统一管理所有调用方（聊天/提醒/读屏/日程面板），避免重复暂停/恢复打架。
let wakeHeld = false
let wakeResumeTimer = null
function holdWake() {
  if (wakeResumeTimer) { clearTimeout(wakeResumeTimer); wakeResumeTimer = null }
  if (!wakeHeld) {
    wakeHeld = true
    try { window.electron?.petWakePause?.() } catch { /* ignore */ }
  }
}
function resumeWake() {
  if (wakeResumeTimer) { clearTimeout(wakeResumeTimer); wakeResumeTimer = null }
  if (wakeHeld) {
    wakeHeld = false
    try { window.electron?.petWakeResume?.() } catch { /* ignore */ }
  }
}
// 朗读结束后通知桌宠收起对应气泡；token 防止旧朗读的结束通知误关新内容。
function notifyPetBubbleHide(token) {
  try { window.electron?.petHideBubble?.(token) } catch { /* ignore */ }
}
function notifyPetBubbleShow(text, token) {
  try {
    // 头顶气泡不展示一串长 URL 或 Markdown 空链接；正文与聊天窗保持一致。
    const visible = humanReadableText(text).trim()
    if (visible) window.electron?.petShowBubble?.(visible, token)
  } catch { /* ignore */ }
}
function stopAudio(resumeWakeAfter = true, settleEnd = true, reason = 'interrupted') {
  const end = activeEnd
  if (settleEnd) activeEnd = null
  if (activeTimer) { clearTimeout(activeTimer); activeTimer = null }
  if (wakeResumeTimer) { clearTimeout(wakeResumeTimer); wakeResumeTimer = null }
  if (currentAudio) {
    const audio = currentAudio
    currentAudio = null
    // 先解除事件关联，避免 pause/error 重入；旧队列仍由 end() 结算一次。
    audio.onended = null
    audio.onerror = null
    try { audio.pause() } catch { /* ignore */ }
  }
  if (currentUrl) {
    try { URL.revokeObjectURL(currentUrl) } catch { /* ignore */ }
    currentUrl = null
  }
  if (settleEnd && end) {
    try { end(false, reason) } catch { /* caller callback must not break interruption */ }
  }
  // 切换到新播报时由新请求继续持有暂停；完全停止/播放结束才恢复唤醒。
  if (resumeWakeAfter) resumeWake()
}

export function useSpeech() {
  const supported = typeof window !== 'undefined' &&
    (typeof Audio !== 'undefined' || 'speechSynthesis' in window)

  // ---- 浏览器语音兜底 ----
  let zhVoice = null
  const hasSynth = typeof window !== 'undefined' && 'speechSynthesis' in window
  function pickVoice() {
    if (!hasSynth) return
    const voices = window.speechSynthesis.getVoices()
    zhVoice = voices.find(v => /zh|cmn|Chinese/i.test(v.lang)) || null
  }
  if (hasSynth) {
    pickVoice()
    window.speechSynthesis.onvoiceschanged = pickVoice
  }
  function browserSpeak(text, onEnd, isCurrent = () => true) {
    if (!hasSynth || !text) { onEnd && onEnd(); return }
    let finished = false
    const finish = () => {
      if (finished) return
      finished = true
      if (!isCurrent()) return   // 旧 utterance 的迟到回调不能结束新朗读
      onEnd && onEnd()
    }
    try {
      const u = new SpeechSynthesisUtterance(text)
      u.lang = 'zh-CN'
      if (zhVoice) u.voice = zhVoice
      u.rate = (() => {
        // 浏览器语音兜底也尊重朗读语速设置（后端不可用时）
        try {
          const m = { '-25%': 0.75, '+0%': 1, '+25%': 1.25, '+50%': 1.5, '+75%': 1.75, '+100%': 2 }
          return m[localStorage.getItem('tts_rate') || '+0%'] ?? 1
        } catch { return 1 }
      })()
      u.volume = getSpeechVolume()
      u.onend = finish
      u.onerror = finish
      window.speechSynthesis.cancel()   // 打断上一条，避免排队堆积
      window.speechSynthesis.speak(u)
    } catch { finish() }
  }

  /**
   * 朗读文本。先请求后端 TTS 返回音频 Blob 播放；失败再退回浏览器语音。
   * onEnd 在音频真正播放结束（或失败）时回调，用于播报后续听下一轮。
   */
  async function speak(text, voice, onEnd, options = {}) {
    // 先移除原始 URL 再解码，避免 %29 变成 ')' 后把链接尾巴留在朗读里。
    text = decodePct(stripUrls(stripMarkdownLinkTargets(text)))
    // 朗读文本可能含仅用于停顿的逗号；气泡默认使用去掉【】的书面原文。
    const bubbleText = stripMarkers(humanReadableText(options.bubbleText ?? text))
    // ① 人话化朗读：把时间/日期/金额/车次转成自然口语（开关控制，标准模式默认关）
    try {
      const st = useSettingsStore()
      if (st && st.ttsHumanize) text = humanizeSpeech(text)
    } catch { /* Pinia 未就绪时跳过，不影响朗读 */ }
    if (!text) { onEnd && onEnd(); return }
    // 纯标点/符号没有可发音内容，后端会快速 400、浏览器语音也只会静默，直接结束
    if (!/[\p{L}\p{N}]/u.test(String(text))) { onEnd && onEnd(); return }
    // 普通回复立即领取代次，使旧 TTS 的在途请求失效。自动位置介绍则先申请，
    // 若桌宠/简报正在播报就直接跳过，不能先作废主窗口当前回复。
    const requestId = ++speechRequestSeq
    const kind = options.kind || 'answer'
    if (kind === 'answer') latestAnswerRequest = requestId
    else if (activeAnswerRequests.size > 0) {
      try { onEnd?.({ interrupted: true, reason: 'busy' }) } catch { /* consumer callback */ }
      return
    } else latestContextRequest = requestId
    latestMainSpeechRequest = requestId
    mainSpeechRequests.add(requestId)
    const cancelVersion = speechCancelSeq
    let myToken = kind === 'context' ? 0 : ++speakToken
    if (kind === 'answer') activeAnswerRequests.add(requestId)
    const releaseAnswerActivity = () => { activeAnswerRequests.delete(requestId) }
    const isLatest = () => myToken > 0 && speakToken === myToken
    installPreemptListener()
    const claim = await claimSpeech(requestId, kind)
    const claimObsolete = kind === 'context'
      ? (latestContextRequest !== requestId || latestAnswerRequest > requestId)
      : (latestAnswerRequest !== requestId || !isLatest())
    if (cancelVersion !== speechCancelSeq || claimObsolete || !claim.granted) {
      if (claim.granted) releaseSpeechClaim(requestId)
      releaseAnswerActivity()
      mainSpeechRequests.delete(requestId)
      try { onEnd?.({ interrupted: true, reason: !claim.granted ? 'busy' : 'superseded' }) } catch { /* consumer callback */ }
      return
    }
    if (kind === 'context') myToken = ++speakToken
    speechClaims.set(myToken, { requestId })
    speaking.value = true
    // 先显示文字再合成音频，避免 TTS 等待期间“只有思考、没有回答气泡”。
    // silent 仅用于桌宠自身已经 showBubble 的独立播放链路（若以后复用）。
    if (options.syncPetBubble !== false) notifyPetBubbleShow(bubbleText, myToken)
    let settled = false
    let usedNvda = false
    const finishOnce = (notifyPet = false, reason = 'ended') => {
      if (settled) return
      settled = true
      if (activeEnd === finishOnce) activeEnd = null
      if (isLatest() && activeTimer) {
        clearTimeout(activeTimer)
        activeTimer = null
      }
      if (notifyPet) notifyPetBubbleHide(myToken)
      if (isLatest()) speaking.value = false
      const ownedClaim = speechClaims.get(myToken)
      if (ownedClaim) {
        releaseSpeechClaim(ownedClaim.requestId)
        speechClaims.delete(myToken)
      }
      releaseAnswerActivity()
      mainSpeechRequests.delete(requestId)
      if (usedNvda) {
        try { void cancelNvdaSpeech('main', requestId, reason === 'ended').catch(() => {}) } catch { /* ignore */ }
      }
      try { onEnd?.({ interrupted: reason !== 'ended', reason }) } catch { /* consumer callback */ }
    }
    // 朗读文本同步到桌宠头顶气泡（仅 Electron 环境有 window.electron）。
    // 气泡不在固定秒数后消失，而是由本次朗读的 token 在真正结束时通知桌宠收起。
    // 先保存并移除旧所有权，再登记本次请求；绝不能把新 finishOnce 当旧回调立即执行。
    const previousEnd = activeEnd
    const previousAudio = currentAudio
    const previousUrl = currentUrl
    activeEnd = null
    currentAudio = null
    currentUrl = null
    if (activeTimer) { clearTimeout(activeTimer); activeTimer = null }
    if (wakeResumeTimer) { clearTimeout(wakeResumeTimer); wakeResumeTimer = null }
    if (previousAudio) {
      previousAudio.onended = null
      previousAudio.onerror = null
      try { previousAudio.pause() } catch { /* ignore */ }
    }
    if (previousUrl) {
      try { URL.revokeObjectURL(previousUrl) } catch { /* ignore */ }
    }
    activeEnd = finishOnce
    if (previousEnd) {
      try { previousEnd(false, 'superseded') } catch { /* old queue continuation must not break new speech */ }
    }
    try { window.speechSynthesis?.cancel() } catch { /* ignore */ }
    // 项2：播报期间暂停桌宠唤醒，结束（或被打断）时恢复
    holdWake()
    // 被取代时也要回调 onEnd（串行播报链据此 resolve），但不恢复唤醒——最新那次仍在播。
    // 旧 token 的关闭通知会被桌宠忽略，不会关掉新朗读的气泡。
    const superseded = () => {
      if (isLatest()) return
      notifyPetBubbleHide(myToken)
      finishOnce(false, 'superseded')
    }
    const done = () => {
      if (isLatest()) {
        notifyPetBubbleHide(myToken)
        resumeWake()
      }
      finishOnce()
    }
    // 0) NVDA 屏幕阅读器优先：盲人用户用熟悉的 NVDA 语音，就不再播自有音频
    try {
      // NVDA 是优先探测通道；后端冷启动/未安装时静默进入 TTS，不把探测失败变成弹窗。
      const r = await tryNvdaSpeak(text, 'main', requestId, { silent: true })
      if (r?.data?.spoken) {
        usedNvda = true
        // 停止/抢占发生在 NVDA 请求途中：响应到达后必须立即取消，不能再开始朗读。
        if (!isLatest()) {
          try { void cancelNvdaSpeech('main', requestId, false).catch(() => {}) } catch { /* ignore */ }
        }
      }
      if (!isLatest()) { superseded(); return }
      if (r && r.data && r.data.spoken) {
        // NVDA 异步朗读：按字数估时长，到时再恢复唤醒并回调 onEnd，
        // 避免调用方立刻续听/衔接下一句，盖住 NVDA 正在读的内容
        const hold = Math.min(15000, Math.max(1500, text.length * 220 + 600))
        activeTimer = setTimeout(() => {
          activeTimer = null
          done()
        }, hold)
        return
      }
    } catch { /* NVDA 不可用 → 走正常 TTS */ }

    // 1) 后端 TTS（主路径）
    try {
      // 合成失败由下方浏览器语音兜底；不能每次自动问候都弹“网络异常”。
      const blob = options.preferLocal
        ? await synthesizeSpeech(text, voice, { silent: true }, { preferLocal: true })
        : await synthesizeSpeech(text, voice, { silent: true })
      if (!isLatest()) { superseded(); return }   // 连点时旧请求已过期，丢弃不播
      const isAudio = blob instanceof Blob && blob.type && blob.type.startsWith('audio') && blob.size > 1024
      if (!isAudio && blob instanceof Blob && blob.size > 0 && blob.size <= 1024) {
        // 后端返回过短音频（如脱离桌面会话时 SAPI 只写了 WAV 头的 46 字节空音频），
        // 视为无效，不播放静音，改走浏览器语音兜底
        console.warn('[useSpeech] 后端返回过短音频(' + blob.size + 'B)，视为无效，回退浏览器语音')
      }
      if (isAudio) {
        const url = URL.createObjectURL(blob)
        if (!isLatest()) { try { URL.revokeObjectURL(url) } catch { /* ignore */ }; superseded(); return }
        currentUrl = url
        const audio = new Audio(url)
        audio.volume = getSpeechVolume()
        currentAudio = audio
        let fallbackStarted = false
        const startBrowserFallback = () => {
          if (fallbackStarted || !isLatest()) return
          fallbackStarted = true
          browserSpeak(text, done, isLatest)
        }
        audio.onended = () => {
          if (currentAudio !== audio) return
          currentAudio = null
          if (currentUrl) {
            try { URL.revokeObjectURL(currentUrl) } catch { /* ignore */ }
            currentUrl = null
          }
          done()
        }
        audio.onerror = () => {
          // 被新朗读/stopAudio 替换的旧音频，其 pause/error 不得停止当前音频或启动旧兜底。
          if (currentAudio !== audio || !isLatest()) return
          currentAudio = null
          if (currentUrl) {
            try { URL.revokeObjectURL(currentUrl) } catch { /* ignore */ }
            currentUrl = null
          }
          // 保留 activeEnd=finishOnce：浏览器兜底仍属于同一次朗读，不能提前解锁队列。
          startBrowserFallback()
        }
        try {
          await audio.play()
        } catch {
          // play() 拒绝后仍可能已被新代次替换；旧请求不得启动浏览器兜底。
          if (!isLatest()) { superseded(); return }
          if (currentAudio === audio) currentAudio = null
          startBrowserFallback()
        }
        return
      }
    } catch { /* 后端不可用或播放被中断 → 仅在仍为最新请求时兜底 */ }

    // 2) 浏览器语音（兜底）
    if (!isLatest()) { superseded(); return }
    browserSpeak(text, done, isLatest)
  }

  // stop 推进代次，让仍在 await 的在途请求也失效，避免「点了停止，稍后又播出来」
  const stop = () => {
    const previousToken = speakToken
    ++speakToken
    ++speechRequestSeq
    ++speechCancelSeq
    latestMainSpeechRequest = 0
    if (previousToken > 0) notifyPetBubbleHide(previousToken)
    try { window.speechSynthesis?.cancel() } catch { /* ignore */ }
    speaking.value = false
    stopAudio()
    for (const pendingId of mainSpeechRequests) releaseSpeechClaim(pendingId)
    mainSpeechRequests.clear()
    activeAnswerRequests.clear()
    latestAnswerRequest = 0
    latestContextRequest = 0
  }
  return { supported, speak, stop, speaking }
}
