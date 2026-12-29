<!--
  QrPanel.vue（已升级为「🔍 识物」面板）— 视觉识别独立窗口第三个页签。

  能做的事：
    - 识物：选图片 / 把图片拖进窗口 / 开摄像头拍一帧 → POST /api/vision/recognize-object
      · 先本地 OpenCV 解二维码（保留扫码读出能力，不联网、零成本）
      · 不是二维码 → 云端视觉大模型用口语说出是什么（药品/食品/电器/文字告示都能读）
      · 断网/没 key → 后端退回本地 OCR 读出图片上的文字
    - 摄像头开着时每 700ms 只做本地二维码检测（免费、可连续扫），识物用「📸 拍当前画面识物」手动触发，
      避免每帧都调收费的视觉大模型。
    - 和 SignPanel / FacePanel 一样：进页面只枚举设备，不自动点亮摄像头；
      识别结果自动朗读；网址类二维码只提示「这是一个网址」不念长链接，可复制或用浏览器打开。
-->
<template>
  <div class="qr-panel" @dragover.prevent @drop.prevent="onDropFile">
    <div class="qr-video-wrap">
      <video
        ref="videoRef"
        autoplay
        muted
        playsinline
        :class="{ 'qr-mirror': mirror, 'qr-streaming': isStreaming }"
      />
      <div v-if="!isStreaming" class="qr-placeholder">
        <span>🔍</span>
        <small>点「🖼 选图片识物」选一张照片/截图，或点「▶ 开摄像头」对着要识别的东西</small>
      </div>
      <div v-if="fps > 0" class="qr-fps">{{ fps }} FPS</div>
    </div>

    <div class="qr-controls">
      <input ref="fileInputRef" type="file" accept="image/*" class="qr-file-input" @change="onPickFile" />
      <el-button size="small" type="primary" :loading="busy" @click="pickImage">🖼 选图片识物</el-button>
      <el-select v-model="selectedDeviceId" placeholder="选择摄像头" :disabled="isStreaming" class="qr-select">
        <el-option v-for="d in devices" :key="d.deviceId" :label="d.label" :value="d.deviceId" />
      </el-select>
      <el-button size="small" @click="scanDevices" :disabled="isStreaming">🔄 扫描</el-button>
      <el-button size="small" @click="startCamera" :disabled="isStreaming || !selectedDeviceId">▶ 开摄像头</el-button>
      <el-button size="small" :loading="busy" :disabled="!isStreaming || busy" @click="snapObject">📸 拍当前画面识物</el-button>
      <el-button size="small" @click="stopCamera" :disabled="!isStreaming">⏹</el-button>
      <el-switch v-model="mirror" active-text="镜像" size="small" :disabled="isStreaming" />
    </div>
    <div class="qr-tip">电脑端最方便：把照片/截图直接拖进本窗口，或点「🖼 选图片识物」。摄像头开着时会自动扫二维码和商品条形码（本地免费）；识物需联网调用视觉大模型。</div>

    <div class="qr-result" :class="{ ok: !!resultText }" aria-live="polite">
      <template v-if="resultText">
        <div class="qr-result-head">
          <span class="qr-result-tag">{{ resultTag }}</span>
          <el-button size="small" text @click="speakResult">🔊 再念一遍</el-button>
          <el-button size="small" text @click="copyResult">复制</el-button>
          <el-button
            v-if="resultKind === 'link' && canOpenExternal"
            size="small"
            text
            type="primary"
            @click="openLink"
          >用浏览器打开</el-button>
        </div>
        <div class="qr-result-text">{{ resultText }}</div>
      </template>
      <div v-else class="qr-hint">
        {{ hintText }}
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { ElMessage } from 'element-plus'
import { useSpeech } from '@/composables/useSpeech'

// 与 api/index.js 相同的后端地址规则：打包版 file:// 下相对 /api 永远失败。
const API_BASE = String(import.meta.env.VITE_API_BASE || '').replace(/\/+$/, '')
  || (import.meta.env.DEV ? '/api' : (window.location.protocol === 'file:' ? 'http://127.0.0.1:8000/api' : '/api'))

const QR_SCAN_INTERVAL = 700  // 摄像头开着时本地扫二维码的间隔（本地解码，免费）
const REPEAT_SPEAK_GAP = 4000 // 同一个内容连续识别到时不重复念

