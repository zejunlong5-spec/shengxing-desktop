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
      <div class="sp-header-right">
        <span class="sp-status" :class="statusOk ? 'ok' : 'bad'" role="status">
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

        <div class="sp-device">
          <div class="sp-device-label">📷 摄像头源</div>
          <el-select
            v-model="selectedDeviceId"
            placeholder="点扫描列出设备"
            size="small"
            :disabled="isStreaming"
            style="width:100%"
          >
            <el-option
              v-for="d in devices"
              :key="d.deviceId"
              :label="d.label || '(未命名设备 ' + d.deviceId.slice(-4) + ')'"
              :value="d.deviceId"
            />
          </el-select>
          <el-button size="small" text @click="scanDevices" :disabled="isStreaming">
            🔄 扫描
          </el-button>
        </div>

        <div class="sp-result">
          <div class="sp-result-title">当前检测</div>          <template v-if="lastHands.length">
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

        <!-- 连续手语：后端 30 帧序列模型（31 类），做一段手势后停顿半秒即出结果 -->
        <div class="sp-result sp-seq">
          <div class="sp-result-title">
            手语句子
            <span class="sp-seq-count">已完成 {{ seqCompleted }} 段</span>
          </div>
          <div v-if="signSentence" class="sp-seq-sentence" aria-live="polite">{{ signSentence }}</div>
          <div v-else class="sp-empty">
            {{ isStreaming ? '比一段手势后停半秒，我把它拼成句子' : '等待开启摄像头…' }}
          </div>
          <div v-if="seqActive && liveSign" class="sp-seq-live" aria-live="polite">当前手势：{{ liveSign }}</div>
          <div v-if="lastSigns.length" class="sp-seq-tags">
            <span v-for="(s, i) in lastSigns" :key="i" class="sp-seq-tag">
              {{ s.zh || s.gesture || '?' }}<em v-if="s.confidence"> {{ Math.round(s.confidence * 100) }}%</em>
            </span>
          </div>
          <div class="sp-seq-actions">
            <el-button size="small" text :disabled="!isStreaming" @click="clearSequence">清空句子</el-button>
            <span class="sp-seq-hint">静态手势直接成词（👍好的 / ✌️耶 / 🤟我爱你…）· 动态演示词 5 类：你好 / 再见 / 谢谢 / 早上好 / 休息 · 结果自动朗读</span>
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

        <div class="sp-status-bar" :class="{ warn: status.error }" role="status">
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
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { ElMessage } from 'element-plus'
import { getSignStatus, detectSignFrame, getSignSequence, resetSignSequence } from '@/api'
import { useSpeech } from '@/composables/useSpeech'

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
// 必须是 computed：写成普通函数时模板里 statusOk 永远为真，会出现「引擎就绪」与「引擎异常」同屏。
const statusOk = computed(() => !!status.available && !status.error)

const isStreaming = ref(false)
const starting    = ref(false)
const mirror      = ref(true)

const lastHands    = ref([])    // [{handedness, landmarks}]
const lastGestures = ref([])    // [{label, zh, finger_extended}]

// ── 连续手语（30 帧序列模型 / 31 类）──────────────────────────
const signSentence  = ref('')   // 已拼接的中文句子
const lastSigns     = ref([])   // 最近识别出的手语词
const seqCompleted  = ref(0)    // 累计完成段数
const liveSign      = ref('')   // 手还在画面里时的即时手势（后端多数表决）
const seqActive     = ref(false)
const { speak } = useSpeech()
let seqTimer = null

async function pollSignSequence() {
  if (!isStreaming.value) return
  try {
    const resp = await getSignSequence()
    const data = resp?.data || {}
    if (data.sentence) signSentence.value = data.sentence
    if (typeof data.total_completed === 'number') seqCompleted.value = data.total_completed
    seqActive.value = !!data.active
    liveSign.value = data.active ? (data.current_sign || '') : ''
    const news = (data.new_signs || []).filter(s => s && s.gesture && s.gesture !== 'unknown')
    if (news.length) {
      lastSigns.value = news.slice(-6)
      // 聋哑人打出的是手语，这里是"手语 → 语音"，把词念出来
      const words = news.map(s => s.zh || s.gesture).filter(Boolean)
      if (words.length) { try { speak(words.join('，')) } catch { /* TTS 失败不影响识别 */ } }
    }
  } catch { /* 单次轮询失败静默 */ }
}

