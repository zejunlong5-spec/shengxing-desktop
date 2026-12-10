<template>
  <el-drawer
    :model-value="modelValue"
    title="智能助手"
    direction="rtl"
    size="520px"
    :close-on-click-modal="false"
    @update:model-value="(v) => $emit('update:modelValue', v)"
  >
    <div class="chat-root">
      <!-- 左侧：历史会话列表（新建 / 切换 / 删除，参考主流 AI 多会话侧边栏） -->
      <div class="sessions-panel">
        <el-button size="small" type="primary" class="new-btn" @click="onNewChat">＋ 新对话</el-button>
        <div class="sessions-list">
          <div
            v-for="s in store.sessions"
            :key="s.id"
            class="session-item"
            :class="{ active: s.id === store.activeId }"
            @click="onSwitch(s.id)"
          >
            <span class="session-title" :title="s.title">{{ s.title }}</span>
            <el-popconfirm
              title="删除这个对话？"
              confirm-button-text="删除"
              cancel-button-text="取消"
              width="180"
              @confirm.stop.prevent="onDelete(s.id)"
            >
              <template #reference>
                <span class="session-del" @click.stop>✕</span>
              </template>
            </el-popconfirm>
          </div>
          <div v-if="!store.sessions.length" class="sessions-empty">暂无历史对话</div>
        </div>
      </div>

      <div class="chat-wrap">
      <div class="hint">
        全程语音交互：按住 🎤 说话，或打字。我会帮你管日程、查票、规划出行，并用语音回复你。
      </div>
      <div class="model-bar" v-if="llmInfo.current">
        <span class="model-label">模型</span>
        <el-select
          :model-value="llmInfo.current"
          size="small"
          class="model-select"
          :loading="llmSwitching"
          placeholder="选择模型"
          @change="switchModelTo"
        >
          <el-option
            v-for="p in llmInfo.available"
            :key="p"
            :label="modelLabel(p)"
            :value="p"
          />
        </el-select>
        <span class="model-id" v-if="llmInfo.model">{{ llmInfo.model }}</span>
      </div>

      <div class="msg-list" ref="listRef">
        <div
          v-for="m in messages"
          :key="m.id"
          class="msg"
          :class="m.role"
        >
          <div class="avatar">
            <img v-if="m.role === 'assistant'" :src="assistantAvatar" alt="助手" />
            <span v-else>{{ m.role === 'user' ? '我' : '助手' }}</span>
          </div>
          <div class="bubble">
            <div v-if="m.role === 'assistant' && m.steps && m.steps.length" class="steps">
              <el-collapse>
                <el-collapse-item :title="`调用了 ${m.steps.length} 个工具`">
                  <div v-for="(s, i) in m.steps" :key="i" class="step-line">
                    <span class="tool-name">{{ s.tool }}</span>
                    <span class="tool-ok" :class="s.ok ? 'ok' : 'fail'">{{ s.ok ? '成功' : '失败' }}</span>
                  </div>
                </el-collapse-item>
              </el-collapse>
            </div>
            <div class="text" v-html="linkify(m.text)"></div>
          </div>
        </div>
        <div v-if="!messages.length && !loading" class="msg assistant welcome-msg">
          <div class="avatar"><img :src="assistantAvatar" alt="助手" /></div>
          <div class="bubble">你好，我是声行助手小伴。想查日程、订票、还是规划出行？直接说就行。</div>
        </div>
        <div v-if="loading" class="msg assistant">
          <div class="avatar"><img :src="assistantAvatar" alt="助手" /></div>
          <div class="bubble"><span class="typing">思考中…</span></div>
        </div>
      </div>

      <div class="input-bar">
        <el-input
          v-model="input"
          placeholder="打字，或点右边麦克风说话"
          :disabled="loading"
          @keyup.enter="sendText"
          clearable
        />
        <el-button
          :type="recording ? 'danger' : 'primary'"
          :loading="voiceBusy"
          circle
          @click="toggleMic"
          :title="recording ? '停止录音' : '按住/点击说话'"
        >
          {{ recording ? '■' : '🎤' }}
        </el-button>
        <el-button type="primary" :loading="loading" :disabled="!input.trim()" @click="sendText">
          发送
        </el-button>
      </div>
      </div>
    </div>
  </el-drawer>
