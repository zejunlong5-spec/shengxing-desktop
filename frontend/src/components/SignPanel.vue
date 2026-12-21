<!--
  SignPanel.vue — Phase 6 前端：摄像头 + 实时手部 21 关键点 + 骨架 + 手势分类

  架构：
    video (getUserMedia)  →  临时 canvas 截帧  →  JPEG base64
    → POST /api/sign/detect  →  landmarks + gestures
    → overlay canvas 画骨架 (21 点 + 标准连线)

  节流：targetFPS（默认 5），单帧 HTTP 串行，上一帧没回来就跳过当前帧。
  骨架颜色：左手 #42a5f5（蓝） / 右手 #ef5350（红）
-->
<template>
  <div class="sign-panel">
    <header class="sp-header">
      <h3 class="sp-title">🤟 手语识别 · MediaPipe Hands</h3>
      <div class="sp-header-right">
        <span class="sp-status" :class="statusOk ? 'ok' : 'bad'">
          {{ statusOk ? '引擎就绪' : (status.error || '引擎未就绪') }}
        </span>
        <span v-if="isStreaming" class="sp-fps" :title="'目标 ' + targetFPS + ' fps'">
          {{ fps }} fps
        </span>
        <el-button size="small" @click="$emit('close')">关闭</el-button>
      </div>
    </header>

    <div class="sp-body">
      <!-- 摄像头 + 骨架叠加层 -->
      <div class="sp-camera-wrap" ref="cameraWrap">
        <video
          ref="videoEl"
          class="sp-video"
          autoplay
          playsinline
          muted
          :class="{ 'mirror': mirror }"
        ></video>
        <canvas
          ref="canvasEl"
          class="sp-overlay"
        ></canvas>

        <!-- 未开启摄像头时的占位提示 -->
        <div v-if="!isStreaming && !starting" class="sp-placeholder">
          <div class="sp-ph-icon">📷</div>
          <div class="sp-ph-text">点下方按钮开启摄像头</div>
          <div class="sp-ph-sub">识别双手 21 个关键点 + 6 种静态手势</div>
        </div>

        <!-- 骨架标签（双手时区分左右） -->
        <div v-if="lastHands.length" class="sp-skeleton-tag">
          <span
            v-for="(h, i) in lastHands"
            :key="i"
            class="sp-hand-chip"
            :style="{ background: handColor(h.handedness).bg, color: handColor(h.handedness).fg }"
          >
            {{ h.handedness }} 手
          </span>
        </div>
      </div>

      <!-- 右侧信息面板 -->
      <aside class="sp-info">
        <div class="sp-control">
          <el-button
            type="primary"
            :disabled="!statusOk || starting"
            :loading="starting"
            @click="startCamera"
          >
            {{ starting ? '启动中…' : '▶ 开摄像头' }}
          </el-button>
          <el-button
            type="danger"
            :disabled="!isStreaming"
            @click="stopCamera"
          >
            ■ 停止
          </el-button>
          <el-checkbox v-model="mirror" :disabled="isStreaming">镜像</el-checkbox>
        </div>

        <div class="sp-result">
          <div class="sp-result-title">当前检测</div>
          <template v-if="lastHands.length">
            <div v-for="(h, i) in lastHands" :key="i" class="sp-hand-card">
              <div class="sp-hand-header">
                <span class="sp-hand-label">{{ h.handedness }} 手</span>
                <span v-if="lastGestures[i]" class="sp-gesture-badge">
                  {{ lastGestures[i].zh }}
                  <span class="sp-gesture-en">({{ lastGestures[i].label }})</span>
                </span>
              </div>
              <div v-if="lastGestures[i]" class="sp-fingers">
                <span
                  v-for="(v, k) in lastGestures[i].finger_extended"
                  :key="k"
                  class="sp-finger"
                  :class="{ on: v }"
                >{{ FINGER_ZH[k] }}</span>
              </div>
              <div v-else class="sp-fingers empty">（未分类）</div>
            </div>
          </template>
          <div v-else class="sp-empty">
            {{ isStreaming ? '未检测到手' : '等待开启摄像头…' }}
          </div>
        </div>

        <div class="sp-spec">
          <div class="sp-spec-title">MediaPipe 手部 21 点</div>
          <div class="sp-spec-body">
            <div><b>0</b> 腕</div>
            <div><b>1-4</b> 拇指 CMC/MCP/IP/TIP</div>
            <div><b>5-8</b> 食指</div>
            <div><b>9-12</b> 中指</div>
            <div><b>13-16</b> 无名指</div>
            <div><b>17-20</b> 小指</div>
          </div>
          <div class="sp-spec-title" style="margin-top:10px">启发式手势</div>
          <div class="sp-spec-body">
            open_palm 手掌展开 · fist 拳头 · thumbs_up 点赞<br/>
            peace 剪刀 · rock_on 摇滚 · point 指向
          </div>
        </div>

        <div class="sp-status-bar" :class="{ warn: status.error }">
          <template v-if="status.error">
            ⚠️ 引擎异常：{{ status.error }}
          </template>
          <template v-else-if="!status.available">
            ⚠️ MediaPipe 不可用，手语面板无法开启
          </template>
          <template v-else>
            mediapipe {{ status.mediapipe_version || '—' }} · task {{ (status.task_size_bytes / 1024 / 1024).toFixed(1) }}MB
          </template>
        </div>
      </aside>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, onBeforeUnmount } from 'vue'
