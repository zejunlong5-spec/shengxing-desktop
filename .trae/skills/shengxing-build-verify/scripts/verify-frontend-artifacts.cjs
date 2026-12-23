#!/usr/bin/env node
/*
 * verify-frontend-artifacts.cjs
 *
 * Verify that the packaged renderer is complete and contains fixes for the
 * recurring "care mode collapsed to 280px" and "chat opens at oldest message"
 * regressions. Also supports checking a dist directory and a live CDP target.
 *
 * Usage:
 *   node verify-frontend-artifacts.cjs --asar <app.asar> [--source-frontend <dir>]
 *     [--require-fresh-dist] [--dist <dir>] [--json]
 *   node verify-frontend-artifacts.cjs --dist <dir>
 *   node verify-frontend-artifacts.cjs --cdp-port 9225 [--require-chat-bottom]
 *
 * Exit 0 = all requested checks passed; 1 = verification failed; 2 = usage error.
 * This file intentionally uses only Node built-ins and @electron/asar.
 */
'use strict'

const fs = require('fs')
const path = require('path')
const http = require('http')
const crypto = require('crypto')
const { pathToFileURL } = require('url')

const args = process.argv.slice(2)
function arg(name, fallback = null) {
  const i = args.indexOf(name)
  if (i < 0) return fallback
  return args[i + 1] == null ? fallback : args[i + 1]
}
function hasFlag(name) { return args.includes(name) }

const asarPath = arg('--asar')
const distPath = arg('--dist')
const sourceFrontend = arg('--source-frontend')
const cdpPort = arg('--cdp-port')
const expectedAppAsar = arg('--expect-asar')
const requireFreshDist = hasFlag('--require-fresh-dist')
const requireChatBottom = hasFlag('--require-chat-bottom')
const jsonOutput = hasFlag('--json')
const asarModulePath = arg('--asar-module', 'D:/timeplay/TimePlay/frontend/node_modules/@electron/asar')

const results = []
function check(id, ok, detail) {
  results.push({ id, ok: !!ok, detail: detail || '' })
}
function fail(message) {
  check('usage', false, message)
  printResults()
  process.exit(2)
}
function printResults() {
  if (jsonOutput) {
    console.log(JSON.stringify({ ok: results.every(r => r.ok), results }, null, 2))
    return
  }
  for (const r of results) {
    console.log(`${r.ok ? 'PASS' : 'FAIL'} [${r.id}]${r.detail ? ' ' + r.detail : ''}`)
  }
}

function loadAsar() {
  // @electron/asar v4 是 ESM-only（package.json 用 exports 而非 main），
  // require(包目录) 会报 Cannot find module，需要回退到 lib/asar.js。
  try {
    return require(asarModulePath)
  } catch (err) {
    if (err && err.code === 'MODULE_NOT_FOUND') {
      return require(path.join(asarModulePath, 'lib', 'asar.js'))
    }
    throw err
  }
}