</template>

<script setup>
import { ref, computed, nextTick, onMounted, onBeforeUnmount, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { agentChat, getLlmStatus, switchLlm } from '@/api'
import { useSpeech } from '@/composables/useSpeech'
import { usePageReader } from '@/composables/usePageReader'
import { useRecorder } from '@/composables/useRecorder'
import assistantAvatar from '@/assets/assistant-avatar.png'
import { useConversationsStore } from '@/stores/conversations'

const props = defineProps({
  modelValue: Boolean,
  initialMessage: { type: String, default: '' },
  // 语音唤醒打开时为 true：打开即自动录音，回复播报完自动续听下一轮
  autoRecord: { type: Boolean, default: false },
})
const emit = defineEmits(['update:modelValue', 'consumed'])

const { speak, stop: stopSpeak } = useSpeech()
// 网页阅读器：读任意网页 → 抓重点朗读 + 「继续/下一段」本地指令
const pageReader = usePageReader({ speak, stop: stopSpeak, pushMsg })
// onResult：VAD 静音自动停止时，识别结果通过回调送达（手动停止仍走 stopRecording 的 Promise）
const { startRecording, stopRecording, cancelRecording, finishRecording } = useRecorder({
  onResult: (r) => handleVoiceResult(r),
})

// 唤醒模式：播报结束后自动续听下一轮（盲人无需再找按钮 / 再喊唤醒词）
function _autoContinueAfterSpeak() {
  if (!props.autoRecord || !props.modelValue) return
  if (loading.value || voiceBusy.value) return
  // 延迟一下，确保 voiceState 已归位 idle 且 TTS 音频已完全释放
  setTimeout(() => {
    if (!props.autoRecord || !props.modelValue) return
    if (loading.value || voiceBusy.value || recording.value) return
    recording.value = true
    voiceBusy.value = true
    startRecording()
  }, 450)
}

const store = useConversationsStore()
const messages = computed(() => store.messages)
const input = ref('')
const loading = ref(false)
const recording = ref(false)
const voiceBusy = ref(false)
const listRef = ref(null)
const llmInfo = ref({ current: '', model: '', available: [] })
const llmSwitching = ref(false)
// WGS84 → GCJ02（火星坐标系）转换。
// 前端 navigator.geolocation 拿到的是 WGS84，但高德导航/逆地理/POI 搜索都要 GCJ02，
// 不转换直接传会让位置在中国偏移 100~500 米（实测武汉偏了约 500 米，定位到八公房子）。
function _outOfChina(lng, lat) {
  return !(lng > 73.66 && lng < 135.05 && lat > 3.86 && lat < 53.55)
}
function _transformLat(x, y) {
  let ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * Math.sqrt(Math.abs(x))
  ret += (20.0 * Math.sin(6.0 * x * Math.PI) + 20.0 * Math.sin(2.0 * x * Math.PI)) * 2.0 / 3.0
  ret += (20.0 * Math.sin(y * Math.PI) + 40.0 * Math.sin(y / 3.0 * Math.PI)) * 2.0 / 3.0
  ret += (160.0 * Math.sin(y / 12.0 * Math.PI) + 320 * Math.sin(y * Math.PI / 30.0)) * 2.0 / 3.0
  return ret
}
function _transformLng(x, y) {
  let ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * Math.sqrt(Math.abs(x))
  ret += (20.0 * Math.sin(6.0 * x * Math.PI) + 20.0 * Math.sin(2.0 * x * Math.PI)) * 2.0 / 3.0
  ret += (20.0 * Math.sin(x * Math.PI) + 40.0 * Math.sin(x / 3.0 * Math.PI)) * 2.0 / 3.0
  ret += (150.0 * Math.sin(x / 12.0 * Math.PI) + 300.0 * Math.sin(x / 30.0 * Math.PI)) * 2.0 / 3.0
  return ret
}
function wgs84ToGcj02(lng, lat) {
  if (_outOfChina(lng, lat)) return { lon: lng, lat: lat }
  const a = 6378245.0
  const ee = 0.00669342162296594323
  let dLat = _transformLat(lng - 105.0, lat - 35.0)
  let dLng = _transformLng(lng - 105.0, lat - 35.0)
  const radLat = lat / 180.0 * Math.PI
  let magic = Math.sin(radLat)
  magic = 1 - ee * magic * magic
  const sqrtMagic = Math.sqrt(magic)
  dLat = (dLat * 180.0) / ((a * (1 - ee)) / (magic * sqrtMagic) * Math.PI)
  dLng = (dLng * 180.0) / (a / sqrtMagic * Math.cos(radLat) * Math.PI)
  return { lon: lng + dLng, lat: lat + dLat }
}

let _geoUnavailable = false   // 定位失败/未授权后置 true，避免每条消息都卡超时
const userLocation = ref(null)   // 前端定位（已转 GCJ02），发消息时带给后端（附近搜索/导航用）

function tryLocate() {
  if (_geoUnavailable || !navigator.geolocation) return
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      const gcj = wgs84ToGcj02(pos.coords.longitude, pos.coords.latitude)
      userLocation.value = { lat: gcj.lat, lon: gcj.lon, ts: Date.now() }
      // 定位成功 → 桌宠切「定位成功」形象，2 秒后回待机
      try { window.electron?.petSetState?.('located') } catch { /* ignore */ }
      setTimeout(() => { try { window.electron?.petSetState?.('idle') } catch { /* ignore */ } }, 2000)
    },
    () => { _geoUnavailable = true /* 未授权定位，后续地图工具会降级到按城市搜索 */ },
    { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
  )
}

