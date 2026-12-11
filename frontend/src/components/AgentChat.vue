<template>
  <div class="chat-page">
    <div class="chat-shell">
      <!-- 左侧：历史会话列表（新建 / 切换 / 删除，参考主流 AI 多会话侧边栏） -->
      <aside v-if="!settings.isCare" class="sessions-panel">
        <div class="panel-brand">
          <img :src="assistantAvatar" alt="" class="brand-avatar" />
          <div class="brand-text">
            <div class="brand-name">小伴</div>
            <div class="brand-sub">智能助手</div>
          </div>
        </div>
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
      </aside>

      <!-- 右侧：对话区 -->
      <section class="chat-col">
        <div class="chat-topbar">
          <div class="chat-title">
            <span class="chat-title-main">{{ settings.isCare ? '和小伴说话' : '智能助手' }}</span>
            <span v-if="!settings.isCare" class="chat-title-sub">声行 · 小伴</span>
          </div>
          <el-button v-if="settings.isCare" size="large" plain @click="onNewChat">＋ 新对话</el-button>
          <div class="model-bar" v-if="llmInfo.current && !settings.isCare">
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
        </div>

        <div v-if="!settings.isCare" class="hint">
          全程语音交互：按住 🎤 说话，或打字。我会帮你管日程、查票、规划出行，并用语音回复你。
        </div>

        <div class="msg-list" ref="listRef">
          <div
            v-for="m in messages"
            :key="m.id"
            class="msg"
            :class="[m.role, { speaking: isSpeaking(m) }]"
          >
            <div class="avatar">
              <img v-if="m.role === 'assistant'" :src="assistantAvatar" alt="助手" />
              <span v-else>{{ m.role === 'user' ? '我' : '助手' }}</span>
            </div>
            <div class="bubble">
              <div v-if="m.role === 'assistant' && m.steps && m.steps.length" class="steps">
                <el-collapse>
                  <el-collapse-item :title="`已为你处理（共 ${m.steps.length} 项）`">
                    <div v-for="(s, i) in m.steps" :key="i" class="step-line">
                      <span class="tool-name">{{ s.label || s.tool }}</span>
                      <span class="tool-ok" :class="s.ok ? 'ok' : 'fail'">{{ s.ok ? '完成' : '没成功' }}</span>
                    </div>
                  </el-collapse-item>
                </el-collapse>
              </div>
              <div class="text" v-html="displayHtml(m.text)"></div>
              <!-- 链接下拉框：正文不再堆长链接，需要的用户自行展开点击 -->
              <div v-if="(linksByMsg.get(m.id) || []).length" class="links-box">
                <button
                  type="button"
                  class="links-toggle"
                  :class="{ open: openLinkIds.has(m.id) }"
                  :aria-expanded="openLinkIds.has(m.id)"
                  :aria-label="`相关链接，共 ${(linksByMsg.get(m.id) || []).length} 个，${openLinkIds.has(m.id) ? '已展开' : '点击展开'}`"
                  @click.stop="toggleLinks(m.id)"
                >
                  <span class="links-toggle-icon">🔗</span>
                  <span class="links-toggle-label">相关链接（{{ (linksByMsg.get(m.id) || []).length }} 个）</span>
                  <span class="links-chevron">{{ openLinkIds.has(m.id) ? '收起 ▴' : '展开 ▾' }}</span>
                </button>
                <div v-if="openLinkIds.has(m.id)" class="links-list" role="list" @click.stop>
                  <a
                    v-for="(l, i) in (linksByMsg.get(m.id) || [])"
                    :key="i"
                    :href="l.url"
                    target="_blank"
                    rel="noopener"
                    class="link-item"
                    @click.prevent.stop="openExternal(l.url)"
                  >
                    <span class="link-host">{{ l.host }}</span>
                    <span class="link-url">{{ l.url }}</span>
                  </a>
                </div>
              </div>
              <!-- ② 重听本条（安心模式：消息可回听） -->
              <button
                v-if="settings.msgReplay && m.role === 'assistant'"
                type="button"
                class="replay-btn"
                aria-label="朗读这条消息"
                @click.stop="replayMsg(m)"
              >🔊 重听</button>
            </div>
          </div>
          <div v-if="!messages.length && !loading" class="msg assistant welcome-msg">
            <div class="avatar"><img :src="assistantAvatar" alt="助手" /></div>
            <div class="bubble">你好，我是声行助手小伴。想查日程、订票、还是规划出行？直接说就行。</div>
          </div>
          <!-- 空状态建议：整页更充实，也帮盲人/老人快速起步 -->
          <div v-if="!messages.length && !loading && !settings.quickActions" class="suggestions">
            <div class="suggestions-title">你可以试着对我说：</div>
            <div class="suggestion-chips">
              <span class="chip" @click="send('今天有什么安排')">今天有什么安排</span>
              <span class="chip" @click="send('帮我规划去北京的行程')">帮我规划去北京的行程</span>
              <span class="chip" @click="send('读一下屏幕上有什么')">读一下屏幕上有什么</span>
              <span class="chip" @click="send('明天武汉到上海的高铁')">明天武汉到上海的高铁</span>
            </div>
          </div>
          <div v-if="loading" class="msg assistant">
            <div class="avatar"><img :src="assistantAvatar" alt="助手" /></div>
            <div class="bubble"><span class="typing">思考中…</span></div>
          </div>
        </div>

        <!-- ⑦ 安心模式：常用需求大按钮（零输入，老人/视障点一下就行） -->
        <div v-if="settings.quickActions" class="quick-actions-wrap">
          <div class="quick-actions" role="toolbar" aria-label="常用需求快捷按钮">
            <button
              v-for="q in visibleQuickActions"
              :key="q.text"
              type="button"
              class="qa-btn"
              @click="q.mode ? switchMode(q.mode) : send(q.text)"
            >{{ q.icon }} {{ q.text }}</button>
          </div>
          <button
            v-if="quickActions.length > 4"
            type="button"
            class="qa-more-toggle"
            :aria-expanded="showAllQuickActions"
            @click="showAllQuickActions = !showAllQuickActions"
          >{{ showAllQuickActions ? '收起 ▴' : '更多需求 ▾' }}</button>
        </div>

        <!-- ⑧ 出错给可点的下一步：把死胡同变成有台阶下 -->
        <div v-if="settings.errorSuggestions && lastErrorMsg" class="error-suggest" role="region" aria-label="建议操作">
          <div class="es-title">没查到或出错了，你可以试试：</div>
          <div class="es-chips">
            <span class="chip" @click="send('今天有什么安排')">查今天日程</span>
            <span class="chip" @click="send('明天天气怎么样')">明天天气</span>
            <span class="chip" @click="send('读一下屏幕上有什么')">读一下屏幕</span>
            <span class="chip" @click="lastErrorMsg = ''">知道了</span>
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
            :loading="voiceBusy && !recording"
            :disabled="loading"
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
      </section>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, nextTick, onMounted, onBeforeUnmount, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { agentChat, getLlmStatus, switchLlm, readScreen } from '@/api'
