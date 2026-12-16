import { effectScope, nextTick, ref } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { syncPetWakeLock, usePetWakeLock } from './usePetWakeLock'

describe('主窗口与桌宠唤醒互斥', () => {
  let electron

  beforeEach(() => {
    electron = {
      petWakePause: vi.fn(),
      petWakeResume: vi.fn(),
    }
  })

  it.each(['recording', 'processing', 'speaking'])('仅真实占用麦克风的状态暂停唤醒：%s', (state) => {
    syncPetWakeLock(state, electron)
    expect(electron.petWakePause).toHaveBeenCalledOnce()
    expect(electron.petWakeResume).not.toHaveBeenCalled()
  })

  it('idle 时恢复唤醒', () => {
    syncPetWakeLock('idle', electron)
    expect(electron.petWakeResume).toHaveBeenCalledOnce()
    expect(electron.petWakePause).not.toHaveBeenCalled()
  })

  it('聊天页打开但 idle 不暂停，录音和朗读仍保持互斥', async () => {
    const open = ref(false)
    const voiceState = ref('idle')
    const scope = effectScope()
    scope.run(() => usePetWakeLock(voiceState, electron))

    open.value = true
    await nextTick()
    expect(electron.petWakePause).not.toHaveBeenCalled()
    expect(electron.petWakeResume).not.toHaveBeenCalled()

    voiceState.value = 'recording'
    await nextTick()
    expect(electron.petWakePause).toHaveBeenCalledOnce()

    voiceState.value = 'processing'
    await nextTick()
    expect(electron.petWakePause).toHaveBeenCalledOnce()

    voiceState.value = 'speaking'
    await nextTick()
    expect(electron.petWakePause).toHaveBeenCalledOnce()

    voiceState.value = 'idle'
    await nextTick()
    expect(electron.petWakeResume).toHaveBeenCalledOnce()

    open.value = false
    await nextTick()
    expect(electron.petWakeResume).toHaveBeenCalledOnce()
    scope.stop()
  })
})