// 发消息前确保有一个新鲜定位：2 分钟内的直接用；没有或太旧就现场取（最多等 6 秒）。
// 盲人在移动中，不能拿几分钟前的位置去导航。
async function ensureLocation() {
  if (_geoUnavailable || !navigator.geolocation) return
  const loc = userLocation.value
  if (loc && (Date.now() - (loc.ts || 0)) < 120000) return
  await new Promise((resolve) => {
    const done = () => resolve()
    const timer = setTimeout(done, 6000)
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        clearTimeout(timer)
        const gcj = wgs84ToGcj02(pos.coords.longitude, pos.coords.latitude)
        userLocation.value = { lat: gcj.lat, lon: gcj.lon, ts: Date.now() }
        done()
      },
      () => { clearTimeout(timer); _geoUnavailable = true; done() },
      { enableHighAccuracy: true, timeout: 6000, maximumAge: 0 }
    )
  })
}

function scrollBottom() {
  nextTick(() => {
    const el = listRef.value
    if (el) el.scrollTop = el.scrollHeight
  })
}

// 仅本地显示、不广播也不入库（网页阅读器的状态/进度提示用）
function pushMsg(role, text, steps = []) {
  store.appendLocalOnly(role, text, steps)
  scrollBottom()
}

// 从回复文本提取订票/导航链接，自动用浏览器打开（盲人看不见也复制不了，直接帮打开）
const _openedLinks = new Set()
function openBookingLinks(text) {
  if (!text) return false
  const urls = text.match(/https?:\/\/[^\s，。、）)\]]+/g) || []
  let opened = false
  let openedThisTurn = 0
  for (const u of urls) {
    if (openedThisTurn >= 2) break   // 单轮最多开 2 个，避免一下弹一堆标签页
    if (_openedLinks.has(u)) continue
    // 只打开订票/导航相关链接，避免误开普通网址
    if (/12306|ctrip|amap|uri\.amap|fliggy|qunar|travel|weather|airchina|ceair|csair|hainanairlines|xiamenair|shenzhenairlines|sichuanair|shandongair|ch\.com|juneyaoair|flychinaunited|cdal|loongair|9air|donghaiair|chongqingairlines|hbhk|qdairlines|okair|westair|tianjin-air|variflight/i.test(u)) {
      _openedLinks.add(u)
      window.electron?.openExternalUrl?.(u)
      opened = true
      openedThisTurn++
      // 桌宠形象：导航链接切「引路」，订票链接切「确认」
      try { window.electron?.petSetState?.(/amap|uri\.amap/i.test(u) ? 'navigate' : 'confirm') } catch { /* ignore */ }
    }
  }
  return opened
}
// 去掉 URL，避免语音读出一堆字母；直接删除（不替换成"相关页面"，避免与前端追加提示重复）
function stripUrls(text) {
  return (text || '').replace(/https?:\/\/[^\s，。、）)\]]+/g, '')
}
// 解码文本中残留的 URL 百分号编码（如 12306 的「武汉%2CWHN」），
// 仅当存在 %XX 模式且解码成功时替换，避免误伤「优惠5%」等正常百分号。
function decodePct(text) {
  if (typeof text !== 'string' || !/%[0-9A-Fa-f]{2}/.test(text)) return text
  try { return decodeURIComponent(text) } catch { return text }
}
function escapeHtml(s) {
  return String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))
}
// 明眼人可点击的链接渲染；【】是后端 LLM 标注的关键数据 → 渲染成高亮 mark
function highlightMarkers(text) {
  return text.replace(/【([^】]+)】/g, '<mark class="hl">$1</mark>')
}
function linkify(text) {
  text = decodePct(text)   // 气泡展示前解码百分号编码，避免界面显示「武汉%2CWHN」
  return highlightMarkers(escapeHtml(text)).replace(/(https?:\/\/[^\s，。、）)\]]+)/g, '<a href="$1" target="_blank" rel="noopener" class="bubble-link">$1</a>')
}
// 朗读用：】→ 短停顿（逗号）、去掉【，让关键数据念完自然停顿一下以示强调
function markersToSpeech(text) {
  return (text || '').replace(/】/g, '，').replace(/【/g, '')
}

