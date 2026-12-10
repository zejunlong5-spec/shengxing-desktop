/**
 * 「切换标准 / 安心模式」本地语音指令。
 * 必须在请求大模型之前拦截，避免被当成创建日程或普通问答。
 */

const QUESTION_RE = /怎么|如何|为什么|什么是|是什么|有什么区别|介绍一下/

/**
 * @param {string} text
 * @returns {'care'|'standard'|'toggle'|null}
 */
export function parseModeCommand(text) {
  const raw = String(text || '').trim()
  if (!raw || QUESTION_RE.test(raw)) return null
  if (/不要|不用|别切换|别换|取消切换/.test(raw)) return null
  // 去掉口语停顿和标点，保留关键词
  const t = raw.replace(/[\s，。！？、,.!?~～吧啊呀呢]/g, '').replace(/^小伴/, '')

  const hasCare = /安心模式|安心版|关怀模式|老人模式|大字模式/.test(t)
  const hasStandard = /标准模式|标准版|普通模式|正常模式/.test(t)
  if (!hasCare && !hasStandard) {
    // 「切换模式 / 换个模式 / 切换两种模式」没有指定目标时，在两种模式间翻转。
    if (/(?:切换|换|改).{0,8}模式|模式(?:切换|翻转)/.test(t)) return 'toggle'
    return null
  }

  // 必须带有切换/开启/使用等操作意图，避免把「安心模式有什么功能」误执行。
  const action = /切换|换成|换到|切到|改为|改成|打开|开启|进入|调到|调成|使用|用|变成|恢复|我要|我想/.test(t)
    || /^(?:安心模式|标准模式|安心版|标准版|老人模式|普通模式)$/.test(t)
  if (hasCare && !hasStandard) {
    if (/关闭|退出/.test(t)) return 'standard'
    return action ? 'care' : null
  }
  if (hasStandard && !hasCare) {
    if (/关闭|退出/.test(t)) return 'care'
    return action ? 'standard' : null
  }
  return null
}

export const MODE_VOICE_REPLY = {
  care: '已切换到安心模式。字会变大，首页保留两个大入口，常用操作也更容易点。',
  standard: '已切换到标准模式，恢复完整页面。',
}