function startSequencePolling() {
  stopSequencePolling()
  seqTimer = setInterval(pollSignSequence, 900)
}
function stopSequencePolling() {
  if (seqTimer) { clearInterval(seqTimer); seqTimer = null }
}
async function clearSequence() {
  try { await resetSignSequence() } catch { /* 忽略 */ }
  signSentence.value = ''
  lastSigns.value = []
  seqCompleted.value = 0
  liveSign.value = ''
  seqActive.value = false
}
const fps          = ref(0)

// 桌宠联动状态
let petGestureSentAt  = 0       // 上次发 gesture 给桌宠的时间戳
let petIdleSentAt     = 0       // 上次发 idle 给桌宠的时间戳
let lastHandSeenAt    = 0       // 最近一次检测到手的时间戳
let petToken          = 0        // 气泡 token（每次新气泡 +1）
const PET_HOLD_MS     = 2500    // 连续 2.5s 没检测到手 → 让桌宠回 idle
const PET_IPC_THROTTLE_MS = 1500 // 手势反馈节流
// 手势语音播报：小伴不只弹气泡，还要同步说话（旧版只弹气泡不出声）
let lastSpokenGesture = ''
let lastSpokenGestureAt = 0
const GESTURE_SPEAK_COOLDOWN_MS = 5000 // 同一个手势 5s 内不重复念
const GESTURE_SPEAK_MIN_GAP_MS = 1200  // 两次播报最小间隔，防叠音
function shouldSpeakGesture(zh, now) {
  if (!zh) return false
  if (zh === lastSpokenGesture && now - lastSpokenGestureAt < GESTURE_SPEAK_COOLDOWN_MS) return false
  if (now - lastSpokenGestureAt < GESTURE_SPEAK_MIN_GAP_MS) return false
  lastSpokenGesture = zh
  lastSpokenGestureAt = now
  return true
}

// 节流
const targetFPS  = 5
const frameMs    = 1000 / targetFPS
let nextSendAt   = 0
let sending      = false
let rafId        = null
let stream       = null
let stopFlag     = false

// 摄像头设备
const devices         = ref([])        // [{deviceId, label}]
// localStorage 存 FriendlyName 而非 deviceId —— 因为 Electron 重启后 deviceId 可能变，
// 但 FriendlyName 稳定（比如 "HD Webcam" 每次都叫这个）。
// 也顺便避免之前存了 OPPO 的 deviceId 导致即使过滤后它还被选中。
const savedDeviceLabel = localStorage.getItem('sign_camera_label') || ''
const selectedDeviceId = ref('')  // 先空着，scanDevices 时根据 savedDeviceLabel 匹配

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
  // 不在打开面板时自动枚举摄像头（会弹警告 toast 吓人）；点「开摄像头/扫描」时再枚举。
})

onBeforeUnmount(() => {
  stopCamera()
})

// ── 主入口 ────────────────────────────────────────────────────

/**
 * 多 fallback 链打开摄像头
 * 顺序：exact deviceId → ideal deviceId → facingMode user → facingMode environment → 裸调用
 * 每步失败都会收集错误原因，最后一起显示给用户
 */
