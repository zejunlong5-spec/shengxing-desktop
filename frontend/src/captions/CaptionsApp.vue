<template>
  <div class="cap-root">
    <header class="cap-bar">
      <div class="cap-title">
        <span class="cap-title-icon" aria-hidden="true">📝</span>
        <div>
          <strong>实时字幕</strong>
          <small>听障辅助 · 电脑声音 / 麦克风</small>
        </div>
      </div>
      <div class="cap-actions">
        <span class="cap-status" :class="{ live: running, starting: starting, silent: running && silenceHint }" role="status" aria-live="polite">
          <i class="cap-dot" aria-hidden="true"></i>{{ statusText }}
        </span>
        <button v-if="hasPin" type="button" class="cap-btn" :class="{ on: pinned }" @click="togglePin">
          {{ pinned ? '📌 已置顶' : '📌 置顶' }}
        </button>
        <button type="button" class="cap-btn" :disabled="!lines.length" @click="copyAll">复制全文</button>
        <button type="button" class="cap-btn" :disabled="!lines.length && !pendingText" @click="clearAll">清空</button>
        <button type="button" class="cap-btn" @click="closeWin">关闭窗口</button>
      </div>
    </header>

    <section class="cap-controls" aria-label="字幕控制">
      <div class="cap-sources" role="group" aria-label="声音来源">
        <button
          type="button"
          class="cap-src"
          :class="{ active: source === 'system' }"
          :aria-pressed="source === 'system'"
          @click="chooseSource('system')"
        >💻 电脑声音<small>网课 / 视频 / 会议</small></button>
        <button
          type="button"
          class="cap-src"
          :class="{ active: source === 'mic' }"
          :aria-pressed="source === 'mic'"
          @click="chooseSource('mic')"
        >🎤 麦克风<small>面对面说话</small></button>
      </div>
      <div class="cap-font" role="group" aria-label="字幕字号">
        <button type="button" class="cap-btn" aria-label="减小字号" @click="changeFont(-4)">A-</button>
        <span>{{ fontSize }}px</span>
        <button type="button" class="cap-btn" aria-label="增大字号" @click="changeFont(4)">A+</button>
      </div>
      <button
        type="button"
        class="cap-run"
        :class="{ running }"
        :disabled="starting"
        @click="toggleRun"
      >{{ starting ? '正在启动…' : (running ? '⏹ 停止字幕' : '▶ 开始字幕') }}</button>
    </section>

    <p v-if="errorTip" class="cap-error" role="alert">{{ errorTip }}</p>
    <p v-else class="cap-tip">{{ tipText }}</p>
    <div v-if="running" class="cap-live" aria-live="polite">
      <span class="cap-meter-label">收音</span>
      <span class="cap-meter" aria-hidden="true"><i :style="{ width: levelPct + '%' }" :class="{ on: level > 0.04 }"></i></span>
      <span class="cap-live-hint" :class="{ warn: silenceHint }">{{ liveHint }}</span>
    </div>

    <main ref="stageRef" class="cap-stage" aria-live="polite" aria-label="实时字幕内容">
      <div v-if="!lines.length && !pendingText" class="cap-empty">
        <div class="cap-empty-icon" aria-hidden="true">👂</div>
        <p>点「▶ 开始字幕」，把电脑里播放的声音或麦克风里说的话，实时变成大字字幕。</p>
        <small>不会自动打开麦克风；点开始才开始采集。字幕记录只保存在本机；联网识别时当前这句音频会发给千问方言通道。</small>
      </div>
      <template v-else>
        <p
          v-for="(line, i) in lines"
          :key="i"
          class="cap-line"
          :style="{ fontSize: fontSize + 'px' }"
        >{{ line }}</p>
        <p
          v-if="pendingText"
          class="cap-line cap-pending"
          :style="{ fontSize: fontSize + 'px' }"
        >{{ pendingText }}</p>
      </template>
    </main>

    <footer class="cap-foot">
      <span>已记录 {{ lines.length }} 句</span>
      <span>适合网课/视频/会议里的人声和歌词；纯音乐、伴奏没有人声时不会出字，也不能识别歌名</span>
      <span>识别引擎：声行本地 ASR（联网时自动走千问方言通道）；字幕仅本机显示</span>
    </footer>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { createCaptionEngine, floatTo16k, buildCaptionWavBlob } from './captionEngine.js'

