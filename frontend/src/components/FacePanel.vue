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
      <el-switch v-model="mirror" active-text="镜像" size="small" />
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
    <!-- 状态提示：之前任何失败都被 catch{} 吞掉，界面一片空白像「不生效」，现在把原因直接写在面板上 -->
    <div class="fp-status" :class="statusKind" aria-live="polite">{{ statusText }}</div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { ElMessage } from 'element-plus'
import { coverMetrics, mapPoint, mapBBox } from '@/utils/videoOverlay'
import { useSpeech } from '@/composables/useSpeech'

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
const engineAvailable = ref(null)   // null=还没探测 / true=就绪 / false=不可用
const engineError = ref('')
const requestError = ref('')

const statusKind = computed(() => {
  if (requestError.value || engineAvailable.value === false) return 'error'
  if (!isStreaming.value) return 'idle'
  return lastFaces.value.length ? 'ok' : 'warn'
})
const statusText = computed(() => {
  if (engineAvailable.value === false) return `表情引擎不可用：${engineError.value || '初始化失败'}`
  if (requestError.value) return requestError.value
  if (!isStreaming.value) return engineAvailable.value ? '表情引擎就绪，点「▶ 开摄像头」开始（不会自动打开摄像头）' : ''
  if (!lastFaces.value.length) return '正在看…没检测到人脸，请让脸正对镜头、光线亮一点（距离 30~60 厘米）'
  return `识别中：${exprEmoji(lastExpression.value)} ${exprZh(lastExpression.value)}`
})

let stream = null
let detectTimer = null
let lastFpsCalc = 0, frameCount = 0, fpsFrames = 0

const DETECT_INTERVAL = 300   // 300ms 检测一次（比手语 200ms 稍慢）
const PET_THROTTLE = 1500     // 桌宠联动节流
const PET_HOLD = 2500         // 表情消失回 idle 延迟

let petExprSentAt = 0, petIdleSentAt = 0, petToken = 0, lastExprSeenAt = 0
// 表情语音同步：旧版只弹气泡不出声，这里加小伴语音播报 + 冷却（同一种表情 8s 内不重复念，防吵）
const { speak } = useSpeech()
let lastAnnouncedExpr = ''
let lastAnnounceAt = 0
const FACE_SPEAK_COOLDOWN_MS = 8000

onMounted(async () => {
  // 2026-12-29：只做设备枚举（enumerateDevices 不会点亮摄像头）。
  // 旧版这里还会对每路设备 getUserMedia 试亮度，会把手机那路 USB 摄像头一起唤醒，用户嫌烦。
  await scanDevices()
  const prev = localStorage.getItem('sign_camera_deviceId')
  const hit = prev && (devices.value.find(d => d.label === prev) || devices.value.find(d => d.deviceId === prev))
  selectedDeviceId.value = (hit || devices.value[0] || {}).deviceId || ''
  checkEngine()
})

async function checkEngine() {
  try {
    const resp = await fetch(`${API_BASE}/face/status`, { signal: AbortSignal.timeout(4000) })
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    const st = await resp.json()
    engineAvailable.value = !!st.available
    engineError.value = st.error || ''
  } catch (e) {
    engineAvailable.value = false
    engineError.value = `本地服务连不上（${e.message || e}）`
  }
}

onBeforeUnmount(() => stopCamera())

async function scanDevices() {
  try {
    const all = await navigator.mediaDevices.enumerateDevices()
    devices.value = all.filter(d => d.kind === 'videoinput')
      .map((d, i) => ({ deviceId: d.deviceId, label: d.label || `摄像头 #${i+1}` }))
  } catch {}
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
    requestError.value = ''
    frameCount = 0; lastFpsCalc = performance.now()
    // 开摄像头时再确认一次引擎状态（面板上能看到原因，不再静默失败）
    checkEngine()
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
  requestError.value = ''
  fps.value = 0
  clearOverlay()   // 关摄像头后把画在叠加层上的人脸框/关键点一起清掉（旧版没清，关了还留在画面上）
  // 桌宠回 idle 并收起气泡
  if (window.electron?.petHideBubble) window.electron.petHideBubble(`face-${petToken}`)
  if (window.electron?.petSetState) window.electron.petSetState('idle')
  lastExprSeenAt = 0
}

// ── 叠加层绘制 ────────────────────────────────────────────────────
// 三个坐标坑一次修清：
//  1. 发给后端的必须是「原始未镜像」的帧，后端返回的 bbox/关键点才是原始坐标；
//     旧版发送前镜像了一次、画的时候又镜像一次 → 框被镜像到脸的另一侧。
//  2. 预览是 CSS 镜像的（mirror=true），所以叠加层按「原始 x → 镜像后的屏幕 x」换算。
//  3. 视频是 object-fit: cover（容器比例和摄像头不一定一致，会裁边），叠加层必须按 cover
//     的缩放和偏移换算，并按容器 CSS 尺寸绘制，否则框会整体偏移。
//  文字不放进镜像变换里，保证字是正的。
function clearOverlay() {
  const c = overlayRef.value
  if (!c) return
  try { c.getContext('2d')?.clearRect(0, 0, c.width, c.height) } catch { /* ignore */ }
}

