<template>
  <div class="app-container" :class="{ 'care-chat-open': view === 'chat', 'care-home-open': view === 'calendar' && settings.minimalHome }">
    <header class="app-header">
      <div class="title-wrap">
        <h1 class="app-title" :title="projectInfo.name"><img :src="logoImg" alt="" class="app-title-logo" /><span class="app-title-text">{{ projectInfo.name }}</span></h1>
        <div class="app-subtitle">{{ projectInfo.competition }} · {{ projectInfo.category }}</div>
      </div>

      <!-- 主导航：作品介绍 + 行程/助手（展开） -->
      <div class="header-nav">
        <el-button
          v-if="view !== 'chat' && view !== 'careAgenda'"
          :type="view === 'intro' ? 'primary' : 'default'"
          :plain="view === 'intro'"
          @click="toggleView"
        >
          {{ view === 'intro' ? '返回首页' : '作品介绍' }}
        </el-button>

        <template v-if="view === 'calendar' && !settings.minimalHome">
          <el-button
            type="primary" plain
            :disabled="store.isBusy || store.agendaLoading"
            :loading="store.agendaLoading"
            @click="store.openAgenda"
          >
            <el-icon><Calendar /></el-icon> 行程安排
          </el-button>
          <el-button
            type="success" plain
            @click="openAgent"
          >
            <el-icon><ChatDotRound /></el-icon> 智能助手
          </el-button>
          <VoiceButton />
          <span class="wake-status" :title="'唤醒词：' + WAKE_WORD">{{ wakeLabel }}</span>
        </template>

        <el-button
          v-if="view === 'chat' || view === 'careAgenda'"
          type="primary" plain
          @click="goHome"
        >
          <el-icon><Back /></el-icon> 返回首页
        </el-button>

        <!-- Phase 功能：收成一个下拉 -->
        <el-dropdown trigger="click">
          <el-button plain>
            <el-icon><Grid /></el-icon>功能中心<el-icon class="el-icon--right"><ArrowDown /></el-icon>
          </el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item @click="workflowOpen = true"><el-icon><VideoPlay /></el-icon>工作流录制</el-dropdown-item>
              <el-dropdown-item @click="openVision('sign')"><el-icon><MagicStick /></el-icon>手语识别</el-dropdown-item>
              <el-dropdown-item @click="openVision('face')"><el-icon><Brush /></el-icon>表情识别</el-dropdown-item>
              <el-dropdown-item @click="openVision('qr')"><el-icon><Camera /></el-icon>识物（扫码/认东西）</el-dropdown-item>
              <el-dropdown-item @click="openCaptions"><el-icon><Headset /></el-icon>实时字幕（听障辅助）</el-dropdown-item>
              <el-dropdown-item @click="memoryOpen = true"><el-icon><CollectionTag /></el-icon>记忆向量</el-dropdown-item>
              <el-dropdown-item divided @click="settingsOpen = true"><el-icon><Setting /></el-icon>显示与设置</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </header>

    <!-- 后端不可达：顶部可见横幅，与「当天暂无事件」明确区分 -->
    <div v-if="backendBanner" class="backend-banner" role="alert">
      <span class="backend-banner-icon" aria-hidden="true">⚠️</span>
      <span v-if="backendRetrying">连不上本地服务，正在重试… 日程先显示本机保存的内容，查票、天气和语音识别可能暂时用不了。</span>
      <span v-else>连不上本地服务。日程先显示本机保存的内容；请确认声行已完整启动，或重启声行后再试。</span>
    </div>

    <!-- 安心模式：极简主页，只留两个大入口，不再重复显示下方完整日程列表 -->
    <main v-if="view === 'calendar' && settings.minimalHome" class="care-home">
      <div class="care-cards">
        <div class="care-card talk" tabindex="0" role="button" aria-label="和小伴说话：喊一声小伴，或点这里告诉我你想办什么"
             @click="openAgent" @keyup.enter="openAgent" @keyup.space.prevent="openAgent">
          <div class="care-card-icon" aria-hidden="true">💬</div>
          <div class="care-card-title">和小伴说话</div>
          <div class="care-card-sub">喊一声「小伴」，或点这里告诉我你想办什么</div>
        </div>
        <div class="care-card agenda" tabindex="0" role="button" :aria-label="`我的日程：今天有 ${todayCount} 条安排，点进来看大字详情`"
             @click="openCareAgenda" @keyup.enter="openCareAgenda" @keyup.space.prevent="openCareAgenda">
          <div class="care-card-icon" aria-hidden="true">📅</div>
          <div class="care-card-title">我的日程</div>
          <div class="care-card-sub">今天有 {{ todayCount }} 条安排，点进来看大字详情</div>
        </div>
      </div>
      <button type="button" class="care-listen-today" @click="announceToday">
        🔊 先把今天的安排念给我听
      </button>
    </main>

    <!-- 安心模式：独立大字日程页 -->
    <main v-else-if="view === 'careAgenda'" class="care-agenda-page">
      <div class="ca-datebar">
        <button type="button" class="ca-date-btn" aria-label="前一天" @click="shiftCareDate(-1)">← 前一天</button>
        <div class="ca-date-center">
          <div class="ca-date">{{ careDateLabel }}</div>
          <div class="ca-count">{{ store.dayEvents.length }} 条安排</div>
        </div>
        <button type="button" class="ca-date-btn" aria-label="后一天" @click="shiftCareDate(1)">后一天 →</button>
      </div>
      <div class="ca-tools">
        <button type="button" class="ca-tool listen" @click="announceCareDay">🔊 念出这一天</button>
        <button type="button" class="ca-tool today" @click="goCareToday">回到今天</button>
        <button type="button" class="ca-tool travel" @click="store.openAgenda">🚄 车次 / 航班</button>
        <button type="button" class="ca-tool add" @click="store.openCreateForm(store.selectedDate)">＋ 添加日程</button>
      </div>

      <div v-if="store.loading" class="ca-empty">正在读取日程…</div>
      <div v-else-if="!store.dayEvents.length" class="ca-empty">
        <div class="ca-empty-icon">📭</div>
        <div>这一天暂无安排</div>
        <div class="ca-empty-sub">可以点上方「添加日程」，或者直接告诉小伴</div>
      </div>
      <div v-else class="ca-list">
        <article
          v-for="event in store.dayEvents"
          :key="event.id"
          class="ca-event"
          :class="{ past: isPastEvent(event) }"
        >
          <button type="button" class="ca-event-main" @click="store.openEditForm(event)">
            <span class="ca-event-time">{{ event.event_time }}</span>
            <span class="ca-event-body">
              <span class="ca-event-title">{{ event.title }}</span>
              <span v-if="event.description" class="ca-event-desc">{{ event.description }}</span>
              <span v-if="event.category !== 'default'" class="ca-event-cat">{{ catLabel(event.category) }}</span>
            </span>
            <span v-if="event.reminder" class="ca-bell" title="已开启提醒">🔔</span>
          </button>
          <div class="ca-event-actions">
            <button type="button" class="ca-small-btn" @click="speakCareEvent(event)">🔊 念这条</button>
            <button type="button" class="ca-small-btn" @click="store.openEditForm(event)">修改</button>
            <el-popconfirm
              title="确定删除这条日程吗？"
              confirm-button-text="删除"
              cancel-button-text="取消"
              width="220"
              @confirm="deleteCareEvent(event.id)"
            >
              <template #reference>
                <button type="button" class="ca-small-btn danger">删除</button>
              </template>
            </el-popconfirm>
          </div>
        </article>
      </div>
    </main>

    <main v-else-if="view === 'calendar'" class="app-main">
      <section class="calendar-section">
        <CalendarGrid />
      </section>

      <section class="events-section">
        <EventList />
      </section>
    </main>

    <main v-else-if="view === 'intro'" class="intro-main">
      <ProjectIntro />
    </main>

    <!-- 智能助手：整页（v-show 保持组件挂载，唤醒/待发消息跳转与自动录音逻辑沿用） -->
    <main v-show="view === 'chat'" class="chat-main">
      <AgentChat v-model="agentOpen" :initial-message="agentDraft" :auto-record="agentAutoRecord" @consumed="agentDraft = ''" />
    </main>

    <EventForm />
    <RecognitionConfirm />
    <BatchConfirmDialog />

    <!-- [Day4] 行程分析抽屉 -->
    <AgendaPanel />

    <!-- 显示与无障碍设置（标准模式 / 安心模式 + 独立开关） -->
    <SettingsPanel v-model="settingsOpen" />
    <WorkflowPanel v-model="workflowOpen" />   <!-- Phase 4: 工作流面板 -->

    <!-- Phase 6: 手语识别面板（浏览器/开发环境回退；桌面端由 openVision 打开独立窗口） -->
    <el-dialog
      v-model="signOpen"
      title="🤟 手语识别 · MediaPipe Hands"
      width="min(1000px, 96vw)"
      top="4vh"
      :modal="false"
      :close-on-click-modal="false"
      :show-close="true"
      append-to-body
      destroy-on-close
      custom-class="floating-dialog"
    >
      <SignPanel @close="signOpen = false" />
    </el-dialog>

    <!-- Phase 7: 表情识别面板（浏览器/开发环境回退；桌面端由 openVision 打开独立窗口） -->
    <el-dialog
      v-model="faceOpen"
      title="😊 表情识别 · MediaPipe Face Landmarker"
      width="min(1000px, 96vw)"
      top="4vh"
      :modal="false"
      :close-on-click-modal="false"
      :show-close="true"
      append-to-body
      destroy-on-close
      custom-class="floating-dialog"
    >
      <FacePanel @close="faceOpen = false" />
    </el-dialog>

    <!-- Phase 7: 记忆面板（悬浮窗） -->
    <el-dialog
      v-model="memoryOpen"
      title="🧠 记忆 · 向量语义搜索"
      width="min(600px, 92vw)"
      top="8vh"
      :modal="false"
      :show-close="true"
      append-to-body
      destroy-on-close
      custom-class="floating-dialog"
    >
      <MemoryPanel />
    </el-dialog>

    <footer v-show="view !== 'chat' || !settings.isCare" class="app-footer">
      <span>{{ projectInfo.competition }} · {{ projectInfo.stage }} · {{ projectInfo.category }}</span>
      <span>{{ projectInfo.name }}</span>
      <span>团队成员：{{ projectInfo.team }} ｜ 指导教师：{{ projectInfo.advisors }}</span>
    </footer>
  </div>