// 与 api/index.js、QrPanel 相同的后端地址规则：打包版 file:// 下相对 /api 永远失败。
const API_BASE = String(import.meta.env.VITE_API_BASE || '').replace(/\/+$/, '')
  || (import.meta.env.DEV ? '/api' : (window.location.protocol === 'file:' ? 'http://127.0.0.1:8000/api' : '/api'))
const FONT_KEY = 'sx_caption_font_size'
const SOURCE_KEY = 'sx_caption_source'

const hasPin = typeof window !== 'undefined' && typeof window.electron?.setCaptionsPin === 'function'
const running = ref(false)
const starting = ref(false)
const source = ref('system')
const fontSize = ref(40)
const pinned = ref(false)
const lines = ref([])
const pendingText = ref('')
const errorTip = ref('')
const stageRef = ref(null)
const level = ref(0)
const silenceHint = ref(false)

let engine = null
let audio = null
let levelTimer = null
let lastLoudAt = 0

const levelPct = computed(() => Math.round(Math.min(1, level.value * 1.6) * 100))
const liveHint = computed(() => {
  if (silenceHint.value) return '已经 2 秒多没听到声音：确认电脑正在播放、系统音量没静音；也可切到「🎤 麦克风」'
  if (level.value > 0.04) return '已收到声音，正在识别…（纯音乐/伴奏没有人声不会出字，有人声或歌词才会转写）'
  return '正在收音…'
})

const statusText = computed(() => {
  if (starting.value) return '正在启动…'
  if (!running.value) return '未开始'
  if (silenceHint.value) return '没听到声音'
  return source.value === 'system' ? '正在听电脑声音…' : '正在听麦克风…'
})
const tipText = computed(() => (
  source.value === 'system'
    ? '把电脑正在播放的声音（网课、视频、会议、带人声的歌曲）实时变成字幕；点「开始字幕」后才会抓取，不会自动开启。'
    : '把麦克风里说的话实时变成字幕（适合面对面交流）；点「开始字幕」后才会打开麦克风，不会自动开启。'
))

function loadPrefs() {
  try {
    const s = localStorage.getItem(SOURCE_KEY)
    if (s === 'system' || s === 'mic') source.value = s
    const f = Number(localStorage.getItem(FONT_KEY))
    if (Number.isFinite(f) && f >= 24 && f <= 72) fontSize.value = f
  } catch { /* localStorage 不可用时用默认值 */ }
}
function savePref(key, val) { try { localStorage.setItem(key, String(val)) } catch { /* ignore */ } }

function changeFont(delta) {
  fontSize.value = Math.min(72, Math.max(24, fontSize.value + delta))
  savePref(FONT_KEY, fontSize.value)
}

function scrollBottom() {
  nextTick(() => {
    const el = stageRef.value
    if (el) el.scrollTop = el.scrollHeight
  })
}
watch([lines, pendingText], scrollBottom, { deep: true })

async function postAudio(path, samples) {
  const form = new FormData()
  form.append('file', buildCaptionWavBlob(samples), 'caption.wav')
  const resp = await fetch(`${API_BASE}${path}`, { method: 'POST', body: form })
  if (!resp.ok) throw new Error(`后端返回 ${resp.status}`)
  const data = await resp.json()
  if (data?.status !== 'ok') throw new Error(data?.message || '识别失败')
  return String(data?.data?.text || '').trim()
}

const requestAsr = (samples) => postAudio('/voice/asr?raw=1', samples)
const requestPartial = (samples) => postAudio('/voice/asr-partial?captions=1', samples)

function friendlyMediaError(e, kind) {
  const name = e?.name || ''
  if (name === 'NotAllowedError' || name === 'SecurityError') {
    return kind === 'mic' ? '麦克风权限被拒绝，请在系统设置里允许声行使用麦克风' : '没有拿到电脑声音采集权限'
  }
  if (name === 'NotFoundError') return kind === 'mic' ? '没找到可用的麦克风' : '没找到可采集的声音来源'
  return e?.message || '设备打开失败'
}

