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