async function startCamera() {
  if (!statusOk.value) {
    ElMessage.warning('手语引擎不可用，请先启动后端或检查 MediaPipe 依赖')
    return
  }

  // 安全网：如果 selectedDeviceId 是空的（onMounted 时 scanDevices 可能还没跑完），
  // 先强制扫描 —— scanDevices 是纯枚举，不调 getUserMedia，不会触发 OPPO 弹框
  if (!selectedDeviceId.value) {
    await scanDevices()
  }
  if (!selectedDeviceId.value) {
    ElMessage.warning('没找到可用摄像头 — 点 🔄 扫描 手动选一个')
    return
  }

  starting.value = true
  const errors = []

  // 先停掉可能残留的旧 stream
  if (stream) { stream.getTracks().forEach(t => t.stop()); stream = null }

  // 扩展候选：先试 selectedDeviceId（6级约束），再试 devices.value 里其他 deviceId
  // 这样如果用户选中的设备是全黑的（如 Unknown 锁死的内置摄像头），自动 fallback 到 OPPO
  const allDeviceIds = [selectedDeviceId.value]
  for (const d of devices.value) {
    if (d.deviceId !== selectedDeviceId.value) allDeviceIds.push(d.deviceId)
  }
  let allCandidates = []
  for (const devId of allDeviceIds) {
    allCandidates = allCandidates.concat(buildConstraintsCandidates(devId))
  }

  for (let i = 0; i < allCandidates.length; i++) {
    const c = allCandidates[i]
    try {
      stream = await navigator.mediaDevices.getUserMedia(c.constraints)

      // 快速亮度测试 — 拿到 stream 立刻测一帧是不是全黑
      // 如果这个 deviceId 本身是全黑的（如 Unknown 锁死的内置摄像头），skip 到下一个设备
      const quickTest = await quickCheckBrightness(stream)
      if (!quickTest.ok) {
        stream.getTracks().forEach(t => t.stop())
        stream = null
        errors.push(`  ${c.label}: 全黑（mean=${quickTest.mean.toFixed(1)}）`)
        continue  // 自动试下一个！
      }

      videoEl.value.srcObject = stream

      // 关键：await video.play() 必须成功才能保证 stream 真的在出帧
      try {
        await videoEl.value.play()
      } catch (playErr) {
        // Chrome 可能抛 AbortError（被新的 load 打断），但 srcObject 已绑好
        if (playErr?.name !== 'AbortError') throw playErr
      }

      // 等 video 有了真实尺寸再设置 canvas
      const waitSize = () => new Promise((resolve) => {
        if (videoEl.value.videoWidth > 0) return resolve()
        videoEl.value.addEventListener('loadedmetadata', resolve, { once: true })
      })
      await waitSize()
      setupCanvas()

      // 健康检查：video 是否真的在出帧（不是"黑屏 stream"）
      const track = stream.getVideoTracks()[0]

      await verifyVideoIsPlaying(track)

      isStreaming.value = true
      stopFlag = false
      nextSendAt = 0
      requestAnimationFrame(tick)
      // 新会话：清掉上一段的序列缓冲，再开始轮询"已完成手语"结果
      clearSequence()
      startSequencePolling()
      console.log(`[sign-diag] 摄像头开启成功（${track?.label || '?'}），detect 循环启动`)

      // 保存 FriendlyName（稳定）到 localStorage，而非 deviceId（易变）
      localStorage.setItem('sign_camera_label', track.label || '')

      const settings = track?.getSettings?.() || {}
      ElMessage.success(
        `✅ 已用「${track?.label || '摄像头'}」 ${settings.width || '?'}x${settings.height || '?'}`
      )
      break
    } catch (e) {
      const name = e?.name || 'UnknownError'
      const msg = e?.message || String(e)
      errors.push(`  ${c.label}: ${name} — ${msg.slice(0, 120)}`)
      if (i === allCandidates.length - 1) {
        const hint = interpretError(errors)
        ElMessage.error(
          `❌ 所有摄像头方案都打不开\n${errors.join('\n')}\n\n${hint}`,
          { duration: 8000, showClose: true }
        )
      }
    }
  }
  starting.value = false
}

/** 快速亮度检查 — getUserMedia 刚拿到 stream 时测一帧
 *  返回 { ok: boolean, mean: number, brightRatio: number }
 *  ok=true 表示画面不是全黑（mean > 2 或 非黑像素比例 > 10%）
 */