async function acquireAudioStream(kind) {
  if (!navigator.mediaDevices) throw new Error('当前环境不支持采集声音，请在声行电脑桌面版里使用')
  if (kind === 'mic') {
    try {
      return await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        video: false,
      })
    } catch (e) {
      throw new Error(friendlyMediaError(e, 'mic'))
    }
  }
  if (typeof navigator.mediaDevices.getDisplayMedia !== 'function') {
    throw new Error('当前环境不支持抓取电脑声音，请切换为「🎤 麦克风」')
  }
  let stream
  try {
    stream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: true })
  } catch (e) {
    throw new Error(`没拿到电脑声音：${friendlyMediaError(e, 'system')}。可改用「🎤 麦克风」`)
  }
  const audioTracks = stream.getAudioTracks()
  if (!audioTracks.length) {
    stream.getTracks().forEach((t) => { try { t.stop() } catch { /* ignore */ } })
    throw new Error('没抓到电脑声音：电脑可能没在播放声音，或声卡不支持回环采集，请改用「🎤 麦克风」')
  }
  // 视频轨不需要，立即释放；只保留系统声音回环音轨
  stream.getVideoTracks().forEach((t) => { try { t.stop() } catch { /* ignore */ } })
  return new MediaStream(audioTracks)
}

function cleanupAudio() {
  if (levelTimer) { clearInterval(levelTimer); levelTimer = null }
  if (!audio) return
  const { stream, ctx, srcNode, proc, mute } = audio
  audio = null
  try { if (proc) proc.onaudioprocess = null } catch { /* ignore */ }
  try { srcNode?.disconnect() } catch { /* ignore */ }
  try { proc?.disconnect() } catch { /* ignore */ }
  try { mute?.disconnect() } catch { /* ignore */ }
  try { stream?.getTracks().forEach((t) => t.stop()) } catch { /* ignore */ }
  try { ctx?.close?.() } catch { /* ignore */ }
}

async function startCapture() {
  if (starting.value || running.value) return
  starting.value = true
  errorTip.value = ''
  let stream = null
  try {
    stream = await acquireAudioStream(source.value)
    const Ctx = window.AudioContext || window.webkitAudioContext
    if (!Ctx) throw new Error('当前环境不支持音频处理')
    const ctx = new Ctx()
    if (ctx.state === 'suspended') { try { await ctx.resume() } catch { /* ignore */ } }
    const srcNode = ctx.createMediaStreamSource(stream)
    const proc = ctx.createScriptProcessor(4096, 1, 1)
    const mute = ctx.createGain()
    mute.gain.value = 0
    const eng = createCaptionEngine({
      postAsr: requestAsr,
      postPartial: requestPartial,
      onPending: (t) => { pendingText.value = t; if (t) errorTip.value = '' },
      onLine: (t) => {
        lines.value = [...lines.value.slice(-199), t]
        pendingText.value = ''
        errorTip.value = ''
      },
      onError: (e) => {
        errorTip.value = `字幕识别失败：${e?.message || '后端无响应，请确认声行服务正在运行'}`
        ElMessage.error('字幕识别失败，请检查声行服务是否正常')
      },
      onLevel: (v) => {
        level.value = v
        if (v > 0.04) {
          lastLoudAt = Date.now()
          if (silenceHint.value) silenceHint.value = false
        }
      },
    })
    proc.onaudioprocess = (ev) => {
      const f32 = ev.inputBuffer.getChannelData(0)
      eng.push(floatTo16k(f32, ctx.sampleRate))
    }
    srcNode.connect(proc)
    proc.connect(mute)
    mute.connect(ctx.destination)
    audio = { stream, ctx, srcNode, proc, mute }
    engine = eng
    level.value = 0
    silenceHint.value = false
    lastLoudAt = Date.now()
    eng.start()
    running.value = true
    levelTimer = setInterval(() => {
      if (running.value && Date.now() - lastLoudAt > 2500) silenceHint.value = true
    }, 500)
    stream.getAudioTracks().forEach((track) => {
      track.addEventListener('ended', () => {
        if (running.value) {
          ElMessage.warning('声音来源已结束，字幕已停止')
          stopCapture()
        }
      }, { once: true })
    })
  } catch (e) {
    try { stream?.getTracks().forEach((t) => t.stop()) } catch { /* ignore */ }
    cleanupAudio()
    engine = null
    errorTip.value = e?.message || '启动字幕失败'
    ElMessage.error(errorTip.value)
  } finally {
    starting.value = false
  }
}