</template>

<script setup>
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import dayjs from 'dayjs'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Calendar, ChatDotRound, Setting, VideoPlay, MagicStick, Brush, Camera, CollectionTag, ArrowDown,
  Grid, Reading, Back, Headset
} from '@element-plus/icons-vue'
import { useCalendarStore } from '@/stores/calendar'
import { useConversationsStore } from '@/stores/conversations'
import { useSettingsStore } from '@/stores/settings'
import { onEventsChanged } from '@/utils/eventChanges'
import { parseModeCommand, MODE_VOICE_REPLY } from '@/utils/modeVoiceCommand'
import { openVisionWindow } from '@/utils/visionWindow'
import { skipNextContextForMode, consumeContextSkipForMode } from '@/utils/modeAnnouncement'
import { catLabel } from '@/config/categories'
import { useReminder } from '@/composables/useReminder'
import { useCalendarDay } from '@/composables/useCalendarDay'
import { useSpeech } from '@/composables/useSpeech'
import { usePetWakeLock } from '@/composables/usePetWakeLock'
import { useCue } from '@/composables/useCue'
import { useBackend } from '@/composables/useBackend'
import CalendarGrid from '@/components/CalendarGrid.vue'
import EventList from '@/components/EventList.vue'
import EventForm from '@/components/EventForm.vue'
import RecognitionConfirm from '@/components/RecognitionConfirm.vue'
import BatchConfirmDialog from '@/components/BatchConfirmDialog.vue'
import VoiceButton from '@/components/VoiceButton.vue'
import AgendaPanel from '@/components/AgendaPanel.vue'        // Day4
import ProjectIntro from '@/components/ProjectIntro.vue'      // 参赛作品介绍页
import AgentChat from '@/components/AgentChat.vue'           // 智能助手（LLM agent）
import SettingsPanel from '@/components/SettingsPanel.vue'   // 显示与无障碍设置
import WorkflowPanel from '@/components/WorkflowPanel.vue'   // Phase 4: 工作流录制回放
import SignPanel   from '@/components/SignPanel.vue'           // Phase 6: 手语识别 MediaPipe
import FacePanel   from '@/components/FacePanel.vue'           // Phase 7: 表情识别 MediaPipe Face Landmarker
import MemoryPanel from '@/components/MemoryPanel.vue'  // Phase 7: 记忆向量搜索
import projectInfo from '@/config/project'
import logoImg from '@/assets/shengxing-logo.png'

