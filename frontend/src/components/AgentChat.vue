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
        <div class="new-row">
          <el-button size="small" type="primary" class="new-btn" :disabled="loading" @click="onNewChat">＋ 新对话</el-button>
          <el-button
            v-if="store.sessions.length"
            size="small"
            type="danger"
            plain
            class="clear-btn"
            :disabled="loading || clearing"
            @click="onClearAll"
          >清空</el-button>
        </div>
        <div class="sessions-list">
          <div
            v-for="s in store.sessions"
            :key="s.id"
            class="session-item"
            :class="{ active: s.id === store.activeId }"
          >
            <button
              type="button"
              class="session-switch"
              :aria-current="s.id === store.activeId ? 'page' : undefined"
              :disabled="loading"
              :title="s.title"
              @click="onSwitch(s.id)"
            >{{ s.title }}</button>
            <el-popconfirm
              title="删除这个对话？"
              confirm-button-text="删除"
              cancel-button-text="取消"
              width="180"
              @confirm.stop.prevent="onDelete(s.id)"
            >
              <template #reference>
                <button type="button" class="session-del" aria-label="删除这个对话" :disabled="loading" @click.stop>✕</button>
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
          <el-button v-if="settings.isCare" size="large" plain :disabled="loading" @click="onNewChat">＋ 新对话</el-button>
          <div class="model-bar" v-if="llmInfo.current">
            <span class="model-label">模型</span>
            <el-select
              :model-value="currentModelKey"
              size="small"
              class="model-select"
              aria-label="切换对话模型"
              :loading="llmSwitching"
              placeholder="选择模型"
              @change="switchModelTo"
            >
              <el-option
                v-for="p in modelOptions"
                :key="p.name"
                :label="p.configured ? modelLabel(p) : `${modelLabel(p)}（待配置 Key）`"
                :value="p.name"
                :disabled="!p.configured"
              />
            </el-select>
            <span class="model-id" v-if="llmInfo.model && !settings.isCare">{{ llmInfo.model }}</span>
          </div>
        </div>

        <div v-if="!settings.isCare" class="hint">
          全程语音交互：按住 🎤 说话，或打字。我会帮你管日程、查票、规划出行，并用语音回复你。
        </div>

        <div class="msg-list" ref="listRef" @scroll="onMsgListScroll">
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
              <!-- 流式占位气泡：还没收到字时显示“思考中…”，避免出现一个空灰框像坏了；收到字后逐字显示 -->
              <template v-if="m.id === streamingId && !m.text">
                <div class="stream-thinking" aria-live="polite"><span class="typing-dots"></span>思考中…</div>
              </template>
              <div v-else class="text" v-html="displayHtml(m.text)"></div>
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
                v-if="settings.msgReplay && m.role === 'assistant' && !(m.id === streamingId)"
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
              <span role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" class="chip" @click="send('今天有什么安排')">今天有什么安排</span>
              <span role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" class="chip" @click="send('明天早上八点提醒我吃药')">明早 8 点提醒我吃药</span>
              <span role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" class="chip" @click="send('帮我规划去北京的行程')">规划去北京的行程</span>
              <span role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" class="chip" @click="send('读一下屏幕上有什么')">读一下屏幕上有什么</span>
              <span role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" class="chip" @click="send('明天武汉到上海的高铁')">明天武汉到上海的高铁</span>
              <span role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" class="chip" @click="send('打开手语识别')">打开手语识别</span>
            </div>
          </div>
          <!-- 占位气泡创建前的短暂“思考中”（占位一旦创建就由它自己显示思考中/逐字，避免重复两个气泡） -->
          <div v-if="loading && !streamingId" class="msg assistant">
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
            <span role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" class="chip" @click="send('今天有什么安排')">查今天日程</span>
            <span role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" class="chip" @click="send('明天天气怎么样')">明天天气</span>
            <span role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" class="chip" @click="send('读一下屏幕上有什么')">读一下屏幕</span>
            <span role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" class="chip" @click="lastErrorMsg = ''">知道了</span>
          </div>
        </div>

        <!-- 语音阶段反馈：结束短语命中后也明确显示“已结束录音”，避免误以为没听到。 -->
        <div v-if="voiceBusy && !loading" class="gen-status voice-status" role="status" aria-live="polite">
          <span class="gen-stage">{{ recording ? '正在聆听…说完后可以说“我说完了”' : '已结束录音，正在识别…' }}</span>
        </div>

        <!-- 生成阶段提示 + 叫停按钮：让用户清楚知道小伴正在思考/回复，且随时可以停 -->
        <div v-if="loading || stopVoiceListening" class="gen-status" role="status" aria-live="polite">
          <span class="gen-stage">{{ streamingStage }}</span>
          <button v-if="loading" type="button" class="halt-btn" @click="haltGeneration" aria-label="停止生成">■ 停止生成</button>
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
            :disabled="loading && voiceBusy && !stopVoiceListening"
            circle
            @click="toggleMic"
            :aria-label="recording ? '停止录音' : '语音输入：点一下开始说话'"
            :title="recording ? '停止录音' : (loading ? '说“停止生成”' : '按住/点击说话')"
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
import { ElMessage, ElMessageBox } from 'element-plus'
import { agentChat, agentChatStream, getLlmStatus, switchLlm, readScreen, recognizeScreen, recognizeAsr, recognizeAsrPartial } from '@/api'
import { runComputerAction } from '@/utils/computerAction'
import { cleanAssistantText, hasToolCallMetadata } from '@/utils/chatContent'
import { useSpeech } from '@/composables/useSpeech'
import { wgs84ToGcj02 } from '@/utils/geo'
import { extractUrls, stripUrls, stripMarkdownLinkTargets, replaceUrls, decodePct, humanReadableText, needsPreciseLocation, markersToSpeech, stripMarkers } from '@/utils/text'
import { usePageReader } from '@/composables/usePageReader'
import { useRecorder } from '@/composables/useRecorder'
import { isStopGenerationText, stripTrailingStopPhrase, isInvalidVoiceCommandText } from '@/pet/stopPhrases'
import assistantAvatar from '@/assets/assistant-avatar.png'
import { useConversationsStore } from '@/stores/conversations'
import { useCalendarStore } from '@/stores/calendar'
import { applyEventChanges } from '@/utils/eventChanges'
import { useSettingsStore } from '@/stores/settings'
import { parseModeCommand, MODE_VOICE_REPLY } from '@/utils/modeVoiceCommand'
import { parseScreenCommand, nextScreenVoiceStep } from '@/utils/screenCommands'
import { skipNextContextForMode } from '@/utils/modeAnnouncement'
import { useCue } from '@/composables/useCue'
import { acknowledgeReminders } from '@/composables/useReminder'

