// 电脑控制动作的前端边界：只转发后端给出的固定枚举，不接受命令、路径或 URL。
export const COMPUTER_ACTIONS = new Set([
  'volume_up', 'volume_down', 'volume_mute',
  'media_play_pause', 'media_next', 'media_previous',
  'screenshot', 'start_screen_record', 'stop_screen_record', 'open_app',
])

export const COMPUTER_APP_IDS = new Set([
  'browser', 'notepad', 'calculator', 'explorer', 'wechat', 'qq',
])

const SUCCESS_TEXT = {
  volume_up: '已调高音量。',
  volume_down: '已调低音量。',
  volume_mute: '已切换静音。',
  media_play_pause: '已切换播放或暂停。',
  media_next: '已切换到下一首。',
  media_previous: '已切换到上一首。',
  screenshot: '截图已保存到图片文件夹的「声行」目录。',
  start_screen_record: '已开始录屏。',
  stop_screen_record: '录屏已停止并保存到图片文件夹的「声行」目录。',
  open_app: '好的，已经为你打开。',
}

export function sanitizeComputerAction(action) {
  if (!action || typeof action !== 'object' || Array.isArray(action)) return null
  const keys = Object.keys(action).sort()
  if (keys.length === 0 || keys.some((k) => k !== 'action' && k !== 'appId')) return null
  if (typeof action.action !== 'string' || !COMPUTER_ACTIONS.has(action.action)) return null
  if (action.action === 'open_app') {
    if (typeof action.appId !== 'string' || !COMPUTER_APP_IDS.has(action.appId)) return null
    return { action: 'open_app', appId: action.appId }
  }
  if ('appId' in action) return null
  return { action: action.action }
}

/** 执行一次受控动作；任何异常都转成中文播报，不向调用方抛出。 */
export async function runComputerAction(rawAction, bridge) {
  const action = sanitizeComputerAction(rawAction)
  if (!action) return { ok: false, reply: '这个电脑控制指令不受支持，我没有执行。' }
  const api = bridge || (typeof window !== 'undefined' ? window.electron : null)
  if (!api?.computerAction) return { ok: false, reply: '当前环境不支持电脑控制，请在桌面版声行中使用。' }
  try {
    const result = await api.computerAction(action)
    if (!result || result.ok !== true) {
      return { ok: false, reply: result?.error || '电脑控制没有执行成功，请稍后再试。' }
    }
    let reply = result.message || SUCCESS_TEXT[action.action] || '已经操作好了。'
    if (action.action === 'open_app' && result.appLabel) reply = `已为你打开${result.appLabel}。`
    return { ok: true, reply, path: result.path || '' }
  } catch (error) {
    console.warn('[computer-action]', error)
    return { ok: false, reply: '电脑控制执行失败，请稍后再试。' }
  }
}
