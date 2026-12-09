// composables/useSpeech.js
// 优先播放后端 TTS（DashScope qwen3-tts）音频；失败时回退浏览器语音合成。
// Electron 在 Windows 上 speechSynthesis 常拿不到中文音色，所以后端音频是主路径。
import { synthesizeSpeech } from '../api'

let currentAudio = null
let currentUrl = null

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
    if (!text) { onEnd && onEnd(); return }
    // 朗读文本同步到桌宠头顶气泡（仅 Electron 环境有 window.electron）
    try { window.electron?.petShowBubble?.(text) } catch { /* ignore */ }
    stopAudio()
    try { window.speechSynthesis?.cancel() } catch { /* ignore */ }

    // 1) 后端 TTS（主路径）
    try {
      const blob = await synthesizeSpeech(text, voice)
      const isAudio = blob instanceof Blob && blob.type && blob.type.startsWith('audio')
      if (isAudio) {
        currentUrl = URL.createObjectURL(blob)
        const audio = new Audio(currentUrl)
        currentAudio = audio
        audio.onended = () => { stopAudio(); onEnd && onEnd() }
        audio.onerror = () => { stopAudio(); browserSpeak(text, onEnd) }
        await audio.play()
        return
      }
    } catch { /* 后端不可用 → 浏览器兜底 */ }

    // 2) 浏览器语音（兜底）
    browserSpeak(text, onEnd)
  }

  return { supported, speak, stop: stopAudio }
}
