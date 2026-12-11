// @vitest-environment happy-dom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  getPreferredMicDeviceId,
  getUserMediaWithPreferredMic,
  pickMicDeviceId,
  resolveMicDeviceId,
  scoreMicDevice,
  setPreferredMicDeviceId,
  withMicDevice,
} from './micDevice'

const KEY = 'shengxing.mic.deviceId.v1'

function input(deviceId, label) {
  return { kind: 'audioinput', deviceId, label }
}

beforeEach(() => {
  window.localStorage.clear()
})

describe('scoreMicDevice', () => {
  it('prefers built-in array over bluetooth hands-free and virtual', () => {
    const builtin = scoreMicDevice({ label: '麦克风阵列 (Senary Audio)' })
    const bluetooth = scoreMicDevice({ label: '耳机 (PT10 Hands-Free)' })
    const virtual = scoreMicDevice({ label: '麦克风 (ToDesk Virtual Audio)' })
    expect(builtin).toBeGreaterThan(bluetooth)
    expect(bluetooth).toBeGreaterThan(virtual)
  })
})

describe('pickMicDeviceId', () => {
  it('keeps existing preferred id when still present', () => {
    const devices = [input('a', '麦克风阵列'), input('b', 'PT10 Hands-Free')]
    expect(pickMicDeviceId(devices, 'b')).toBe('b')
  })

  it('chooses highest scored device when no preference', () => {
    const devices = [
      input('virtual', 'ToDesk Virtual Audio'),
      input('bt', 'PT10 Hands-Free'),
      input('real', '麦克风阵列 (Senary Audio)'),
    ]
    expect(pickMicDeviceId(devices, '')).toBe('real')
  })

  it('prefers a physical device over system default alias on equal hardware score', () => {
    const devices = [
      { ...input('default', 'Default - 麦克风阵列 (Senary Audio)') },
      input('physical', '麦克风阵列 (Senary Audio)'),
    ]
    expect(pickMicDeviceId(devices, '')).toBe('physical')
  })

  it('falls back to undefined when labels are hidden (permission not granted)', () => {
    const devices = [input('a', ''), input('b', '')]
    expect(pickMicDeviceId(devices, '')).toBeUndefined()
  })

  it('returns undefined for no inputs', () => {
    expect(pickMicDeviceId([], '')).toBeUndefined()
    expect(pickMicDeviceId([{ kind: 'audiooutput', deviceId: 'x' }], '')).toBeUndefined()
  })
})

describe('preference persistence', () => {
  it('stores and clears device id', () => {
    setPreferredMicDeviceId('mic-1')
    expect(getPreferredMicDeviceId()).toBe('mic-1')
    expect(window.localStorage.getItem(KEY)).toBe('mic-1')
    setPreferredMicDeviceId('')
    expect(getPreferredMicDeviceId()).toBe('')
    expect(window.localStorage.getItem(KEY)).toBeNull()
  })

  it('resolve clears stale preference and picks a valid replacement', async () => {
    setPreferredMicDeviceId('removed')
    const md = {
      enumerateDevices: vi.fn().mockResolvedValue([input('new', '麦克风阵列')]),
    }
    const chosen = await resolveMicDeviceId(md)
    expect(chosen).toBe('new')
    expect(getPreferredMicDeviceId()).toBe('new')
  })
})

describe('withMicDevice', () => {
  it('adds exact deviceId without dropping existing constraints', () => {
    const out = withMicDevice({ echoCancellation: false, channelCount: 1 }, 'abc')
    expect(out).toMatchObject({ echoCancellation: false, channelCount: 1 })
    expect(out.deviceId).toEqual({ exact: 'abc' })
  })

  it('returns original constraints when no device id or audio disabled', () => {
    const c = { echoCancellation: true }
    expect(withMicDevice(c, '')).toBe(c)
    expect(withMicDevice(false, 'abc')).toBe(false)
  })
})

describe('getUserMediaWithPreferredMic', () => {
  it('uses preferred device and returns stream', async () => {
    setPreferredMicDeviceId('mic-1')
    const stream = { id: 's' }
    const gUM = vi.fn().mockResolvedValue(stream)
    const md = {
      getUserMedia: gUM,
      enumerateDevices: vi.fn().mockResolvedValue([input('mic-1', '麦克风阵列')]),
    }
    const result = await getUserMediaWithPreferredMic(
      { audio: { echoCancellation: true } },
      { mediaDevices: md },
    )
    expect(result).toBe(stream)
    expect(gUM).toHaveBeenCalledTimes(1)
    expect(gUM.mock.calls[0][0].audio.deviceId).toEqual({ exact: 'mic-1' })
  })

  it('retries system default once when saved device is gone', async () => {
    setPreferredMicDeviceId('gone')
    const err = Object.assign(new Error('no device'), { name: 'NotFoundError' })
    const stream = { id: 'default' }
    const gUM = vi.fn()
      .mockRejectedValueOnce(err)
      .mockResolvedValueOnce(stream)
    const md = {
      getUserMedia: gUM,
      // 模拟 enumerate 仍报告该设备（例如缓存），但打开时失败
      enumerateDevices: vi.fn().mockResolvedValue([input('gone', '麦克风阵列')]),
    }
    const result = await getUserMediaWithPreferredMic(
      // 即使调用方误放了旧 deviceId，回退时也必须剥离，不能只移除本函数附加的 ID。
      { audio: { noiseSuppression: true, deviceId: { exact: 'stale' } } },
      { mediaDevices: md },
    )
    expect(result).toBe(stream)
    expect(gUM).toHaveBeenCalledTimes(2)
    // 第二次不带 deviceId，回退系统默认
    expect(gUM.mock.calls[1][0].audio.deviceId).toBeUndefined()
    expect(getPreferredMicDeviceId()).toBe('')
  })

  it('does not clear preference for unrelated constraint errors', async () => {
    setPreferredMicDeviceId('m')
    const err = Object.assign(new Error('bad sampleRate'), {
      name: 'OverconstrainedError',
      constraint: 'sampleRate',
    })
    const gUM = vi.fn().mockRejectedValue(err)
    const md = { getUserMedia: gUM }
    await expect(
      getUserMediaWithPreferredMic({ audio: true }, { mediaDevices: md, deviceId: 'm' }),
    ).rejects.toThrow('bad sampleRate')
    expect(gUM).toHaveBeenCalledTimes(1)
    expect(getPreferredMicDeviceId()).toBe('m')
  })

  it('does not retry on permission errors', async () => {
    const err = Object.assign(new Error('denied'), { name: 'NotAllowedError' })
    const gUM = vi.fn().mockRejectedValue(err)
    const md = {
      getUserMedia: gUM,
      enumerateDevices: vi.fn().mockResolvedValue([input('m', '麦克风')]),
    }
    await expect(
      getUserMediaWithPreferredMic({ audio: true }, { mediaDevices: md, deviceId: 'm' }),
    ).rejects.toThrow('denied')
    expect(gUM).toHaveBeenCalledTimes(1)
  })
})