async function stopCapture() {
  const eng = engine
  engine = null
  running.value = false
  cleanupAudio()
  try { await eng?.stop?.() } catch { /* ignore */ }
  pendingText.value = ''
  level.value = 0
  silenceHint.value = false
}

async function toggleRun() {
  if (starting.value) return
  if (running.value) await stopCapture()
  else await startCapture()
}

async function chooseSource(kind) {
  if (kind !== 'system' && kind !== 'mic') return
  if (starting.value) return
  if (running.value) await stopCapture()
  source.value = kind
  savePref(SOURCE_KEY, kind)
  errorTip.value = ''
}

function clearAll() {
  lines.value = []
  pendingText.value = ''
  errorTip.value = ''
}

async function copyAll() {
  const text = [...lines.value, pendingText.value].filter(Boolean).join('\n')
  if (!text) return
  try {
    if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text)
    else throw new Error('no clipboard')
    ElMessage.success('字幕已复制')
  } catch {
    try {
      const ta = document.createElement('textarea')
      ta.value = text
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      const ok = document.execCommand('copy')
      document.body.removeChild(ta)
      if (ok) ElMessage.success('字幕已复制')
      else ElMessage.warning('复制失败，请手动选中字幕复制')
    } catch {
      ElMessage.warning('复制失败，请手动选中字幕复制')
    }
  }
}

async function togglePin() {
  const next = !pinned.value
  try {
    const r = await window.electron?.setCaptionsPin?.(next)
    pinned.value = r?.pinned ?? next
    ElMessage.success(pinned.value ? '字幕窗口已置顶，不会盖住其他窗口' : '已取消置顶')
  } catch {
    ElMessage.error('置顶失败')
  }
}

async function closeWin() {
  await stopCapture()
  if (window.electron?.closeCaptionsWindow) window.electron.closeCaptionsWindow()
  else window.close()
}

onMounted(loadPrefs)
onBeforeUnmount(() => {
  running.value = false
  const eng = engine
  engine = null
  cleanupAudio()
  try { eng?.stop?.() } catch { /* ignore */ }
})
</script>