import { runComputerAction } from '@/utils/computerAction'
import { useSpeech } from '@/composables/useSpeech'
import { wgs84ToGcj02 } from '@/utils/geo'
import { extractUrls, stripUrls, replaceUrls, decodePct } from '@/utils/text'
import { usePageReader } from '@/composables/usePageReader'
import { useRecorder } from '@/composables/useRecorder'
import assistantAvatar from '@/assets/assistant-avatar.png'
import { useConversationsStore } from '@/stores/conversations'
import { useCalendarStore } from '@/stores/calendar'
import { applyEventChanges } from '@/utils/eventChanges'
import { useSettingsStore } from '@/stores/settings'
import { parseModeCommand, MODE_VOICE_REPLY } from '@/utils/modeVoiceCommand'
import { useCue } from '@/composables/useCue'
import { acknowledgeReminders } from '@/composables/useReminder'

const props = defineProps({
  modelValue: Boolean,
  initialMessage: { type: String, default: '' },
  // 语音唤醒打开时为 true：打开即自动录音，回复播报完自动续听下一轮
  autoRecord: { type: Boolean, default: false },
})
const emit = defineEmits(['update:modelValue', 'consumed'])

const { speak, stop: stopSpeak } = useSpeech()
const settings = useSettingsStore()
const cue = useCue()
const _fb = () => settings.auditoryFeedback   // 听觉反馈是否开启
const lastErrorMsg = ref('')                  // 最近一次错误/没查到，供「出错给建议」展示
// ⑦ 安心模式常用需求大按钮
const quickActions = computed(() => settings.isCare ? [
  { icon: '📅', text: '今天有什么安排' },
  { icon: '🔎', text: '查一下明天的火车票' },
  { icon: '✈️', text: '查一下航班' },
  { icon: '☀️', text: '明天天气怎么样' },
  { icon: '🏠', text: '回家导航' },
  { icon: '💊', text: '提醒我今晚八点吃药' },
  { icon: '⏰', text: '明天早上七点叫我起床' },
  { icon: '📖', text: '读一下屏幕上有什么' },
  { icon: '📍', text: '我现在在哪里' },
  { icon: '⚙️', text: '切换到标准模式', mode: 'standard' },
] : [
  { icon: '📅', text: '今天有什么安排' },
  { icon: '☀️', text: '明天天气怎么样' },
  { icon: '🏠', text: '回家导航' },
  { icon: '💊', text: '提醒我今晚八点吃药' },
  { icon: '📖', text: '读一下屏幕上有什么' },
])
// 默认只展示最常用的 4 个，避免整屏按钮把聊天记录挤没；其余在「更多需求」里。
const showAllQuickActions = ref(false)
const visibleQuickActions = computed(() =>
  showAllQuickActions.value ? quickActions.value : quickActions.value.slice(0, 4))

