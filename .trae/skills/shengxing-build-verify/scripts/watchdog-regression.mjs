#!/usr/bin/env node
// Watchdog branch regressions: normal stop / crash restart / restart cap / env strip.
// Uses a live dummy parent and a fake app command; never touches the real app.

import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
function arg(name, fallback) {
  const i = process.argv.indexOf(name)
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback
}
const watchdog = path.resolve(arg('--watchdog', 'D:\\timeplay\\TimePlay\\frontend\\electron\\watchdog.cjs'))
if (!fs.existsSync(watchdog)) throw new Error(`missing watchdog: ${watchdog}`)

const node = process.execPath
const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'sx-wd-regression-'))
const dummyParentCode = 'setInterval(() => {}, 1000)'
let passed = 0

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)) }

function startDummyParent() {
  const child = spawn(node, ['-e', dummyParentCode], { stdio: 'ignore' })
  return child
}

function makeState(parentPid, extra = {}) {
  const id = `${Date.now()}-${Math.random().toString(36).slice(2)}`
  const dir = path.join(tmpRoot, id)
  fs.mkdirSync(dir, { recursive: true })
  const marker = path.join(dir, 'restarted.json')
  const envFile = path.join(dir, 'child-env.json')
  // Fake "app": records whether ELECTRON_RUN_AS_NODE leaked into its env.
  const appCode = `require('fs').writeFileSync(${JSON.stringify(marker)}, 'yes');` +
    `require('fs').writeFileSync(${JSON.stringify(envFile)}, JSON.stringify({runAsNode: process.env.ELECTRON_RUN_AS_NODE || null}));`
  const stateFile = path.join(dir, 'state.json')
  const state = {
    parentPid,
    stopFile: path.join(dir, 'normal-stop.flag'),
    logFile: path.join(dir, 'watchdog.log'),
    appExe: node,
    appArgs: ['-e', appCode],
    backendPid: null,
    backendPort: 59999,
    historyFile: path.join(dir, 'history.json'),
    ...extra,
  }
  fs.writeFileSync(stateFile, JSON.stringify(state), 'utf8')
  return { dir, stateFile, state, marker, envFile, logFile: state.logFile }
}

function runWatchdog(stateFile, timeoutMs = 25000) {
  return new Promise((resolve, reject) => {
    const child = spawn(node, [watchdog, '--state', stateFile], { stdio: 'ignore' })
    const timer = setTimeout(() => {
      try { child.kill() } catch {}
      reject(new Error('watchdog timeout'))
    }, timeoutMs)
    child.on('exit', (code) => { clearTimeout(timer); resolve(code) })
  })
}

async function waitFor(fn, timeoutMs = 12000, intervalMs = 250) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (fn()) return true
    await sleep(intervalMs)
  }
  return false
}

async function withDummy(fn) {
  const parent = startDummyParent()
  try { return await fn(parent) } finally {
    try { parent.kill('SIGKILL') } catch {}
  }
}

async function test(name, fn) {
  try {
    await fn()
    passed++
    console.log(`PASS ${name}`)
  } catch (e) {
    console.error(`FAIL ${name}`)
    console.error(`  ${e && e.stack ? e.stack : e}`)
    process.exitCode = 1
  }
}

await test('watchdog: normal-stop flag prevents restart after parent exit', async () => {
  await withDummy(async (parent) => {
    const c = makeState(parent.pid)
    fs.writeFileSync(c.state.stopFile, String(Date.now()))
    parent.kill('SIGKILL')
    await runWatchdog(c.stateFile)
    await sleep(1200)
    assert.equal(fs.existsSync(c.marker), false, 'fake app was restarted despite stop flag')
    assert.match(fs.readFileSync(c.logFile, 'utf8'), /正常退出标记/)
  })
})

await test('watchdog: parent crash triggers restart and strips ELECTRON_RUN_AS_NODE', async () => {
  await withDummy(async (parent) => {
    const c = makeState(parent.pid)
    parent.kill('SIGKILL')
    await runWatchdog(c.stateFile)
    assert.equal(await waitFor(() => fs.existsSync(c.marker)), true, 'fake app did not restart')
    const env = JSON.parse(fs.readFileSync(c.envFile, 'utf8'))
    assert.equal(env.runAsNode, null, `ELECTRON_RUN_AS_NODE leaked: ${env.runAsNode}`)
    assert.match(fs.readFileSync(c.logFile, 'utf8'), /已重启应用/)
  })
})

await test('watchdog: 5 restarts within 60s stops further restart', async () => {
  await withDummy(async (parent) => {
    const c = makeState(parent.pid)
    fs.writeFileSync(c.state.historyFile, JSON.stringify(Array(5).fill(Date.now())), 'utf8')
    parent.kill('SIGKILL')
    await runWatchdog(c.stateFile)
    await sleep(1200)
    assert.equal(fs.existsSync(c.marker), false, 'restarted despite cap')
    assert.match(fs.readFileSync(c.logFile, 'utf8'), /达到上限/)
  })
})

await test('watchdog: stale restart history outside 60s window does not block', async () => {
  await withDummy(async (parent) => {
    const c = makeState(parent.pid)
    fs.writeFileSync(c.state.historyFile, JSON.stringify(Array(5).fill(Date.now() - 120000)), 'utf8')
    parent.kill('SIGKILL')
    await runWatchdog(c.stateFile)
    assert.equal(await waitFor(() => fs.existsSync(c.marker)), true, 'stale history blocked restart')
  })
})

try { fs.rmSync(tmpRoot, { recursive: true, force: true }) } catch {}

if (process.exitCode) {
  console.error(`\nWATCHDOG_RESULT=FAIL (${passed} passed before failure)`)
} else {
  console.log(`\nWATCHDOG_RESULT=PASS (${passed} tests)`)
}