const store = useCalendarStore()
const convStore = useConversationsStore()   // 智能助手会话（桌宠/助手共用，跨窗口同步）
const settings = useSettingsStore()        // 显示与无障碍（标准 / 安心模式 + 独立开关）
const settingsOpen = ref(false)
const backend = useBackend()
const backendRetrying = backend.retrying || ref(true) // 兼容旧版 useBackend（无 retrying 时按正在重试提示）
// 后端横幅：探活确认离线并持续 4 秒才显示，避免冷启动首帧闪烁；恢复即消失。
const backendBanner = ref(false)
let backendBannerTimer = null
watch(() => [backend.checked?.value ?? true, backend.online.value], ([checked, online]) => {
  if (checked && !online) {
    if (!backendBannerTimer && !backendBanner.value) {
      backendBannerTimer = setTimeout(() => { backendBanner.value = true; backendBannerTimer = null }, 4000)
    }
  } else {
    if (backendBannerTimer) { clearTimeout(backendBannerTimer); backendBannerTimer = null }
    backendBanner.value = false
  }
})
const workflowOpen = ref(false)   // Phase 4: 工作流面板
const signOpen = ref(false)       // Phase 6: 手语识别弹窗（仅浏览器/开发环境回退；桌面端走独立窗口）
const faceOpen = ref(false)       // Phase 7: 表情识别弹窗（仅浏览器/开发环境回退；桌面端走独立窗口）
// 视觉识别（手语 / 表情）：桌面端打开独立窗口，不和主界面抢地方，关掉它主程序照常用；
// 没有 Electron 桥接（浏览器/开发调试）时才退回主窗口内悬浮弹窗。
function openVision(tab) {
  openVisionWindow(tab, (t) => {
    if (t === 'face') faceOpen.value = true
    else if (t === 'sign') signOpen.value = true
    else ElMessage.info('识物 / 扫码读出在电脑桌面版声行里使用（打开独立窗口）')
  })
}
// 听障实时字幕：独立大字窗口；点窗口内「开始字幕」才采集电脑声音/麦克风，不自动开启
function openCaptions() {
  const bridge = window.electron?.openCaptionsWindow
  if (typeof bridge === 'function') {
    try {
      Promise.resolve(bridge()).then((r) => {
        if (r && r.ok === false) ElMessage.error('打开实时字幕窗口失败：' + (r.error || '未知错误'))
      }).catch(() => ElMessage.error('打开实时字幕窗口失败'))
      return
    } catch { /* 桥接异常 → 提示桌面版 */ }
  }
  ElMessage.info('实时字幕在电脑桌面版声行里使用（打开独立窗口）')
}
const memoryOpen = ref(false)  // Phase 7: 记忆面板
const ttsVoice = ref(localStorage.getItem('tts_voice') || 'zh-CN-XiaoxiaoNeural')
const ttsRate = ref(localStorage.getItem('tts_rate') || '+0%')
const { speak, stop: stopSpeech } = useSpeech()
const cue = useCue()
const syncStatus = ref('syncing') // syncing | ready | error
const view = ref('calendar')      // calendar | intro | chat
const agentOpen = ref(false)      // 智能助手页（true 时 view 切到 chat）
const agentDraft = ref('')        // 日程麦克风转 AI 对话的待发文本
const agentAutoRecord = ref(false) // 唤醒打开对话时为 true（自动录音+续听），手动打开为 false

// ─── 语音唤醒（喊「小伴」即开对话）──────────────────────────
const WAKE_WORD = '小伴'
const petWakeState = ref('idle')   // 桌宠同步过来的唤醒状态，仅用于首页文案显示

// header 状态文案（主要给测试/旁观者看，盲人靠语音反馈）
const wakeLabel = computed(() => {
  if (view.value !== 'calendar') return ''
  const s = petWakeState.value
  if (s === 'listening') return `聆听「${WAKE_WORD}」中（本地）`
  if (s === 'matched') return '已唤醒'
  if (s === 'error') return '麦克风不可用'
  return `待唤醒`
})

// 视图切换不再控制唤醒（唤醒已移到桌宠，常驻桌面）

// 对话页只负责视图切换；打开页面本身不占用麦克风，避免外部订票页面期间
// 桌宠被永久静音。真正的录音/识别/朗读由下方 voiceState 互斥暂停。
watch(agentOpen, (open) => {
  if (open) {
    view.value = 'chat'
  } else {
    // 不在 watcher 里 stopSpeech：这里在 view 变化之后执行，会作废刚启动的首页播报。
    // 旧回复由 goHome() 在切换前停止；其它关闭路径由 announceContext 的新朗读自然打断。
    if (view.value === 'chat') view.value = 'calendar'
    if (store.voiceState !== 'idle') store.setVoiceState('idle')
    window.electron?.petWakeResume?.()
  }
})

// 麦克风互斥：仅日程/对话录音、识别或朗读时暂停桌宠唤醒，结束后恢复。
usePetWakeLock(() => store.voiceState)

// 应用跨午夜不重启时，日历“今天”、首页日期和默认查询日期都必须前进，
// 不能继续使用 Pinia 初始化时的旧日期。手动选中的其它日期不被打断。
useCalendarDay((next) => { store.refreshCalendarDay(next) })

// ─── 桌宠小伴：把语音状态同步给桌面形象；点击桌宠也能唤醒 ────────
const petStateMap = { idle: 'idle', recording: 'listening', processing: 'confirm', speaking: 'speaking' }
function syncPetState() {
  window.electron?.petSetState?.(petStateMap[store.voiceState] || 'idle')
}
watch(() => store.voiceState, syncPetState)
// 桌宠把唤醒状态同步回来，供首页文案显示（点击桌宠/唤醒命中都由桌宠本地处理）
window.electron?.onPetWakeState?.((s) => { petWakeState.value = s })

function toggleView() {
  view.value = view.value === 'calendar' ? 'intro' : 'calendar'
}

// 手动点「智能助手」：不自动录音（唤醒打开才自动录）
function openAgent() {
  agentAutoRecord.value = false
  agentOpen.value = true
}

// 「返回首页」：从对话页/作品介绍页回到日历
function goHome() {
  // 必须在 view 切换前停止旧回复：随后的 view watch 会播报「当前是首页…」。
  // 不要在 agentOpen 的关闭 watcher 里再次 stop，否则会把这次首页播报取消。
  stopSpeech()
  agentOpen.value = false          // 若是从对话页返回，关闭对话（watch 会把 view 切回 calendar）
  if (view.value !== 'calendar') view.value = 'calendar'
  if (store.isSearching) store.exitSearchMode()
  // 今日数据由 view watcher 统一 await 刷新后再播报，避免把其它日期的条数念成今天。
}

// ─── 安心模式：独立大字日程页 ─────────────────────────────────
const careDateLabel = computed(() => {
  const d = dayjs(store.selectedDate)
  const week = ['日', '一', '二', '三', '四', '五', '六'][d.day()]
  const isToday = store.selectedDate === store.today
  return `${d.format('YYYY年M月D日')} 周${week}${isToday ? '（今天）' : ''}`
})
function openCareAgenda() {
  if (store.isSearching) store.exitSearchMode()
  // 首页卡片表达的是「今天」；不受标准模式此前选中的其它日期影响。
  store.fetchDayEvents(store.today)
  view.value = 'careAgenda'
}
function shiftCareDate(delta) {
  const d = dayjs(store.selectedDate).add(delta, 'day').format('YYYY-MM-DD')
  store.fetchDayEvents(d)
}
function goCareToday() {
  store.fetchDayEvents(store.today)
}
function isPastEvent(event) {
  return dayjs(`${event.event_date} ${event.event_time}`).isBefore(dayjs())
}
function eventSpeechText(event) {
  return `${event.event_time}，${event.title}${event.description ? '，' + event.description : ''}`
}
function speakCareEvent(event) {
  if (settings.auditoryFeedback) cue.tick()
  speak(eventSpeechText(event))
}
function announceCareDay() {
  const evs = store.dayEvents || []
  if (settings.auditoryFeedback) cue.tick()
  const dateTxt = dayjs(store.selectedDate).format('M月D号')
  if (!evs.length) { speak(`${dateTxt}没有安排`); return }
  speak(`${dateTxt}有${evs.length}条安排：${evs.map(eventSpeechText).join('；')}`)
}
async function deleteCareEvent(id) {
  try {
    await store.deleteEvent(id)
    ElMessage.success('已删除这条日程')
    speak('已删除这条日程')
  } catch { /* 请求错误由拦截器提示 */ }
}