// 即时语音应答：盲人说完话立刻听到反馈，消除等待期间的静默焦虑。
// 走浏览器原生 speechSynthesis（0 网络延迟），只说一两个字，生硬可接受；
// 完整回复仍走后端 edge-tts（自然音色），speak 时会自动 cancel 掉这句。
// 记录即时应答说的词，正式播报时去掉回复开头相同的词，避免连播两遍
let _ackWord = ''
function instantAck() {
  const word = '好的'
  _ackWord = word
  // 统一走后端 edge-tts（Cherry 音色），与完整回复音色一致，不再用生硬的浏览器语音
  speak(word)
}
// 去掉 AI 回复开头与即时应答重复的客套词（只去重一次）
function stripAckEcho(text) {
  if (!text || !_ackWord) return text
  const escaped = _ackWord.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const t = text.replace(new RegExp('^' + escaped + '[，,。.\\s]*'), '')
  _ackWord = ''
  return t
}

// 等待进度提示：超过一定时间还没回复，播一句让盲人知道还在处理，
// 避免把"思考中"误判为卡死。走浏览器原生 speechSynthesis（0 延迟）。
let _progressTimer = null
function _clearProgress() {
  if (_progressTimer) { clearTimeout(_progressTimer); _progressTimer = null }
  // 进度提示现在走后端 speak()，回复的 speak() 会自动 stopAudio 停掉它，无需手动 cancel
}
function _scheduleProgress() {
  _clearProgress()
  _progressTimer = setTimeout(() => {
    if (!loading.value) return
    // 统一走后端 edge-tts（Cherry 音色），与 AI 回答音色一致
    speak('还在查询中，请稍等一下')
  }, 4500)
}

async function send(text) {
  const content = (text || '').trim()
  if (!content || loading.value) return
  // 阅读器激活时，「继续/下一段/不念了」本地处理，不走 agent
  if (pageReader.tryHandleCommand(content)) return
  await ensureLocation()   // 导航/附近搜索需要新鲜定位；已有 2 分钟内定位则立即返回不卡
  if (!store.activeId) { try { await store.init() } catch { /* 后端未就绪，忽略 */ } }
  input.value = ''
  store.appendUser(content)
  loading.value = true
  stopSpeak()
  instantAck()   // 立刻给听觉反馈，避免盲人等待时静默焦虑
  _scheduleProgress()   // 等太久就播一句进度提示，避免误以为卡死
  try {
    const res = await agentChat(content, store.activeId, userLocation.value)
    const data = res.data || {}
    store.appendAssistant({ reply: data.reply || '（没有回复）', steps: data.steps || [] })
    // 网页朗读：agent 标记了要读的页面 → 阅读器接管（打开页面→抓重点→朗读）
    if (data.read_pages && data.read_pages.length) {
      pageReader.handleReadPages(data.read_pages)
    } else {
      // 自动打开订票/导航链接（盲人无需复制）
      const opened = openBookingLinks(data.reply || '')
      // 语音播报：去掉 URL 避免读字母；打开了页面就补一句提示
      let speakText = stripAckEcho(markersToSpeech(stripUrls(data.reply || '')))
      if (opened) speakText += '。已为你打开。'
      if (speakText.trim()) {
        speak(speakText, undefined, _autoContinueAfterSpeak)
      } else {
        _autoContinueAfterSpeak()
      }
    }
  } catch {
    store.appendError('抱歉，我这边没连上，你再说一次试试。')
  } finally {
    _clearProgress()
    loading.value = false
    voiceBusy.value = false
    finishRecording()   // 重置 voiceState→idle，确保下次录音不被卡死
  }
}

