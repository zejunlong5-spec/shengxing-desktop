const test = require('node:test')
const assert = require('node:assert/strict')
const { createBackendSupervisor } = require('./backendSupervisor.cjs')

test('concurrent ensure calls share one restart and healthy backend resets failures', async () => {
  let now = 1000
  let starts = 0
  let healthy = false
  const supervisor = createBackendSupervisor({ now: () => now })
  const start = async () => { starts++; healthy = true; return true }
  const health = async () => healthy
  const [a, b] = await Promise.all([supervisor.ensure(start, health), supervisor.ensure(start, health)])
  assert.equal(a, true)
  assert.equal(b, true)
  assert.equal(starts, 1)
  assert.equal(await supervisor.ensure(start, health), true)
})

test('restart limit stops crash loops inside the rolling window', async () => {
  let now = 0
  const supervisor = createBackendSupervisor({ now: () => now, maxRestarts: 3, windowMs: 60000 })
  const health = async () => false
  const start = async () => false
  assert.equal(await supervisor.ensure(start, health), false)
  assert.equal(await supervisor.ensure(start, health), false)
  assert.equal(await supervisor.ensure(start, health), false)
  assert.equal(supervisor.canRestart(), false)
  assert.equal(await supervisor.ensure(start, health), false)
  now += 60001
  assert.equal(supervisor.canRestart(), true)
})

test('a successful restart does not consume the failure budget', async () => {
  let now = 0
  const supervisor = createBackendSupervisor({ now: () => now, maxRestarts: 1 })
  assert.equal(await supervisor.ensure(async () => true, async () => false), true)
  now += 1000
  assert.equal(supervisor.canRestart(), true)
  assert.equal(await supervisor.ensure(async () => true, async () => false), true)
  assert.equal(supervisor.canRestart(), true)
})

test('scheduled and manual recovery share one in-flight start', async () => {
  let fireTimer
  const timers = []
  const supervisor = createBackendSupervisor({
    setTimeoutFn: fn => { fireTimer = fn; return 'timer' },
    clearTimeoutFn: () => {},
  })
  let starts = 0
  let resolveStart
  const start = () => {
    starts++
    return new Promise(resolve => { resolveStart = resolve })
  }
  assert.equal(supervisor.scheduleRestart(1200, start), true)
  fireTimer()
  const manual = supervisor.ensure(start, async () => false)
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(starts, 1)
  resolveStart(true)
  assert.equal(await manual, true)
})

test('process exit invalidates a long health wait so scheduled restart can spawn again', async () => {
  let fireTimer
  const supervisor = createBackendSupervisor({
    setTimeoutFn: fn => { fireTimer = fn; return 'timer' },
    clearTimeoutFn: () => {},
  })
  let starts = 0
  let resolveFirstStart
  const firstStart = () => {
    starts++
    return new Promise(resolve => {
      if (starts === 1) resolveFirstStart = resolve
      else resolve(true)
    })
  }
  const firstEnsure = supervisor.ensure(firstStart, async () => false)
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(starts, 1)

  // 模拟 spawn 后立即 exit：旧 start 的健康等待仍未结束，但恢复链必须放行。
  supervisor.invalidateStarting()
  assert.equal(supervisor.scheduleRestart(1200, firstStart), true)
  fireTimer()
  const secondEnsure = supervisor.ensure(firstStart, async () => false)
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(starts, 2)

  resolveFirstStart(false)
  assert.equal(await firstEnsure, false)
  assert.equal(await secondEnsure, true)
})

test('scheduled restart is cancelled by normal shutdown reset', async () => {
  let clearedTimer = null
  const supervisor = createBackendSupervisor({
    setTimeoutFn: () => 'timer',
    clearTimeoutFn: timer => { clearedTimer = timer },
  })
  assert.equal(supervisor.scheduleRestart(800, async () => true), true)
  supervisor.resetFailures()
  assert.equal(clearedTimer, 'timer')
  assert.equal(supervisor.canRestart(), true)
})