// ─── ② 消息可回听（安心模式默认开）：重播 / 跳读 / 暂停 ────────
const replayIndex = ref(-1)
const assistantMsgs = computed(() =>
  (store.messages || []).filter(m => m.role === 'assistant' && m.text))
function isSpeaking(m) {
  return replayIndex.value >= 0 && assistantMsgs.value[replayIndex.value] === m
}
function speakMessage(i) {
  const list = assistantMsgs.value
  if (!list.length) return
  if (i < 0) i = 0
  if (i >= list.length) i = list.length - 1
  replayIndex.value = i
  const text = markersToSpeech(stripUrls(cleanRawDump(list[i].text || '')))
  if (_fb()) cue.tick()
  speak(text)
}
function replayMsg(m) {
  const i = assistantMsgs.value.findIndex(x => x === m)
  if (i >= 0) speakMessage(i)
}
function replayPrev() {
  if (!settings.msgReplay) return
  const list = assistantMsgs.value
  if (!list.length) return
  const i = replayIndex.value < 0 ? list.length - 1 : replayIndex.value - 1
  speakMessage(i)
}
function replayNext() {
  if (!settings.msgReplay) return
  const list = assistantMsgs.value
  if (!list.length) return
  const i = replayIndex.value < 0 ? 0 : Math.min(replayIndex.value + 1, list.length - 1)
  speakMessage(i)
}
function replayStop() {
  try { window.speechSynthesis?.cancel() } catch { /* ignore */ }
  stopSpeak()
  if (_fb()) cue.tick()
}
function onReplayKeydown(e) {
  if (!settings.msgReplay || !props.modelValue) return   // 仅在智能助手页生效（组件常驻挂载，避免首页误触）
  const tag = (e.target && e.target.tagName) || ''
  if (tag === 'INPUT' || tag === 'TEXTAREA') return      // 输入框内不拦截方向键/空格/Esc，避免影响打字
  if (e.altKey || e.ctrlKey || e.metaKey) return         // 不抢 Alt+← 等系统/浏览器快捷键
  if (e.key === 'ArrowLeft' || e.key === 'j' || e.key === 'J') { e.preventDefault(); replayPrev() }
  else if (e.key === 'ArrowRight' || e.key === 'k' || e.key === 'K') { e.preventDefault(); replayNext() }
  else if (e.key === 'Escape' || e.key === ' ') { e.preventDefault(); replayStop() }
}
// 网页阅读器：读任意网页 → 抓重点朗读 + 「继续/下一段」本地指令
const pageReader = usePageReader({
  speak,
  stop: stopSpeak,
  pushMsg,
  canSpeak: () => !!props.modelValue,
})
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
    beginVoiceRecording()
  }, 450)
}

const store = useConversationsStore()
const calendarStore = useCalendarStore()
const messages = computed(() => store.messages)
const input = ref('')
const loading = ref(false)
// 每次打开/离开对话页都会 +1。旧请求返回时若世代不一致，只更新消息，不再自动出声，
// 避免用户已返回首页后，迟到的 AI 回复/进度提示把「当前是首页」播报顶掉。
let chatGeneration = 0
function isChatCurrent(gen) {
  return !!props.modelValue && gen === chatGeneration
}
function speakIfChatCurrent(gen, text, onEnd) {
  if (!isChatCurrent(gen) || !text) return false
  speak(text, undefined, onEnd)
  return true
}
const recording = ref(false)
const voiceBusy = ref(false)
// MediaRecorder.onstop 后会立刻进入 processing；不能仍显示可点击的停止键，
// 否则第二次 stopRecording 可能与 VAD 的 onResult 消费同一条结果。
watch(() => calendarStore.voiceState, (state) => {
  if (state === 'recording') {
    recording.value = true
    voiceBusy.value = true
  } else if (state === 'processing') {
    recording.value = false
    voiceBusy.value = true
  } else if (state === 'idle') {
    recording.value = false
    voiceBusy.value = false
  }
})
const listRef = ref(null)
const llmInfo = ref({ current: '', model: '', available: [] })
const llmSwitching = ref(false)
// WGS84 → GCJ02（火星坐标系）转换。
// 前端 navigator.geolocation 拿到的是 WGS84，但高德导航/逆地理/POI 搜索都要 GCJ02，
// 不转换直接传会让位置在中国偏移 100~500 米（实测武汉偏了约 500 米，定位到八公房子）。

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
  const urls = extractUrls(text)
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

