'use strict'

// clipboard.readText() 在剪贴板被占用或内容为图片时，个别情况下会返回非字符串。
// 先统一转字符串，避免每 1.5 秒抛 TypeError: text.match is not a function。
function toClipboardText(value) {
  return String(value || '')
}

// 从剪贴板文本中提取 http(s) 链接，并去掉句末中英文标点。
// 非字符串输入也必须安全返回 ''。
function extractHttpUrl(value) {
  const text = toClipboardText(value)
  const m = text.match(/https?:\/\/[^\s"'<>，。、）)\]]+/i)
  return m ? m[0].replace(/[。，、）)\]]+$/, '') : ''
}

module.exports = { toClipboardText, extractHttpUrl }