const props = defineProps({
  modelValue: Boolean,
  initialMessage: { type: String, default: '' },
  // 语音唤醒打开时为 true：打开即自动录音，回复播报完自动续听下一轮
  autoRecord: { type: Boolean, default: false },
})
const emit = defineEmits(['update:modelValue', 'consumed'])

const { speak, stop: stopSpeak, speaking } = useSpeech()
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
  { icon: '🔍', text: '识屏' },
  { icon: '📍', text: '我现在在哪里' },
  { icon: '⚙️', text: '切换到标准模式', mode: 'standard' },
] : [
  { icon: '📅', text: '今天有什么安排' },
  { icon: '☀️', text: '明天天气怎么样' },
  { icon: '🏠', text: '回家导航' },
  { icon: '💊', text: '提醒我今晚八点吃药' },
  { icon: '📖', text: '读一下屏幕上有什么' },
  { icon: '🔍', text: '识屏' },
])
// 默认只展示最常用的 4 个，避免整屏按钮把聊天记录挤没；其余在「更多需求」里。
const showAllQuickActions = ref(false)
const visibleQuickActions = computed(() =>
  showAllQuickActions.value ? quickActions.value : quickActions.value.slice(0, 4))

// ─── ② 消息可回听（安心模式默认开）：重播 / 跳读 / 暂停 ────────
const replayIndex = ref(-1)
const assistantMsgs = computed(() =>
  (store.messages || []).filter(m => m.role === 'assistant' && m.text && !hasToolCallMetadata(m)))
function isSpeaking(m) {
  return replayIndex.value >= 0 && assistantMsgs.value[replayIndex.value] === m
}
function speakMessage(i) {
  const list = assistantMsgs.value
  if (!list.length) return
  if (i < 0) i = 0
  if (i >= list.length) i = list.length - 1
  replayIndex.value = i
  const text = markersToSpeech(humanReadableText(cleanRawDump(list[i].text || '')))
  if (_fb()) cue.tick()
  speak(text, undefined, undefined, { bubbleText: cleanRawDump(list[i].text || '') })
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
  else if (e.key === 'Escape') { e.preventDefault(); if (loading.value) haltGeneration(); else replayStop() }
  else if (e.key === ' ') { e.preventDefault(); replayStop() }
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
  recognize: recognizeAsr,
  recognizeEarly: recognizeAsrPartial,
  // 生成中/回复朗读中仍可快速识别“停止生成”；所有录音轮次都支持“我说完了”。
  isEarlyStopText: (text) => (text === undefined
    ? Boolean(loading.value || speaking.value || pageReader.isActive())
    : isStopGenerationText(text)),
  isFinishPhrase: (text) => {
    const signal = matchStopSignal(text || '')
    return Boolean(signal && /^(?:我)?(?:说完|讲完|输完|是完|是晚)/.test(signal.canonical || ''))
      || /(?:我说完了|我输完了|我讲完了|说完了|讲完了)\s*[。！？!?；;]?\s*$/u.test(String(text || '').trim())
  },
  onFinishPhrase: () => {
    // 仅改变反馈状态，不把 partial 文本当作用户消息发送。
    recording.value = false
    voiceBusy.value = true
  },
})

// 唤醒模式：播报结束后自动续听下一轮（盲人无需再找按钮 / 再喊唤醒词）
function _autoContinueAfterSpeak(endState = {}) {
  // 被桌宠/新的页面播报抢占不是“本轮正常说完”，不能立刻开麦抢回声音。
  if (endState?.interrupted) return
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
// 工具调用中间消息由后端历史接口和 conversations.normalize 过滤；
// 这里保持原始列表引用，确保流式 patch 原地更新时气泡立即重绘。
const messages = computed(() => store.messages)
const input = ref('')
const loading = ref(false)
// 流式生成状态：streamingId 是当前正在逐字回填的占位气泡 id；streamedText 镜像已累积
// 文本，供“阶段提示”判断小伴是在思考（还没字）还是在回复（已有字）。
const streamingId = ref(null)
const streamedText = ref('')
const userHalted = ref(false)
let lastHaltedGeneration = 0         // AbortController 尚未创建时也记住本轮已停止
let currentAbort = null   // 当前请求的 AbortController，点“停止生成”时 abort → 后端真停
const stopVoiceListening = ref(false)   // 正在生成中录“停止生成”口令
let activeVoiceRound = 0                // 当前录音/识别轮次；0 表示没有语音流程占用麦克风
let voiceRoundSeq = 0                   // 单调递增；关闭重开/取消也不能让旧轮次 ID 被复用
let voiceGenerationAtStart = 0          // 本轮录音开始时的对话世代，防止旧口令误停新请求
const streamingStage = computed(() => {
  if (stopVoiceListening.value) {
    return recording.value ? '正在聆听，说“停止”或“停止生成”即可叫停' : '已结束录音，正在识别停止口令…'
  }
  if (!loading.value) return ''
  const base = streamedText.value ? '小伴正在回复，随时可叫停' : '小伴正在思考，随时可叫停'
  return `${base}；也可以点麦克风说“停止”`
})
function haltGeneration() {
  // abort SSE：前端断开，后端 routes/agent.py finally 会 cancel agent 任务并释放会话锁（真停）。
  if (!loading.value && !currentAbort) {
    stopSpeak()
    return
  }
  userHalted.value = true
  lastHaltedGeneration = chatGeneration
  _clearProgress()
  if (currentAbort) { try { currentAbort.abort() } catch { /* ignore */ } }
  // abort 事件和 fetch catch 可能晚几秒才到；先同步收起思考态并提交已有片段，
  // 不能让用户喊停后仍看着“正在思考/回复”等待网络 Promise。
  const ac = currentAbort
  if (ac && ac._chatPhId && !ac._haltCommitted) {
    ac._haltCommitted = true
    const partial = String(streamedText.value || '').trim()
    store.commitStreamedMessage(
      ac._chatPhId,
      { reply: partial ? `${partial}\n\n（已停止生成）` : '（已停止生成）', steps: [] },
      ac._chatSessionId || store.activeId,
    )
  }
  if (ac && currentAbort === ac) {
    currentAbort = null
    streamingId.value = null
    streamedText.value = ''
  }
  loading.value = false
  stopSpeak()
  if (_fb()) cue.tick()
}
// 每次打开/离开对话页都会 +1。旧请求返回时若世代不一致，只更新消息，不再自动出声，
// 避免用户已返回首页后，迟到的 AI 回复/进度提示把「当前是首页」播报顶掉。
let chatGeneration = 0
function isChatCurrent(gen) {
  return !!props.modelValue && gen === chatGeneration
}
function speakIfChatCurrent(gen, text, onEnd, bubbleText = text) {
  if (!isChatCurrent(gen) || !text) return false
  speak(text, undefined, onEnd, { bubbleText })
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
    // 录音器在“录音过短/无声/识别失败”时可能直接回 idle，不再回调结果；
    // 此时必须作废本轮，否则停止提示和请求 finally 会一直误以为语音仍在占用。
    if (activeVoiceRound) {
      activeVoiceRound = 0
      stopVoiceListening.value = false
      voiceGenerationAtStart = 0
    }
  }
})
const listRef = ref(null)
const llmInfo = ref({ current: '', model: '', available: [], providers: [] })
const llmSwitching = ref(false)
// 兼容旧后端：没有 providers 明细时，available 中的供应商视为已配置。
// 有 models 白名单的供应商拆成“供应商|模型”复合选项（如 智谱·flash / 智谱·flashx）。
const modelOptions = computed(() => {
  const provs = Array.isArray(llmInfo.value.providers) && llmInfo.value.providers.length
    ? llmInfo.value.providers
    : (llmInfo.value.available || []).map(name => ({ name, configured: true }))
  const out = []
  for (const p of provs) {
    if (!p.configured) continue  // 未配置 Key 的供应商（如 ollama）不进切换列表
    const models = Array.isArray(p.models) ? p.models : []
    if (models.length) {
      for (const m of models) {
        out.push({ name: `${p.name}|${m}`, provider: p.name, model: m, configured: p.configured })
      }
    } else {
      out.push({ name: p.name, provider: p.name, model: '', configured: p.configured })
    }
  }
  return out
})
// 当前选中项的复合 key（供应商|模型），供下拉回显
const currentModelKey = computed(() => {
  const cur = llmInfo.value.current
  if (!cur) return ''
  return llmInfo.value.model ? `${cur}|${llmInfo.value.model}` : cur
})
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

