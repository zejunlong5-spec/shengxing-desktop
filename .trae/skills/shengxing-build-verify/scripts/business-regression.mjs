#!/usr/bin/env node
// Business regressions: trailing stop phrases + clipboard non-string safety.
// Loads the real production modules; no browser/Electron runtime needed.

import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
import { pathToFileURL } from 'node:url'

function arg(name, fallback) {
  const i = process.argv.indexOf(name)
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback
}

const frontend = path.resolve(arg('--frontend', 'D:\\timeplay\\TimePlay\\frontend'))
const petMain = path.join(frontend, 'src', 'pet', 'main.js')
const stopModule = path.join(frontend, 'src', 'pet', 'stopPhrases.js')
const clipboardModule = path.join(frontend, 'electron', 'clipboardText.cjs')
const electronMain = path.join(frontend, 'electron', 'main.cjs')

if (!fs.existsSync(stopModule)) throw new Error(`missing ${stopModule}`)
if (!fs.existsSync(clipboardModule)) throw new Error(`missing ${clipboardModule}`)

const { matchStopPhrase, stripTrailingStopPhrase } = await import(pathToFileURL(stopModule).href)
const require = createRequire(import.meta.url)
const { toClipboardText, extractHttpUrl } = require(clipboardModule)

let passed = 0
function test(name, fn) {
  try {
    fn()
    passed++
    console.log(`PASS ${name}`)
  } catch (e) {
    console.error(`FAIL ${name}`)
    console.error(`  ${e && e.stack ? e.stack : e}`)
    process.exitCode = 1
  }
}

// ── stop phrases ──────────────────────────────────────────────────────────
test('stop: 就这样 is recognized with trailing punctuation', () => {
  assert.equal(matchStopPhrase('帮我查天气，就这样。'), '就这样')
})

test('stop: longest suffix wins (好了就这样 vs 就这样)', () => {
  assert.equal(matchStopPhrase('好了就这样'), '好了就这样')
})

test('stop: 就这样吧 recognized', () => {
  assert.equal(matchStopPhrase('可以了，就这样吧！'), '就这样吧')
})

test('stop: strip removes phrase and punctuation before it', () => {
  assert.equal(stripTrailingStopPhrase('帮我查一下明天的天气，就这样。'), '帮我查一下明天的天气')
})

test('stop: strip repeated phrase layers', () => {
  assert.equal(stripTrailingStopPhrase('就这样就这样。'), '')
})

test('stop: embedded phrase 我说完了演讲 must NOT trigger', () => {
  assert.equal(matchStopPhrase('我说完了演讲'), null)
  assert.equal(stripTrailingStopPhrase('我说完了演讲'), '我说完了演讲')
})

test('stop: sentence containing 就这样 mid-text must NOT trigger', () => {
  assert.equal(matchStopPhrase('我们就这样决定吧'), null)
})

test('stop: empty / punctuation / non-string safe', () => {
  assert.equal(matchStopPhrase(''), null)
  assert.equal(matchStopPhrase('  。，！ '), null)
  assert.equal(matchStopPhrase(null), null)
  assert.equal(stripTrailingStopPhrase(null), '')
})

// ── clipboard ─────────────────────────────────────────────────────────────
test('clipboard: non-string falsy values become empty string', () => {
  assert.equal(toClipboardText(null), '')
  assert.equal(toClipboardText(undefined), '')
  assert.equal(toClipboardText(0), '')
  assert.equal(toClipboardText(false), '')
})

test('clipboard: truthy non-string values are stringified, never left as number/object', () => {
  assert.equal(toClipboardText(123), '123')
  assert.equal(typeof toClipboardText({ a: 1 }), 'string')
  assert.doesNotThrow(() => extractHttpUrl(123))
  assert.equal(extractHttpUrl(123), '')
})

test('clipboard: extracts URL and trims Chinese sentence punctuation', () => {
  assert.equal(
    extractHttpUrl('看到这个 https://example.com/a?x=1。'),
    'https://example.com/a?x=1'
  )
})

test('clipboard: extracts URL and trims closing parenthesis', () => {
  assert.equal(
    extractHttpUrl('（见 https://example.com/docs）'),
    'https://example.com/docs'
  )
})

test('clipboard: no URL / empty input returns empty', () => {
  assert.equal(extractHttpUrl('没有链接'), '')
  assert.equal(extractHttpUrl(null), '')
})

// ── production wiring guard ───────────────────────────────────────────────
test('wiring: pet main.js imports and calls shared stop module', () => {
  const src = fs.readFileSync(petMain, 'utf8')
  assert.match(src, /from '\.\/stopPhrases'/)
  assert.match(src, /stripTrailingStopPhrase\(/)
  // Newer pet flow centralizes matching in updateStopConfirmation; older
  // versions call matchStopPhrase directly. Both must use the shared module.
  assert.match(src, /(?:matchStopPhrase|updateStopConfirmation)\(/)
  assert.doesNotMatch(src, /const STOP_PHRASES = \[/)
})

test('wiring: electron main.cjs uses clipboard safe parser', () => {
  const src = fs.readFileSync(electronMain, 'utf8')
  assert.match(src, /require\('\.\/clipboardText\.cjs'\)/)
  assert.match(src, /extractHttpUrl\(clipboard\.readText\(\)\)/)
  assert.match(src, /toClipboardText\(clipboard\.readText\(\)\)/)
})

if (process.exitCode) {
  console.error(`\nBUSINESS_RESULT=FAIL (${passed} passed before failure)`)
} else {
  console.log(`\nBUSINESS_RESULT=PASS (${passed} tests)`)
}