function sendText() {
  send(input.value)
}

// 统一处理识别结果：手动停止（Promise）和 VAD 自动停止（onResult 回调）都走这里，
// 避免两套逻辑导致状态不一致、二次录音无反应。
function handleVoiceResult(data) {
  recording.value = false
  voiceBusy.value = true
  const text = data && data.text ? data.text.trim() : ''
  if (text) {
    send(text)   // send 的 finally 会收尾：voiceBusy=false + finishRecording
  } else {
    voiceBusy.value = false
    finishRecording()
  }
}

async function toggleMic() {
  if (loading.value) return
  if (!recording.value) {
    recording.value = true
    voiceBusy.value = true
    startRecording()
  } else {
    // 手动停止：结果同样交给 handleVoiceResult 统一处理（保证与 VAD 路径一致）
    const data = await stopRecording()
    handleVoiceResult(data)
  }
}

async function onNewChat() {
  stopSpeak()
  try { await store.newSession() } catch { /* ignore */ }
  // 新会话空状态会显示欢迎气泡；给盲人一句语音问候
  speak('好的，我们开始新的对话。你想办什么事？')
}

async function onSwitch(id) {
  if (loading.value || id === store.activeId) return
  stopSpeak()
  try { await store.switchSession(id) } catch { /* ignore */ }
}

async function onDelete(id) {
  try { await store.deleteSession(id) } catch { /* ignore */ }
}

function modelLabel(name) {
  const map = { zhipu: '智谱', deepseek: 'DeepSeek', qwen: '千问' }
  return map[name] || name
}

async function refreshLlmStatus() {
  try {
    const res = await getLlmStatus()
    if (res && res.data) llmInfo.value = res.data
  } catch { /* 后端未启动时忽略 */ }
}

// 下拉切换可用模型；即时生效，重启后端后恢复 .env 默认
async function switchModelTo(provider) {
  if (!provider || provider === llmInfo.value.current || llmSwitching.value) return
  llmSwitching.value = true
  try {
    const res = await switchLlm(provider)
    if (res && res.data) llmInfo.value = res.data
    const label = modelLabel(llmInfo.value.current)
    ElMessage.success(`已切换到：${label}`)
    speak(`已切换到${label}`)
  } catch { /* ignore */ } finally {
    llmSwitching.value = false
  }
}

// 日程麦克风转 AI 对话：收到 initialMessage 就自动发送给助手理解
watch(() => props.initialMessage, (val) => {
  if (val && val.trim()) {
    send(val.trim())
    emit('consumed')
  }
})

// 语音唤醒模式：抽屉打开后自动开始听；关闭时停掉录音与播报
watch(() => props.modelValue, (open) => {
  if (open) {
    if (!props.autoRecord) return
    // 唤醒刚停掉监听，给麦克风一点释放时间，避免 getUserMedia 抢不到
    setTimeout(() => {
      if (!props.modelValue || !props.autoRecord) return
      if (loading.value || voiceBusy.value || recording.value) return
      // 有 initialMessage 待发时不抢（日程转对话走发送链路）
      if (props.initialMessage && props.initialMessage.trim()) return
      recording.value = true
      voiceBusy.value = true
      startRecording()
    }, 500)
  } else {
    try { cancelRecording() } catch { /* ignore */ }
    stopSpeak()
    recording.value = false
    voiceBusy.value = false
  }
})