// ─── 语音 / 跨窗口切换模式 ────────────────────────────────────
function applyVoiceMode(mode) {
  const target = mode === 'toggle' ? (settings.isCare ? 'standard' : 'care') : mode
  // 只有本次确实会改变被监听的设置时才跳过随后的位置播报，避免留下失效的抑制标记。
  // 聊天窗的模式确认语由 modeAnnouncement 的一次性标记合并，不经过 IPC 设置同步。
  const nextContextVoice = target === 'care'
  if (settings.mode !== target || settings.contextVoice !== nextContextVoice) {
    skipNextContextForMode(target)
  }
  // 作废尚未开始的 F1/切页播报，避免它们在模式确认语之后突然插入。
  contextRequestSeq += 1
  settings.setMode(target)
  if (target === 'standard' && view.value === 'careAgenda') {
    skipNextCalendarContext = true
    view.value = 'calendar'
  }
  const reply = MODE_VOICE_REPLY[target]
  ElMessage.success(target === 'care' ? '已切换到安心模式' : '已切换到标准模式')
  speak(reply)
  return reply
}

// 首页麦克风（日历结构化识别失败转 AI 之前）先拦截模式指令。
// 复用 agentPendingMessage 通道时，watch 只在值变化时触发；先清空可保证同一句话连说两次也能再次触发。
watch(() => store.agentPendingMessage, (val) => {
  if (val == null || val === '') return
  const mode = parseModeCommand(val)
  if (mode) {
    store.clearAgentPendingMessage()
    store.setVoiceState('idle')
    applyVoiceMode(mode)
    return
  }
  agentAutoRecord.value = false
  agentDraft.value = val
  agentOpen.value = true
  store.clearAgentPendingMessage()
})

// ─── 安心模式：极简主页「我的日程」今日条数 ────────────────────
const todayCount = computed(() => (store.dayEvents || []).length)
async function announceToday() {
  if (store.selectedDate !== store.today) await store.fetchDayEvents(store.today)
  const evs = store.dayEvents || []
  if (settings.auditoryFeedback) cue.tick()
  if (!evs.length) { speak('今天没有安排，你可以跟我说想办什么。'); return }
  const parts = evs.slice(0, 5).map(e => `${e.event_time}，${e.title}`)
  speak(`今天有${evs.length}条安排：${parts.join('；')}${evs.length > 5 ? '，还有更多' : ''}`)
}

// ─── ③「我在哪」上下文语音（安心模式默认开，标准模式可单独开） ──
// 每个分支说清"在哪 + 能干什么"，避免与前缀重复造成废话
function announceContext({ manual = false } = {}) {
  if (!settings.contextVoice) return
  let txt = ''
  if (view.value === 'calendar') {
    txt = `当前是首页，今天${dayjs().format('M月D号')}，有${todayCount.value}条日程`
  } else if (view.value === 'chat') {
    txt = '当前是智能助手对话页，跟我说你想办什么'
  } else if (view.value === 'intro') {
    txt = '当前是作品介绍页，展示作品信息、实时统计和常用快捷键说明'
  } else if (view.value === 'careAgenda') {
    txt = `当前是我的日程页，${careDateLabel.value}，有${store.dayEvents.length}条安排`
  } else {
    txt = `当前是${VIEW_LABEL[view.value] || '首页'}`
  }
  // 诊断只记录页面与字数，不记录日程正文；便于确认返回首页播报确实触发。
  console.info('[context-voice]', view.value, 'chars=', txt.length)
  // 页面位置介绍是可跳过的背景提示：若回复/简报正在说话，让现有内容优先。
  // F1 主动询问传 manual，仍按普通主动播报接管。
  speak(txt, undefined, undefined, { kind: manual ? 'answer' : 'context' })
}
// 所有「我在哪」主动播报的统一入口。
// 进首页/F1 先取今天的日程；请求序号防止查库期间切页或重复触发后旧播报仍响起。
let contextRequestSeq = 0
async function requestContextVoice({ refreshHome = false, manual = false } = {}) {
  if (!settings.contextVoice) return
  const seq = ++contextRequestSeq
  const targetView = view.value
  if (targetView === 'calendar' && refreshHome) {
    try { await store.fetchDayEvents(store.today) } catch { /* store 内已有兜底 */ }
    if (seq !== contextRequestSeq || view.value !== targetView || !settings.contextVoice) return
  }
  if (seq !== contextRequestSeq || view.value !== targetView || !settings.contextVoice) return
  announceContext({ manual })
}

// 语音从大字日程页切回标准模式时，已经播「已切换到标准模式」，跳过紧随的首页位置播报。
let skipNextCalendarContext = false
// 切页：提示音 + 上下文语音（首页先刷新今日数据）。
watch(view, (v) => {
  if (settings.auditoryFeedback) cue.tick()
  if (v === 'calendar' && skipNextCalendarContext) {
    skipNextCalendarContext = false
    contextRequestSeq += 1
    return
  }
  requestContextVoice({ refreshHome: v === 'calendar' })
})

// 设置面板切换模式/开关时，同一轮状态变化只触发一次，避免模式与开关两个 watcher 重复播报。
// 语音切换已有「已切换到…」确认语，通过标记跳过这一次位置播报。
watch(
  () => [settings.mode, settings.contextVoice],
  ([mode, enabled], [oldMode, oldEnabled] = []) => {
    if (consumeContextSkipForMode(mode)) return
    if (!enabled) return
    const modeChanged = mode !== oldMode
    const turnedOn = enabled && !oldEnabled
    if (modeChanged || turnedOn) {
      requestContextVoice({ refreshHome: view.value === 'calendar' })
    }
  },
)
// 模式切换：全局加 / 去 mode-care 类（控制大字等全局样式）
watch(() => settings.isCare, (v) => {
  document.body.classList.toggle('mode-care', !!v)
})
// 独立开关关闭极简主页时，也要离开大字日程页；开启时首页条数始终按今天计算。
watch(() => settings.minimalHome, (enabled) => {
  if (!enabled && view.value === 'careAgenda') view.value = 'calendar'
  if (enabled && view.value === 'calendar' && store.selectedDate !== store.today) {
    store.fetchDayEvents(store.today)
  }
})

// Phase 7: TTS 设置持久化
watch([ttsVoice, ttsRate], ([v, r]) => {
  localStorage.setItem('tts_voice', v)
  localStorage.setItem('tts_rate', r)
})
// 设置面板改朗读语速 → 同步本窗口 ref，避免反向覆盖 localStorage
try {
  window.addEventListener('sx-speech-rate', (e) => {
    if (e?.detail) ttsRate.value = e.detail
  })
} catch { /* 非浏览器环境 */ }