import { ElMessage } from 'element-plus'
import { getSignStatus, detectSignFrame } from '@/api'

// ── 常量 ──────────────────────────────────────────────────────

const FINGER_ZH = { thumb: '拇', index: '食', middle: '中', ring: '无', pinky: '小' }

// MediaPipe Hands 标准骨架连线（21 点）
const HAND_CONNECTIONS = [
  [0, 1], [1, 2], [2, 3], [3, 4],            // 拇指
  [0, 5], [5, 6], [6, 7], [7, 8],            // 食指
  [5, 9], [9, 10], [10, 11], [11, 12],       // 中指 + MCP 链
  [9, 13], [13, 14], [14, 15], [15, 16],     // 无名指 + MCP 链
  [13, 17], [17, 18], [18, 19], [19, 20],    // 小指 + MCP 链
  [0, 17],                                    // 腕 → 小指 MCP（掌面闭合）
]

// 骨架颜色：handedness label "Left"/"Right"（MediaPipe 返回的是镜像后的语义）
const HAND_PALETTE = {
  Left:  { stroke: '#42a5f5', fill: '#42a5f5', bg: 'rgba(66,165,245,0.15)', fg: '#1565c0' },
  Right: { stroke: '#ef5350', fill: '#ef5350', bg: 'rgba(239,83,80,0.15)',   fg: '#c62828' },
}

// ── 状态 ──────────────────────────────────────────────────────

const videoEl    = ref(null)
const canvasEl   = ref(null)
const cameraWrap = ref(null)

const status   = reactive({ available: false, error: null, mediapipe_version: null, task_size_bytes: 0 })
const statusOk = () => status.available && !status.error

const isStreaming = ref(false)
const starting    = ref(false)
const mirror      = ref(true)

const lastHands    = ref([])    // [{handedness, landmarks}]
const lastGestures = ref([])    // [{label, zh, finger_extended}]
const fps          = ref(0)

// 桌宠联动状态
let petGestureSentAt  = 0       // 上次发 gesture 给桌宠的时间戳
let petIdleSentAt     = 0       // 上次发 idle 给桌宠的时间戳
let lastHandSeenAt    = 0       // 最近一次检测到手的时间戳
let petToken          = 0        // 气泡 token（每次新气泡 +1）
const PET_HOLD_MS     = 2500    // 连续 2.5s 没检测到手 → 让桌宠回 idle
const PET_IPC_THROTTLE_MS = 1500 // 手势反馈节流

// 节流
const targetFPS  = 5
const frameMs    = 1000 / targetFPS
let nextSendAt   = 0
let sending      = false
let rafId        = null
let stream       = null
let stopFlag     = false

// FPS 统计
let fpsWindow = []     // 最近 N 帧耗时
const FPS_WINDOW_N = 15

