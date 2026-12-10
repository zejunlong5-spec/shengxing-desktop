// composables/useSpeech.js
// 优先播放后端 TTS（DashScope qwen3-tts）音频；失败时回退浏览器语音合成。
// Electron 在 Windows 上 speechSynthesis 常拿不到中文音色，所以后端音频是主路径。
import { synthesizeSpeech, tryNvdaSpeak } from '../api'
import { useSettingsStore } from '../stores/settings'
import { humanizeSpeech } from '../utils/humanizeSpeech'
import { decodePct } from '../utils/text'

let currentAudio = null
let currentUrl = null
// 朗读代次：连点/并发调用 speak 时，后端 TTS 有几百毫秒 await 窗口，
// 期间 currentAudio 还是 null，入口 stopAudio() 拦不住第二次调用，
// 会导致两个音频同时播放（重音）。每次 speak 递增代次，旧调用在
// await 之后发现自己已不是最新代次就丢弃结果、不再播放。
let speakToken = 0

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
function scheduleResumeWake(delay) {
  if (wakeResumeTimer) clearTimeout(wakeResumeTimer)
  wakeResumeTimer = setTimeout(resumeWake, delay)
}

function stopAudio() {
  if (currentAudio) {
    try { currentAudio.pause() } catch { /* ignore */ }
    currentAudio.onended = null
    currentAudio = null
  }
  if (currentUrl) {
    try { URL.revokeObjectURL(currentUrl) } catch { /* ignore */ }
    currentUrl = null
  }
  // 被打断/停止时也要恢复唤醒，避免一直处于暂停态
  resumeWake()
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
  function browserSpeak(text, onEnd) {
    if (!hasSynth || !text) { onEnd && onEnd(); return }
    try {
      const u = new SpeechSynthesisUtterance(text)
      u.lang = 'zh-CN'
      if (zhVoice) u.voice = zhVoice
      u.rate = 1
      const finish = () => { onEnd && onEnd() }
      u.onend = finish
      u.onerror = finish
      window.speechSynthesis.cancel()   // 打断上一条，避免排队堆积
      window.speechSynthesis.speak(u)
    } catch { onEnd && onEnd() }
  }

  /**
   * 朗读文本。先请求后端 TTS 返回音频 Blob 播放；失败再退回浏览器语音。
   * onEnd 在音频真正播放结束（或失败）时回调，用于播报后续听下一轮。
   */
  async function speak(text, voice, onEnd) {
    text = decodePct(text)   // 统一兜底解码，覆盖全部朗读路径与桌宠头顶气泡
    // ① 人话化朗读：把时间/日期/金额/车次转成自然口语（开关控制，标准模式默认关）
    try {
      const st = useSettingsStore()
      if (st && st.ttsHumanize) text = humanizeSpeech(text)
    } catch { /* Pinia 未就绪时跳过，不影响朗读 */ }
    if (!text) { onEnd && onEnd(); return }
    // 领取本次朗读代次；后续 await 后若已被更新的 speak 取代，则丢弃结果不再播放
    const myToken = ++speakToken
    const isLatest = () => speakToken === myToken
    // 朗读文本同步到桌宠头顶气泡（仅 Electron 环境有 window.electron）
    try { if (isLatest()) window.electron?.petShowBubble?.(text) } catch { /* ignore */ }
    stopAudio()
    try { window.speechSynthesis?.cancel() } catch { /* ignore */ }
    // 项2：播报期间暂停桌宠唤醒，结束（或被打断）时恢复
    holdWake()
    // 被取代时也要回调 onEnd（串行播报链据此 resolve），但不恢复唤醒——最新那次仍在播
    const superseded = () => { onEnd && onEnd() }
    const done = () => { if (isLatest()) resumeWake(); onEnd && onEnd() }

    // 0) NVDA 屏幕阅读器优先：盲人用户用熟悉的 NVDA 语音，就不再播自有音频
    try {
      const r = await tryNvdaSpeak(text)
      if (!isLatest()) { superseded(); return }
      if (r && r.data && r.data.spoken) {
        // NVDA 异步朗读：按字数估时长，到时再恢复唤醒并回调 onEnd，
        // 避免调用方立刻续听/衔接下一句，盖住 NVDA 正在读的内容
        const hold = Math.min(15000, Math.max(1500, text.length * 220 + 600))
        scheduleResumeWake(hold)
        setTimeout(() => { if (isLatest()) resumeWake(); onEnd && onEnd() }, hold)
        return
      }
    } catch { /* NVDA 不可用 → 走正常 TTS */ }

    // 1) 后端 TTS（主路径）
    try {
      const blob = await synthesizeSpeech(text, voice)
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
        currentAudio = audio
        audio.onended = () => { if (isLatest()) { stopAudio(); done() } }
        audio.onerror = () => { if (isLatest()) { stopAudio(); browserSpeak(text, done) } else { done() } }
        await audio.play()
        return
      }
    } catch { /* 后端不可用 → 浏览器兜底 */ }

    // 2) 浏览器语音（兜底）
    if (!isLatest()) { superseded(); return }
    browserSpeak(text, done)
  }

  // stop 推进代次，让仍在 await 的在途请求也失效，避免「点了停止，稍后又播出来」
  const stop = () => { ++speakToken; stopAudio() }
  return { supported, speak, stop }
}