// F1：开启「我在哪」后询问当前位置；焦点在 INPUT/TEXTAREA 时不拦截，避免影响打字
function onGlobalKeydown(e) {
  if (e.key !== 'F1') return
  const tag = (e.target && e.target.tagName) || ''
  if (tag === 'INPUT' || tag === 'TEXTAREA') return
  e.preventDefault()
  if (settings.contextVoice) requestContextVoice({ refreshHome: view.value === 'calendar', manual: true })
  else if (settings.auditoryFeedback) cue.tick()
}

// 在父组件 setup 阶段先注册会话同步：早于子组件挂载、数据库同步和后端冷启动广播。
window.electron?.onChatMessageAppended?.((p) => convStore.onRemoteMessage(p))
window.electron?.onChatActiveSessionChanged?.((id) => convStore.onRemoteActiveChanged(id))
window.electron?.onChatSessionsChanged?.(() => convStore.onRemoteSessionsChanged())

// 后端冷启动需要 ~10s（Python FastAPI + 模型加载）。启动播报在后端 ready 前
// 会 fallback 到浏览器 SAPI → 机器人声（Windows 默认中文语音），体验极差。
// 这里等后端起来再播，确保走 edge-tts Xiaoxiao 高质量音色。
// 与 api/index.js 相同的后端地址规则：打包版 file:// 下相对 /api/health 永远失败，
// 会白等满 15 秒才播报（还可能降级机器人声），必须直连本地后端。
const API_BASE = String(import.meta.env.VITE_API_BASE || '').replace(/\/+$/, '')
  || (import.meta.env.DEV ? '/api' : (window.location.protocol === 'file:' ? 'http://127.0.0.1:8000/api' : '/api'))

async function waitForBackend(maxWaitMs = 15000) {
  const start = Date.now()
  while (Date.now() - start < maxWaitMs) {
    try {
      const r = await fetch(`${API_BASE}/health`, { method: 'GET', signal: AbortSignal.timeout(800) })
      if (r.ok) return true
    } catch { /* 后端还没 listen，等下一轮 */ }
    await new Promise(res => setTimeout(res, 500))
  }
  return false   // 超时：继续走，后续 synthesize 会 fallback
}

onMounted(async () => {
  // 应用初始模式对应的全局样式
  document.body.classList.toggle('mode-care', !!settings.isCare)
  document.addEventListener('keydown', onGlobalKeydown)

  // 注册「本地日历为空、后端仍有备份」的恢复询问（必须在 syncDatabase 之前）
  store.registerRestoreConfirm(async (count) => {
    try {
      await ElMessageBox.confirm(
        `检测到本地日历数据为空，但后端备份中还有 ${count} 条日程。是否恢复到本机？\n（选择「暂不恢复」不会删除后端备份，之后新增日程时会再次询问。）`,
        '恢复日程备份',
        { confirmButtonText: '恢复日程', cancelButtonText: '暂不恢复', type: 'info' }
      )
      return true
    } catch {
      return false
    }
  })

  // 日历先本地秒渲染（数字+事件+农历节日全不等后端）
  store.fetchDayEvents(store.selectedDate)
  store.fetchMonthEvents()
  store.fetchEnrichment()   // ← 加这行！先读 localStorage 缓存秒出，后台再刷新

  // 后台等后端起来再同步 IndexedDB
  store.syncDatabase().then(result => {
    syncStatus.value = result.success ? 'ready' : 'error'
  }).catch(() => {})

  // 启动时若已开启「我在哪」（安心模式默认开），等后端 ready 再播——
  // 避免后端冷启动期间 fallback 到浏览器 SAPI（机器人声）。
  if (settings.contextVoice) {
    waitForBackend().then(() => {
      requestContextVoice({ refreshHome: view.value === 'calendar' })
    })
  }

  // [Day3] 首次进入申请系统通知权限（被拒也没关系，降级为应用内通知）
  if ('Notification' in window && Notification.permission === 'default') {
    Notification.requestPermission().catch(() => {})
  }

  const e = window.electron
  // 设置监听必须在 await 后端初始化之前注册，并主动推送给后启动的桌宠。
  e?.onSettingsChanged?.((payload) => {
    settings.syncFromRemote(payload)
    if (!settings.minimalHome && view.value === 'careAgenda') view.value = 'calendar'
  })
  e?.onSettingsRequest?.(() => settings._broadcast())
  settings._broadcast()

  // 智能助手会话：拉取当前活跃会话 + 列表 + 消息，并注册跨窗口实时同步
  // （桌宠说的话实时进消息流；在助手页发的内容桌宠也接着同一会话聊）
  try {

    await convStore.init()

  } catch { /* 后端未启动时忽略，抽屉打开时会再尝试 */ }

  syncPetState()
})

// 桌宠/其他窗口通过 agent 改了日程 → 重新从 IndexedDB 加载，日历立即更新
let unsubscribeEventsChanged = null
onMounted(() => {
  unsubscribeEventsChanged = onEventsChanged(() => {
    store.reloadEvents().catch(() => {})
    // 行程分析面板若开着，旧报告会继续显示幽灵数据，按当前区间重算
    if (store.agendaVisible) {
      const s = store.agendaReport?.scope?.start_date || store.selectedDate
      const e = store.agendaReport?.scope?.end_date || s
      store.runAgenda({ start_date: s, end_date: e })
    }
  })
})

onBeforeUnmount(() => {
  unsubscribeEventsChanged?.()
  document.removeEventListener('keydown', onGlobalKeydown)
  try { window.electron?.petSetState?.('goodbye') } catch { /* ignore */ }
})

// [Day3] 建立 SSE 长连接（内部 onMounted 自动 connect，onUnmounted 自动断开）
useReminder()
</script>

<style>
/* 全局样式 */
:root {
  --app-max-width: 1760px;
}
.backend-banner {
  display: flex; gap: 10px; align-items: flex-start;
  margin: 0 0 14px; padding: 14px 18px; border-radius: 12px;
  background: #fdf6ec; border: 2px solid #e6a23c; color: #7a4d0d;
  font-size: 17px; line-height: 1.6; font-weight: 600;
}

body {
  margin: 0;
  font-family: -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif;
  background: #f5f7fa;
  -webkit-text-size-adjust: 100%;
}

.app-container {
  width: 100%;
  max-width: var(--app-max-width);
  margin: 0 auto;
  padding: 16px;
  box-sizing: border-box;
}

.app-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 0;
  margin-bottom: 16px;
}
.title-wrap {
  flex: 1 1 0;
  width: 0;
  min-width: 0;
  margin-right: 18px;
}
.header-actions { display: none; }  /* 已被 header-nav + header-tools 替代 */
.wake-status {
  margin-left: 10px;
  font-size: 12px;
  color: #6b7a90;
  padding: 3px 10px;
  border-radius: 10px;
  background: #eef3fa;
  white-space: nowrap;
  user-select: none;
}
.app-title {
  display: flex;
  align-items: flex-start;
  font-size: 18px;
  line-height: 1.45;
  margin: 0;
}
.app-title-logo {
  flex: 0 0 auto;
  width: 36px;
  height: 36px;
  margin-right: 10px;
  border-radius: 8px;
  box-shadow: 0 2px 6px rgba(0,0,0,.25);
}
.app-title-text {
  flex: 1 1 auto;
  min-width: 0;
  white-space: normal;
  overflow-wrap: anywhere;
  word-break: break-word;
}
.app-subtitle {
  margin-top: 4px;
  font-size: 11px;
  color: #8a94a6;
  letter-spacing: 0.2px;
}