function drawOverlay() {
  const v = videoRef.value, c = overlayRef.value
  if (!c) return
  const wrap = c.parentElement
  const cw = Math.round(c.clientWidth || wrap?.clientWidth || 0)
  const ch = Math.round(c.clientHeight || wrap?.clientHeight || 0)
  if (!cw || !ch) return
  if (c.width !== cw) c.width = cw
  if (c.height !== ch) c.height = ch
  const ctx = c.getContext('2d')
  if (!ctx) return
  ctx.clearRect(0, 0, cw, ch)
  const faces = lastFaces.value
  if (!v || !faces.length) return

  const vw = v.videoWidth || 640, vh = v.videoHeight || 480
  const m = coverMetrics(cw, ch, vw, vh)   // object-fit: cover 的缩放/偏移
  const flip = mirror.value

  for (const face of faces) {
    const landmarks = Array.isArray(face.landmarks) ? face.landmarks : []
    // 画 landmarks（稀疏一点，每 5 个点画一个，避免卡顿）
    ctx.fillStyle = '#42a5f5'
    ctx.beginPath()
    for (let i = 0; i < landmarks.length; i += 5) {
      if (!Array.isArray(landmarks[i])) continue
      const p = landmarks[i]
      const q = mapPoint(p[0], p[1], m, flip)
      ctx.moveTo(q.x, q.y); ctx.arc(q.x, q.y, 1.5, 0, Math.PI * 2)
    }
    ctx.fill()

    // bbox（按 cover + 镜像换算；矩形左右边取两者较小/较大值，镜像后仍是正矩形）
    if (!Array.isArray(face.bbox) || face.bbox.length < 4) continue
    const box = mapBBox(face.bbox, m, flip)
    const { left, top, width: w, height: h } = box
    ctx.strokeStyle = '#42a5f5'; ctx.lineWidth = 2
    ctx.strokeRect(left, top, w, h)
    // 文字在未镜像坐标里画，保证正字；贴着框左上角，太靠上就放到框内
    ctx.fillStyle = '#42a5f5'; ctx.font = 'bold 14px sans-serif'
    const label = `${exprEmoji(face.expression)} ${exprZh(face.expression)}`
    const tw = ctx.measureText(label).width
    const lx = Math.min(Math.max(left, 2), Math.max(2, cw - tw - 4))
    const ly = top > 22 ? top - 6 : Math.min(ch - 6, top + 20)
    ctx.fillText(label, lx, ly)
  }
}

async function captureAndDetectFace() {
  if (!streaming.value || sending.value) return
  const v = videoRef.value
  if (!v || !v.videoWidth) return
  sending.value = true
  try {
    // 发送原始帧（不镜像），后端返回的坐标就是原始坐标
    const canvas = document.createElement('canvas')
    canvas.width = v.videoWidth || 640; canvas.height = v.videoHeight || 480
    canvas.getContext('2d').drawImage(v, 0, 0, canvas.width, canvas.height)
    const b64 = canvas.toDataURL('image/jpeg', 0.75)

    // 必须带超时：请求挂死时 sending 永远 true，识别静默停摆到重启摄像头为止
    const resp = await fetch(`${API_BASE}/face/detect`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ image: b64 }),
      signal: AbortSignal.timeout(5000)
    })
    if (!resp.ok) throw new Error(`表情识别接口报错 HTTP ${resp.status}`)
    const data = await resp.json()
    if (data?.available === false || data?.error) {
      requestError.value = `表情识别出错：${data.error || '引擎不可用'}`
      engineAvailable.value = data?.available === false ? false : engineAvailable.value
      engineError.value = data?.error || engineError.value
      lastFaces.value = []; lastExpression.value = ''
      clearOverlay()
      return
    }
    requestError.value = ''
    lastFaces.value = Array.isArray(data?.faces) ? data.faces : []
    lastExpression.value = lastFaces.value[0]?.expression || ''

    // 叠加层：和预览画面严格对齐（cover + 镜像 + 正字）
    drawOverlay()

    // FPS
    frameCount++
    const now = performance.now()
    if (now - lastFpsCalc > 1000) {
      fps.value = frameCount; frameCount = 0; lastFpsCalc = now
    }

    // 桌宠联动（独立节流，不碰 SignPanel）
    if (enablePetNotify.value) notifyPetFace(lastExpression.value)

  } catch (e) {
    // 不再静默吞掉：把出错原因写到面板状态条
    requestError.value = `表情识别请求失败：${e?.message || e}`
  } finally { sending.value = false }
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
      const line = `你${zh}了 😊`
      const shouldAnnounce = expression !== lastAnnouncedExpr || (now - lastAnnounceAt) > FACE_SPEAK_COOLDOWN_MS
      if (shouldAnnounce) {
        lastAnnouncedExpr = expression
        lastAnnounceAt = now
        // 气泡 + 语音同步：speak() 会把同一句显示到桌宠气泡、播完自动收起；
        // kind=context：环境播报，小伴正在回答用户时先让位不抢话
        try {
          speak(line, undefined, undefined, { kind: 'context', preferLocal: true })
        } catch {
          window.electron.petShowBubble?.(line, `face-${petToken}`)
        }
      }
      // 冷却期内不重复弹气泡/播报：speak() 自带的气泡会在播完后自动收起，
      // 旧写法在 else 里每 1.5s 再弹一次会覆盖语音气泡的 token 造成气泡残留。
    }
  } else {
    if (lastExprSeenAt && now - lastExprSeenAt > PET_HOLD && now - petIdleSentAt > PET_HOLD) {
      petIdleSentAt = now
      lastAnnouncedExpr = ''
      window.electron.petHideBubble?.(`face-${petToken}`)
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
.fp-status { padding: 6px 10px; border-radius: 8px; font-size: 13px; line-height: 1.4; background: #f4f4f5; color: #606266; }
.fp-status.ok { background: #f0f9eb; color: #529b2e; }
.fp-status.warn { background: #fdf6ec; color: #b88230; }
.fp-status.error { background: #fef0f0; color: #c45656; }
</style>