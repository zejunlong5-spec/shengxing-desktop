// composables/usePageReader.js
// 读任意网页：agent 标记 read_pages → 主进程内嵌浏览器加载+Readability 提取
// → 前端调后端 LLM 提炼 2~4 个【】要点 → 朗读；支持「继续/下一段/不念了」本地指令。
// 主进程（main.cjs）维护 readerWindow 与分段进度，本模块只负责触发与朗读。
import { summarizePage } from '../api'
import { markersToSpeech } from '../utils/text'

/**
 * @param {object} opts
 * @param {(text,voice,onEnd)=>void} opts.speak  朗读函数（useSpeech().speak）
 * @param {()=>void} [opts.stop]                  停止朗读
 * @param {(role,text)=>void} [opts.pushMsg]     把文本显示到聊天 UI（桌宠无 UI 可不传）
 */
export function usePageReader({ speak, stop, pushMsg, canSpeak }) {
  let active = false
  let activeSessionId = null
  // 每次暂停/停用都会推进世代；网络总结返回后，旧世代不能再排队朗读。
  let runToken = 0
  let currentText = ''   // 当前段文本，供「再读一遍」
  let fullText = ''      // 阅读器返回的全文（截断），供补充提炼
  let lastSummary = ''   // 已说过的内容，补充时传给后端避开重复
  let supplementCount = 0
  let speakChain = Promise.resolve()   // 播报串行队列，flush() 可等全部播完

  // 串行播报：每次朗读排进 speakChain，finish 在 speak 回调/兜底时触发，resolve 队列
  function doSpeak(text, onEnd, token = runToken, sessionId = null) {
    const t = (text || '').trim()
    speakChain = speakChain.then(() => new Promise((resolve) => {
      if (!t) { try { onEnd && onEnd() } catch (_) {} resolve(); return }
      let done = false
      const finish = (endState) => {
        if (done) return
        done = true
        // 作废已经排入队列的后续段落；onEnd 也会收到中断状态，不能再追加提示。
        if (endState?.interrupted && token === runToken) runToken += 1
        try { onEnd?.(endState) } catch (_) {}
        resolve()
      }
      // 即使已经离开页面，也把要点保留在发起会话里；只是不再自动出声。
      pushMsg?.('assistant', text, [], sessionId)
      const speechAllowed = token === runToken && canSpeak?.() !== false
      if (!speechAllowed) { finish({ interrupted: true, reason: 'inactive' }); return }
      try { speak?.(markersToSpeech(text), undefined, finish, { bubbleText: text }) } catch (_) { finish() }
    }))
    return speakChain
  }

  function say(text, token = runToken, sessionId = null) {
    return doSpeak(text, undefined, token, sessionId)
  }

  /** 本地拦截阅读器语音指令；命中则处理并返回 true（调用方不再走 agent）。 */
  function tryHandleCommand(raw, sessionId = null) {
    if (!active) return false
    const text = (raw || '').trim()
    if (/^(继续|接着|往下|下一段|再读|还有呢|后面|然后呢)/.test(text)) {
      nextSegment(sessionId || activeSessionId); return true
    }
    if (/^(不念了|停止|闭嘴|别读了|停下|不用读了)/.test(text)) {
      // 先作废旧任务，再用新令牌只播这一句确认；旧队列里的后续段落不会再出声。
      runToken += 1
      active = false
      stop?.()
      try { window.electron?.closeReader?.() } catch { /* ignore */ }
      say('好的，不念了。', runToken, sessionId)
      return true
    }
    if (/^(再读一遍|重读|重复|再说一遍)/.test(text)) {
      if (currentText) doSpeak(currentText, undefined, runToken, sessionId || activeSessionId)
      return true
    }
    return false
  }

  /** 收到 agent 返回的 read_pages 后调用：打开页面 → 总结 → 朗读要点。 */
  async function handleReadPages(readPages, sessionId = null) {
    if (!readPages || !readPages.length) return
    const token = ++runToken
    if (!window.electron?.readPage) {
      say('当前环境不支持网页朗读。', token, sessionId); return
    }
    const url = readPages[0]
    active = true
    activeSessionId = sessionId
    pushMsg?.('assistant', '好的，我打开页面读给你听……', [], sessionId)

    let res
    try {
      res = await window.electron.readPage(url)
    } catch (e) {
      active = false
      say('阅读器出了点问题，没能打开页面。', token, sessionId); return
    }
    if (token !== runToken) return
    if (!res || !res.ok) {
      active = false
      say(res?.error || '这个页面读不了，你可以换个页面试试。', token, sessionId); return
    }

    // 只念 LLM 整合后的关键解读，绝不逐段念原文
    fullText = res.text || res.segment || ''
    lastSummary = ''
    supplementCount = 0
    let summary = ''
    try {
      const sum = await summarizePage(fullText)
      summary = sum?.data?.reply || sum?.reply || ''
    } catch { /* 总结失败 → 读首段兜底 */ }
    const toSpeak = summary || res.segment || ''
    lastSummary = toSpeak
    currentText = toSpeak
    doSpeak(toSpeak, () => {
      const hint = '要点就这些。想多了解一些细节，可以说「继续」。'
      doSpeak(hint, undefined, token, sessionId)
    }, token, sessionId)
  }

  async function nextSegment(sessionId = null) {
    if (!active) return
    const token = runToken
    supplementCount += 1
    if (supplementCount > 2) {
      say('这页主要内容就这些了，想了解具体哪方面可以直接问我。', token, sessionId)
      return
    }
    // 「继续」也是让 LLM 基于已说内容补充关键信息，不是念原文分段
    let extra = ''
    try {
      const r = await summarizePage(fullText, lastSummary)
      extra = r?.data?.reply || r?.reply || ''
    } catch { /* 网络/LLM 失败 */ }
    if (token !== runToken) return
    if (!extra || /(就这些|没有.{0,4}补充|没什么|没了|没别的)/.test(extra)) {
      say('主要内容就是这些了。', token, sessionId)
      return
    }
    lastSummary = lastSummary ? lastSummary + '\n' + extra : extra
    currentText = extra
    doSpeak(extra, undefined, token, sessionId)
  }

  function deactivate({ stopAudio = true } = {}) {
    active = false
    activeSessionId = null
    runToken += 1
    if (stopAudio) stop?.()
    try { window.electron?.closeReader?.() } catch { /* ignore */ }
  }

  return { handleReadPages, tryHandleCommand, deactivate, isActive: () => active, flush: () => speakChain }
}
