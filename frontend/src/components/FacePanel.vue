<template>
  <div class="fp-panel">
    <!-- 摄像头预览区（和 SignPanel 共享同一摄像头？不，独立的——用户选） -->
    <div class="fp-video-wrap">
      <video ref="videoRef" autoplay muted playsinline
             :class="{ 'fp-mirror': mirror, 'fp-streaming': isStreaming }" />
      <canvas ref="overlayRef" class="fp-overlay" />
      <div v-if="!isStreaming" class="fp-placeholder">
        <span>📷</span>
        <small>表情识别面板</small>
      </div>
      <div v-if="fps > 0" class="fp-fps">{{ fps }} FPS</div>
    </div>

    <!-- 控制栏 -->
    <div class="fp-controls">
      <el-select v-model="selectedDeviceId" placeholder="选择摄像头"
                 :disabled="isStreaming" class="fp-select">
        <el-option v-for="d in devices" :key="d.deviceId"
                   :label="d.label" :value="d.deviceId" />
      </el-select>
      <el-button size="small" @click="scanDevices" :disabled="isStreaming">🔄 扫描</el-button>
      <el-button size="small" type="primary" @click="startCamera"
                 :disabled="isStreaming || !selectedDeviceId">▶ 开摄像头</el-button>
      <el-button size="small" @click="stopCamera" :disabled="!isStreaming">⏹</el-button>
      <el-switch v-model="enablePetNotify" active-text="桌宠联动" size="small" />
    </div>

    <!-- 表情结果 -->
    <div class="fp-result" v-if="lastExpression || lastFaces.length">
      <div class="fp-expression" v-if="lastExpression">
        <span class="fp-emoji">{{ exprEmoji(lastExpression) }}</span>
        <span class="fp-label">{{ exprZh(lastExpression) }}</span>
      </div>
      <div class="fp-faces" v-if="lastFaces.length">
        <span>检测到 {{ lastFaces.length }} 张脸</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { ElMessage } from 'element-plus'

// 与 api/index.js 相同的后端地址规则：打包版 file:// 下相对 /api 永远失败且被 catch 吞掉，表情识别会静默全灭。
const API_BASE = String(import.meta.env.VITE_API_BASE || '').replace(/\/+$/, '')
  || (import.meta.env.DEV ? '/api' : (window.location.protocol === 'file:' ? 'http://127.0.0.1:8000/api' : '/api'))


const videoRef    = ref(null)
const overlayRef  = ref(null)
const mirror      = ref(true)
const isStreaming = ref(false)
const streaming   = ref(false)
const sending     = ref(false)
const devices     = ref([])
const selectedDeviceId = ref('')
const lastFaces   = ref([])
const lastExpression = ref('')
const fps         = ref(0)
const enablePetNotify = ref(true)

let stream = null
let detectTimer = null
let lastFpsCalc = 0, frameCount = 0, fpsFrames = 0

const DETECT_INTERVAL = 300   // 300ms 检测一次（比手语 200ms 稍慢）
const PET_THROTTLE = 1500     // 桌宠联动节流
const PET_HOLD = 2500         // 表情消失回 idle 延迟

let petExprSentAt = 0, petIdleSentAt = 0, petToken = 0, lastExprSeenAt = 0

onMounted(async () => {
  await scanDevices()
  // 自动亮度测试选第一个非黑设备
  scanDevicesAndPick()
})

onBeforeUnmount(() => stopCamera())

async function scanDevices() {
  try {
    const all = await navigator.mediaDevices.enumerateDevices()
    devices.value = all.filter(d => d.kind === 'videoinput')
      .map((d, i) => ({ deviceId: d.deviceId, label: d.label || `摄像头 #${i+1}` }))
  } catch {}
}

