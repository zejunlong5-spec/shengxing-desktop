'use strict'

// 听障实时字幕独立窗口契约测试：不启动 Electron，只核对主进程/preload/vite/页面接线，
// 确保菜单能打开 captions.html、不自动开麦克风/系统声音、开始后走新 raw ASR 与 partial 接口。
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const root = path.join(__dirname, '..')
const mainSrc = fs.readFileSync(path.join(root, 'electron', 'main.cjs'), 'utf8')
const preloadSrc = fs.readFileSync(path.join(root, 'electron', 'preload.cjs'), 'utf8')
const viteSrc = fs.readFileSync(path.join(root, 'vite.config.js'), 'utf8')
const capSrc = fs.readFileSync(path.join(root, 'src', 'captions', 'CaptionsApp.vue'), 'utf8')
const appSrc = fs.readFileSync(path.join(root, 'src', 'App.vue'), 'utf8')

function sliceFunction(src, name) {
  const start = src.indexOf('function ' + name)
  assert.notEqual(start, -1, '缺少函数 ' + name)
  const end = src.indexOf('\n}\n', start)
  assert.notEqual(end, -1, name + ' 函数体没有正常结束')
  return src.slice(start, end)
}

test('main.cjs 注册 captions:open / close / pin，退出时关闭字幕窗口', () => {
  assert.match(mainSrc, /ipcMain\.handle\('captions:open'/)
  assert.match(mainSrc, /ipcMain\.handle\('captions:close'/)
  assert.match(mainSrc, /ipcMain\.handle\('captions:pin'/)
  const quit = sliceFunction(mainSrc, 'quitApp')
  assert.match(quit, /captionsWindow && !captionsWindow\.isDestroyed\(\)\) captionsWindow\.close\(\)/)
})

test('字幕窗口复用同一实例、带 preload、后台不降频、加载 dist/captions.html', () => {
  const body = sliceFunction(mainSrc, 'openCaptionsWindow')
  assert.match(body, /if \(captionsWindow && !captionsWindow\.isDestroyed\(\)\)[\s\S]*?return captionsWindow/)
  assert.match(body, /preload:\s*path\.join\(__dirname,\s*'preload\.cjs'\)/)
  assert.match(body, /backgroundThrottling:\s*false/)
  assert.doesNotMatch(body, /session\s*:/)
  assert.match(body, /loadFile\(path\.join\(__dirname,\s*'\.\.',\s*'dist',\s*'captions\.html'\)\)/)
  assert.match(mainSrc, /captionsWindow\.on\('closed', \(\) => \{ captionsWindow = null \}\)/)
})

test('电脑声音采集走 Windows 回环 handler，且权限放行 display-capture', () => {
  assert.match(mainSrc, /setDisplayMediaRequestHandler/)
  assert.match(mainSrc, /callback\(\{ video: sources\[0\], audio: 'loopback' \}\)/)
  assert.match(mainSrc, /permission === 'display-capture'/)
})

test('preload 暴露字幕窗口接口，通道名与主进程一致', () => {
  assert.match(preloadSrc, /openCaptionsWindow:[\s\S]*?ipcRenderer\.invoke\('captions:open'/)
  assert.match(preloadSrc, /closeCaptionsWindow:[\s\S]*?ipcRenderer\.invoke\('captions:close'/)
  assert.match(preloadSrc, /setCaptionsPin:[\s\S]*?ipcRenderer\.invoke\('captions:pin'/)
})

test('vite 多入口包含 captions.html，页面挂载 CaptionsApp', () => {
  assert.match(viteSrc, /captions:\s*resolve\(__dirname,\s*'captions\.html'\)/)
  const html = fs.readFileSync(path.join(root, 'captions.html'), 'utf8')
  assert.match(html, /src="\/src\/captions\/main\.js"/)
  const mainEntry = fs.readFileSync(path.join(root, 'src', 'captions', 'main.js'), 'utf8')
  assert.match(mainEntry, /CaptionsApp/)
})

test('字幕页面不自动采集声音：只有点「开始字幕」才调用采集', () => {
  // onMounted 只加载偏好，不得开启 getUserMedia/getDisplayMedia
  const mounted = capSrc.slice(capSrc.indexOf('onMounted('), capSrc.indexOf('onBeforeUnmount('))
  assert.doesNotMatch(mounted, /getUserMedia|getDisplayMedia|startCapture\(\)/)
  assert.match(capSrc, /点「▶ 开始字幕」/)
  assert.match(capSrc, /不会自动打开麦克风/)
  assert.match(capSrc, /async function toggleRun/)
  assert.match(capSrc, /async function startCapture/)
  // 两种声音来源都支持
  assert.match(capSrc, /acquireAudioStream\('system'\)|acquireAudioStream\(source\.value\)/)
  assert.match(capSrc, /getDisplayMedia\(\{ video: true, audio: true \}\)/)
  assert.match(capSrc, /getUserMedia\(/)
  assert.match(capSrc, /电脑声音/)
  assert.match(capSrc, /麦克风/)
})

test('字幕页面接线 raw ASR 整句与 partial 实时字幕，并支持置顶/复制/清空/字号', () => {
  assert.match(capSrc, /\/voice\/asr\?raw=1/)
  assert.match(capSrc, /\/voice\/asr-partial/)
  // 打包版 file:// 下必须走 127.0.0.1:8000 绝对地址（相对 /api 会 Failed to fetch）
  assert.match(capSrc, /window\.location\.protocol === 'file:' \? 'http:\/\/127\.0\.0\.1:8000\/api'/)
  assert.doesNotMatch(capSrc, /fetch\(`\$\{API_BASE\}\/api\/voice/)
  assert.match(capSrc, /createCaptionEngine/)
  assert.match(capSrc, /floatTo16k/)
  assert.match(capSrc, /buildCaptionWavBlob/)
  assert.match(capSrc, /setCaptionsPin/)
  assert.match(capSrc, /closeCaptionsWindow/)
  assert.match(capSrc, /copyAll/)
  assert.match(capSrc, /clearAll/)
  assert.match(capSrc, /changeFont/)
  // 高对比大字样式
  assert.match(capSrc, /font-size/)
  assert.match(capSrc, /aria-live="polite"/)
})

test('App.vue 功能中心有「实时字幕（听障辅助）」入口', () => {
  assert.match(appSrc, /@click="openCaptions"/)
  assert.match(appSrc, /实时字幕（听障辅助）/)
  assert.match(appSrc, /<Headset \/>/)
  const body = sliceFunction(appSrc, 'openCaptions')
  assert.match(body, /openCaptionsWindow/)
})