const videoRef = ref(null)
const fileInputRef = ref(null)
const mirror = ref(false)
const isStreaming = ref(false)
const devices = ref([])
const selectedDeviceId = ref('')
const resultText = ref('')
const resultKind = ref('object')   // 'object' | 'link' | 'qrtext'
const resultSource = ref('')       // 后端返回的 source，用来区分云端/本地离线结果
const fileHint = ref('')
const busy = ref(false)
const fps = ref(0)
const canOpenExternal = typeof window !== 'undefined' && !!window.electron?.openExternalUrl

let stream = null
let detectTimer = null
let sending = false
let lastSpokenAt = 0
let lastSpokenText = ''
let fpsFrames = 0
let fpsSince = 0

const { speak } = useSpeech()

const resultTag = computed(() => {
  if (resultKind.value === 'link') return '🔗 网址二维码'
  if (resultKind.value === 'qrtext') return '📝 二维码内容'
  if (resultKind.value === 'barcode') return '📊 条形码'
  // 断网/没配视觉模型密钥时，后端会改用本地 YOLOX 模型给出物品、明暗和主色
  if (resultSource.value.startsWith('local_detect')) return '📷 离线识物（本地模型）'
  if (resultSource.value.startsWith('local_scene')) return '📷 离线场景（明暗/主色）'
  if (resultSource.value === 'ocr_local_fallback') return '📄 只读到文字'
  return '🔍 识物结果'
})

const hintText = computed(() => {
  if (fileHint.value) return fileHint.value
  if (busy.value) return '正在看这张图…'
  if (isStreaming.value) return '正在自动扫二维码/条形码；想认东西就点「📸 拍当前画面识物」(会自动念出来)'
  return '点「🖼 选图片识物」选一张照片，或点「▶ 开摄像头」；二维码和商品条形码本地解码，不用联网；断网时识物会改用本地模型说出物品、明暗和主色'
})

onMounted(async () => {
  // 只做设备枚举（enumerateDevices 不会点亮摄像头）
  await scanDevices()
  const prev = localStorage.getItem('sign_camera_deviceId')
  const hit = prev && (devices.value.find((d) => d.label === prev) || devices.value.find((d) => d.deviceId === prev))
  selectedDeviceId.value = (hit || devices.value[0] || {}).deviceId || ''
})

onBeforeUnmount(() => stopCamera())

async function scanDevices() {
  try {
    const all = await navigator.mediaDevices.enumerateDevices()
    devices.value = all.filter((d) => d.kind === 'videoinput')
      .map((d, i) => ({ deviceId: d.deviceId, label: d.label || `摄像头 #${i + 1}` }))
  } catch { /* 无媒体设备权限时留空 */ }
}

async function startCamera() {
  if (isStreaming.value || detectTimer) return
  try {
    const constraints = selectedDeviceId.value
      ? { video: { deviceId: { exact: selectedDeviceId.value }, width: { ideal: 640 }, height: { ideal: 480 } }, audio: false }
      : { video: { facingMode: 'user', width: { ideal: 640 } }, audio: false }
    stream = await navigator.mediaDevices.getUserMedia(constraints)
    videoRef.value.srcObject = stream
    isStreaming.value = true
    fpsSince = performance.now()
    fpsFrames = 0
    detectTimer = setInterval(captureQrFrame, QR_SCAN_INTERVAL)
  } catch (e) {
    ElMessage.error(`开摄像头失败: ${e.message}`)
  }
}

function stopCamera() {
  if (detectTimer) { clearInterval(detectTimer); detectTimer = null }
  if (stream) { stream.getTracks().forEach((t) => t.stop()); stream = null }
  if (videoRef.value) videoRef.value.srcObject = null
  isStreaming.value = false
  fps.value = 0
}

async function postJson(path, payload, timeoutMs) {
  const resp = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(timeoutMs),
  })
  let body = null
  try { body = await resp.json() } catch { /* ignore */ }
  if (!resp.ok) {
    const detail = body?.detail || body?.message || `HTTP ${resp.status}`
    throw new Error(String(detail))
  }
  return body
}