async function scanDevicesAndPick() {
  await scanDevices()
  // localStorage 匹配
  const prev = localStorage.getItem('sign_camera_deviceId')
  if (prev && devices.value.find(d => d.deviceId === prev)) {
    selectedDeviceId.value = prev; return
  }
  // 快速测亮度
  for (const d of devices.value) {
    try {
      const s = await navigator.mediaDevices.getUserMedia({
        video: { deviceId: { exact: d.deviceId }, width: { ideal: 640 } }, audio: false
      })
      const v = document.createElement('video')
      v.srcObject = s; v.muted = true; v.playsInline = true
      await new Promise(r => { v.onloadedmetadata = r; v.play().catch(() => r()) })
      const c = document.createElement('canvas')
      c.width = 640; c.height = 480
      const ctx = c.getContext('2d')
      ctx.drawImage(v, 0, 0, 640, 480)
      const data = ctx.getImageData(0, 0, 640, 480).data
      let sum = 0; for (let i = 0; i < data.length; i += 4) sum += data[i] + data[i+1] + data[i+2]
      if (sum / (data.length/4) > 2) {
        selectedDeviceId.value = d.deviceId
        localStorage.setItem('sign_camera_deviceId', d.label)
      }
      s.getTracks().forEach(t => t.stop())
      if (selectedDeviceId.value) break
    } catch {}
  }
  if (!selectedDeviceId.value && devices.value.length) {
    selectedDeviceId.value = devices.value[0].deviceId
  }
}

async function startCamera() {
  if (streaming.value || detectTimer) return // 防连点开出两条流/两个轮询
  try {
    const constraints = selectedDeviceId.value
      ? { video: { deviceId: { exact: selectedDeviceId.value }, width: { ideal: 640 }, height: { ideal: 480 } }, audio: false }
      : { video: { facingMode: 'user', width: { ideal: 640 } }, audio: false }
    stream = await navigator.mediaDevices.getUserMedia(constraints)
    videoRef.value.srcObject = stream
    isStreaming.value = true; streaming.value = true
    // 预加载 /api/face/status
    try { await fetch(`${API_BASE}/face/status`, { signal: AbortSignal.timeout(3000) }) } catch {}
    detectTimer = setInterval(captureAndDetectFace, DETECT_INTERVAL)
  } catch (e) {
    ElMessage.error(`开摄像头失败: ${e.message}`)
  }
}

function stopCamera() {
  if (detectTimer) clearInterval(detectTimer); detectTimer = null
  if (stream) { stream.getTracks().forEach(t => t.stop()); stream = null }
  if (videoRef.value) videoRef.value.srcObject = null
  isStreaming.value = false; streaming.value = false
  lastFaces.value = []; lastExpression.value = ''
  // 桌宠回 idle
  if (window.electron?.petSetState) window.electron.petSetState('idle')
}