function escapeHtml(s) {
  return String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))
}
// 明眼人可点击的链接渲染；【】是后端 LLM 标注的关键数据 → 渲染成高亮 mark
function highlightMarkers(text) {
  return text.replace(/【([^】]+)】/g, '<mark class="hl">$1</mark>')
}
function linkify(text) {
  text = decodePct(text)   // 气泡展示前解码百分号编码，避免界面显示「武汉%2CWHN」
  return replaceUrls(highlightMarkers(escapeHtml(text)), '<a href="$1" target="_blank" rel="noopener" class="bubble-link">$1</a>')
}
// 朗读用：】→ 短停顿（逗号）、去掉【，让关键数据念完自然停顿一下以示强调
function markersToSpeech(text) {
  return (text || '').replace(/】/g, '，').replace(/【/g, '')
}

// ── 链接下拉框：把回复里的长链接从正文抽出来，老人可读干净正文，需要时展开自行点击 ──
function extractLinks(text) {
  if (!text) return []
  const seen = new Set()
  const out = []
  const urls = extractUrls(text)
  for (const u of urls) {
    if (seen.has(u)) continue
    seen.add(u)
    let host = ''
    try { host = new URL(u).hostname.replace(/^www\./, '') } catch { host = u.slice(0, 28) }
    out.push({ url: u, host: host || '链接' })
  }
  return out
}
// 旧历史里可能存着模型抄回来的整段工具 JSON；展示和朗读都不能把它直接放出来。
const RAW_DUMP_OK_RE = /['"]ok['"]\s*:\s*(?:true|false)/i
const RAW_DUMP_REPLY = '我已经帮你查到了，详细内容放在下方的「相关链接」里。需要我把关键信息念给你听吗？'
function cleanRawDump(text) {
  const raw = String(text || '')
  const head = raw.replace(/^\s*```(?:json|python)?\s*/i, '').trimStart()
  if (/^[[({]/.test(head) && RAW_DUMP_OK_RE.test(raw)) return RAW_DUMP_REPLY
  return raw
}
// 正文展示：去掉链接 + 折叠多余空白，避免长链接干扰老人阅读
function displayHtml(text) {
  const t = stripUrls(decodePct(cleanRawDump(text)))
    .replace(/[ \t]{2,}/g, ' ')
    .replace(/\n{3,}/g, '\n\n')
  return highlightMarkers(escapeHtml(t))
}
// 每条助手消息的链接（computed 缓存，历史消息也统一生效）
const linksByMsg = computed(() => {
  const map = new Map()
  for (const m of store.messages) {
    if (m.role !== 'assistant') continue
    const links = extractLinks(m.text)
    if (links.length) map.set(m.id, links)
  }
  return map
})
const openLinkIds = ref(new Set())
function toggleLinks(id) {
  const s = new Set(openLinkIds.value)
  if (s.has(id)) s.delete(id); else s.add(id)
  openLinkIds.value = s
}
function openExternal(url) {
  try { window.electron?.openExternalUrl?.(url) } catch { /* ignore */ }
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
function _scheduleProgress(gen) {
  _clearProgress()
  _progressTimer = setTimeout(() => {
    if (!loading.value || !isChatCurrent(gen)) return
    // 统一走后端 edge-tts（Cherry 音色），与 AI 回答音色一致
    speak('还在查询中，请稍等一下')
  }, 4500)
}

// 屏幕读取触发词：用户说「读屏幕/念一下这个页面/现在屏幕上有什么」等时触发
function _isScreenReadCmd(text) {
  return /(读|念|看).{0,3}(屏幕|画面|当前页面|这个页面|页面内容)|屏幕上.{0,4}(什么|内容|有啥|显示)|读取屏幕/.test(text || '')
}

// 截当前主屏 → 后端视觉模型提取关键信息 → 显示并朗读
async function doReadScreen(content) {
  const gen = ++chatGeneration
  input.value = ''
  store.appendUser(content)
  loading.value = true
  stopSpeak()
  pushMsg('assistant', '好的，我看一下屏幕……')
  speakIfChatCurrent(gen, '好的，我看一下屏幕')
  try {
    if (!window.electron?.screenCapture) {
      pushMsg('assistant', '当前环境不支持读取屏幕。')
      speakIfChatCurrent(gen, '当前环境不支持读取屏幕'); return
    }
    const cap = await window.electron.screenCapture()
    if (!cap || !cap.ok) {
      pushMsg('assistant', '截屏失败了：' + (cap?.error || '未知错误'))
      speakIfChatCurrent(gen, '截屏失败了'); return
    }
    const res = await readScreen(cap.image)
    const text = (res && res.data && res.data.text) || '没看清屏幕上有什么。'
    pushMsg('assistant', text)
    speakIfChatCurrent(gen, markersToSpeech(text))
  } catch (e) {
    console.error('[read-screen]', e)
    pushMsg('assistant', '读取屏幕时出了点问题，你可以再说一次。')
    speakIfChatCurrent(gen, '读取屏幕时出了点问题')
  } finally {
    _clearProgress()
    loading.value = false
    voiceBusy.value = false
  }
}

function switchMode(mode) {
  settings.setMode(mode)
  const reply = MODE_VOICE_REPLY[mode]
  store.appendAssistant({ reply })
  speak(reply)
  if (_fb()) cue.success()
}

async function send(text) {
  const content = (text || '').trim()
  if (!content || loading.value) return
  const gen = ++chatGeneration
  // 「切换安心 / 标准模式」本地执行，不经过大模型，也不创建任何日程
  const modeCmd = parseModeCommand(content)
  if (modeCmd) {
    input.value = ''
    acknowledgeReminders()
    store.appendUser(content)
    const target = modeCmd === 'toggle' ? (settings.isCare ? 'standard' : 'care') : modeCmd
    switchMode(target)
    return
  }
  // 阅读器激活时，「继续/下一段/不念了」本地处理，不走 agent
  if (pageReader.tryHandleCommand(content)) return
  // 屏幕读取：读屏幕/念一下这个页面 → 截图给视觉模型，不走 agent、不需要定位
  if (_isScreenReadCmd(content)) { doReadScreen(content); return }
  await ensureLocation()   // 导航/附近搜索需要新鲜定位；已有 2 分钟内定位则立即返回不卡
  if (!store.activeId) { try { await store.init() } catch { /* 后端未就绪，忽略 */ } }
  // 等待定位/会话初始化期间可能已经返回首页：仍发送请求并保留消息，但不能停掉首页播报。
  const chatWasOpen = isChatCurrent(gen)
  input.value = ''
  acknowledgeReminders()   // 用户开始说话 → 视为已应答，停止重复提醒
  store.appendUser(content)
  if (chatWasOpen && _fb()) cue.tick()
  loading.value = true
  if (chatWasOpen) {
    stopSpeak()
    instantAck()   // 立刻给听觉反馈，避免盲人等待时静默焦虑
  }
  _scheduleProgress(gen)   // 等太久就播一句进度提示，避免误以为卡死
  try {
    const res = await agentChat(content, store.activeId, userLocation.value, settings.confirmGate)
    const data = res.data || {}
    let replyTxt = data.reply || ''
    // 电脑控制由主进程执行固定白名单动作，再把真实结果写回对话与播报。
    if (data.computer_action) {
      const controlled = await runComputerAction(data.computer_action)
      replyTxt = controlled.reply
    }
    // agent 直接写了后端 SQLite → 回写 IndexedDB，让主日历立刻可见/可删
    if (data.event_changes?.length) {
      const evChanged = await applyEventChanges(data.event_changes)
      if (evChanged) await calendarStore.reloadEvents()
    }
    store.appendAssistant({ reply: replyTxt || '（没有回复）', steps: data.steps || [] })
    const chatStillOpen = isChatCurrent(gen)
    if (chatStillOpen && _fb()) cue.arrive()
    // ⑧ 出错给建议：识别「没查到」类回复，展示可点的下一步
    lastErrorMsg.value = /没查到|查不到|没有找到|暂无|没找到|找不到|没连上/.test(replyTxt) ? 'notfound' : ''
    // 网页朗读：agent 标记了要读的页面 → 阅读器接管（打开页面→抓重点→朗读）。
    // 已离开聊天页则不自动打开阅读器，避免与首页播报冲突。
    if (data.read_pages && data.read_pages.length) {
      if (chatStillOpen) pageReader.handleReadPages(data.read_pages)
    } else {
      // 自动打开订票/导航链接（盲人无需复制）；离开后只保留消息中的链接。
      const opened = chatStillOpen ? openBookingLinks(data.reply || '') : false
      // 语音播报：去掉 URL 避免读字母；打开了页面就补一句提示
      let speakText = stripAckEcho(markersToSpeech(stripUrls(data.reply || '')))
      if (opened) speakText += '。已为你打开。'
      if (speakText.trim()) {
        if (chatStillOpen) speak(speakText, undefined, _autoContinueAfterSpeak)
      } else if (chatStillOpen) {
        _autoContinueAfterSpeak()
      }
    }
  } catch {
    store.appendError('抱歉，我这边没连上，你再说一次试试。')
    if (isChatCurrent(gen) && _fb()) cue.fail()
    lastErrorMsg.value = 'connect'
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
async function handleVoiceResult(data) {
  recording.value = false
  const text = data && data.text ? data.text.trim() : ''
  if (!text) {
    voiceBusy.value = false
    finishRecording()
    return
  }
  voiceBusy.value = true
  try {
    // send 的提前返回（本地模式命令、屏幕阅读等）不一定经过它自己的 finally，
    // 因此语音这一轮的状态必须由调用方在 await 结束后统一收尾。
    await send(text)
  } finally {
    voiceBusy.value = false
    finishRecording()
  }
}

async function beginVoiceRecording() {
  recording.value = true
  voiceBusy.value = true
  try {
    const started = await startRecording()
    // 权限拒绝/启动失败时录音器已回到 idle；同步复位按钮，避免一直 loading。
    if (!started && calendarStore.voiceState === 'idle') {
      recording.value = false
      voiceBusy.value = false
    }
  } catch (err) {
    console.error('启动录音失败', err)
    recording.value = false
    voiceBusy.value = false
    finishRecording()
  }
}

async function toggleMic() {
  if (loading.value) return
  if (!recording.value) {
    await beginVoiceRecording()
  } else {
    recording.value = false
    voiceBusy.value = true
    try {
      // 手动停止：结果同样交给 handleVoiceResult 统一处理（保证与 VAD 路径一致）
      const data = await stopRecording()
      await handleVoiceResult(data)
    } catch (err) {
      console.error('停止录音失败', err)
      recording.value = false
      voiceBusy.value = false
      finishRecording()
    }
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

// 语音唤醒模式：打开后自动开始听；关闭时停掉录音与播报
watch(() => props.modelValue, (open) => {
  if (open) {
    if (!props.autoRecord) return
    // 唤醒刚停掉监听，给麦克风一点释放时间，避免 getUserMedia 抢不到
    setTimeout(() => {
      if (!props.modelValue || !props.autoRecord) return
      if (loading.value || voiceBusy.value || recording.value) return
      // 有 initialMessage 待发时不抢（日程转对话走发送链路）
      if (props.initialMessage && props.initialMessage.trim()) return
      beginVoiceRecording()
    }, 500)
  } else {
    // 使进行中的 AI/读屏/进度任务失效：结果仍写入会话，但不再自动出声或打开链接。
    chatGeneration += 1
    _clearProgress()
    try { pageReader.deactivate({ stopAudio: false }) } catch { /* ignore */ }
    try { cancelRecording() } catch { /* ignore */ }
    // 不在此处 stopSpeak：v-show 常驻时，关闭瞬间停止会作废 App 的「返回首页」播报。
    // 旧回复由 App 在 goHome() 切换前统一停止，再按 contextVoice 播报新页面。
    recording.value = false
    voiceBusy.value = false
  }
})

onMounted(async () => {
  tryLocate()   // 尝试获取定位（供附近搜索/导航，不阻塞）
  refreshLlmStatus()
  document.addEventListener('keydown', onReplayKeydown)   // ② 消息回听快捷键
  // App 已初始化会话；这里兜底（组件可能在 App init 完成前挂载）
  try { await store.init() } catch { /* 后端未启动时忽略 */ }
})

// 切换会话 / 远程追加消息 → 自动滚到底（含桌宠实时同步过来的消息）
watch(() => [store.activeId, store.messages.length], () => {
  scrollBottom()
  replayIndex.value = -1
})

onBeforeUnmount(() => {
  document.removeEventListener('keydown', onReplayKeydown)
  try { cancelRecording() } catch { /* ignore */ }   // 释放麦克风，避免卸载后 MediaRecorder 占麦
  if (_progressTimer) { clearTimeout(_progressTimer); _progressTimer = null }
  try { pageReader.deactivate() } catch { /* ignore */ }
  stopSpeak()
})
</script>

<style scoped>
/* 整页容器：撑满主区域，内容居中不随超宽屏拉伸得太空 */
.chat-page {
  width: 100%;
  height: 100%;
  min-height: 0;
  display: flex;
  justify-content: center;
}
.chat-shell {
  display: flex;
  width: 100%;
  max-width: 1120px;
  height: 100%;
  min-height: 0;
  background: #fff;
  border-radius: 14px;
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.06);
  overflow: hidden;
}

/* 左侧：历史会话面板（参考主流 AI 助手的多会话侧边栏） */
.sessions-panel {
  width: 220px;
  flex-shrink: 0;
  border-right: 1px solid #eef1f5;
  display: flex;
  flex-direction: column;
  padding: 14px 10px;
  gap: 10px;
  background: #fafbfc;
}
.panel-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 4px 6px 10px;
  border-bottom: 1px solid #eef1f5;
}
.brand-avatar {
  width: 38px;
  height: 38px;
  border-radius: 50%;
  object-fit: cover;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.15);
}
.brand-name {
  font-size: 15px;
  font-weight: 700;
  color: #1f2d3d;
  line-height: 1.2;
}
.brand-sub {
  font-size: 11px;
  color: #9aa4b2;
  margin-top: 2px;
}
.new-btn { width: 100%; }
.sessions-list {
  flex: 1;
  min-height: 0;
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
  padding: 8px 10px;
  border-radius: 7px;
  cursor: pointer;
  font-size: 13px;
  color: #4a5160;
  line-height: 1.4;
}
.session-item:hover { background: #eef3fa; }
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
  font-size: 12px;
  color: #b0b6c0;
  text-align: center;
  padding: 20px 4px;
}

/* 右侧：对话列 */
.chat-col {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: 16px 22px;
}
.chat-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 12px;
  border-bottom: 1px solid #eef1f5;
}
.chat-title { display: flex; align-items: baseline; gap: 10px; }
.chat-title-main { font-size: 17px; font-weight: 700; color: #1f2d3d; }
.chat-title-sub { font-size: 12px; color: #9aa4b2; }
.hint {
  font-size: 12.5px;
  color: #9aa4b2;
  padding: 10px 2px 6px;
  line-height: 1.6;
}
.model-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #606266;
}
.model-label { font-weight: 600; white-space: nowrap; }
.model-select { width: 150px; }
.model-id {
  color: #9aa4b2;
  font-size: 11px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 160px;
}

.msg-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 8px 4px 14px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.msg {
  display: flex;
  gap: 10px;
  align-items: flex-start;
}
.msg.user { flex-direction: row-reverse; }
.avatar {
  flex-shrink: 0;
  width: 34px;
  height: 34px;
  border-radius: 50%;
  background: #e8edf3;
  color: #5a6472;
  font-size: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
}
.avatar img { width: 100%; height: 100%; object-fit: cover; display: block; }
.msg.user .avatar { background: #409eff; color: #fff; }
.bubble {
  max-width: min(78%, 720px);
  padding: 11px 14px;
  border-radius: 12px;
  background: #f5f7fa;
  font-size: 14.5px;
  line-height: 1.7;
  word-break: break-word;
  white-space: pre-wrap;
}
.msg.user .bubble { background: #ecf5ff; color: #1f2d3d; }
.steps { margin-bottom: 8px; }
.step-line {
  font-size: 12px;
  color: #7a8494;
  display: flex;
  justify-content: space-between;
  padding: 2px 0;
}
.tool-name { font-family: monospace; }
.tool-ok.ok { color: #67c23a; }
.tool-ok.fail { color: #f56c6c; }
.typing { color: #9aa4b2; }

/* 空状态建议气泡：整页更充实，帮用户快速起步 */
.suggestions {
  margin-top: 4px;
  padding: 14px 16px;
  background: #f7f9fc;
  border: 1px dashed #d8e0ec;
  border-radius: 12px;
}
.suggestions-title {
  font-size: 12.5px;
  color: #7a8494;
  margin-bottom: 10px;
  font-weight: 600;
}
.suggestion-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.chip {
  padding: 7px 14px;
  background: #fff;
  border: 1px solid #dce4f0;
  border-radius: 18px;
  font-size: 13px;
  color: #1f6feb;
  cursor: pointer;
  transition: all .15s;
  user-select: none;
}
.chip:hover {
  background: #1f6feb;
  color: #fff;
  border-color: #1f6feb;
  transform: translateY(-1px);
}

.input-bar {
  display: flex;
  gap: 8px;
  align-items: center;
  padding-top: 12px;
  border-top: 1px solid #eef1f5;
}
.input-bar .el-input { flex: 1; }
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

/* 链接下拉框：把长链接从正文收起来，老人可读干净正文，需要时展开点击 */
.links-box { margin-top: 10px; }
.links-toggle {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 9px 12px;
  background: #eef4ff;
  border: 1px solid #cfe0ff;
  border-radius: 9px;
  color: #1f6feb;
  font-size: 13.5px;
  font-weight: 600;
  cursor: pointer;
  text-align: left;
  transition: background .15s;
}
.links-toggle:hover { background: #dbe8ff; }
.links-toggle.open {
  background: #dbe8ff;
  border-bottom-left-radius: 0;
  border-bottom-right-radius: 0;
}
.links-toggle-icon { font-size: 15px; }
.links-toggle-label { flex: 1; }
.links-chevron { font-size: 12px; font-weight: 500; opacity: .8; white-space: nowrap; }
.links-list {
  border: 1px solid #cfe0ff;
  border-top: none;
  border-bottom-left-radius: 9px;
  border-bottom-right-radius: 9px;
  background: #fafcff;
  overflow: hidden;
  max-height: 240px;
  overflow-y: auto;
}
.link-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 9px 12px;
  border-bottom: 1px solid #eaf1fb;
  text-decoration: none;
  color: inherit;
  transition: background .12s;
}
.link-item:last-child { border-bottom: none; }
.link-item:hover { background: #eef4ff; }
.link-host { font-size: 13px; font-weight: 600; color: #1f6feb; }
.link-url {
  font-size: 11.5px;
  color: #8a93a3;
  word-break: break-all;
  line-height: 1.4;
}

/* 大屏：会话栏略宽，气泡阅读区更舒展 */
@media (min-width: 1440px) {
  .chat-shell { max-width: 1200px; }
  .sessions-panel { width: 240px; }
  .chat-col { padding: 20px 28px; }
  .bubble { font-size: 15px; max-width: min(80%, 760px); }
}

/* 平板：收紧会话栏 */
@media (max-width: 900px) {
  .sessions-panel { width: 180px; padding: 12px 8px; }
  .chat-col { padding: 14px 16px; }
}

/* 窄屏：隐藏会话栏，对话区铺满，避免太空也避免挤压 */
@media (max-width: 700px) {
  .sessions-panel { display: none; }
  .chat-topbar { flex-wrap: wrap; }
  .model-bar { width: 100%; justify-content: flex-start; }
  .bubble { max-width: 86%; font-size: 14px; }
}

/* ── ⑦ 安心模式：常用需求大按钮 ────────────────────────── */
.quick-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  padding: 10px 4px 4px;
}
.qa-btn {
  border: none;
  background: #ecf5ff;
  color: #2b6cb0;
  font-size: 16px;
  font-weight: 600;
  padding: 12px 18px;
  border-radius: 12px;
  cursor: pointer;
  transition: background 0.12s, transform 0.1s;
}
.qa-btn:hover { background: #d6eaff; transform: translateY(-1px); }
.qa-btn:focus-visible { outline: 2px solid #409eff; outline-offset: 2px; }

/* ── ⑧ 出错给可点的下一步 ─────────────────────────────── */
.error-suggest {
  margin: 8px 4px;
  padding: 12px 14px;
  background: #fff7e6;
  border: 1px solid #ffd591;
  border-radius: 12px;
}
.es-title { font-size: 14px; color: #ad6800; margin-bottom: 8px; font-weight: 600; }
.es-chips { display: flex; flex-wrap: wrap; gap: 8px; }

/* ── ② 消息回听：重听按钮 + 当前朗读高亮 ─────────────────── */
.replay-btn {
  margin-top: 6px;
  border: 1px solid #d6e4ff;
  background: #fff;
  color: #409eff;
  font-size: 13px;
  padding: 4px 12px;
  border-radius: 999px;
  cursor: pointer;
}
.replay-btn:hover { background: #ecf5ff; }
.msg.speaking .bubble {
  box-shadow: 0 0 0 2px #67c23a, 0 2px 10px rgba(103, 194, 58, 0.25);
}

/* ── 安心模式：对话区大字、大按钮，隐藏高级信息后把空间留给消息 ── */
body.mode-care .chat-main { height: calc(100vh - 160px); }
body.mode-care .chat-col { padding: 14px 24px; }
body.mode-care .chat-topbar { margin-bottom: 6px; }
body.mode-care .chat-title-main { font-size: 28px; }
body.mode-care .bubble { font-size: 23px; line-height: 1.75; max-width: 88%; }
body.mode-care .msg .avatar img,
body.mode-care .msg .avatar > span { width: 46px; height: 46px; }
body.mode-care .msg .avatar { font-size: 20px; }
body.mode-care .msg-list { padding: 12px 6px; }
body.mode-care .qa-btn {
  flex: 1 1 calc(50% - 12px);
  min-height: 56px;
  font-size: 20px;
  border-radius: 14px;
  padding: 10px 16px;
  text-align: center;
}
body.mode-care .quick-actions { gap: 10px; padding: 8px 4px 4px; }
.qa-more-toggle {
  display: block;
  margin: 6px auto 0;
  border: none;
  background: transparent;
  color: #2b6cb0;
  font-size: 18px;
  font-weight: 650;
  padding: 8px 20px;
  min-height: 42px;
  cursor: pointer;
}
.qa-more-toggle:hover { text-decoration: underline; }
.qa-more-toggle:focus-visible { outline: 3px solid #409eff; outline-offset: 2px; border-radius: 10px; }
body.mode-care .input-bar { gap: 12px; padding-top: 12px; }
body.mode-care .input-bar :deep(.el-input__inner) { font-size: 22px; height: 48px; }
body.mode-care .input-bar :deep(.el-input__wrapper) { min-height: 58px; border-radius: 14px; }
body.mode-care .input-bar .el-button { min-height: 56px; font-size: 21px; padding: 12px 22px; }
body.mode-care .input-bar .el-button.is-circle { width: 58px; height: 58px; padding: 0; font-size: 24px; }
body.mode-care .replay-btn { font-size: 19px; padding: 8px 18px; min-height: 42px; }
body.mode-care .links-toggle { font-size: 19px; min-height: 46px; }
body.mode-care .es-title { font-size: 20px; }
body.mode-care .es-chips .chip { font-size: 20px; padding: 10px 16px; }
body.mode-care .steps { font-size: 18px; }

@media (max-width: 700px) {
  body.mode-care .chat-col { padding: 12px; }
  body.mode-care .bubble { font-size: 20px; max-width: 90%; }
  body.mode-care .qa-btn { flex-basis: 100%; font-size: 21px; }
  body.mode-care .input-bar { flex-wrap: wrap; }
  body.mode-care .input-bar :deep(.el-input) { flex-basis: 100%; }
}
</style>
