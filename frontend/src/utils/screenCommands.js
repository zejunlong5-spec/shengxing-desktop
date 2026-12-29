// utils/screenCommands.js —— 屏幕类操作（读屏 / 识屏 / 截图 / 录屏）的语音指令解析与确认话术。
// 纯函数、无 DOM/IPC 依赖，供桌宠、智能助手页和单测共用。
//
// 分工约定：
//   读屏（read）      = 把屏幕/窗口上能看清的文字完整读出来（逐字、不概括）
//   识屏（recognize） = 说清屏幕上是什么软件/什么界面/有什么东西（不逐字念文字）
//   截图（screenshot）/ 录屏（record_start / record_stop）
// 语音说清楚（操作 + 范围）→ 仍需向用户确认一次才开始；没说清楚 → 先追问缺的那一项再确认。

export const SCREEN_OPS = Object.freeze(['read', 'recognize', 'screenshot', 'record_start', 'record_stop'])
export const SCREEN_SCOPES = Object.freeze(['full', 'window'])

const READ_RE = /(读屏|读一下屏|读屏幕|读读屏|念屏|念一下屏|念屏幕|读取屏幕|(把|将).{0,2}(屏幕|页面).{0,6}(读|念|朗读)|(读|念|朗读).{0,4}(屏幕|页面|窗口)|(屏幕|页面|窗口).{0,4}(读|念|朗读)|(读|念|朗读).{0,6}(屏幕|页面|窗口)(里|上)?的?(字|文字|内容)|识别.{0,3}(屏幕|页面)上的?(字|文字))/i
const RECOGNIZE_RE = /(识屏|识一下屏幕?|识一下屏|屏幕识别|识别.{0,3}(屏幕|界面)(是什么|有什么|内容|上是什么|上是啥)?|(看看?|看一下|瞧瞧?|告诉我).{0,4}(这个)?屏幕(上)?(是什么|是啥|有什么东西|什么东西)|(这个|当前)?屏幕(上)?(是|有)(什么|啥)(东西|软件|界面|程序|画面)|屏幕上是啥|这是什么(界面|软件|页面|程序|画面|东西)|识别.{0,4}画面)/i
const SCREENSHOT_RE = /(截屏|截图|截个图|截个屏|截一张|屏幕截图|截取|截(个|一下|一张|取)?(全屏|屏幕|屏|窗口|图)|把屏幕(截|拍)下来|拍一下屏幕|拍个屏)/i
const RECORD_STOP_RE = /((停止|结束|停掉|关闭|取消|不要|别).{0,4}(录屏|录制|录像|录视频))/i
const RECORD_START_RE = /(录屏|录个屏|录制屏幕|屏幕录制|录一下屏|录视频|录个视频|录一段视频|开始录制|开始录像|录一下像)/i
// 只提到“屏幕/画面/界面”但没说清要读字还是识别东西 → 必须先追问
const VAGUE_SCREEN_RE = /(屏幕|画面|界面|页面)/

const SCOPE_FULL_RE = /(全屏|全屏幕|整屏|整个屏幕|整块屏幕|整个桌面|主屏|主显示器|主屏幕|所有屏幕|全部屏幕|当前屏幕|这个屏幕)/i
const SCOPE_WINDOW_RE = /(窗口|这个窗口|当前窗口|活动窗口|那个窗口|某个窗口|当前程序|这个软件)/i

/** 从任意一句话里取“范围”：全屏 / 窗口 / 未说明(null)。 */
export function parseScope(text) {
  const value = String(text || '').trim()
  if (!value) return null
  if (SCOPE_WINDOW_RE.test(value) && !/全屏/.test(value)) return 'window'
  if (SCOPE_FULL_RE.test(value)) return 'full'
  if (SCOPE_WINDOW_RE.test(value)) return 'window'
  return null
}

/**
 * 解析一句（语音转写/键入）文本是不是屏幕类指令。
 * @returns {null | { op: string|null, scope: 'full'|'window'|null, ambiguous: boolean, raw: string }}
 *   op=null 且 ambiguous=true 表示只模糊提到屏幕，需要追问读屏还是识屏等。
 */
