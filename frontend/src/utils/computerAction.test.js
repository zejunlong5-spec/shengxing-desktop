import { describe, it, expect, vi } from 'vitest'
import {
  sanitizeComputerAction,
  runComputerAction,
} from './computerAction.js'

describe('sanitizeComputerAction', () => {
  it('保留合法无参动作', () => {
    expect(sanitizeComputerAction({ action: 'volume_up' })).toEqual({ action: 'volume_up' })
    expect(sanitizeComputerAction({ action: 'screenshot' })).toEqual({ action: 'screenshot' })
    expect(sanitizeComputerAction({ action: 'start_screen_record' }))
      .toEqual({ action: 'start_screen_record' })
    expect(sanitizeComputerAction({ action: 'stop_screen_record' }))
      .toEqual({ action: 'stop_screen_record' })
  })

  it('保留合法 open_app 的 appId', () => {
    expect(sanitizeComputerAction({ action: 'open_app', appId: 'notepad' }))
      .toEqual({ action: 'open_app', appId: 'notepad' })
    expect(sanitizeComputerAction({ action: 'open_app', appId: 'wechat' }))
      .toEqual({ action: 'open_app', appId: 'wechat' })
    expect(sanitizeComputerAction({ action: 'open_app', appId: 'qq' }))
      .toEqual({ action: 'open_app', appId: 'qq' })
  })

  it('拒绝任意命令、路径、URL 与未知动作', () => {
    const bad = [
      null, undefined, [], 'volume_up', {},
      { action: 'rm_rf' },
      { action: 'volume_up', command: 'whoami' },
      { action: 'screenshot', path: 'C:/temp/x.png' },
      { action: 'open_app', appId: 'C:/Windows/System32/cmd.exe' },
      { action: 'open_app' },
      { action: 'volume_up', appId: 'notepad' },
    ]
    for (const raw of bad) expect(sanitizeComputerAction(raw)).toBeNull()
  })
})

describe('runComputerAction', () => {
  it('成功时只调用一次 IPC 并返回中文反馈', async () => {
    const computerAction = vi.fn().mockResolvedValue({ ok: true, message: '已调高音量。' })
    const r = await runComputerAction({ action: 'volume_up' }, { computerAction })
    expect(computerAction).toHaveBeenCalledTimes(1)
    expect(computerAction).toHaveBeenCalledWith({ action: 'volume_up' })
    expect(r.ok).toBe(true)
    expect(r.reply).toContain('音量')
  })

  it('后端失败时返回错误播报且不抛异常', async () => {
    const computerAction = vi.fn().mockResolvedValue({ ok: false, error: '没有找到微信。' })
    const r = await runComputerAction({ action: 'open_app', appId: 'wechat' }, { computerAction })
    expect(computerAction).toHaveBeenCalledTimes(1)
    expect(r.ok).toBe(false)
    expect(r.reply).toContain('微信')
  })

  it('IPC 抛异常时转成中文提示', async () => {
    const computerAction = vi.fn().mockRejectedValue(new Error('ipc lost'))
    const r = await runComputerAction({ action: 'screenshot' }, { computerAction })
    expect(r.ok).toBe(false)
    expect(r.reply).toContain('失败')
  })

  it('非桌面环境给出明确提示且不调用', async () => {
    const r = await runComputerAction({ action: 'volume_up' }, {})
    expect(r.ok).toBe(false)
    expect(r.reply).toContain('桌面版')
  })

  it('非法动作不会发到 IPC', async () => {
    const computerAction = vi.fn()
    const r = await runComputerAction(
      { action: 'open_app', appId: 'cmd', command: 'del /f' },
      { computerAction },
    )
    expect(r.ok).toBe(false)
    expect(computerAction).not.toHaveBeenCalled()
  })
})
