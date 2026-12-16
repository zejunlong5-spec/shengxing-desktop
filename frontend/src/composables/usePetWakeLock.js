import { watch } from 'vue'

/**
 * 主窗口对桌宠 KWS 的麦克风互斥。
 *
 * 聊天页打开、被浏览器遮住或停留在前台，都不等于正在使用麦克风；
 * 只有 voiceState 进入 recording/processing/speaking 时才暂停桌宠唤醒。
 * 否则用户打开过智能助手后，即使没有录音，外部 12306 页面获得焦点时
 * 桌宠也会长期无法续听、接收“停”或再次被“小伴”唤醒。
 */
export function syncPetWakeLock(voiceState, electronApi = globalThis.window?.electron) {
  if (voiceState === 'idle') electronApi?.petWakeResume?.()
  else electronApi?.petWakePause?.()
}

export function usePetWakeLock(voiceStateSource, electronApi = globalThis.window?.electron) {
  return watch(
    voiceStateSource,
    (voiceState, previousState) => {
      // recording → processing → speaking 仍在同一轮占用中，不重复暂停。
      if (voiceState !== 'idle' && previousState !== 'idle') return
      syncPetWakeLock(voiceState, electronApi)
    },
    { flush: 'sync' },
  )
}
