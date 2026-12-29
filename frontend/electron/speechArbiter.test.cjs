'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const { createSpeechArbiter } = require('./speechArbiter.cjs')

test('普通回复跨窗口接管，自动位置介绍在有声音时跳过', () => {
  const arbiter = createSpeechArbiter()
  const first = arbiter.claim('pet', 'answer', 1)
  assert.equal(first.granted, true)
  assert.equal(first.preemptOwner, null)

  const context = arbiter.claim('main', 'context', 2)
  assert.equal(context.granted, false)
  assert.equal(context.currentOwner, 'pet')
  assert.deepEqual(arbiter.snapshot(), { token: first.token, requestId: 1, owner: 'pet', kind: 'answer' })

  const next = arbiter.claim('main', 'answer', 3)
  assert.equal(next.granted, true)
  assert.equal(next.preemptOwner, 'pet')
  assert.equal(arbiter.snapshot().owner, 'main')
})

test('同窗口新播报不产生回声，旧 requestId 不能释放新所有权', () => {
  const arbiter = createSpeechArbiter()
  const first = arbiter.claim('main', 'answer', 10)
  const second = arbiter.claim('main', 'answer', 11)
  assert.equal(second.preemptOwner, null)

  assert.equal(arbiter.release('main', 10), false)
  assert.equal(arbiter.snapshot().requestId, 11)
  assert.equal(arbiter.release('pet', 11), false)
  assert.equal(arbiter.release('main', 11), true)
  assert.equal(arbiter.snapshot(), null)
  assert.equal(first.granted, true)
})

test('视觉独立窗口也能认领播报，关闭时只释放自己的声音所有权', () => {
  const arbiter = createSpeechArbiter()
  const vision = arbiter.claim('vision', 'answer', 7)
  assert.equal(vision.granted, true)
  assert.equal(arbiter.snapshot().owner, 'vision')
  // 主窗口普通回复可接管视觉窗口播报，并通知视觉窗口停止
  const main = arbiter.claim('main', 'answer', 8)
  assert.equal(main.granted, true)
  assert.equal(main.preemptOwner, 'vision')
  // 视觉窗口 context 播报在主窗口说话时让位
  const ctx = arbiter.claim('vision', 'context', 9)
  assert.equal(ctx.granted, false)
  // 释放不影响当前 owner
  arbiter.releaseOwner('vision')
  assert.equal(arbiter.snapshot().owner, 'main')
})

test('窗口关闭只释放自己的所有权，拒绝非法请求', () => {
  const arbiter = createSpeechArbiter()
  arbiter.claim('main', 'answer', 1)
  arbiter.releaseOwner('pet')
  assert.equal(arbiter.snapshot().owner, 'main')
  arbiter.releaseOwner('main')
  assert.equal(arbiter.snapshot(), null)
  assert.equal(arbiter.claim('unknown', 'answer', 2).granted, false)
  assert.equal(arbiter.claim('pet', 'answer', 0).granted, false)
})