// ── 引擎探测 ──────────────────────────────────────────────────

onMounted(async () => {
  try {
    const resp = await getSignStatus()
    Object.assign(status, resp.data || {})
  } catch (e) {
    status.error = e?.message || '探测失败'
  }
})

onBeforeUnmount(() => {
  stopCamera()
})

// ── 主入口 ────────────────────────────────────────────────────

async function startCamera() {
  if (!statusOk()) {
    ElMessage.warning('手语引擎不可用，请先启动后端或检查 MediaPipe 依赖')
    return
  }
  starting.value = true
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: 'user' },
      audio: false,
    })
    videoEl.value.srcObject = stream
    await videoEl.value.play()

    // 等 video 有了真实尺寸再设置 canvas
    const waitSize = () => new Promise((resolve) => {
      if (videoEl.value.videoWidth > 0) return resolve()
      videoEl.value.addEventListener('loadedmetadata', resolve, { once: true })
    })
    await waitSize()
    setupCanvas()

    isStreaming.value = true
    stopFlag = false
    nextSendAt = 0
    requestAnimationFrame(tick)
  } catch (e) {
    ElMessage.error('摄像头开启失败：' + (e?.message || e))
  } finally {
    starting.value = false
  }
}

function stopCamera() {
  stopFlag = true
  if (rafId) cancelAnimationFrame(rafId)
  rafId = null
  if (stream) {
    stream.getTracks().forEach(t => t.stop())
    stream = null
  }
  if (videoEl.value) videoEl.value.srcObject = null
  isStreaming.value = false
  lastHands.value = []
  lastGestures.value = []
  clearCanvas()
}

// ── 逐帧循环 ──────────────────────────────────────────────────

function tick(now) {
  if (stopFlag) return

  // FPS 统计
  fpsWindow.push(now)
  while (fpsWindow.length && now - fpsWindow[0] > 1000) fpsWindow.shift()
  fps.value = fpsWindow.length

  // 节流：没到时间或上一帧还没回来 → 只画最后一次结果（骨架保持）
  if (now >= nextSendAt && !sending) {
    captureAndSend()
    nextSendAt = now + frameMs
  }

  rafId = requestAnimationFrame(tick)
}

// ── canvas 尺寸 / 镜像处理 ────────────────────────────────────

function setupCanvas() {
  const v = videoEl.value
  const c = canvasEl.value
  c.width  = v.videoWidth  || 640
  c.height = v.videoHeight || 480
  // canvas 叠加层跟 video 一样大
  c.style.width  = v.clientWidth  + 'px'
  c.style.height = v.clientHeight + 'px'
}

// video 元素尺寸变化时同步 canvas（窗口 resize 等）
const _ro = new ResizeObserver(() => {
  if (!canvasEl.value || !videoEl.value) return
  // 保持 canvas 的像素尺寸（内部 drawing buffer）不变，只改 CSS 显示尺寸
  canvasEl.value.style.width  = videoEl.value.clientWidth  + 'px'
  canvasEl.value.style.height = videoEl.value.clientHeight + 'px'
})
onMounted(() => { if (cameraWrap.value) _ro.observe(cameraWrap.value) })

// ── 截帧 + HTTP ───────────────────────────────────────────────

async function captureAndSend() {
  sending = true
  try {
    const v = videoEl.value
    // 用 videoWidth/Height 截帧，不是 clientWidth/Height（前者是像素）
    const w = v.videoWidth, h = v.videoHeight
    if (!w || !h) return

    const tmp = document.createElement('canvas')
    tmp.width = w; tmp.height = h
    const tctx = tmp.getContext('2d')
    // 镜像：先 scale(-1,1) 再 drawImage
    if (mirror.value) {
      tctx.translate(w, 0)
      tctx.scale(-1, 1)
    }
    tctx.drawImage(v, 0, 0, w, h)

    const b64 = tmp.toDataURL('image/jpeg', 0.72).split(',')[1]

    const resp = await detectSignFrame(b64, true)
    const data = resp.data || {}

    if (data.error) {
      // 单帧后端报错（偶发）→ 静默跳过，保留上一次骨架
      return
    }
    lastHands.value = data.hands || []
    lastGestures.value = data.gestures || []
    drawSkeleton(lastHands.value)
    notifyPet(data)
  } catch (e) {
    // silent 模式：网络问题等统一静默
  } finally {
    sending = false
  }
}