// 用户主动向上翻历史时，流式增长不能强行把视图拽回底部。
// 距底阈值覆盖滚轮/触摸滚动的小幅偏差；新消息仍由 scrollBottom 无条件定位。
let stickToBottom = true
function onMsgListScroll() {
  const el = listRef.value
  if (!el) return
  stickToBottom = el.scrollHeight - el.scrollTop - el.clientHeight <= 48
}
function scrollBottom() {
  stickToBottom = true
  nextTick(() => {
    const el = listRef.value
    if (!el) return
    el.scrollTop = el.scrollHeight
    // 历史消息里的头像、折叠面板和字体可能在首帧后继续改变高度，下一帧再校正一次，
    // 避免「已经滚过，但只滚到半中间」。页面仍隐藏时此操作无效，打开时会再次调用。
    requestAnimationFrame(() => {
      if (listRef.value === el) el.scrollTop = el.scrollHeight
    })
  })
}
function followStreamingBottom() {
  if (!stickToBottom) return
  nextTick(() => {
    const el = listRef.value
    if (el && stickToBottom) el.scrollTop = el.scrollHeight
  })
}
// 切换安心模式、出现重听按钮/快捷操作栏或窗口缩放都会改变消息视口高度。
// 原本跟随最新消息时，重排后要重新贴底；用户已主动上翻则保留其阅读位置。
let layoutBottomFrame = 0
function followBottomAfterLayout() {
  if (!stickToBottom || layoutBottomFrame) return
  layoutBottomFrame = requestAnimationFrame(() => {
    layoutBottomFrame = 0
    const el = listRef.value
    if (el && stickToBottom) el.scrollTop = el.scrollHeight
  })
}

// 仅本地显示、不广播也不入库（网页阅读器的状态/进度提示用）
function pushMsg(role, text, steps = [], sessionId = store.activeId) {
  const msg = store.appendLocalOnly(role, text, steps, sessionId)
  if (msg && sessionId === store.activeId) scrollBottom()
}