export function parseScreenCommand(text) {
  const raw = String(text || '').trim()
  if (!raw) return null
  if (RECORD_STOP_RE.test(raw)) {
    return { op: 'record_stop', scope: null, ambiguous: false, raw }
  }
  let op = null
  if (READ_RE.test(raw)) op = 'read'
  else if (RECOGNIZE_RE.test(raw)) op = 'recognize'
  else if (SCREENSHOT_RE.test(raw)) op = 'screenshot'
  else if (RECORD_START_RE.test(raw)) op = 'record_start'
  if (!op) {
    if (VAGUE_SCREEN_RE.test(raw) && /(看|读|念|识|截|录|什么|啥|内容)/.test(raw)) {
      return { op: null, scope: parseScope(raw), ambiguous: true, raw }
    }
    return null
  }
  return { op, scope: parseScope(raw), ambiguous: false, raw }
}

/** 追问“要哪种操作”时，从用户回答里解析操作（如「读文字」「识屏」「截图」）。 */
export function parseOpAnswer(text) {
  const value = String(text || '').trim()
  if (!value) return null
  const parsed = parseScreenCommand(value)
  if (parsed && parsed.op) return parsed.op
  // 回答常用简写：只说了动作词
  if (/^(读|念|读出来|念出来|读字|念字|看字|文字|字|读文字|念文字)/.test(value)) return 'read'
  if (/(识|识别|看是什么东西|看看是什么|是什么东西|看东西)/.test(value)) return 'recognize'
  if (/(截图|截屏|截个图|拍个照|拍下来)/.test(value)) return 'screenshot'
  if (/(录屏|录个像|录像|录制|录视频|录下来)/.test(value)) return 'record_start'
  return null
}

/** 追问“全屏还是窗口”时，从回答里解析范围；听不清返回 null。 */
export function parseScopeAnswer(text) {
  const value = String(text || '').trim()
  if (!value) return null
  if (/全部用全屏|都行|随便|都可以/.test(value) && /全屏|屏幕/.test(value)) return 'full'
  const scope = parseScope(value)
  if (scope) return scope
  if (/^(整个|全部|全|大)(的)?屏幕?$/.test(value) || /^全屏$/.test(value)) return 'full'
  if (/^(这个)?(窗口|界面|程序)$/.test(value)) return 'window'
  return null
}

const OP_LABEL = {
  read: '读屏',
  recognize: '识屏',
  screenshot: '截图',
  record_start: '录屏',
}

export function describeScreenAction(op, scope) {
  const where = scope === 'window' ? '所选窗口' : '全屏'
  switch (op) {
    case 'read': return `把${where}上的文字完整读一遍`
    case 'recognize': return `识别一下${where}上是什么东西`
    case 'screenshot': return `截取${where}`
    case 'record_start': return `开始录制${where}`
    default: return '执行屏幕操作'
  }
}

/**
 * 语音指令状态机：根据当前已知的 {op, scope} 决定下一步。
 * @returns {{ step: 'op'|'scope'|'confirm'|'execute', question: string, label?: string }}
 */
export function nextScreenVoiceStep(intent = {}) {
  if (!intent || typeof intent !== 'object') intent = {}
  const { op = null, scope = null, ambiguous = false } = intent
  if (op === 'record_stop') {
    return { step: 'execute', question: '好的，马上停止录屏。' }
  }
  if (!op) {
    return {
      step: 'op',
      question: ambiguous
        ? '你是想把屏幕上的文字读一遍，还是识别点屏幕上是什么东西？也可以说截图或录屏。'
        : '你是想读屏、识屏、截图，还是录屏？请告诉我，例如“读屏”或“识屏”。',
    }
  }
  const label = OP_LABEL[op] || '屏幕操作'
  if (!scope) {
    return {
      step: 'scope',
      question: `${label}要操作全屏，还是某个窗口？`,
    }
  }
  return {
    step: 'confirm',
    label,
    question: `我这就${describeScreenAction(op, scope)}，可以吗？`,
  }
}