async function quickCheckBrightness(stream) {
  try {
    const v = document.createElement('video')
    v.srcObject = stream; v.muted = true; v.playsInline = true
    await new Promise(r => { v.onloadedmetadata = r; v.play().catch(() => r()) })
    // 等 500ms 让摄像头 warm-up（前几帧经常是黑的）
    await new Promise(r => setTimeout(r, 500))

    const c = document.createElement('canvas')
    c.width = 320; c.height = 240  // 小分辨率够快
    const ctx = c.getContext('2d')
    try { ctx.drawImage(v, 0, 0, c.width, c.height) } catch { return { ok: true, mean: 0, brightRatio: 0 } }
    const data = ctx.getImageData(0, 0, c.width, c.height).data
    let sum = 0, bright = 0
    for (let i = 0; i < data.length; i += 4) {
      const gray = (data[i] + data[i + 1] + data[i + 2]) / 3
      sum += gray
      if (gray > 5) bright++
    }
    const mean = sum / (data.length / 4)
    const brightRatio = bright / (data.length / 4)
    return { ok: mean > 2 || brightRatio > 0.1, mean, brightRatio }
  } catch {
    return { ok: true, mean: 0, brightRatio: 0 }  // 测不了就当通过
  }
}

/** 等几帧确认 video 真的在出画面（不是空 stream） */
function verifyVideoIsPlaying(track) {
  return new Promise((resolve, reject) => {
    const v = videoEl.value
    const ctx = document.createElement('canvas').getContext('2d')
    const w = v.videoWidth, h = v.videoHeight
    if (!w || !h) { reject(new Error('video 无尺寸')); return }

    let ticks = 0
    let nonZeroTicks = 0
    const check = () => {
      ticks++
      try {
        ctx.drawImage(v, 0, 0, w, h, 0, 0, 1, 1)  // 缩到 1x1 省 CPU
        const data = ctx.getImageData(0, 0, 1, 1).data
        // 看 1x1 像素是不是全黑（全 0）
        if (data[0] || data[1] || data[2]) nonZeroTicks++
      } catch { /* SecurityError in some configs */ }

      const rs = track?.readyState
      if (rs === 'ended' || rs === 2 /*ended*/) {
        reject(new Error('Track readyState=ended（设备已断开）'))
        return
      }
      if (nonZeroTicks >= 2) { resolve(); return }
      if (ticks > 30) {
        reject(new Error('连续 30 帧全黑（设备被占用或 USB 供电不足）'))
        return
      }
      requestAnimationFrame(check)
    }
    requestAnimationFrame(check)
  })
}

/** 构建多级别 fallback 约束 */
function buildConstraintsCandidates(deviceId) {
  if (deviceId) {
    return [
      { label: '精确 deviceId(exact) + 640x480', constraints: { audio: false, video: { deviceId: { exact: deviceId }, width: { ideal: 640 }, height: { ideal: 480 } } } },
      { label: 'deviceId(非 exact) + 640x480', constraints: { audio: false, video: { deviceId: deviceId, width: { ideal: 640 }, height: { ideal: 480 } } } },
      { label: 'deviceId(无分辨率约束)', constraints: { audio: false, video: { deviceId: deviceId } } },
      { label: '回退 facingMode:user', constraints: { audio: false, video: { facingMode: 'user', width: { ideal: 640 }, height: { ideal: 480 } } } },
      { label: '回退 facingMode:environment', constraints: { audio: false, video: { facingMode: { ideal: 'environment' } } } },
      { label: '裸 video:true (最宽松)', constraints: { audio: false, video: true } },
    ]
  }
  return [
    { label: 'facingMode:user + 640x480', constraints: { audio: false, video: { facingMode: 'user', width: { ideal: 640 }, height: { ideal: 480 } } } },
    { label: 'facingMode:environment', constraints: { audio: false, video: { facingMode: { ideal: 'environment' } } } },
    { label: '裸 video:true', constraints: { audio: false, video: true } },
  ]
}

