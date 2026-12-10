// utils/text.js —— 链接提取/剥离与百分号解码的共享文本工具。
// 桌宠（pet/main.js）、主窗口（AgentChat.vue）、TTS（useSpeech.js）共用，
// 消除多处重复实现；正则与解码逻辑与原各处逐字一致。

// 带捕获组的全局正则：排除空白、中英文逗号/句号/顿号及右括号，避免吞掉句尾标点。
// 每次调用新建实例，避免全局正则 lastIndex 在多次调用之间串状态。
function urlRe() {
  return /(https?:\/\/[^\s，。、）)\]]+)/g
}

// 提取文本中全部 http(s) 链接（返回完整匹配；不去重，调用方按需用 Set 去重）
export function extractUrls(text) {
  return String(text || '').match(urlRe()) || []
}

// 直接删除 URL（不替换成「相关页面」，避免与前端追加提示重复）
export function stripUrls(text) {
  return String(text || '').replace(urlRe(), '')
}

// 用 replacer 替换文本中的 URL（replacer 可为含 $1 的字符串或函数）
export function replaceUrls(text, replacer) {
  return String(text || '').replace(urlRe(), replacer)
}

// 解码文本中残留的 URL 百分号编码（如 12306 的「武汉%2CWHN」）。
// 仅当存在 %XX（百分号+两位十六进制）模式且解码成功时才替换，
// 避免误伤「优惠5%」「进度80%」等正常百分号用法。
export function decodePct(text) {
  if (typeof text !== 'string' || !/%[0-9A-Fa-f]{2}/.test(text)) return text
  try { return decodeURIComponent(text) } catch { return text }
}

// 提取第一个 http(s) 网址，并去掉尾随中文标点/右括号。
export function extractUrl(text) {
  if (!text) return ''
  const match = String(text).match(/https?:\/\/[^\s"'<>，。、）)\]]+/i)
  return match ? match[0].replace(/[。，、）)\]]+$/, '') : ''
}

// 检测「想读网页」意图：容错，盲人说「读一下」即可；但不能把「读一下今天安排」当成读网址。
export function wantsToRead(text) {
  if (!text) return false
  const value = String(text).trim()
  if (/网页|页面|网址|链接|剪贴板/.test(value) && /读|念|看|朗读/.test(value)) return true
  const bare = value.replace(/[\s，。！？,.!?]/g, '')
  return /^(帮我|请|给我|麻烦)?(读一下|念一下|朗读一下|读一读|念一念|读给我听|念给我听|读一下这个|念一下这个|读这个|念这个|看看这个|看一下这个)(吧|啊|呀|呗|好吗|可以吗|谢谢)?$/.test(bare)
}

// 【】是后端 LLM 标注的关键数据：气泡显示去掉括号，朗读时 】→ 短停顿以示强调。
export function stripMarkers(text) {
  return (text || '').replace(/[【】]/g, '')
}

export function markersToSpeech(text) {
  return (text || '').replace(/】/g, '，').replace(/【/g, '')
}

// 把整段文本切成适合逐句合成的片段：句末标点强断；逗号处累积够长就断；超长硬切。
// 中文回复常一整段只有末尾一个句号、中间全是逗号，若只按句号切就等于没切 →
// 首句必须短，才能合成快、开口早；后续句在播放期间后台排队，气泡与开口更同步。
export function splitSentences(text) {
  if (!text) return []
  const value = String(text).replace(/\s+/g, ' ').trim()
  if (!value) return []

  const END = new Set(['。', '！', '？', '!', '?', '；', ';', '\n'])
  const SOFT = new Set(['，', ',', '、'])
  const MIN_SEG = 10   // 逗号处断句的最小长度，避免碎句
  const MAX_SEG = 40   // 强制断句上限，兜底保证单句合成不致太慢
  const out = []
  let buf = ''

  const flush = () => {
    const segment = buf.trim()
    if (segment) out.push(segment)
    buf = ''
  }

  for (const char of value) {
    buf += char
    if (END.has(char)) {
      flush()
      continue
    }
    if (SOFT.has(char) && buf.length >= MIN_SEG) {
      flush()
      continue
    }
    if (buf.length >= MAX_SEG) flush()
  }
  flush()

  // 合并过短的尾部片段（<6 字）到前一句，避免单字/太短导致合成空音频或节奏碎。
  for (let i = out.length - 1; i > 0; i--) {
    if (out[i].length < 6) {
      out[i - 1] += out[i]
      out.splice(i, 1)
    }
  }
  return out.length ? out : [value]
}
