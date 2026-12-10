// composables/usePageReader.js
// 读任意网页：agent 标记 read_pages → 主进程内嵌浏览器加载+Readability 提取
// → 前端调后端 LLM 提炼 2~4 个【】要点 → 朗读；支持「继续/下一段/不念了」本地指令。
// 主进程（main.cjs）维护 readerWindow 与分段进度，本模块只负责触发与朗读。
import { summarizePage } from '../api'

function markersToSpeech(text) {
  // 与 AgentChat / pet 一致：】→ 停顿（逗号），【→ 去掉
  return (text || '').replace(/】/g, '，').replace(/【/g, '')
}

/**
 * @param {object} opts
 * @param {(text,voice,onEnd)=>void} opts.speak  朗读函数（useSpeech().speak）
 * @param {()=>void} [opts.stop]                  停止朗读
 * @param {(role,text)=>void} [opts.pushMsg]     把文本显示到聊天 UI（桌宠无 UI 可不传）
 */
export function usePageReader({ speak, stop, pushMsg }) {
  let active = false
  let currentText = ''   // 当前段文本，供「再读一遍」

  function say(text) {
    if (!text) return
    pushMsg?.('assistant', text)
    speak?.(markersToSpeech(text))
  }

  /** 本地拦截阅读器语音指令；命中则处理并返回 true（调用方不再走 agent）。 */
  function tryHandleCommand(raw) {
    if (!active) return false
    const text = (raw || '').trim()
    if (/^(继续|接着|往下|下一段|再读|还有呢|后面|然后呢)/.test(text)) {
      nextSegment(); return true
    }
    if (/^(不念了|停止|闭嘴|别读了|停下|不用读了)/.test(text)) {
      say('好的，不念了。'); deactivate(); return true
    }
    if (/^(再读一遍|重读|重复|再说一遍)/.test(text)) {
      if (currentText) speak?.(markersToSpeech(currentText))
      return true
    }
    return false
  }

  /** 收到 agent 返回的 read_pages 后调用：打开页面 → 总结 → 朗读要点。 */
  async function handleReadPages(readPages) {
    if (!readPages || !readPages.length) return
    if (!window.electron?.readPage) {
      say('当前环境不支持网页朗读。'); return
    }
    const url = readPages[0]
    active = true
    pushMsg?.('assistant', '好的，我打开页面读给你听……')

    let res
    try {
      res = await window.electron.readPage(url)
    } catch (e) {
      active = false
      say('阅读器出了点问题，没能打开页面。'); return
    }
    if (!res || !res.ok) {
      active = false
      say(res?.error || '这个页面读不了，你可以换个页面试试。'); return
    }

    // LLM 把全文提炼成 2~4 个口语要点；失败则直接读首段
    let summary = ''
    try {
      const sum = await summarizePage(res.text || res.segment || '')
      summary = sum?.data?.reply || sum?.reply || ''
    } catch { /* 总结失败 → 读首段 */ }
    const toSpeak = summary || res.segment || ''
    currentText = toSpeak
    pushMsg?.('assistant', toSpeak)
    speak?.(markersToSpeech(toSpeak), undefined, () => {
      if (res.total > 1) {
        const hint = '要点读完了。想听更详细的内容，就说「继续」或者「下一段」。'
        pushMsg?.('assistant', hint)
        speak?.(hint)
      }
    })
  }

  async function nextSegment() {
    if (!active || !window.electron?.readNextSegment) return
    let res
    try { res = await window.electron.readNextSegment() } catch { return }
    if (!res || !res.ok) { say(res?.error || '没有更多内容了。'); return }
    currentText = res.segment || ''
    pushMsg?.('assistant', currentText)
    speak?.(markersToSpeech(currentText), undefined, () => {
      if (!res.hasMore) {
        const end = '这页就读完了。'
        pushMsg?.('assistant', end); speak?.(end); deactivate()
      }
    })
  }

  function deactivate() {
    active = false
    stop?.()
    try { window.electron?.closeReader?.() } catch { /* ignore */ }
  }

  return { handleReadPages, tryHandleCommand, deactivate, isActive: () => active }
}