// ── 桌宠联动（仅 Electron 环境有效；浏览器访问 window.electron 不存在）──

function notifyPet(data) {
  if (!window.electron || !isStreaming.value) return
  const now = performance.now()

  if ((data.hands?.length || 0) > 0) {
    lastHandSeenAt = now
    // 节流：避免每帧都发 IPC
    if (now - petGestureSentAt < PET_IPC_THROTTLE_MS) return

    // 取第一只手的手势
    const gesture = (data.gestures && data.gestures[0]) || null
    if (gesture && gesture.label !== 'unknown') {
      petGestureSentAt = now
      petToken++
      // 桌宠进 gesture 状态（Three.js 形象会自动摆姿势）
      window.electron.petSetState?.('gesture')
      // 气泡反馈（token 每次 +1，防止被迟到的旧气泡 hide 掉）
      const zh = gesture.zh
      window.electron.petShowBubble?.(`我看到你比了 ${zh}`, String(petToken))
    }
  } else {
    // 没检测到手 → 超时后让桌宠回 idle + 收起气泡
    if (lastHandSeenAt && now - lastHandSeenAt > PET_HOLD_MS && now - petIdleSentAt > PET_HOLD_MS) {
      petIdleSentAt = now
      // 隐藏气泡（传当前 token，防止旧 hide 误杀新气泡）
      window.electron.petHideBubble?.(String(petToken))
      window.electron.petSetState?.('idle')
      lastHandSeenAt = 0  // 重置，避免重复发
    }
  }
}

// ── 骨架绘制 ──────────────────────────────────────────────────

function drawSkeleton(hands) {
  const c = canvasEl.value
  if (!c) return
  const ctx = c.getContext('2d')
  ctx.clearRect(0, 0, c.width, c.height)

  if (!hands?.length) return

  for (const hand of hands) {
    const lm = hand.landmarks
    if (!lm || lm.length < 21) continue
    const color = handColor(hand.handedness)

    // 骨架连线
    ctx.strokeStyle = color.stroke
    ctx.lineWidth = 3
    ctx.lineCap = 'round'
    ctx.lineJoin = 'round'
    for (const [a, b] of HAND_CONNECTIONS) {
      const pa = lm[a], pb = lm[b]
      ctx.beginPath()
      ctx.moveTo(pa.x * c.width, pa.y * c.height)
      ctx.lineTo(pb.x * c.width, pb.y * c.height)
      ctx.stroke()
    }

    // 关节点（小实圆）
    ctx.fillStyle = color.fill
    for (let i = 0; i < lm.length; i++) {
      const p = lm[i]
      ctx.beginPath()
      ctx.arc(p.x * c.width, p.y * c.height, i === 0 ? 5 : 3.5, 0, Math.PI * 2)
      ctx.fill()
    }

    // 手腕处标 handedness
    const wrist = lm[0]
    ctx.font = 'bold 13px system-ui'
    ctx.fillStyle = color.stroke
    ctx.fillText(hand.handedness + ' hand', wrist.x * c.width + 8, wrist.y * c.height - 8)
  }
}

function clearCanvas() {
  const c = canvasEl.value
  if (!c) return
  c.getContext('2d').clearRect(0, 0, c.width, c.height)
}

function handColor(label) {
  return HAND_PALETTE[label] || HAND_PALETTE.Right
}
</script>

<style scoped>
.sign-panel {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: #fafafa;
  border-radius: 8px;
  overflow: hidden;
  font-family: system-ui, "Microsoft YaHei", sans-serif;
}

.sp-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 14px;
  background: linear-gradient(135deg, #2b6cb0, #4299e1);
  color: #fff;
}
.sp-title { margin: 0; font-size: 15px; font-weight: 600; }
.sp-header-right { display: flex; gap: 10px; align-items: center; }
.sp-status {
  font-size: 12px; padding: 2px 8px; border-radius: 10px;
  background: rgba(255,255,255,.2);
}
.sp-status.ok { background: rgba(72,187,120,.35); }
.sp-status.bad { background: rgba(245,101,101,.4); }
.sp-fps { font-family: monospace; font-size: 12px; opacity: .85; }

