import test from 'node:test'
import assert from 'node:assert/strict'
import { sanitizeComputerAction, runComputerAction } from 'file:///D:/timeplay/TimePlay/frontend/src/utils/computerAction.js'

test('accepts only fixed action and app fields', () => {
  for (const action of ['volume_up', 'volume_down', 'volume_mute', 'media_play_pause',
    'media_next', 'media_previous', 'screenshot',
    'start_screen_record', 'stop_screen_record']) {
    assert.deepEqual(sanitizeComputerAction({ action }), { action })
  }
  for (const appId of ['browser', 'notepad', 'calculator', 'explorer', 'wechat', 'qq']) {
    assert.deepEqual(sanitizeComputerAction({ action: 'open_app', appId }), { action: 'open_app', appId })
  }
})

test('rejects arbitrary command path url and malformed payloads', () => {
  for (const raw of [
    null, '', {}, { action: '' }, { action: 'shell' },
    { action: 'open_app' }, { action: 'open_app', appId: 'cmd' },
    { action: 'open_app', appId: 'notepad', command: 'format c:' },
    { action: 'volume_up', path: 'C:/Windows' },
    { action: 'screenshot', args: ['--upload'] },
  ]) assert.equal(sanitizeComputerAction(raw), null)
})

test('successful bridge returns spoken Chinese feedback', async () => {
  const calls = []
  const result = await runComputerAction({ action: 'volume_up' }, {
    computerAction: async (a) => { calls.push(a); return { ok: true } },
  })
  assert.equal(result.ok, true)
  assert.match(result.reply, /音量/)
  assert.equal(calls.length, 1)
})

test('bridge failure and thrown error are contained', async () => {
  const fail = await runComputerAction({ action: 'open_app', appId: 'wechat' }, {
    computerAction: async () => ({ ok: false, error: '没有找到微信' }),
  })
  assert.equal(fail.ok, false)
  assert.match(fail.reply, /微信/)
  const threw = await runComputerAction({ action: 'screenshot' }, {
    computerAction: async () => { throw new Error('boom') },
  })
  assert.equal(threw.ok, false)
  assert.match(threw.reply, /失败/)
})