async function captureAndDetectFace() {
  if (!streaming.value || sending.value) return
  sending.value = true
  try {
    const v = videoRef.value, c = overlayRef.value
    c.width = v.videoWidth || 640; c.height = v.videoHeight || 480
    const ctx = c.getContext('2d')
    ctx.save()
    if (mirror.value) { ctx.translate(c.width, 0); ctx.scale(-1, 1) }
    ctx.drawImage(v, 0, 0, c.width, c.height)
    ctx.restore()
    const canvas = document.createElement('canvas')
    canvas.width = v.videoWidth || 640; canvas.height = v.videoHeight || 480
    const c2 = canvas.getContext('2d')
    if (mirror.value) { c2.translate(canvas.width, 0); c2.scale(-1, 1) }
    c2.drawImage(v, 0, 0, canvas.width, canvas.height)
    const b64 = canvas.toDataURL('image/jpeg', 0.75)

    // 必须带超时：请求挂死时 sending 永远 true，识别静默停摆到重启摄像头为止
    const resp = await fetch(`${API_BASE}/face/detect`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ image: b64 }),
      signal: AbortSignal.timeout(5000)
    })
    const data = await resp.json()
    lastFaces.value = Array.isArray(data?.faces) ? data.faces : []

    // 画骨骼 + 表情文本
    ctx.clearRect(0, 0, c.width, c.height)
    if (mirror.value) { ctx.translate(c.width, 0); ctx.scale(-1, 1) }
    for (const face of lastFaces.value) {
      // 画 landmarks（稀疏一点，每 5 个点画一个，避免卡顿）
      ctx.fillStyle = '#42a5f5'; ctx.beginPath()
      const landmarks = Array.isArray(face.landmarks) ? face.landmarks : []
      for (let i = 0; i < landmarks.length; i += 5) {
        if (!Array.isArray(landmarks[i])) continue
        const p = landmarks[i]
        ctx.moveTo(p[0], p[1]); ctx.arc(p[0], p[1], 1.5, 0, Math.PI*2)
      }
      ctx.fill()
      // 画 bbox + 表情
      if (!Array.isArray(face.bbox) || face.bbox.length < 4) continue
      const [bx, by, bw, bh] = face.bbox
      ctx.strokeStyle = '#42a5f5'; ctx.lineWidth = 2
      ctx.strokeRect(bx, by, bw, bh)
      ctx.fillStyle = '#42a5f5'; ctx.font = 'bold 14px sans-serif'
      ctx.fillText(`${exprEmoji(face.expression)} ${exprZh(face.expression)}`, bx, by - 6)
    }

    const expr = lastFaces.value[0]?.expression || ''
    lastExpression.value = expr

    // FPS
    frameCount++
    const now = performance.now()
    if (now - lastFpsCalc > 1000) {
      fps.value = frameCount; frameCount = 0; lastFpsCalc = now
    }

    // 桌宠联动（独立节流，不碰 SignPanel）
    if (enablePetNotify.value) notifyPetFace(expr)

  } catch {} finally { sending.value = false }
}

function notifyPetFace(expression) {
  if (!window.electron) return
  const now = performance.now()

  if (expression && expression !== 'neutral') {
    lastExprSeenAt = now
    if (now - petExprSentAt < PET_THROTTLE) return
    petExprSentAt = now; petToken++
    window.electron.petSetState?.(`expr_${expression}`)
    const zh = exprZh(expression)
    if (zh && zh !== '中性') {
      window.electron.petShowBubble?.(`你${zh}了 😊`, String(petToken))
    }
  } else {
    if (lastExprSeenAt && now - lastExprSeenAt > PET_HOLD && now - petIdleSentAt > PET_HOLD) {
      petIdleSentAt = now
      window.electron.petHideBubble?.(String(petToken))
      window.electron.petSetState?.('idle')
      lastExprSeenAt = 0
    }
  }
}

// ── 工具 ──
function exprEmoji(e) {
  return { smile: '😊', frown: '😟', surprise: '😮', blink: '😉', mouth_open: '😮', neutral: '🙂' }[e] || '🙂'
}
function exprZh(e) {
  return { smile: '微笑', frown: '皱眉', surprise: '惊讶', blink: '眨眼', mouth_open: '张嘴', neutral: '中性' }[e] || '中性'
}
</script>

<style scoped>
.fp-panel { display: flex; flex-direction: column; gap: 8px; height: 100%; }
.fp-video-wrap { position: relative; aspect-ratio: 4/3; background: #1a1a2e; border-radius: 10px; overflow: hidden; }
.fp-video-wrap video { width: 100%; height: 100%; object-fit: cover; opacity: 0; }
.fp-video-wrap video.fp-streaming { opacity: 1; }
.fp-mirror { transform: scaleX(-1); }
.fp-overlay { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
.fp-placeholder { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; color: #888; gap: 8px; }
.fp-placeholder span { font-size: 40px; }
.fp-fps { position: absolute; top: 6px; right: 8px; font-size: 11px; color: #888; background: rgba(0,0,0,.4); padding: 2px 6px; border-radius: 4px; }
.fp-controls { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.fp-select { width: 180px; }
.fp-result { display: flex; gap: 12px; align-items: center; padding: 8px; background: #f8f8fc; border-radius: 8px; font-size: 14px; }
.fp-expression { display: flex; gap: 6px; align-items: center; }
.fp-emoji { font-size: 22px; }
.fp-label { font-weight: 500; }
</style>