// 识物/扫码：摄像头拍照和本地图片走同一个接口（后端先本地解二维码，不是码就调视觉大模型识物）
async function recognizeImage(dataUrl) {
  return await postJson('/vision/recognize-object', { image: dataUrl }, 30000)
}

function applyResult(payload, { speakIt = true } = {}) {
  if (!payload || !payload.text) return
  if (payload.kind === 'qr') {
    resultKind.value = payload.qr_kind === 'link' ? 'link' : 'qrtext'
  } else if (payload.kind === 'barcode') {
    resultKind.value = 'barcode'
  } else {
    resultKind.value = 'object'
  }
  resultText.value = payload.text
  resultSource.value = payload.source || ''
  fileHint.value = ''
  const now = performance.now()
  const same = payload.text === lastSpokenText && (now - lastSpokenAt) < REPEAT_SPEAK_GAP
  if (speakIt && !same) {
    lastSpokenText = payload.text
    lastSpokenAt = now
    speakResult()
  }
}

// 摄像头轮询：只做本地二维码检测（免费），识物用「📸 拍当前画面识物」手动触发
async function captureQrFrame() {
  if (!isStreaming.value || sending) return
  const v = videoRef.value
  if (!v || !v.videoWidth) return
  sending = true
  try {
    const b64 = frameDataUrl(v, mirror.value)
    const data = await postJson('/vision/decode-qr', { image: b64 }, 6000)
    fpsFrames++
    const now = performance.now()
    if (now - fpsSince >= 1000) {
      fps.value = fpsFrames
      fpsFrames = 0
      fpsSince = now
    }
    const payload = data?.data
    if (data?.status === 'ok' && payload?.found && payload.text) {
      if (payload.kind === 'barcode') {
        applyResult({ kind: 'barcode', text: payload.text })
      } else {
        applyResult({ kind: 'qr', qr_kind: payload.kind === 'link' ? 'link' : 'text', text: payload.text })
      }
    }
  } catch { /* 单帧失败不打断轮询 */ } finally { sending = false }
}

function frameDataUrl(v, mirrored = false) {
  const canvas = document.createElement('canvas')
  canvas.width = v.videoWidth || 640
  canvas.height = v.videoHeight || 480
  const ctx = canvas.getContext('2d')
  if (mirrored) { ctx.translate(canvas.width, 0); ctx.scale(-1, 1) }
  ctx.drawImage(v, 0, 0, canvas.width, canvas.height)
  return canvas.toDataURL('image/jpeg', 0.82)
}

// 拍当前画面识物：发未镜像的原始帧，包装上的文字才不会左右颠倒
async function snapObject() {
  const v = videoRef.value
  if (!v || !v.videoWidth || busy.value) return
  busy.value = true
  resultText.value = '' // 清掉上一张的旧结果，避免识别新图时还挂着旧内容
  resultSource.value = ''
  fileHint.value = '正在看画面里的东西…'
  try {
    const b64 = frameDataUrl(v, false)
    const data = await recognizeImage(b64)
    const payload = data?.data
    if (data?.status === 'ok' && payload?.found && payload.text) {
      applyResult(payload, { speakIt: true })
    } else {
      fileHint.value = '没看清画面里是什么，对准一点再拍一次试试'
    }
  } catch (e) {
    fileHint.value = `识物失败：${e?.message || e}`
  } finally { busy.value = false }
}

// ── 电脑端更顺手：选本地图片 / 截图，或直接把图片拖进窗口 ──
function pickImage() {
  fileInputRef.value?.click()
}

function onPickFile(e) {
  const f = e.target?.files?.[0]
  if (e.target) e.target.value = ''
  if (f) handleFile(f)
}

function onDropFile(e) {
  const f = e.dataTransfer?.files?.[0]
  if (f) handleFile(f)
}

async function fileToDataUrl(file) {
  // 大图（>4MB）先缩到最长边 2000px 再传，避免超过后端 8MB base64 上限
  if (file.size > 4 * 1024 * 1024) {
    const bitmap = await createImageBitmap(file)
    const maxSide = 2000
    const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(bitmap.width * scale))
    canvas.height = Math.max(1, Math.round(bitmap.height * scale))
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    try { bitmap.close?.() } catch { /* ignore */ }
    return canvas.toDataURL('image/jpeg', 0.9)
  }
  return await new Promise((resolve, reject) => {
    const fr = new FileReader()
    fr.onload = () => resolve(String(fr.result || ''))
    fr.onerror = () => reject(fr.error || new Error('读取图片失败'))
    fr.readAsDataURL(file)
  })
}