// 从回复文本提取订票/导航链接，自动用浏览器打开（盲人看不见也复制不了，直接帮打开）
function openBookingLinks(text) {
  if (!text) return false
  const urls = extractUrls(text)
  let opened = false
  let openedThisTurn = 0
  // 去重仅限本轮：同一路线/日期再次查询是新一轮明确意图，不能因历史打开过就跳过。
  const openedUrls = new Set()
  for (const u of urls) {
    if (openedThisTurn >= 2) break   // 单轮最多开 2 个，避免一下弹一堆标签页
    if (openedUrls.has(u)) continue
    // 只打开订票/导航相关链接，避免误开普通网址
    if (/12306|ctrip|amap|uri\.amap|fliggy|qunar|travel|weather|airchina|ceair|csair|hainanairlines|xiamenair|shenzhenairlines|sichuanair|shandongair|ch\.com|juneyaoair|flychinaunited|cdal|loongair|9air|donghaiair|chongqingairlines|hbhk|qdairlines|okair|westair|tianjin-air|variflight/i.test(u)) {
      openedUrls.add(u)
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
// 旧历史里可能存着模型抄回来的整段工具/协议 JSON；展示和朗读都不能直接放出来。
function cleanRawDump(text) {
  return cleanAssistantText(text)
}
// 正文展示：去掉链接 + 折叠多余空白，避免长链接干扰老人阅读
function displayHtml(text) {
  const t = humanReadableText(cleanRawDump(text))
    .replace(/[ \t]{2,}/g, ' ')
    .replace(/\n{3,}/g, '\n\n')
  return highlightMarkers(escapeHtml(t))
}
// 每条助手消息的链接（computed 缓存，历史消息也统一生效）
const linksByMsg = computed(() => {
  const map = new Map()
  for (const m of store.messages) {
    if (m.role !== 'assistant') continue
    const links = extractLinks(cleanRawDump(m.text))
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
let _streamBubbleTimer = null
let _streamBubbleText = ''
function flushStreamingPetBubble() {
  if (_streamBubbleTimer) { clearTimeout(_streamBubbleTimer); _streamBubbleTimer = null }
  const text = humanReadableText(cleanRawDump(_streamBubbleText)).trim()
  if (text) {
    // 非负 token 仅用于和朗读 token 区分；流式内容在停止/切会话前保持可见。
    window.electron?.petShowBubble?.(text, `stream-${chatGeneration}`)
  }
}
function syncStreamingPetBubble(text, gen) {
  if (!isChatCurrent(gen)) return
  _streamBubbleText = text
  if (!_streamBubbleTimer) {
    _streamBubbleTimer = setTimeout(flushStreamingPetBubble, 150)
  }
}
function clearStreamingPetBubble(gen = chatGeneration) {
  _streamBubbleText = ''
  if (_streamBubbleTimer) { clearTimeout(_streamBubbleTimer); _streamBubbleTimer = null }
  // 流式显示使用独立所有者；只清定时器不会收起已经显示的最后一段。
  // token 让主进程/桌宠忽略迟到的旧清理，避免关掉新一轮回复。
  try { window.electron?.petHideBubble?.(`stream-${gen}`) } catch { /* ignore */ }
}

let _progressTimer = null
let _progressToken = 0
let _progressStarted = false
function _clearProgress() {
  if (_progressTimer) { clearTimeout(_progressTimer); _progressTimer = null }
  const wasSpeaking = _progressStarted
  _progressStarted = false
  _progressToken = 0
  // 只有提示真的开始播放才停止；尚未触发的定时器取消即可，避免误停其它朗读。
  if (wasSpeaking) stopSpeak()
}
function _scheduleProgress(gen) {
  _clearProgress()
  const token = ++_progressToken
  _progressTimer = setTimeout(() => {
    _progressTimer = null
    if (!loading.value || !isChatCurrent(gen) || token !== _progressToken) return
    _progressStarted = true
    // 统一走后端 edge-tts（Cherry 音色），与 AI 回答音色一致。
    // onEnd 在真实播放结束/被打断时才触发，不能用 speak() 的 Promise 完成时机。
    speak('还在查询中，请稍等一下', undefined, () => {
      if (token === _progressToken) {
        _progressToken = 0
        _progressStarted = false
      }
    })
  }, 4500)
}

// 屏幕类指令（读屏 / 识屏 / 截屏 / 录屏 / 停止录屏）：本地解析，先弹选屏器选全屏或窗口再执行，不走 agent。
// 读屏 = 完整读出屏幕上的文字；识屏 = 说清屏幕上是什么软件/界面/东西；说法模糊时先追问，不直接动手。
const SCREEN_OP_LABEL = { read: '读屏', recognize: '识屏', screenshot: '截图', record_start: '录屏', record_stop: '录屏' }
async function doScreenCommand(content, cmd) {
  const gen = ++chatGeneration
  const requestSessionId = store.activeId
  input.value = ''
  store.appendUser(content, requestSessionId)
  loading.value = true
  stopSpeak()
  const finish = (text) => {
    pushMsg('assistant', text, [], requestSessionId)
    speakIfChatCurrent(gen, markersToSpeech(text), undefined, text)
  }
  try {
    if (!cmd.op) {
      finish(nextScreenVoiceStep({ op: null, ambiguous: true }).question)
      return
    }
    const label = SCREEN_OP_LABEL[cmd.op] || '屏幕操作'
    if (cmd.op === 'record_stop') {
      if (!window.electron?.computerAction) { finish('当前环境不支持录屏。'); return }
      const r = await window.electron.computerAction({ action: 'stop_screen_record' })
      finish(r?.ok ? (r?.message || '录屏已保存到视频文件夹。') : (r?.error || '停止录屏失败'))
      return
    }
    if (!window.electron?.screenCapture) { finish(`当前环境不支持${label}。`); return }
    if (typeof window.electron.pickCaptureSource !== 'function') { finish(`请升级声行后再使用${label}。`); return }
    speakIfChatCurrent(gen, `请在弹出的窗口里点一下要${label}的屏幕或窗口。`)
    const picked = await window.electron.pickCaptureSource(label)
    if (!picked || !picked.ok) { finish(`好的，已取消${label}。`); return }
    const sourceId = picked.source?.id ? String(picked.source.id) : ''
    if (cmd.op === 'screenshot') {
      const r = await window.electron.screenScreenshot({ sourceId })
      finish(r?.ok ? (r?.message || '截图已保存到图片文件夹。') : (r?.error || '截图失败'))
      return
    }
    if (cmd.op === 'record_start') {
      const r = await window.electron.startScreenRecordSelected({ sourceId })
      finish(r?.ok ? (r?.message || '录屏已开始，说“停止录屏”即可结束并保存。') : (r?.error || '开始录屏失败'))
      return
    }
    const cap = await window.electron.screenCapture({ sourceId })
    if (!cap || !cap.ok) { finish('截屏失败了：' + (cap?.error || '未知错误')); return }
    const res = cmd.op === 'read'
      ? await readScreen(cap.image, '', 'zhipu', 'full')
      : await recognizeScreen(cap.image)
    const fallback = cmd.op === 'read' ? '没看清屏幕上有什么。' : '没认出屏幕上是什么。'
    finish((res && res.data && res.data.text) || fallback)
  } catch (e) {
    console.error('[screen-command]', e)
    finish(`${SCREEN_OP_LABEL[cmd.op] || '屏幕操作'}时出了点问题，你可以再说一次。`)
  } finally {
    _clearProgress()
    loading.value = false
    voiceBusy.value = false
  }
}

function switchMode(mode, sessionId = store.activeId) {
  if (settings.mode !== mode || settings.contextVoice !== (mode === 'care')) {
    skipNextContextForMode(mode)
  }
  settings.setMode(mode)
  const reply = MODE_VOICE_REPLY[mode]
  store.appendAssistant({ reply }, sessionId)
  speak(reply)
  if (_fb()) cue.success()
}

async function send(text) {
  const content = (text || '').trim()
  if (!content || loading.value) return
  const gen = ++chatGeneration
  let requestHalted = gen === lastHaltedGeneration  // 本轮独立停止状态，不受下一轮复位影响
  // 「切换安心 / 标准模式」本地执行，不经过大模型，也不创建任何日程
  const modeCmd = parseModeCommand(content)
  if (modeCmd) {
    input.value = ''
    acknowledgeReminders()
    store.appendUser(content, store.activeId)
    const target = modeCmd === 'toggle' ? (settings.isCare ? 'standard' : 'care') : modeCmd
    switchMode(target, store.activeId)
    return
  }
  // 阅读器激活时，「继续/下一段/不念了」本地处理，不走 agent
  if (pageReader.tryHandleCommand(content, store.activeId)) return
  // 屏幕类指令：读屏/识屏/截屏/录屏/停止录屏 → 先选屏幕或窗口再执行，不走 agent、不需要定位
  const screenCmd = parseScreenCommand(content)
  if (screenCmd) { doScreenCommand(content, screenCmd); return }
  // 先给可见/可听反馈，再做会话恢复和按需定位，避免普通查询被 GPS 超时堵在“无响应”状态。
  const chatWasOpen = isChatCurrent(gen)
  input.value = ''
  acknowledgeReminders()
  loading.value = true
  // 在入口就复位叫停标记：初始化/定位等待期间用户也可能点停止，不能被稍后的复位覆盖。
  userHalted.value = gen === lastHaltedGeneration
  streamedText.value = ''
  if (chatWasOpen) {
    stopSpeak()
    instantAck()
  }
  _scheduleProgress(gen)
  let requestSessionId = store.activeId
  let ac = null   // 本次请求的 AbortController；提到 try 外，finally 里也要用
  try {
    if (!requestSessionId) {
      try { await store.init() } catch { /* 由下方错误提示统一处理 */ }
      requestSessionId = store.activeId
    }
    if (!requestSessionId) throw new Error('no active session')
    store.appendUser(content, requestSessionId)
    if (chatWasOpen && _fb()) cue.tick()
    // 占位空气泡：流式期间逐字更新，结束后用最终文本回填（本地不广播，避免高频刷新）
    const ph = store.appendLocalOnly('assistant', '', [], requestSessionId)
    if (lastHaltedGeneration === gen) {
      store.commitStreamedMessage(ph.id, { reply: '（已停止生成）', steps: [] }, requestSessionId)
      return
    }
    streamingId.value = ph.id
    ac = new AbortController()
    ac._chatPhId = ph.id
    ac._chatSessionId = requestSessionId
    currentAbort = ac
    // 只有附近/导航/路线请求值得等待新鲜 GPS；日程和票务不能被定位权限或超时阻塞。
    if (needsPreciseLocation(content)) await ensureLocation()
    let acc = ''
    let finalData = null
    // 若用户在初始化/定位等待期间已点停止（此时 ac 尚未创建），直接跳过实际请求。
    if (!requestHalted && lastHaltedGeneration !== gen) {
      try {
        await agentChatStream(content, requestSessionId, userLocation.value, settings.confirmGate, {
          onDelta: (piece) => {
            if (!acc) {
              // 首个正文分片已到达：不能让 4.5 秒等待提示再补播“还在思考/查询”。
              _clearProgress()
            }
            acc += piece
            streamedText.value = acc
            if (requestSessionId === store.activeId) {
              store.patchMessage(ph.id, { text: acc })
              followStreamingBottom()
              syncStreamingPetBubble(acc, gen)
            }
          },
          onDone: (data) => { finalData = data },
        }, ac.signal)
      } catch (err) {
        // 用户主动叫停：保留已经显示的部分文本，不报错、不重发。
        if (userHalted.value || ac.signal.aborted) {
          userHalted.value = true
        } else if (!acc && !finalData) {
          // 流式连接断开：后端可能已执行（尤其写操作），绝不自动重发。
          // 完全没收到则清理占位，交给外层 catch 提示。
          store.removeMessage(ph.id)
          streamingId.value = null
          if (!err?.response && err?.code !== 'ECONNABORTED') {
            try { await window.electron?.ensureBackendReady?.() } catch { /* 保留原始错误 */ }
          }
          throw err
        }
      }
    }
    const data = finalData || {}
    // 用户已叫停：丢弃后续副作用（电脑动作/日程回写/自动开链接/语音播报），
    // 只把已生成的半截话留在对话里；即使一个字都没生成，也保留一条明确的
    // “已停止生成”提示，避免用户看到自己的提问后没有任何回应、不确定是否停成功。
    if (userHalted.value) {
      if (ac?._haltCommitted) return
      const partial = (data.reply || acc || '').trim()
      store.commitStreamedMessage(
        ph.id,
        {
          reply: partial ? `${partial}\n\n（已停止生成）` : '（已停止生成）',
          steps: data.steps || [],
        },
        requestSessionId,
      )
      if (requestSessionId !== store.activeId) window.electron?.chatSessionsChanged?.()
      return
    }
    // 没拿到 done 但有部分流式文本：用已累积内容兜底（可能不完整）
    let replyTxt = data.reply || acc || ''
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
    // 电脑控制/日程回写也有 await；必须在它们之后重新判断，并且写入函数
    // 始终使用 requestSessionId，防止等待期间新建/切换会话造成串消息。
    const sameSession = requestSessionId === store.activeId
    store.commitStreamedMessage(
      ph.id,
      { reply: replyTxt || '（没有回复）', steps: data.steps || [] },
      requestSessionId,
    )
    // streamingId 在 finally 才清空，重听按钮随后出现会再增加气泡高度；
    // 等这一轮 DOM 更新结束后再定位，避免最后一行/按钮被消息区下沿遮住。
    if (sameSession && stickToBottom) scrollBottom()
    if (!sameSession) {
      // 后端已保存完整问答；通知原会话刷新，但绝不写入当前显示的新会话。
      window.electron?.chatSessionsChanged?.()
    }
    const chatStillOpen = sameSession && isChatCurrent(gen)
    if (chatStillOpen && _fb()) cue.arrive()
    // ⑧ 出错给建议：识别「没查到」类回复，展示可点的下一步
    lastErrorMsg.value = /没查到|查不到|没有找到|暂无|没找到|找不到|没连上/.test(replyTxt) ? 'notfound' : ''
    // 网页朗读：agent 标记了要读的页面 → 阅读器接管（打开页面→抓重点→朗读）。
    // 已离开聊天页则不自动打开阅读器，避免与首页播报冲突。
    if (data.read_pages && data.read_pages.length) {
      if (chatStillOpen) pageReader.handleReadPages(data.read_pages, requestSessionId)
    } else {
      // 自动打开订票/导航链接（盲人无需复制）；离开后只保留消息中的链接。
      const opened = chatStillOpen ? openBookingLinks(data.reply || '') : false
      // 语音播报：去掉 URL 避免读字母；打开了页面就补一句提示
      const rawBubbleText = cleanRawDump(data.reply || '')
      let speakText = stripAckEcho(markersToSpeech(humanReadableText(rawBubbleText)))
      if (opened) speakText += '。已为你打开。'
      if (speakText.trim()) {
        if (chatStillOpen) speak(speakText, undefined, _autoContinueAfterSpeak, { bubbleText: rawBubbleText })
      } else if (chatStillOpen) {
        _autoContinueAfterSpeak()
      }
    }
  } catch (err) {
    // 主动叫停导致的 abort 不算故障，不追加“连接中断”错误提示。
    if (userHalted.value || ac?._haltCommitted || err?.name === 'AbortError') return
    const sameSession = requestSessionId && requestSessionId === store.activeId
    if (requestSessionId) {
      const unknownOutcome = !err?.response
      store.appendError(unknownOutcome
        ? '连接中断，请求是否已完成尚不确定。请先查看日程和对话记录，确认结果后再决定是否重发；不要直接重复确认删除或新增。'
        : '抱歉，这次请求没有完成，请稍后再试。', requestSessionId)
    }
    if (sameSession && isChatCurrent(gen) && _fb()) cue.fail()
    lastErrorMsg.value = 'connect'
  } finally {
    if (gen === chatGeneration) _clearProgress()
    // 无论成功、电脑动作异常、交给网页阅读器还是请求中断，都不能把最后一段
    // 流式正文永久留在桌宠头顶。若随后开始 TTS，新 token 会接管气泡，
    // 这条旧 stream token 的隐藏通知不会关闭 TTS 的新气泡。
    clearStreamingPetBubble(gen)
    // 旧请求可能在用户已停止并开始下一问后才迟到；不能清掉新请求的 loading。
    if (gen === chatGeneration) loading.value = false
    // 若用户正在录音/识别（包括为了叫停），语音状态由 handleVoiceResult 收尾；
    // 更不能误清随后开始的新一轮录音。没有活动语音轮次时才做兜底复位。
    if (!activeVoiceRound) {
      voiceBusy.value = false
      finishRecording()
    }
    // 清理流式状态：用请求身份判断（关闭聊天页会改变 chatGeneration，但请求仍要正常收尾，
    // 不能因此把 streamingId 遗留成“永久流式中”，否则该消息会一直没有重听按钮）。
    if (ac && currentAbort === ac) {
      currentAbort = null
      streamingId.value = null
      streamedText.value = ''
      userHalted.value = false
    }
  }
}

function sendText() {
  send(input.value)
}

// 统一处理识别结果：手动停止（Promise）和 VAD 自动停止（onResult 回调）都走这里，
// 避免两套逻辑导致状态不一致、二次录音无反应。
async function handleVoiceResult(data, round = activeVoiceRound) {
  // 旧一轮录音的异步结果（取消、超时）不能覆盖新一轮状态。
  if (!round || round !== activeVoiceRound) return
  recording.value = false
  const rawText = data && data.text ? data.text.trim() : ''
  const text = stripTrailingStopPhrase(rawText)
  const wasStopCommand = stopVoiceListening.value
  const startedLoading = voiceGenerationAtStart > 0
  const stopGen = voiceGenerationAtStart
  const sameGeneration = chatGeneration === stopGen
  const stillLoading = loading.value && startedLoading && sameGeneration
  stopVoiceListening.value = false
  voiceGenerationAtStart = 0

  const releaseVoice = () => {
    if (round !== activeVoiceRound) return
    activeVoiceRound = 0
    voiceBusy.value = false
    finishRecording()
  }

  if (isStopGenerationText(text) && (wasStopCommand || !loading.value)) {
    // 停止口令只控制开始录音时的那一轮/当前朗读，绝不能作为用户消息再发给 agent。
    // 即使 ASR 返回时生成恰好结束（wasStopCommand 仍为 true），也不能补发给下一轮。
    if (sameGeneration || !startedLoading) {
      // 网页朗读有独立的串行队列；只 stopSpeak 会让下一段继续播放。
      // deactivate 推进阅读器世代并关闭窗口，再停止当前 TTS。
      if (pageReader.isActive()) pageReader.deactivate({ stopAudio: false })
    }
    if (stillLoading) haltGeneration()
    else if (sameGeneration || !startedLoading) stopSpeak()
    if (_fb()) cue.success()
    releaseVoice()
    return
  }

  if (!text) {
    releaseVoice()
    if (wasStopCommand && loading.value && props.modelValue) {
      ElMessage.info('没听清停止口令，可以再说一次“停止生成”，或点击下方停止按钮')
    }
    return
  }

  // 纯符号或“天，我说完了”这类噪声单字不得变成用户气泡/Agent 请求。
  // 只作用于语音结果；键盘 sendText 仍按用户输入原样发送。
  if (isInvalidVoiceCommandText(text)) {
    console.info('[voice] 丢弃无效语音指令:', JSON.stringify(text))
    ElMessage.info('没有识别到有效内容，请再说一次')
    releaseVoice()
    return
  }

  if (loading.value) {
    // 生成期间只开放“停止口令”通道。无论录音何时开始，只要结果返回时仍在生成，
    // 都不并发提交给 agent（尤其写日程/删除等动作不能和上一轮交叉执行）。
    // 先放到输入框，停止后由用户确认发送，避免静默丢弃或撞上 send 的 loading 保护。
    input.value = text
    ElMessage.info('小伴还在回复，这句话已放到输入框；停止当前回复后可再发送')
    releaseVoice()
    return
  }

  releaseVoice()
  // send 的提前返回（本地模式命令、屏幕阅读等）不经过网络 finally，
  // 但语音按钮也不能被它占用整个生成周期：说完即释放，生成中可再次开麦叫停。
  await send(text)
}

async function beginVoiceRecording() {
  const round = ++voiceRoundSeq
  activeVoiceRound = round
  // 生成中允许开麦，但这一轮只用于说“停止/停止生成”，并绑定当前请求世代。
  stopVoiceListening.value = loading.value
  voiceGenerationAtStart = loading.value ? chatGeneration : 0
  recording.value = true
  voiceBusy.value = true
  try {
    const started = await startRecording()
    if (round !== activeVoiceRound) return
    // 权限拒绝/启动失败时录音器已回到 idle；同步复位按钮，避免一直 loading。
    if (!started && calendarStore.voiceState === 'idle') {
      activeVoiceRound = 0
      recording.value = false
      voiceBusy.value = false
      stopVoiceListening.value = false
      voiceGenerationAtStart = 0
    }
  } catch (err) {
    if (round !== activeVoiceRound) return
    console.error('启动录音失败', err)
    activeVoiceRound = 0
    recording.value = false
    voiceBusy.value = false
    stopVoiceListening.value = false
    voiceGenerationAtStart = 0
    finishRecording()
  }
}

async function toggleMic() {
  if (!recording.value && voiceBusy.value) return
  if (!recording.value) {
    await beginVoiceRecording()
  } else {
    const round = activeVoiceRound
    recording.value = false
    voiceBusy.value = true
    try {
      // 手动停止：结果同样交给 handleVoiceResult 统一处理（保证与 VAD 路径一致）
      const data = await stopRecording()
      await handleVoiceResult(data, round)
    } catch (err) {
      if (round !== activeVoiceRound) return
      console.error('停止录音失败', err)
      activeVoiceRound = 0
      recording.value = false
      voiceBusy.value = false
      stopVoiceListening.value = false
      voiceGenerationAtStart = 0
      finishRecording()
    }
  }
}

async function onNewChat() {
  if (loading.value) return
  stopSpeak()
  try { await store.newSession() } catch { /* ignore */ }
  // 新会话空状态会显示欢迎气泡；给盲人一句语音问候
  speak('好的，我们开始新的对话。你想办什么事？')
}

async function onSwitch(id) {
  if (loading.value || id === store.activeId) return
  stopSpeak()
  try { await store.switchSession(id) } catch { /* ignore */ }
  // 等目标会话消息真正替换并完成渲染后，再定位到该会话最新一条。
  scrollBottom()
}

async function onDelete(id) {
  if (loading.value) return
  try { await store.deleteSession(id) } catch { /* ignore */ }
}

// 一键清空全部历史对话（确认后逐个删除；全删完自动新建一个空会话）
const clearing = ref(false)
async function onClearAll() {
  if (loading.value || clearing.value || !store.sessions.length) return
  try {
    await ElMessageBox.confirm(
      `将删除全部 ${store.sessions.length} 个历史对话，删除后不可恢复。确定清空？`,
      '清空历史对话',
      { confirmButtonText: '清空', cancelButtonText: '取消', type: 'warning' }
    )
  } catch { return }  // 用户取消
  clearing.value = true
  try {
    const ok = await store.clearAllSessions()
    ElMessage.success(ok ? '已清空全部历史对话' : '部分对话没删掉，可以再点一次清空')
    speak(ok ? '已清空全部历史对话' : '部分对话删除失败，可以再试一次')
  } catch { /* ignore */ } finally {
    clearing.value = false
  }
}

const PROVIDER_LABELS = { zhipu: '智谱', deepseek: 'DeepSeek', qwen: '千问' }
const MODEL_SHORT = { 'glm-5.3-flash': 'flash', 'glm-5.3-flashx': 'flashx' }
function modelLabel(p) {
  // 兼容两种入参：供应商名字符串（旧调用）或 { provider, model } 复合对象
  const prov = typeof p === 'string' ? p : p.provider
  const model = typeof p === 'string' ? '' : (p.model || '')
  const base = PROVIDER_LABELS[prov] || prov
  if (!model) return base
  return `${base} · ${MODEL_SHORT[model] || model}`
}

let llmStatusRequestId = 0
async function refreshLlmStatus() {
  // 切换中的 GET 可能读到切换前的旧值；让切换响应作为这段时间的权威状态。
  if (llmSwitching.value) return
  const requestId = ++llmStatusRequestId
  try {
    const res = await getLlmStatus()
    if (requestId === llmStatusRequestId && !llmSwitching.value && res?.data) {
      llmInfo.value = res.data
    }
  } catch { /* 后端未启动时忽略；下次打开聊天可重试 */ }
}

// 下拉切换可用模型（供应商或供应商|模型）；即时生效，重启后端后恢复 .env 默认
async function switchModelTo(key) {
  if (!key || llmSwitching.value) return
  const sep = key.indexOf('|')
  const provider = sep >= 0 ? key.slice(0, sep) : key
  const model = sep >= 0 ? key.slice(sep + 1) : ''
  if (provider === llmInfo.value.current && (model || '') === (llmInfo.value.model || '')) return
  // 使切换前发出的状态请求失效，防止旧响应把下拉覆盖回旧供应商。
  llmStatusRequestId += 1
  llmSwitching.value = true
  try {
    const res = await switchLlm(provider, model || undefined)
    if (res && res.data) llmInfo.value = res.data
    const label = modelLabel({ provider: llmInfo.value.current, model: llmInfo.value.model })
    ElMessage.success(`已切换到：${label}`)
    // 语音播报用纯文本，不带间隔符
    speak(`已切换到${PROVIDER_LABELS[llmInfo.value.current] || llmInfo.value.current}${llmInfo.value.model ? (MODEL_SHORT[llmInfo.value.model] || llmInfo.value.model) : ''}`)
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
    // 组件由 v-show 常驻：历史加载时页面可能还隐藏着，scrollHeight 虽存在但滚动位置
    // 会在重新显示/布局恢复时被浏览器重置。每次进入都重新定位到最新消息。
    scrollBottom()
    if (!props.autoRecord) {
      // 首次挂载可能早于后端就绪；每次打开聊天都重试未完成的初始化。
      store.init().catch(() => {})
      // 模型状态同样可能早于后端；每次进入重新拉取，失败后下次进入可重试。
      refreshLlmStatus()
      return
    }
    // 自动录音路径同样补初始化；init 内部复用 Promise，成功后不会重复拉取。
    store.init().catch(() => {})
    refreshLlmStatus()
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
    activeVoiceRound = 0
    stopVoiceListening.value = false
    voiceGenerationAtStart = 0
  }
})

onMounted(async () => {
  // 不做启动预定位；只有明确的附近/导航请求才获取位置，避免无意义占用定位权限。
  refreshLlmStatus()
  document.addEventListener('keydown', onReplayKeydown)   // ② 消息回听快捷键
  // App 已初始化会话；这里兜底（组件可能在 App init 完成前挂载）
  try { await store.init() } catch { /* 后端未启动时忽略 */ }
  if (props.modelValue) scrollBottom()
})

// 切换会话 / 历史消息整体替换 / 远程追加消息 → 自动滚到底（含桌宠实时同步）。
// 同时监听 messages 引用，避免两个会话条数相同、切换后 length 不变而漏掉滚动。
watch(() => store.activeId, (next, previous) => {
  // 切换/新建/远端改选后，未完成的网页读取和续听不能继续向当前显示注入内容。
  if (next !== previous && pageReader.isActive()) pageReader.deactivate()
})

watch(() => [store.activeId, store.messages, store.messages.length], () => {
  scrollBottom()
  replayIndex.value = -1
})

// 只观察会改变消息区高度的设置；不监听音量、简报时间等无关偏好。
watch(
  () => [settings.isCare, settings.msgReplay, settings.quickActions, settings.errorSuggestions],
  async () => {
    await nextTick()
    followBottomAfterLayout()
  },
)

let resizeObserver = null
onMounted(() => {
  if (typeof ResizeObserver !== 'undefined' && listRef.value) {
    resizeObserver = new ResizeObserver(() => followBottomAfterLayout())
    resizeObserver.observe(listRef.value)
  }
  window.addEventListener('resize', followBottomAfterLayout, { passive: true })
})

onBeforeUnmount(() => {
  if (layoutBottomFrame) cancelAnimationFrame(layoutBottomFrame)
  layoutBottomFrame = 0
  resizeObserver?.disconnect()
  resizeObserver = null
  window.removeEventListener('resize', followBottomAfterLayout)
  activeVoiceRound = 0
  voiceGenerationAtStart = 0
  stopVoiceListening.value = false
  document.removeEventListener('keydown', onReplayKeydown)
  // 应用/组件真正销毁时才中止请求；仅关闭聊天页不中止（后台仍要把结果写入会话）。
  if (currentAbort) { try { currentAbort.abort() } catch { /* ignore */ } currentAbort = null }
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
  max-width: 1360px;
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
.new-row { display: flex; gap: 8px; }
.new-row .new-btn { flex: 1; width: auto; }
.new-row .clear-btn { flex-shrink: 0; margin-left: 0; }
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
.session-switch {
  flex: 1;
  min-width: 0;
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  cursor: pointer;
}
.session-switch:focus-visible,
.session-del:focus-visible {
  outline: 3px solid #409eff;
  outline-offset: 2px;
  border-radius: 4px;
}
.session-del {
  opacity: 0;
  flex: 0 0 auto;
  border: 0;
  background: transparent;
  font-size: 12px;
  color: #c0c4cc;
  padding: 4px 6px;
  cursor: pointer;
  transition: opacity .15s;
}
.session-item:hover .session-del,
.session-item:focus-within .session-del { opacity: 1; }
.session-del:hover { color: #f56c6c; }
.sessions-empty {
  font-size: 12px;
  color: #b0b6c0;
  text-align: center;
  padding: 20px 4px;
}

.input-bar :deep(.el-input__wrapper:focus-within) {
  outline: 3px solid #409eff;
  outline-offset: 1px;
}
.chat-col :deep(.el-button:focus-visible),
.chat-col :deep(.el-select__wrapper:focus-within),
.chat-col :deep(.el-collapse-item__header:focus-visible),
.replay-btn:focus-visible,
.link-url:focus-visible {
  outline: 3px solid #409eff;
  outline-offset: 2px;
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
/* 流式占位气泡里的“思考中”：三个跳动的点 + 文字，明确告诉用户小伴正在处理 */
.stream-thinking {
  display: inline-flex;
  align-items: center;
  gap: 20px;
  color: #5a6a80;
  font-size: 15px;
  padding: 2px 0;
}
.typing-dots {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #409eff;
  animation: typing-pulse 1.1s ease-in-out infinite;
}
.typing-dots::before,
.typing-dots::after {
  content: '';
  position: absolute;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #409eff;
  animation: typing-pulse 1.1s ease-in-out infinite;
}
.typing-dots { position: relative; }
.typing-dots::before { left: -12px; animation-delay: 0.18s; }
.typing-dots::after { left: 12px; animation-delay: 0.36s; }
@keyframes typing-pulse {
  0%, 60%, 100% { opacity: 0.3; transform: scale(0.8); }
  30% { opacity: 1; transform: scale(1); }
}
@media (prefers-reduced-motion: reduce) {
  .typing-dots, .typing-dots::before, .typing-dots::after { animation: none; opacity: 0.85; }
}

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

/* 生成阶段条：明确“正在思考/正在回复”，右侧高对比停止按钮，用户随时可叫停 */
.gen-status {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 8px;
  padding: 8px 12px;
  background: #eef5ff;
  border: 1px solid #c6ddff;
  border-radius: 10px;
}
.gen-stage {
  color: #1f5fbf;
  font-size: 14px;
  font-weight: 600;
}
.halt-btn {
  flex: none;
  min-height: 36px;
  padding: 0 16px;
  border: 1px solid #f0a020;
  border-radius: 8px;
  background: #fff7e8;
  color: #b25f00;
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}
.halt-btn:hover { background: #f0a020; color: #fff; }
.halt-btn:focus-visible { outline: 3px solid #409eff; outline-offset: 2px; }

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
body.mode-care .chat-col { padding: 14px 24px; overflow: hidden; }
body.mode-care .chat-topbar { margin-bottom: 6px; }
body.mode-care .chat-title-main { font-size: 28px; }
body.mode-care .model-bar {
  gap: 10px;
  font-size: 19px;
  min-height: 48px;
}
body.mode-care .model-select { width: 176px; }
body.mode-care .model-select :deep(.el-select__wrapper) {
  min-height: 48px;
  border-radius: 12px;
  font-size: 19px;
}
body.mode-care .model-select :deep(.el-select__selected-item) { font-size: 19px; }
body.mode-care .bubble { font-size: 23px; line-height: 1.75; max-width: 88%; }
body.mode-care .msg .avatar { width: 46px; height: 46px; font-size: 20px; }
body.mode-care .msg .avatar > span { width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; }
body.mode-care .msg-list { padding: 12px 6px; }
body.mode-care .qa-btn {
  flex: 1 1 calc(50% - 12px);
  min-height: 56px;
  font-size: 20px;
  border-radius: 14px;
  padding: 10px 16px;
  text-align: center;
}
body.mode-care .quick-actions-wrap {
  flex: 0 1 auto;
  min-height: 0;
  max-height: min(26vh, 220px);
  overflow-y: auto;
  overscroll-behavior: contain;
  border-top: 1px solid #eef3fa;
}
body.mode-care .quick-actions { gap: 10px; padding: 8px 4px 4px; }
body.mode-care .error-suggest {
  flex: 0 1 auto;
  max-height: 20vh;
  overflow-y: auto;
}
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
  body.mode-care .chat-topbar { gap: 8px; }
  body.mode-care .model-bar { width: 100%; }
  body.mode-care .model-select { flex: 1 1 auto; width: auto; max-width: 240px; }
  body.mode-care .bubble { font-size: 20px; max-width: 90%; }
  body.mode-care .qa-btn { flex-basis: 100%; font-size: 21px; }
  body.mode-care .input-bar { flex-wrap: wrap; }
  body.mode-care .input-bar :deep(.el-input) { flex-basis: 100%; }
}
</style>
