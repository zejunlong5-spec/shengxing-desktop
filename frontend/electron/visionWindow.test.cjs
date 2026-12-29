'use strict'

// 视觉识别独立窗口（手语 / 表情）主进程契约测试：
// 不启动 Electron，只核对 main.cjs / preload.cjs / vite 入口 / 渲染页之间的接线，
// 防止以后改名时主窗口菜单点了「手语识别」没反应或独立窗口加载不出来。
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const root = path.join(__dirname, '..')
const mainSrc = fs.readFileSync(path.join(root, 'electron', 'main.cjs'), 'utf8')
const preloadSrc = fs.readFileSync(path.join(root, 'electron', 'preload.cjs'), 'utf8')
const viteSrc = fs.readFileSync(path.join(root, 'vite.config.js'), 'utf8')
const visionAppSrc = fs.readFileSync(path.join(root, 'src', 'vision', 'VisionApp.vue'), 'utf8')

function sliceFunction(src, name) {
  const start = src.indexOf('function ' + name)
  assert.notEqual(start, -1, '缺少函数 ' + name)
  const end = src.indexOf('\n}\n', start)
  assert.notEqual(end, -1, name + ' 函数体没有正常结束')
  return src.slice(start, end)
}

test('main.cjs 注册 vision:open / vision:close 通道', () => {
  assert.match(mainSrc, /ipcMain\.handle\('vision:open'/)
  assert.match(mainSrc, /ipcMain\.handle\('vision:close'/)
  assert.match(mainSrc, /vision:switch-tab/)
})

test('视觉窗口用默认 session（才能拿到摄像头授权），带 preload 且后台不降频', () => {
  const body = sliceFunction(mainSrc, 'openVisionWindow')
  assert.match(body, /preload:\s*path\.join\(__dirname,\s*'preload\.cjs'\)/)
  assert.match(body, /backgroundThrottling:\s*false/)
  // 不指定自定义 session：沿用默认 session 的 media 权限放行（阅读器的 persist:reader 全拒）
  assert.doesNotMatch(body, /session\s*:/)
  // 必须用 __dirname 相对定位 dist/vision.html（旧 bug：引用了 createPetWindow 局部常量 DIST → ReferenceError 打不开窗口）
  assert.match(body, /loadFile\(path\.join\(__dirname,\s*'\.\.',\s*'dist',\s*'vision\.html'\)/)
  assert.doesNotMatch(body, /\bDIST\b/)
  assert.match(body, /vision\.html/)
})

test('重复点击复用同一窗口：已存在时聚焦并推页签，不新建第二个窗口', () => {
  const body = sliceFunction(mainSrc, 'openVisionWindow')
  assert.match(body, /if \(visionWindow && !visionWindow\.isDestroyed\(\)\)[\s\S]*?visionWindow\.focus\(\)[\s\S]*?return visionWindow/)
  assert.match(body, /visionWindow\.on\('closed', \(\) => \{[\s\S]{0,120}visionWindow = null\s*\}\)/)
})

test('preload 暴露独立窗口接口，通道名与主进程一致', () => {
  assert.match(preloadSrc, /openVisionWindow:[\s\S]*?ipcRenderer\.invoke\('vision:open'/)
  assert.match(preloadSrc, /closeVisionWindow:[\s\S]*?ipcRenderer\.invoke\('vision:close'/)
  assert.match(preloadSrc, /onVisionTab:[\s\S]*?ipcRenderer\.on\('vision:switch-tab'/)
})

test('vite 多入口包含 vision.html，页面挂载 VisionApp', () => {
  assert.match(viteSrc, /vision:\s*resolve\(__dirname,\s*'vision\.html'\)/)
  const html = fs.readFileSync(path.join(root, 'vision.html'), 'utf8')
  assert.match(html, /src="\/src\/vision\/main\.js"/)
  assert.match(visionAppSrc, /SignPanel/)
  assert.match(visionAppSrc, /FacePanel/)
  assert.match(visionAppSrc, /QrPanel/)
  assert.match(visionAppSrc, /onVisionTab/)
})

test('识物页签：识物+扫码接口接线完整，不自动开摄像头', () => {
  const qrSrc = fs.readFileSync(path.join(root, 'src', 'components', 'QrPanel.vue'), 'utf8')
  // 2026-12-29：扫码读出升级为「识物」——先本地解二维码，认不出就调视觉大模型识别任意东西
  assert.match(qrSrc, /\/vision\/recognize-object/)
  assert.match(qrSrc, /\/vision\/decode-qr/)
  assert.match(qrSrc, /enumerateDevices/)
  // 挂载时只枚举设备，不得直接 getUserMedia（用户明确要求一打开不要自动亮摄像头）
  const mounted = qrSrc.slice(qrSrc.indexOf('onMounted('), qrSrc.indexOf('onBeforeUnmount('))
  assert.doesNotMatch(mounted, /getUserMedia|startCamera\(\)/)
  // 电脑端更好用：支持选本地图片 / 拖入图片识物；摄像头可拍当前画面识物
  assert.match(qrSrc, /type="file"/)
  assert.match(qrSrc, /function handleFile/)
  assert.match(qrSrc, /@drop\.prevent="onDropFile"/)
  assert.match(qrSrc, /选图片识物/)
  assert.match(qrSrc, /function snapObject/)
  assert.match(qrSrc, /payload\.kind === 'qr'/)
  assert.match(qrSrc, /qr_kind/)
  assert.match(qrSrc, /识物结果/)
  assert.match(qrSrc, /preferLocal: true/)
})

test('表情/手势识别时小伴气泡 + 语音同步说话', () => {
  const faceSrc = fs.readFileSync(path.join(root, 'src', 'components', 'FacePanel.vue'), 'utf8')
  const signSrc = fs.readFileSync(path.join(root, 'src', 'components', 'SignPanel.vue'), 'utf8')
  // 表情：import useSpeech，非中性表情走 speak(kind:'context')，并有冷却避免持续微笑反复播报
  assert.match(faceSrc, /import \{ useSpeech \} from '@\/composables\/useSpeech'/)
  const faceNotify = sliceFunction(faceSrc, 'notifyPetFace')
  assert.match(faceNotify, /speak\(/)
  assert.match(faceNotify, /kind: 'context'/)
  assert.match(faceNotify, /lastAnnouncedExpr/)
  // 手势：notifyPet 里比手势时也 speak(kind:'context')，且同一手势有去重节流
  const signNotify = sliceFunction(signSrc, 'notifyPet')
  assert.match(signNotify, /speak\(/)
  assert.match(signNotify, /kind: 'context'/)
  assert.match(signSrc, /shouldSpeakGesture/)
  // 手动气泡 token 加前缀，避免和 useSpeech 的数字 token 撞车互相误收气泡
  assert.match(faceSrc, /`face-\$\{petToken\}`/)
  assert.match(signSrc, /`sign-\$\{petToken\}`/)
  // 识别类播报走本地 SAPI 快速通道（edge 网络慢时不至于等 7~11 秒才出声）
  assert.match(faceSrc, /preferLocal: true/)
  assert.match(signSrc, /preferLocal: true/)
})

test('视觉识别总标题图标不与手语识别页签重复', () => {
  assert.match(visionAppSrc, /class="va-title-icon"[^>]*>👁/)
  assert.doesNotMatch(visionAppSrc, /class="va-title-icon"[^>]*>🤟/)
  assert.match(visionAppSrc, />🤟 手语识别</)
})

test('表情识别面板把失败原因显示出来，不再静默吞错', () => {
  const faceSrc = fs.readFileSync(path.join(root, 'src', 'components', 'FacePanel.vue'), 'utf8')
  assert.match(faceSrc, /class="fp-status"/)
  assert.match(faceSrc, /\/face\/status/)
  assert.match(faceSrc, /requestError\.value = /)
  assert.doesNotMatch(faceSrc, /\} catch \{\} finally \{ sending\.value = false \}/)
})

test('表情叠加层坐标对齐：发原始帧、按 cover+镜像换算、停摄像头清画布', () => {
  const faceSrc = fs.readFileSync(path.join(root, 'src', 'components', 'FacePanel.vue'), 'utf8')
  // 发给后端的帧不能镜像（旧 bug：发送镜像 + 叠加层再镜像 → 框跑到脸另一侧）
  const sendBlock = faceSrc.slice(faceSrc.indexOf('const canvas = document.createElement'), faceSrc.indexOf('const b64 ='))
  assert.doesNotMatch(sendBlock, /scale\(-1|translate\(/)
  // 叠加层用统一换算工具（cover 缩放 + 镜像翻转），文字不放进翻转变换里
  assert.match(faceSrc, /coverMetrics\(/)
  assert.match(faceSrc, /mapPoint\(/)
  assert.match(faceSrc, /mapBBox\(/)
  // 关闭摄像头 / 卸载时必须清空叠加层（旧 bug：关了之后框和点还留在画面上）
  const stopBody = sliceFunction(faceSrc, 'stopCamera')
  assert.match(stopBody, /clearOverlay\(\)/)
})

test('视觉窗口声音仲裁放行：speechOwnerForEvent 识别 vision，关窗释放声音所有权', () => {
  const mainSrc = fs.readFileSync(path.join(root, 'electron', 'main.cjs'), 'utf8')
  assert.match(mainSrc, /evt\.sender === visionWindow\.webContents\) return 'vision'/)
  assert.match(mainSrc, /result\.preemptOwner === 'vision'[\s\S]{0,200}speech:preempt-main/)
  assert.match(mainSrc, /visionWindow\.on\('closed', \(\) => \{[\s\S]{0,120}speechArbiter\.releaseOwner\('vision'\)/)
})

test('App.vue 菜单走独立窗口策略 openVisionWindow，并保留浏览器回退', () => {
  const appSrc = fs.readFileSync(path.join(root, 'src', 'App.vue'), 'utf8')
  assert.match(appSrc, /@click="openVision\('sign'\)"/)
  assert.match(appSrc, /@click="openVision\('face'\)"/)
  assert.match(appSrc, /@click="openVision\('qr'\)"/)
  assert.match(appSrc, /import \{ openVisionWindow \} from '@\/utils\/visionWindow'/)
  assert.doesNotMatch(appSrc, /@click="signOpen = true"/)
  assert.doesNotMatch(appSrc, /@click="faceOpen = true"/)
})