async function handleFile(file) {
  const okType = String(file?.type || '').startsWith('image/')
    || /\.(png|jpe?g|webp|bmp|gif)$/i.test(String(file?.name || ''))
  if (!file || !okType) {
    ElMessage.warning('请选择一张图片（照片或截图）')
    return
  }
  if (busy.value) return
  busy.value = true
  resultText.value = '' // 清掉上一张的旧结果
  resultSource.value = ''
  fileHint.value = '正在看这张图…（是二维码会直接读出，否则识别里面是什么东西）'
  try {
    let dataUrl = await fileToDataUrl(file)
    // 有些拖入/剪贴板图片没有 MIME，dataURL 不是 image/* 会让视觉模型拒收，这里兜成 jpeg
    if (dataUrl && !dataUrl.startsWith('data:image/')) {
      dataUrl = dataUrl.replace(/^data:[^;]*;/, 'data:image/jpeg;')
    }
    const data = await recognizeImage(dataUrl)
    const payload = data?.data
    if (data?.status === 'ok' && payload?.found && payload.text) {
      applyResult(payload, { speakIt: true })
    } else {
      fileHint.value = '这张图片没认出内容，换一张清晰一点的图片试试。'
    }
  } catch (e) {
    fileHint.value = `识别失败：${e?.message || e}`
  } finally { busy.value = false }
}

function speakResult() {
  if (!resultText.value) return
  if (resultKind.value === 'link') {
    // 语音里不念长网址（也是防止被当成指令），只提示这是网址并让用户自己打开
    speak('这是一个网址二维码，内容已经显示在屏幕上了，需要的话点「用浏览器打开」。', undefined, undefined, { kind: 'answer', preferLocal: true })
  } else if (resultKind.value === 'qrtext') {
    speak(`二维码内容是：${resultText.value}`, undefined, undefined, { kind: 'answer', preferLocal: true })
  } else {
    // 识物结果本身就是口语短句，直接念
    speak(resultText.value, undefined, undefined, { kind: 'answer', preferLocal: true })
  }
}

async function copyResult() {
  try {
    await navigator.clipboard.writeText(resultText.value)
    ElMessage.success('已复制')
  } catch {
    ElMessage.warning('复制失败，可以手动选中文字复制')
  }
}

function openLink() {
  const url = resultText.value
  if (!/^https?:\/\//i.test(url)) return
  try { window.electron?.openExternalUrl?.(url) } catch { /* ignore */ }
}

defineExpose({ handleFile, snapObject })
</script>

<style scoped>
.qr-panel { display: flex; flex-direction: column; gap: 8px; height: 100%; }
.qr-video-wrap { position: relative; flex: 1; min-height: 200px; background: #1a1a2e; border-radius: 10px; overflow: hidden; }
.qr-video-wrap video { width: 100%; height: 100%; object-fit: cover; opacity: 0; }
.qr-video-wrap video.qr-streaming { opacity: 1; }
.qr-mirror { transform: scaleX(-1); }
.qr-placeholder { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; color: #a0aec0; gap: 8px; padding: 0 24px; text-align: center; }
.qr-placeholder span { font-size: 40px; }
.qr-fps { position: absolute; top: 6px; right: 8px; font-size: 11px; color: #ddd; background: rgba(0,0,0,.4); padding: 2px 6px; border-radius: 4px; }
.qr-controls { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.qr-file-input { display: none; }
.qr-select { width: 180px; }
.qr-tip { font-size: 12px; color: #909399; line-height: 1.4; }
.qr-result { padding: 10px 12px; background: #f8f8fc; border-radius: 8px; font-size: 14px; min-height: 52px; }
.qr-result.ok { background: #f0f9eb; border: 1px solid #c2e7b0; }
.qr-result-head { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 4px; }
.qr-result-tag { font-weight: 600; color: #2f7d32; margin-right: auto; }
.qr-result-text { font-size: 16px; line-height: 1.5; color: #1f2d3d; word-break: break-all; user-select: text; }
.qr-hint { color: #909399; }
</style>