// composables/useSpeech.js
// 浏览器语音合成。中文音色异步加载，需监听 voiceschanged 兜底。
export function useSpeech() {
  const supported = typeof window !== 'undefined' && 'speechSynthesis' in window
  let zhVoice = null

  function pickVoice() {
    if (!supported) return
    const voices = window.speechSynthesis.getVoices()
    zhVoice = voices.find(v => /zh|cmn|Chinese/i.test(v.lang)) || null
  }

  if (supported) {
    pickVoice()
    // 首次 getVoices() 可能为空，列表就绪后再挑一次
    window.speechSynthesis.onvoiceschanged = pickVoice
  }

  function speak(text) {
    if (!supported || !text) return
    try {
      const u = new SpeechSynthesisUtterance(text)
      u.lang = 'zh-CN'
      if (zhVoice) u.voice = zhVoice
      u.rate = 1
      window.speechSynthesis.cancel()   // 打断上一条，避免排队堆积
      window.speechSynthesis.speak(u)
    } catch { /* 不支持则静默 */ }
  }

  return { supported, speak }
}