.sp-body {
  flex: 1; min-height: 0;
  display: flex; gap: 12px; padding: 12px;
}

.sp-camera-wrap {
  position: relative;
  flex: 1; min-width: 0;
  background: #1a202c;
  border-radius: 8px;
  overflow: hidden;
  aspect-ratio: 4/3;
  display: flex; align-items: center; justify-content: center;
}
.sp-video {
  width: 100%; height: 100%;
  object-fit: cover;
  display: block;
}
.sp-video.mirror { transform: scaleX(-1); }
.sp-overlay {
  position: absolute; inset: 0;
  width: 100%; height: 100%;
  pointer-events: none;
  z-index: 2;
}

.sp-placeholder {
  position: absolute; inset: 0;
  display: flex; flex-direction: column;
  align-items: center; justify-content: center;
  color: #a0aec0;
  pointer-events: none;
}
.sp-ph-icon { font-size: 48px; margin-bottom: 10px; opacity: .6; }
.sp-ph-text { font-size: 15px; font-weight: 500; }
.sp-ph-sub { font-size: 12px; margin-top: 4px; opacity: .7; }

.sp-skeleton-tag {
  position: absolute; top: 8px; right: 8px;
  display: flex; gap: 6px; z-index: 3;
}
.sp-hand-chip {
  font-size: 12px; padding: 2px 8px; border-radius: 10px;
  font-weight: 600;
}

.sp-info {
  width: 280px; flex-shrink: 0;
  display: flex; flex-direction: column; gap: 10px;
  overflow-y: auto;
}

.sp-control {
  display: flex; gap: 8px; align-items: center;
  padding: 10px; background: #fff; border-radius: 8px;
  box-shadow: 0 1px 3px rgba(0,0,0,.06);
}
.sp-control .el-checkbox { margin-left: auto; }

.sp-result {
  background: #fff; border-radius: 8px;
  padding: 10px; box-shadow: 0 1px 3px rgba(0,0,0,.06);
}
.sp-result-title { font-size: 13px; font-weight: 600; color: #2d3748; margin-bottom: 8px; }
.sp-hand-card {
  border-left: 3px solid #4299e1;
  padding: 6px 8px; margin-bottom: 8px;
  background: #f7fafc; border-radius: 4px;
}
.sp-hand-header { display: flex; justify-content: space-between; align-items: center; }
.sp-hand-label { font-weight: 600; font-size: 13px; color: #2b6cb0; }
.sp-gesture-badge {
  font-size: 12px; padding: 2px 8px; border-radius: 10px;
  background: #ebf8ff; color: #2b6cb0;
}
.sp-gesture-en { opacity: .6; margin-left: 2px; }
.sp-fingers { display: flex; gap: 4px; margin-top: 6px; flex-wrap: wrap; }
.sp-finger {
  font-size: 11px; padding: 1px 6px; border-radius: 8px;
  background: #edf2f7; color: #a0aec0;
}
.sp-finger.on { background: #48bb78; color: #fff; }
.sp-fingers.empty { color: #a0aec0; font-size: 12px; }
.sp-empty { color: #a0aec0; font-size: 13px; text-align: center; padding: 12px 0; }

.sp-spec {
  background: #fff; border-radius: 8px;
  padding: 10px; box-shadow: 0 1px 3px rgba(0,0,0,.06);
  font-size: 12px; color: #4a5568;
}
.sp-spec-title { font-weight: 600; color: #2d3748; margin-bottom: 4px; font-size: 12px; }
.sp-spec-body { line-height: 1.7; }
.sp-spec-body b { color: #2b6cb0; }

.sp-status-bar {
  margin-top: auto;
  padding: 8px 10px; border-radius: 6px;
  background: #f0fff4; color: #22543d; font-size: 11px;
}
.sp-status-bar.warn { background: #fff5f5; color: #9b2c2c; }
</style>