onMounted(async () => {
  tryLocate()   // 尝试获取定位（供附近搜索/导航，不阻塞）
  refreshLlmStatus()
  // App 已初始化会话；这里兜底（抽屉可能在 App init 完成前挂载）
  try { await store.init() } catch { /* 后端未启动时忽略 */ }
})

// 切换会话 / 远程追加消息 → 自动滚到底（含桌宠实时同步过来的消息）
watch(() => [store.activeId, store.messages.length], () => scrollBottom())

onBeforeUnmount(() => {
  try { cancelRecording() } catch { /* ignore */ }   // 释放麦克风，避免卸载后 MediaRecorder 占麦
  if (_progressTimer) { clearTimeout(_progressTimer); _progressTimer = null }
  try { pageReader.deactivate() } catch { /* ignore */ }
  stopSpeak()
})
</script>

<style scoped>
.chat-root {
  display: flex;
  height: 100%;
}
/* 左侧历史会话面板（参考主流 AI 助手的多会话侧边栏） */
.sessions-panel {
  width: 140px;
  flex-shrink: 0;
  border-right: 1px solid #eef1f5;
  display: flex;
  flex-direction: column;
  padding: 8px 6px;
  gap: 8px;
}
.new-btn { width: 100%; }
.sessions-list {
  flex: 1;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.session-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  padding: 7px 8px;
  border-radius: 6px;
  cursor: pointer;
  font-size: 12px;
  color: #4a5160;
  line-height: 1.4;
}
.session-item:hover { background: #f2f5f9; }
.session-item.active { background: #e8f1ff; color: #1f6feb; font-weight: 600; }
.session-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.session-del {
  opacity: 0;
  font-size: 12px;
  color: #c0c4cc;
  padding: 0 2px;
  transition: opacity .15s;
}
.session-item:hover .session-del { opacity: 1; }
.session-del:hover { color: #f56c6c; }
.sessions-empty {
  font-size: 11px;
  color: #b0b6c0;
  text-align: center;
  padding: 16px 4px;
}
.chat-wrap {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
  height: 100%;
  padding: 0 8px;
}
.hint {
  font-size: 12px;
  color: #9aa4b2;
  padding: 4px 8px 10px;
  line-height: 1.6;
}
.model-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 8px 8px;
  font-size: 12px;
  color: #606266;
}
.model-label {
  font-weight: 600;
  white-space: nowrap;
}
.model-select {
  width: 150px;
}
.model-id {
  color: #9aa4b2;
  font-size: 11px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.msg-list {
  flex: 1;
  overflow-y: auto;
  padding: 0 4px 12px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.msg {
  display: flex;
  gap: 8px;
  align-items: flex-start;
}
.msg.user {
  flex-direction: row-reverse;
}
.avatar {
  flex-shrink: 0;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  background: #e8edf3;
  color: #5a6472;
  font-size: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
}
.avatar img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
.msg.user .avatar {
  background: #409eff;
  color: #fff;
}
.bubble {
  max-width: 78%;
  padding: 10px 12px;
  border-radius: 10px;
  background: #f5f7fa;
  font-size: 14px;
  line-height: 1.65;
  word-break: break-word;
  white-space: pre-wrap;
}
.msg.user .bubble {
  background: #ecf5ff;
  color: #1f2d3d;
}
.steps {
  margin-bottom: 8px;
}
.step-line {
  font-size: 12px;
  color: #7a8494;
  display: flex;
  justify-content: space-between;
  padding: 2px 0;
}
.tool-name {
  font-family: monospace;
}
.tool-ok.ok { color: #67c23a; }
.tool-ok.fail { color: #f56c6c; }
.typing {
  color: #9aa4b2;
}
.input-bar {
  display: flex;
  gap: 6px;
  align-items: center;
  padding-top: 10px;
  border-top: 1px solid #eef1f5;
}
.input-bar .el-input {
  flex: 1;
}
.bubble :deep(.bubble-link) {
  color: #409eff;
  text-decoration: underline;
  word-break: break-all;
}
/* 关键数据高亮：LLM 用【】标注的重点，视觉上加粗着色，方便老人/明眼人一眼抓到 */
.bubble :deep(.hl) {
  color: #e6a23c;
  font-weight: 700;
  background: rgba(230, 162, 60, 0.14);
  padding: 0 3px;
  border-radius: 3px;
}
</style>