/** 把原始 error 名翻译成能让用户理解的话 */
function interpretError(errors) {
  const joined = errors.join(' ')
  if (/PermissionDenied|NotAllowedError/i.test(joined))
    return '👉 请在 Windows 设置 → 隐私和安全性 → 摄像头，确认「桌面应用可以访问摄像头」已开启'
  if (/NotFoundError|Requested device not found/i.test(joined))
    return '👉 该设备已被拔出或被其他程序（如微信/Zoom/OpenCV）占用，关闭后重试'
  if (/NotReadableError|Could not start video source/i.test(joined))
    return '👉 摄像头被其他程序独占（如微信/Zoom/笔记本指纹识别），关闭后重试；或尝试重启声行'
  if (/OverconstrainedError/i.test(joined))
    return '👉 设备不支持请求的分辨率/格式，已用最宽松约束重试过仍不行'
  if (/AbortError/i.test(joined))
    return '👉 设备初始化超时，可能是 USB 供电不足（手机摄像头常见），换个 USB 口或插电'
  return '👉 试试：① 换 USB 口 ② 关闭其他用摄像头的程序 ③ 重启声行.exe'
}

// ── 摄像头设备扫描 ────────────────────────────────────────────
// 绝对不能在这里调任何形式的 getUserMedia！
// 原因：Electron 里 setPermissionRequestHandler / CheckHandler 已放行权限，
// 不需要 probe。任何 getUserMedia（哪怕裸 video:true）都会触发 Windows 的
// USB 摄像头握手 —— 当 OPPO 手机等 USB 摄像头插着时，会弹"断开连接"对话框，
// 导致设备状态混乱。此函数只做纯枚举，不碰任何媒体流。

// ⚠️ Windows 上所有摄像头 FriendlyName 全叫 "HD Webcam" — 无法用名字区分！
// 之前的 PHONE_HINTS / VIRTUAL_HINTS 正则在 Windows 上完全没用，全部匹配不上。
// 所以 scanDevices 现在直接返回所有 videoinput 设备，让用户自己选。
// 枚举本身不会触发 USB 握手，只有 getUserMedia 才会。

async function scanDevices() {
  try {
    if (!navigator.mediaDevices?.enumerateDevices) {
      ElMessage.warning('浏览器不支持 enumerateDevices()')
      return
    }

    // 纯枚举 —— 完全不调 getUserMedia（不触发 USB 握手）
    const all = await navigator.mediaDevices.enumerateDevices()
    const list = all
      .filter(d => d.kind === 'videoinput')
      .map((d, idx) => ({
        deviceId: d.deviceId,
        label: d.label || `摄像头 #${idx + 1}（未授权）`,
      }))

    devices.value = list

    if (list.length === 0) {
      ElMessage.warning('浏览器没枚举到任何摄像头 — 检查 Windows 隐私设置（桌面应用访问摄像头）')
      selectedDeviceId.value = ''
      return
    }

    // 自动选中：先用 localStorage 存的 FriendlyName 匹配（稳定）
    // 没匹配上就选 list[0]（让 startCamera 里的亮度测试兜底）
    const prevLabel = localStorage.getItem('sign_camera_label')
    const matched = prevLabel && list.find(d => d.label === prevLabel)
    selectedDeviceId.value = matched ? matched.deviceId : list[0].deviceId
  } catch (e) {
    // 扫描失败静默
  }
}

function stopCamera() {
  stopFlag = true
  stopSequencePolling()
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
    if (!w || !h) {
      _signDiag('video 尺寸为 0，跳过截帧')
      return
    }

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
      _signDiag(`后端报错: ${data.error}`)
      return
    }
    _signDiag(`帧${w}x${h} ${Math.round(b64.length / 1024)}KB hands=${data.num_hands ?? '?'} ${((data.gestures || []).map(g => g.zh || g.label).join('/')) || '-'}`)
    lastHands.value = data.hands || []
    lastGestures.value = data.gestures || []
    drawSkeleton(lastHands.value)
    notifyPet(data)
  } catch (e) {
    // silent 模式：网络问题等统一静默
    console.log(`[sign-diag] 捕获/发送异常: ${e?.name || 'Error'}: ${String(e?.message || e).slice(0, 120)}`)
  } finally {
    sending = false
  }
}