function normalizeAsarPath(file) {
  return file.replace(/^[\\/]+/, '').replace(/\//g, '\\')
}

function listDistFiles(files) {
  return files.filter(file => /^[\\/]?dist[\\/]/.test(file))
}

function getAppAssetTextsFromAsar(archive) {
  const asar = loadAsar()
  const files = asar.listPackage(archive)
  const distFiles = listDistFiles(files)
  const cssFiles = distFiles.filter(f => /^[\\/]?dist[\\/]assets[\\/][^\\/]+\.css$/i.test(f))
  const jsFiles = distFiles.filter(f => /^[\\/]?dist[\\/]assets[\\/][^\\/]+\.js$/i.test(f))
  const read = file => asar.extractFile(archive, normalizeAsarPath(file)).toString('utf8')
  const cssTexts = cssFiles.map(file => ({ file, text: read(file) }))
  const jsTexts = jsFiles.map(file => ({ file, text: read(file) }))
  const indexFile = distFiles.find(f => /^[\\/]?dist[\\/]index\.html$/i.test(f))
  return {
    archive,
    distFiles,
    read,
    indexHtml: indexFile ? read(indexFile) : '',
    cssFiles: cssTexts,
    jsTexts,
    mainJs: jsTexts.filter(x => /(^|[\\/])main-[^\\/]+\.js$/i.test(x.file)),
  }
}

function getAppAssetTextsFromDist(directory) {
  const assets = path.join(directory, 'assets')
  const names = fs.existsSync(assets) ? fs.readdirSync(assets) : []
  const read = name => fs.readFileSync(path.join(assets, name), 'utf8')
  return {
    directory,
    indexHtml: fs.existsSync(path.join(directory, 'index.html'))
      ? fs.readFileSync(path.join(directory, 'index.html'), 'utf8') : '',
    cssFiles: names.filter(n => n.endsWith('.css')).map(n => ({ file: n, text: read(n) })),
    jsTexts: names.filter(n => n.endsWith('.js')).map(n => ({ file: n, text: read(n) })),
    mainJs: names.filter(n => /^main-.*\.js$/i.test(n)).map(n => ({ file: n, text: read(n) })),
  }
}

function verifyAssets(assets) {
  check('dist.index', !!assets.indexHtml, 'dist/index.html exists')
  check('dist.assets', assets.cssFiles.length > 0 && assets.mainJs.length > 0,
    `css=${assets.cssFiles.length} mainJs=${assets.mainJs.length}`)

  const allCss = assets.cssFiles.map(x => x.text).join('\n')
  const badCareWidth = /body\.mode-care\s*\{\s*width\s*:\s*280px\s*\}/.test(allCss)
  check('care.no-body-width-280', !badCareWidth,
    badCareWidth ? 'found compiled body.mode-care{width:280px}' : 'body width is not locked to 280px')
  check('care.volume-selector-scoped', /body\.mode-care\s+\.volume-control(?:\[[^\]]+\])?\s*\{[^}]*width\s*:\s*280px/.test(allCss),
    'volume control rule keeps its descendant selector')

  const mainJs = assets.mainJs.map(x => x.text).join('\n')
  // Match the scroll helper itself, not any unrelated requestAnimationFrame in the bundle.
  check('chat.scroll-next-frame', /\.scrollTop=[A-Za-z_$][\w$]*\.scrollHeight[;,]requestAnimationFrame\(/.test(mainJs),
    'scrollBottom has a post-layout correction')
  check('chat.watch-messages-reference', /\.activeId,[A-Za-z_$][\w$]*\.messages,[A-Za-z_$][\w$]*\.messages\.length/.test(mainJs),
    'chat watches the messages array reference, not only its length')
  check('chat.reentry-scroll', /modelValue,[A-Za-z_$][\w$]*=>\{if\([A-Za-z_$][\w$]*\)\{(?:if\()?[A-Za-z_$][\w$]*\(\)[,;](?:if\()?!?[A-Za-z_$][\w$]*\.autoRecord/.test(mainJs),
    'opening the chat triggers scroll-to-bottom')
}

function listLocalFiles(root) {
  const out = []
  const walk = dir => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name)
      if (entry.isDirectory()) walk(full)
      else if (entry.isFile()) out.push(full)
    }
  }
  if (fs.existsSync(root)) walk(root)
  return out
}

function sha256(buffer) {
  return crypto.createHash('sha256').update(buffer).digest('hex')
}

function verifyArchiveMatchesDist(archive, directory) {
  if (!fs.existsSync(directory)) {
    check('asar.dist-matches-build', false, `dist directory missing: ${directory}`)
    return
  }
  const asar = loadAsar()
  const local = new Map()
  for (const file of listLocalFiles(directory)) {
    const rel = path.relative(directory, file).split(path.sep).join('/')
    local.set(rel, sha256(fs.readFileSync(file)))
  }
  const packed = new Map()
  for (const file of asar.listPackage(archive)) {
    if (!/^[\\/]?dist[\\/]/.test(file)) continue
    const rel = normalizeAsarPath(file).replace(/^dist\\/i, '').split(path.sep).join('/')
    if (!rel) continue
    try {
      packed.set(rel, sha256(asar.extractFile(archive, normalizeAsarPath(file))))
    } catch {
      // Directory entries are not files; listPackage normally omits them.
    }
  }
  const missing = [...local.keys()].filter(x => !packed.has(x))
  const extra = [...packed.keys()].filter(x => !local.has(x))
  const changed = [...local.keys()].filter(x => packed.has(x) && packed.get(x) !== local.get(x))
  const ok = missing.length === 0 && extra.length === 0 && changed.length === 0
  const sample = [
    missing.length && `missing:${missing.slice(0, 3).join(',')}`,
    extra.length && `extra:${extra.slice(0, 3).join(',')}`,
    changed.length && `different:${changed.slice(0, 3).join(',')}`,
  ].filter(Boolean).join(' | ')
  check('asar.dist-matches-build', ok,
    ok ? `${local.size} files byte-identical to ${directory}` : sample)
}

function newestMtime(root, predicate) {
  let newest = 0
  const stack = [root]
  let count = 0
  while (stack.length) {
    const dir = stack.pop()
    let entries
    try { entries = fs.readdirSync(dir, { withFileTypes: true }) } catch { continue }
    for (const entry of entries) {
      if (['node_modules', '.git', '__pycache__', '.vite'].includes(entry.name)) continue
      const full = path.join(dir, entry.name)
      if (entry.isDirectory()) { stack.push(full); continue }
      if (!entry.isFile() || (predicate && !predicate(full))) continue
      count++
      try { newest = Math.max(newest, fs.statSync(full).mtimeMs) } catch {}
    }
  }
  return { mtimeMs: newest, count }
}

function verifyFreshDist() {
  if (!requireFreshDist) return
  if (!sourceFrontend) return fail('--require-fresh-dist needs --source-frontend')
  const src = path.join(sourceFrontend, 'src')
  const dist = distPath || path.join(sourceFrontend, 'dist')
  const source = newestMtime(src)
  const output = newestMtime(dist, file => /\.(html|js|css|png|jpg|jpeg|svg|webp|wasm|ico)$/i.test(file))
  check('fresh.dist-exists', output.count > 0, `${output.count} built asset files`)
  check('fresh.dist-not-older-than-src', output.mtimeMs >= source.mtimeMs,
    `dist=${new Date(output.mtimeMs).toISOString()} src=${new Date(source.mtimeMs).toISOString()}`)
}

function getJson(url) {
  return new Promise((resolve, reject) => {
    const req = http.get(url, res => {
      let data = ''
      res.on('data', chunk => { data += chunk })
      res.on('end', () => {
        try { resolve(JSON.parse(data)) } catch (e) { reject(e) }
      })
    })
    req.setTimeout(5000, () => req.destroy(new Error('timeout')))
    req.on('error', reject)
  })
}

function cdpSend(ws, id, method, params = {}) {
  return new Promise(resolve => {
    const onMessage = event => {
      const msg = JSON.parse(event.data)
      if (msg.id !== id) return
      ws.removeEventListener('message', onMessage)
      resolve(msg.result)
    }
    ws.addEventListener('message', onMessage)
    ws.send(JSON.stringify({ id, method, params }))
  })
}

async function verifyLiveCdp() {
  if (!cdpPort) return
  let pages
  try { pages = await getJson(`http://127.0.0.1:${cdpPort}/json`) }
  catch (e) {
    check('cdp.connect', false, e.message)
    return
  }
  const page = pages.find(t => t.type === 'page' && (t.title || '').includes('挑战杯'))
  check('cdp.main-page', !!page, page ? page.url : 'main page not found')
  if (!page) return
  if (expectedAppAsar) {
    let matches = false
    try {
      const expectedUrl = pathToFileURL(path.join(expectedAppAsar, 'dist', 'index.html')).href.toLowerCase()
      const actualUrl = String(page.url).split('#')[0].toLowerCase()
      matches = actualUrl === expectedUrl
      check('cdp.loaded-asar', matches, matches ? expectedAppAsar : `expected=${expectedUrl} actual=${actualUrl}`)
    } catch (e) {
      check('cdp.loaded-asar', false, e.message)
    }
  }

  const ws = new WebSocket(page.webSocketDebuggerUrl)
  await new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve, { once: true })
    ws.addEventListener('error', () => reject(new Error('websocket error')), { once: true })
  })
  let callId = 0
  const evaluate = async expression => {
    const result = await cdpSend(ws, ++callId, 'Runtime.evaluate', { expression, returnByValue: true })
    if (result && result.exceptionDetails) throw new Error(result.exceptionDetails.text || 'evaluate failed')
    return result.result && result.result.value
  }
  try {
    const raw = await evaluate(`(() => {
      const rect = selector => { const e=document.querySelector(selector); if(!e)return null; const b=e.getBoundingClientRect(); return {w:Math.round(b.width),h:Math.round(b.height),x:Math.round(b.x)} };
      const list=document.querySelector('.msg-list');
      return JSON.stringify({
        mode: document.body.className,
        view: getComputedStyle(document.querySelector('.chat-main') || document.body).display,
        innerWidth,
        body: rect('body'), app: rect('.app-container'), title: rect('.app-title'),
        card: rect('.care-card'),
        messages: document.querySelectorAll('.msg-list .msg').length,
        scrollTop: list ? Math.round(list.scrollTop) : null,
        scrollHeight: list ? Math.round(list.scrollHeight) : null,
        clientHeight: list ? Math.round(list.clientHeight) : null
      });
    })()`)
    const live = JSON.parse(raw)
    check('live.body-width', live.body && live.body.w >= Math.min(800, live.innerWidth - 40),
      `body=${live.body && live.body.w} inner=${live.innerWidth}`)
    check('live.title-horizontal', !live.title || live.title.h <= 70,
      `titleHeight=${live.title && live.title.h}`)
    if (live.card) check('live.care-card-width', live.card.w >= 280, `cardWidth=${live.card.w}`)

    if (requireChatBottom) {
      await evaluate(`(() => {
        const homeButton = [...document.querySelectorAll('button')].find(b => b.innerText.includes('返回首页'));
        if (homeButton) homeButton.click();
        return true;
      })()`)
      await new Promise(resolve => setTimeout(resolve, 500))
      await evaluate(`(() => {
        const care = [...document.querySelectorAll('.care-card')].find(x => x.innerText.includes('和小伴说话'));
        if (care) care.click();
        else { const b = [...document.querySelectorAll('button')].find(x => x.innerText.includes('智能助手')); if (b) b.click(); }
        return true;
      })()`)
      await new Promise(resolve => setTimeout(resolve, 2200))
      const opened = await evaluate(`(() => {
        const list = document.querySelector('.msg-list');
        return JSON.stringify({
          messages: document.querySelectorAll('.msg-list .msg').length,
          scrollTop: list ? Math.round(list.scrollTop) : 0,
          gap: list ? Math.round(list.scrollHeight - list.scrollTop - list.clientHeight) : 0,
          display: list ? getComputedStyle(list.closest('.chat-main')).display : 'missing'
        });
      })()`)
      const chat = JSON.parse(opened)
      check('live.chat-visible', chat.display !== 'none', `display=${chat.display}`)
      if (chat.messages > 0) check('live.chat-at-bottom', chat.gap <= 40,
        `messages=${chat.messages} gap=${chat.gap}px scrollTop=${chat.scrollTop}`)
      else check('live.chat-at-bottom', true, 'empty/new conversation has no history to scroll')
    }
  } finally {
    ws.close()
  }
}

async function main() {
  if (!asarPath && !distPath && !cdpPort) return fail('one of --asar, --dist or --cdp-port is required')
  verifyFreshDist()

  if (asarPath) {
    check('asar.exists', fs.existsSync(asarPath), asarPath)
    if (!fs.existsSync(asarPath)) return printResults(), process.exit(1)
    try {
      const assets = getAppAssetTextsFromAsar(asarPath)
      check('asar.index', !!assets.indexHtml, 'readable through @electron/asar')
      verifyAssets(assets)
      if (requireFreshDist || distPath) {
        verifyArchiveMatchesDist(asarPath, distPath || path.join(sourceFrontend, 'dist'))
      }
    } catch (e) {
      check('asar.read', false, e.message)
    }
  }

  if (distPath) {
    check('dist.exists', fs.existsSync(distPath), distPath)
    if (fs.existsSync(distPath)) verifyAssets(getAppAssetTextsFromDist(distPath))
  }

  await verifyLiveCdp()
  printResults()
  process.exit(results.every(r => r.ok) ? 0 : 1)
}

main().catch(error => {
  check('verifier.exception', false, error.stack || error.message)
  printResults()
  process.exit(1)
})
