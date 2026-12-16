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