/** [sign-diag] 节流诊断日志（2s 一条）→ 渲染进程 console 进 crash.log */
function _signDiag(msg) {
  const now = performance.now()
  if (now - (window._signDiagAt || 0) < 2000) return
  window._signDiagAt = now
  console.log(`[sign-diag] ${msg}`)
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
      // 气泡 + 语音同步反馈（token 每次 +1，防止被迟到的旧气泡 hide 掉）
      const zh = gesture.zh
      const line = `我看到你比了 ${zh}`
      if (shouldSpeakGesture(zh, now)) {
        // speak() 播报时会把同一句同步显示到桌宠气泡、播完自动收起；
        // kind=context：这是环境播报，小伴正在回答用户时先让位、不抢话
        try {
          speak(line, undefined, undefined, { kind: 'context', preferLocal: true })
        } catch {
          window.electron.petShowBubble?.(line, `sign-${petToken}`)
        }
      }
      // 冷却/去重期内不再手动弹气泡，避免覆盖 speak() 自带气泡的 token（详见 FacePanel 注释）

      // 🆕 触发小伴对话：agent_prompt 是后端给的建议对话
      const prompt = gesture.agent_prompt
      if (prompt && now - (window._signLastAgentPromptAt || 0) > 8000) {
        // 节流 8s：同一种手势不要反复触发对话
        window._signLastAgentPromptAt = now
        window.electron.petShowBubble?.(prompt, `sign-${petToken + 1}`)
        // 触发 AgentChat（如果有全局事件总线/方法的话）
        if (typeof window.electron?.signAgentPrompt === 'function') {
          window.electron.signAgentPrompt(prompt)
        }
        // 兜底：发事件让 App.vue/AgentChat.vue 监听
        window.dispatchEvent(new CustomEvent('sign-agent-prompt', { detail: { prompt } }))
      }
    }
  } else {
    // 没检测到手 → 超时后让桌宠回 idle + 收起气泡
    if (lastHandSeenAt && now - lastHandSeenAt > PET_HOLD_MS && now - petIdleSentAt > PET_HOLD_MS) {
      petIdleSentAt = now
      // 隐藏气泡（传当前 token，防止旧 hide 误杀新气泡）
      window.electron.petHideBubble?.(`sign-${petToken}`)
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

.sp-device {
  background: #fff; border-radius: 8px;
  padding: 10px; box-shadow: 0 1px 3px rgba(0,0,0,.06);
}
.sp-device-label { font-size: 12px; font-weight: 600; color: #2d3748; margin-bottom: 6px; }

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

/* ── 连续手语 / 手语句子 ───────────────────────────────────── */
.sp-seq { border-top: 1px dashed #e2e8f0; }
.sp-seq-count { float: right; font-size: 11px; color: #a0aec0; font-weight: 400; }
.sp-seq-sentence {
  font-size: 15px; font-weight: 600; color: #1a365d;
  background: #f0f7ff; border-radius: 8px; padding: 8px 10px;
  line-height: 1.5; word-break: break-all;
}
.sp-seq-live {
  margin-top: 6px; font-size: 13px; color: #2b6cb0;
  background: #ebf8ff; border-radius: 6px; padding: 4px 8px;
}
.sp-seq-tags { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0 4px; }
.sp-seq-tag {
  font-size: 12px; color: #2d5f4f; background: #e8f6ef;
  border-radius: 999px; padding: 2px 8px;
}
.sp-seq-tag em { font-style: normal; color: #8aa; }
.sp-seq-actions { display: flex; align-items: center; justify-content: space-between; }
.sp-seq-hint { font-size: 11px; color: #b0b8c4; }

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