<style scoped>
.cap-root {
  display: flex;
  flex-direction: column;
  height: 100vh;
  margin: 0;
  color: #f8fafc;
  background: radial-gradient(circle at 15% 0%, #172554 0%, #0b1220 45%, #070b14 100%);
  font-family: "Microsoft YaHei", "PingFang SC", system-ui, sans-serif;
}
.cap-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 18px 10px;
}
.cap-title { display: flex; align-items: center; gap: 10px; }
.cap-title-icon { font-size: 26px; }
.cap-title strong { display: block; font-size: 20px; letter-spacing: .5px; }
.cap-title small { display: block; margin-top: 2px; font-size: 12px; color: #94a3b8; }
.cap-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; justify-content: flex-end; }
.cap-status {
  display: inline-flex; align-items: center; gap: 7px;
  padding: 5px 11px; border-radius: 999px;
  background: rgba(148, 163, 184, .14); color: #cbd5e1; font-size: 13px;
}
.cap-status.live { background: rgba(16, 185, 129, .16); color: #6ee7b7; }
.cap-status.starting { background: rgba(245, 158, 11, .16); color: #fcd34d; }
.cap-dot { width: 8px; height: 8px; border-radius: 50%; background: #64748b; }
.cap-status.live .cap-dot { background: #34d399; animation: capPulse 1.2s ease-in-out infinite; }
@keyframes capPulse { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: .35; transform: scale(.8); } }
.cap-btn {
  padding: 6px 11px; border-radius: 8px; border: 1px solid rgba(148, 163, 184, .35);
  background: rgba(15, 23, 42, .65); color: #e2e8f0; font-size: 13px; cursor: pointer;
}
.cap-btn:hover:not(:disabled) { background: rgba(51, 65, 85, .85); }
.cap-btn:disabled { opacity: .4; cursor: not-allowed; }
.cap-btn.on { border-color: #38bdf8; color: #7dd3fc; }
.cap-controls {
  display: flex; align-items: center; gap: 12px; flex-wrap: wrap;
  padding: 4px 18px 12px; border-bottom: 1px solid rgba(148, 163, 184, .16);
}
.cap-sources { display: flex; gap: 8px; }
.cap-src {
  display: flex; flex-direction: column; align-items: flex-start; gap: 2px;
  padding: 8px 13px; border-radius: 10px; cursor: pointer;
  border: 1px solid rgba(148, 163, 184, .3); background: rgba(15, 23, 42, .55);
  color: #e2e8f0; font-size: 14px; text-align: left;
}
.cap-src small { font-size: 11px; color: #94a3b8; }
.cap-src.active { border-color: #38bdf8; background: rgba(14, 116, 144, .35); box-shadow: 0 0 0 1px rgba(56, 189, 248, .35) inset; }
.cap-src.active small { color: #bae6fd; }
.cap-font { display: flex; align-items: center; gap: 6px; margin-left: auto; font-size: 12px; color: #cbd5e1; }
.cap-run {
  padding: 10px 20px; border-radius: 10px; border: none; cursor: pointer;
  font-size: 16px; font-weight: 700; color: #052e16;
  background: linear-gradient(135deg, #6ee7b7, #34d399);
  box-shadow: 0 6px 18px rgba(16, 185, 129, .25);
}
.cap-run.running { color: #fff; background: linear-gradient(135deg, #f87171, #ef4444); box-shadow: 0 6px 18px rgba(239, 68, 68, .25); }
.cap-run:disabled { opacity: .7; cursor: wait; }
.cap-tip, .cap-error { margin: 0; padding: 8px 18px; font-size: 13px; }
.cap-tip { color: #93c5fd; }
.cap-error { color: #fca5a5; background: rgba(127, 29, 29, .35); }
.cap-live {
  display: flex; align-items: center; gap: 10px;
  padding: 0 18px 8px; font-size: 12px; color: #94a3b8;
}
.cap-meter-label { flex: none; color: #cbd5e1; }
.cap-meter {
  flex: none; width: 96px; height: 8px; border-radius: 999px; overflow: hidden;
  background: rgba(148, 163, 184, .22);
}
.cap-meter i {
  display: block; height: 100%; width: 0; border-radius: inherit;
  background: #64748b; transition: width .12s linear, background .2s;
}
.cap-meter i.on { background: linear-gradient(90deg, #22d3ee, #34d399); }
.cap-live-hint { color: #93c5fd; }
.cap-live-hint.warn { color: #fcd34d; }
.cap-status.silent { background: rgba(245, 158, 11, .16); color: #fcd34d; }
.cap-status.silent .cap-dot { background: #f59e0b; animation: none; }
.cap-stage {
  flex: 1; overflow-y: auto; padding: 14px 22px 20px;
  display: flex; flex-direction: column; gap: 12px;
  scroll-behavior: smooth;
}
.cap-empty { margin: auto; max-width: 560px; text-align: center; color: #cbd5e1; }
.cap-empty-icon { font-size: 46px; margin-bottom: 8px; }
.cap-empty p { margin: 0 0 8px; font-size: 18px; line-height: 1.6; }
.cap-empty small { color: #94a3b8; font-size: 13px; line-height: 1.6; }
.cap-line {
  margin: 0; padding: 10px 14px; border-radius: 12px;
  line-height: 1.5; font-weight: 600; letter-spacing: .3px;
  color: #f8fafc; background: rgba(30, 41, 59, .55);
  border-left: 4px solid rgba(56, 189, 248, .55);
  word-break: break-word;
}
.cap-pending { color: #fde68a; border-left-color: #f59e0b; background: rgba(120, 53, 15, .22); }
.cap-foot {
  display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap;
  padding: 9px 18px; font-size: 12px; color: #64748b;
  border-top: 1px solid rgba(148, 163, 184, .14);
}
</style>