.app-main {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 24px;
  align-items: start;
}

.intro-main {
  margin-bottom: 8px;
}

/* 智能助手整页：占用头部之后的首屏空间，只有消息区内部滚动。 */
.app-container.care-chat-open {
  height: 100vh;
  min-height: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
.app-container.care-chat-open .app-header { flex: 0 0 auto; }
.app-container.care-chat-open .chat-main {
  flex: 1 1 0;
  height: 0;
  min-height: 0;
}
.app-container.care-chat-open .chat-main + .app-footer { display: none; }
.chat-main {
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.app-footer {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 28px;
  padding: 16px 4px 8px;
  border-top: 1px solid #e8edf3;
  font-size: 11.5px;
  line-height: 1.7;
  color: #9aa4b2;
  text-align: center;
}

.calendar-section,
.events-section {
  background: #fff;
  border-radius: 12px;
  padding: 16px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.05);
}

/* 大屏 / 全屏：内容铺开，减少两侧留白 */
@media (min-width: 1440px) {
  .app-container {
    padding: 20px 32px;
  }
  .app-main {
    grid-template-columns: 1.3fr 1fr;
    gap: 28px;
  }
  .calendar-section,
  .events-section {
    padding: 22px 24px;
  }
  .app-title {
    font-size: 24px;
  }
}

/* 平板：保持两栏但收紧间距 */
@media (max-width: 1000px) {
  .app-container {
    padding: 14px;
  }
  .app-main {
    gap: 16px;
  }
}

/* 窄屏堆叠 */
@media (max-width: 700px) {
  .app-main {
    grid-template-columns: 1fr;
  }
  .app-container {
    padding: 12px;
    /* 避开 iOS 底部 Home 指示条 */
    padding-bottom: calc(12px + env(safe-area-inset-bottom));
  }
  .app-header {
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 10px;
  }
  .header-actions {
    flex-wrap: wrap;
    gap: 6px;
  }
  .app-title {
    font-size: 19px;
  }
  .app-subtitle {
    font-size: 10px;
  }
  .calendar-section,
  .events-section {
    padding: 12px;
  }
  .voice-btn {           /* 触屏放大语音按钮，更易长按 */
    width: 52px;
    height: 52px;
  }
  .date-cell {           /* 日历格子命中区不小于 44px */
    min-height: 44px;
  }
}

/* 手机 / 平板：弹窗与抽屉不超出屏幕 */
.el-dialog {
  max-width: 92vw;
}
.el-drawer {
  max-width: 100vw;
}

/* 悬浮窗（无遮罩的 el-dialog）*/
.floating-dialog {
  box-shadow: 0 20px 60px rgba(0, 0, 0, 0.18) !important;
  border-radius: 12px !important;
  overflow: hidden;
}
.floating-dialog .el-dialog__header {
  cursor: move;
  user-select: none;
  background: #fafbfc;
  border-bottom: 1px solid #ebeef5;
  padding: 12px 16px;
}
.floating-dialog .el-dialog__header:hover {
  background: #f3f4f6;
}

/* 设置入口按钮已移入工具箱下拉 */

/* Header 新布局 */
.header-nav {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 6px;
  margin-left: 16px;
}
.header-tools {
  flex: 0 0 auto;
  margin-left: auto;
}
.tools-trigger {
  width: 36px !important;
  height: 36px !important;
  padding: 0 !important;
  font-size: 18px !important;
  line-height: 1 !important;
}
.header-care-tools {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin-left: auto;
}

/* ── 安心模式：全局放大字号 ─────────────────────────────── */
body.mode-care { font-size: 18px; }
body.mode-care .app-title { font-size: 21px; line-height: 1.4; }
body.mode-care .app-header { align-items: flex-start; }
body.mode-care .header-care-tools .el-button {
  font-size: 15px !important;
  min-height: 44px;
  padding: 8px 14px;
  font-weight: 600;
}
/* removed */
body.mode-care .app-subtitle { font-size: 13px; }

/* ── 安心模式：极简主页（两大入口） ─────────────────────── */
.care-home {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  gap: clamp(16px, 2.2vh, 28px);
  min-height: 0;
}
.care-cards {
  display: grid;
  flex: 1 1 auto;
  grid-template-columns: 1fr 1fr;
  gap: clamp(16px, 1.6vw, 28px);
  min-height: 240px;
}
.care-card {
  background: #fff;
  border-radius: 18px;
  padding: clamp(28px, 4vh, 64px) clamp(22px, 2.4vw, 44px);
  text-align: center;
  cursor: pointer;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.06);
  border: 3px solid transparent;
  transition: transform 0.12s, box-shadow 0.12s, border-color 0.12s;
  min-height: 240px;
  height: 100%;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
}
.care-card:hover,
.care-card:focus-visible {
  transform: translateY(-2px);
  border-color: #409eff;
  box-shadow: 0 6px 20px rgba(64, 158, 255, 0.2);
  outline: none;
}
.care-card.agenda:hover,
.care-card.agenda:focus-visible {
  border-color: #67c23a;
  box-shadow: 0 6px 20px rgba(103, 194, 58, 0.2);
}
.care-card-icon { font-size: clamp(56px, 7vh, 92px); line-height: 1; margin-bottom: clamp(12px, 1.8vh, 24px); }
.care-card-title { font-size: clamp(26px, 3.2vh, 40px); font-weight: 700; color: #303133; margin-bottom: clamp(8px, 1.2vh, 16px); }
.care-card-sub { font-size: clamp(16px, 1.8vh, 22px); color: #6b7a90; line-height: 1.6; max-width: 34em; }
.care-events {
  background: #fff;
  border-radius: 14px;
  padding: 18px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.05);
}
.care-listen-today {
  align-self: center;
  flex: 0 0 auto;
  border: 2px solid #b7d3ff;
  background: #f2f8ff;
  color: #1f5fae;
  font-size: clamp(20px, 2.2vh, 27px);
  font-weight: 700;
  padding: clamp(12px, 1.7vh, 20px) clamp(24px, 2.4vw, 40px);
  border-radius: 16px;
  cursor: pointer;
}
.care-listen-today:hover { background: #e2efff; }
.care-listen-today:focus-visible { outline: 3px solid #409eff; outline-offset: 3px; }

/* ── 安心模式：独立大字日程页 ─────────────────────────────── */
.care-agenda-page {
  background: #fff;
  border-radius: 20px;
  padding: 24px;
  box-shadow: 0 2px 12px rgba(0, 0, 0, .06);
  min-height: calc(100vh - 210px);
}
.ca-datebar {
  display: grid;
  grid-template-columns: minmax(130px, 1fr) auto minmax(130px, 1fr);
  align-items: center;
  gap: 18px;
  padding-bottom: 20px;
  border-bottom: 2px solid #edf1f7;
}
.ca-date-center { text-align: center; }
.ca-date { font-size: 32px; line-height: 1.35; font-weight: 800; color: #263445; }
.ca-count { margin-top: 6px; font-size: 21px; color: #66788f; }
.ca-date-btn {
  min-height: 64px;
  border: 2px solid #c8daf3;
  border-radius: 16px;
  background: #f4f9ff;
  color: #1f5fae;
  font-size: 22px;
  font-weight: 700;
  cursor: pointer;
}
.ca-date-btn:last-child { justify-self: end; }
.ca-date-btn:first-child { justify-self: start; }
.ca-date-btn:hover { background: #e2efff; }
.ca-date-btn:focus-visible,
.ca-tool:focus-visible,
.ca-small-btn:focus-visible,
.ca-event-main:focus-visible { outline: 3px solid #409eff; outline-offset: 3px; }
.ca-tools {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  padding: 20px 0 8px;
}
.ca-tool {
  min-height: 62px;
  flex: 1 1 190px;
  border: none;
  border-radius: 15px;
  font-size: 23px;
  font-weight: 700;
  cursor: pointer;
  padding: 10px 20px;
}
.ca-tool.listen { background: #e8f7ee; color: #237a43; border: 2px solid #b7e2c8; }
.ca-tool.today { background: #f2f5f9; color: #43566e; border: 2px solid #d8e0ea; }
.ca-tool.travel { background: #f3efff; color: #5f3da8; border: 2px solid #d8ccf5; }
.ca-tool.add { background: #409eff; color: #fff; border: 2px solid #409eff; }
.ca-tool:hover { filter: brightness(.97); }
.ca-list { display: flex; flex-direction: column; gap: 18px; padding-top: 16px; }
.ca-event {
  border: 2px solid #dfe8f3;
  border-left: 10px solid #409eff;
  border-radius: 18px;
  background: #fff;
  overflow: hidden;
}
.ca-event.past { opacity: .62; }
.ca-event-main {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 22px;
  text-align: left;
  border: none;
  background: transparent;
  color: inherit;
  padding: 24px 26px 18px;
  cursor: pointer;
}
.ca-event-time {
  flex: 0 0 auto;
  min-width: 150px;
  font-size: 40px;
  line-height: 1.2;
  font-weight: 800;
  color: #1769c2;
  font-variant-numeric: tabular-nums;
}
.ca-event-body { flex: 1; display: flex; flex-direction: column; gap: 10px; min-width: 0; }
.ca-event-title { font-size: 32px; line-height: 1.4; font-weight: 750; color: #263445; overflow-wrap: anywhere; }
.ca-event-desc { font-size: 23px; line-height: 1.55; color: #5f7188; white-space: pre-wrap; overflow-wrap: anywhere; }
.ca-event-cat {
  align-self: flex-start;
  font-size: 19px;
  color: #5d6d82;
  background: #eef2f7;
  border-radius: 8px;
  padding: 4px 12px;
}
.ca-bell { font-size: 30px; }
.ca-event-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 12px;
  padding: 0 24px 22px;
}
.ca-small-btn {
  min-height: 52px;
  min-width: 110px;
  border: 2px solid #c8d6e7;
  border-radius: 12px;
  background: #f7faff;
  color: #315b89;
  font-size: 21px;
  font-weight: 650;
  padding: 8px 20px;
  cursor: pointer;
}
.ca-small-btn.danger { color: #c0392b; border-color: #efc2bc; background: #fff7f6; }
.ca-empty {
  min-height: 300px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  font-size: 30px;
  font-weight: 700;
  color: #52657c;
  text-align: center;
  padding: 40px 16px;
}
.ca-empty-icon { font-size: 66px; }
.ca-empty-sub { font-size: 21px; font-weight: 400; color: #8795a8; }

body.mode-care .settings-btn { font-size: 19px; min-height: 46px; }
body.mode-care .app-footer { font-size: 13px; }
/* 安心模式对话页：头部固定，主体占满剩余视口，不出现整页滚动。 */
body.mode-care .app-container {
  display: flex;
  flex-direction: column;
  min-height: 100vh;
}
body.mode-care .app-container.care-home-open {
  height: 100vh;
  min-height: 560px;
  overflow: hidden;
}
body.mode-care .app-container.care-home-open .app-footer {
  flex: 0 0 auto;
  margin-top: clamp(10px, 1.6vh, 24px);
  padding-top: clamp(8px, 1.2vh, 16px);
  padding-bottom: 4px;
}
body.mode-care .app-header { flex: 0 0 auto; margin-bottom: 12px; }
body.mode-care .app-container.care-chat-open {
  height: 100vh;
  min-height: 0;
  overflow: hidden;
}
body.mode-care .care-chat-open .chat-main {
  flex: 1 1 0;
  height: 0;
  min-height: 0;
}
body.mode-care .care-chat-open .chat-main + .app-footer { display: none; }

/* 安心模式：行程分析 / 车次 / 航班抽屉整体放大（ teleport 到 body，必须用全局样式） */
body.mode-care .el-drawer { width: min(940px, 96vw) !important; }
body.mode-care .el-drawer__header { margin-bottom: 18px; padding: 22px 26px; }
body.mode-care .drawer-title-row > span { font-size: 28px; font-weight: 800; }
body.mode-care .el-drawer__body { padding: 0 26px 30px; }
body.mode-care .agenda-section { padding: 20px 0; }
body.mode-care .agenda-section h3 { font-size: 25px; }
body.mode-care .date-chip { min-width: 62px; min-height: 54px; line-height: 1.35; font-size: 19px; display: inline-flex; align-items: center; justify-content: center; }
body.mode-care .range-hint,
body.mode-care .muted,
body.mode-care .brief-date,
body.mode-care .w-date { font-size: 19px; }
body.mode-care .brief-summary,
body.mode-care .brief-tip,
body.mode-care .w-hint,
body.mode-care .tight { font-size: 21px; line-height: 1.75; }
body.mode-care .stat .num { font-size: 34px; }
body.mode-care .stat span { font-size: 18px; }
body.mode-care .trip-label { font-size: 21px; min-width: 52px; }
body.mode-care .trip-row { gap: 12px; margin-bottom: 16px; }
body.mode-care .trip-ctrl,
body.mode-care .trip-date { min-height: 52px; }
body.mode-care .trip-ctrl .el-input__inner,
body.mode-care .trip-date .el-input__inner,
body.mode-care .trip-query .el-input__inner { font-size: 20px; height: 46px; }
body.mode-care .el-radio-button__inner { font-size: 20px; padding: 14px 22px; min-height: 52px; }
body.mode-care .trip-btn,
body.mode-care .train-main .el-button { font-size: 19px; min-height: 48px; padding: 10px 20px; }
body.mode-care .day-label { font-size: 23px; font-weight: 800; }
body.mode-care .train-main { gap: 16px; flex-wrap: wrap; }
body.mode-care .train-no { font-size: 28px; font-weight: 800; }
body.mode-care .train-time { font-size: 27px; font-weight: 750; color: #1769c2; }
body.mode-care .train-dur { font-size: 20px; }
body.mode-care .train-seats { gap: 12px; margin-top: 12px; }
body.mode-care .seat-badge { font-size: 20px; padding: 8px 14px; border-radius: 10px; }
body.mode-care .seat-price { font-size: 21px; }
body.mode-care .train-row { padding: 20px; margin-bottom: 14px; border-width: 2px; }

@media (max-width: 900px) {
  .ca-date { font-size: 26px; }
  .ca-event-time { min-width: 115px; font-size: 32px; }
  .ca-event-title { font-size: 27px; }
}
@media (max-height: 640px) and (min-width: 701px) {
  body.mode-care .app-container.care-home-open { height: auto; min-height: 100vh; overflow: visible; }
  body.mode-care .care-home { flex: 0 0 auto; }
  .care-cards { flex: 0 0 auto; }
}

@media (max-width: 700px) {
  .care-cards { grid-template-columns: 1fr; min-height: 0; }
  .care-card { min-height: 210px; }
  body.mode-care .app-container.care-home-open { height: auto; min-height: 100vh; overflow: visible; }
  body.mode-care .care-home { flex: 0 0 auto; }
  .care-agenda-page { padding: 14px; }
  .ca-datebar { grid-template-columns: 1fr 1fr; gap: 10px; }
  .ca-date-center { grid-column: 1 / -1; grid-row: 1; }
  .ca-date-btn { font-size: 19px; min-height: 56px; }
  .ca-event-main { flex-direction: column; align-items: flex-start; gap: 10px; padding: 18px; }
  .ca-event-time { font-size: 34px; min-width: 0; }
  .ca-event-title { font-size: 26px; }
  .ca-event-actions { justify-content: stretch; padding: 0 18px 18px; }
  .ca-small-btn { flex: 1 1 100px; }
}

/* ════════════════════════════════════════════════════════════
   温和增量优化（Element Plus 默认蓝基础上微调，不换色不搞渐变）
   ════════════════════════════════════════════════════════════ */

/* 背景更干净一点（#f5f7fa → #f7f8fa，几乎看不出差别但更高级）*/
body { background: #f7f8fa; }

/* 全局字体更顺滑 */
* { -webkit-font-smoothing: antialiased; }

/* 按钮统一圆角 + 温和 hover（不变形，只变颜色）*/
.el-button {
  border-radius: 6px !important;
  font-weight: 500 !important;
  transition: background-color .15s, border-color .15s, color .15s !important;
}
/* primary 按钮 hover 只变深一点 */
.el-button--primary:hover { filter: brightness(.96); }
/* plain 按钮 hover 浅底色 */
.el-button--primary.is-plain:hover {
  background: var(--el-color-primary-light-9) !important;
}
/* focus 不残留浅蓝背景 */
.el-button:focus { background: inherit !important; }
.el-button--primary:focus { background: var(--el-color-primary) !important; }
.el-button--primary.is-plain:focus { background: #fff !important; }

/* 卡片/面板：统一圆角 + 细边框 + 柔和阴影 */
.el-card {
  border-radius: 10px !important;
  border: 1px solid #ebeef5 !important;
  box-shadow: 0 1px 3px rgba(0,0,0,.04) !important;
}

/* el-dialog：更圆一点 + header 柔和 */
.el-dialog {
  border-radius: 12px !important;
  overflow: hidden;
}
.el-dialog__header {
  padding: 14px 20px 10px !important;
  border-bottom: 1px solid #f0f2f5;
  background: #fafbfc;
}
.el-dialog__title {
  font-weight: 600 !important;
  font-size: 15px !important;
}

/* el-input / el-select：focus 光晕更柔和 */
.el-input__wrapper.is-focus,
.el-select__wrapper.is-focused {
  box-shadow: 0 0 0 1px var(--el-color-primary) inset,
              0 0 0 3px rgba(64,158,255,.08) !important;
}

/* el-tag 统一圆角 */
.el-tag { border-radius: 4px !important; }

/* el-dropdown / el-popconfirm：细边框 */
.el-popper {
  border: 1px solid #ebeef5 !important;
  box-shadow: 0 6px 20px rgba(0,0,0,.08) !important;
  border-radius: 8px !important;
}

/* Header 区域：加一条底部细分割线，视觉更稳 */
.app-header {
  border-bottom: 1px solid #ebeef5;
  padding-bottom: 14px;
  margin-bottom: 16px;
}

/* 主体面板（calendar / events）：圆角 + 边框 + 阴影，跟 el-card 统一 */
.calendar-section,
.events-section {
  border-radius: 10px;
  border: 1px solid #ebeef5;
  box-shadow: 0 1px 3px rgba(0,0,0,.04);
}

/* 悬浮窗对话框（Phase 功能：手语/表情/记忆）*/
.floating-dialog {
  box-shadow: 0 16px 48px rgba(0,0,0,.15) !important;
}

/* el-table：表头更柔和 */
.el-table th.el-table__cell {
  background: #fafbfc !important;
  font-weight: 600 !important;
  color: #606266 !important;
}

/* el-date-picker / el-picker：圆角统一 */
.el-date-editor,
.el-picker-panel {
  border-radius: 8px !important;
}

/* 滚动条更细（Windows）*/
::-webkit-scrollbar { width: 8px; height: 8px; }
::-webkit-scrollbar-thumb {
  background: #dcdfe6;
  border-radius: 4px;
}
::-webkit-scrollbar-thumb:hover { background: #c0c4cc; }
::-webkit-scrollbar-track { background: transparent; }

/* 悬浮窗标题栏（SignPanel 等 Phase 面板）*/
.floating-dialog .el-dialog__header {
  cursor: move;
  user-select: none;
}

/* tooltip：字体更清晰 */
.el-tooltip__popper { font-size: 12px !important; }

/* 空状态文字：更柔和 */
.el-empty__description p { color: #909399 !important; }

/* 按钮内图标：垂直居中 + 右边一点间距 */
.el-button .el-icon {
  vertical-align: middle;
  margin-right: 3px;
  font-size: 16px;
}
.el-button span { vertical-align: middle; }

/* ────────── 无障碍：键盘焦点可见（2026-12-28 新增）──────────
   视障/键盘用户必须能看见「我现在按在哪」。仅在键盘操作时出现轮廓，
   不改变鼠标用户的任何视觉，也不改布局与配色。 */
:focus-visible {
  outline: 3px solid #1a73e8;
  outline-offset: 2px;
}
/* 非原生按钮但声明为可交互的元素（role/tabindex）同样给轮廓 */
[role="button"]:focus-visible,
[role="link"]:focus-visible,
[role="menuitem"]:focus-visible,
[tabindex="0"]:focus-visible,
[tabindex="-1"]:focus-visible {
  outline: 3px solid #1a73e8;
  outline-offset: 2px;
  border-radius: 6px;
}
/* 安心模式（大字/高对比）下焦点更粗、用高亮琥珀色，弱视力用户也看得见 */
body.mode-care :focus-visible,
body.mode-care [role="button"]:focus-visible,
body.mode-care [tabindex="0"]:focus-visible {
  outline: 4px solid #ffab00;
  outline-offset: 3px;
}
</style>
