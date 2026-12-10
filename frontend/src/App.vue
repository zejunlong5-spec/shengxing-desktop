<template>
  <div class="app-container">
    <header class="app-header">
      <div class="title-wrap">
        <h1 class="app-title"><img :src="logoImg" alt="" style="width:36px;height:36px;vertical-align:middle;margin-right:10px;border-radius:8px;box-shadow:0 2px 6px rgba(0,0,0,.25)" />{{ projectInfo.shortName }}</h1>
        <div class="app-subtitle">{{ projectInfo.competition }} · {{ projectInfo.category }}</div>
      </div>
      <div class="header-actions">
        <!-- 作品介绍 / 答辩页 切换（日历 ↔ 作品介绍；原「返回日历」改为「返回首页」） -->
        <el-button
          v-if="view !== 'chat'"
          :type="view === 'intro' ? 'primary' : 'default'"
          :plain="view === 'intro'"
          @click="toggleView"
          style="margin-right: 8px"
        >
          {{ view === 'intro' ? '返回首页' : '作品介绍' }}
        </el-button>
        <template v-if="view === 'calendar'">
          <!-- [Day4] 行程安排按钮：忙碌或分析中禁用 -->
          <el-button
            type="primary" plain
            :disabled="store.isBusy || store.agendaLoading"
            :loading="store.agendaLoading"
            @click="store.openAgenda"
            style="margin-right: 8px"
          >
            行程安排
          </el-button>
          <el-button
            type="success" plain
            @click="openAgent"
            style="margin-right: 8px"
          >
            智能助手
          </el-button>
          <VoiceButton />
          <span class="wake-status" :title="'唤醒词：' + WAKE_WORD">{{ wakeLabel }}</span>
        </template>
        <!-- 智能助手整页：返回首页 -->
        <el-button
          v-if="view === 'chat'"
          type="primary"
          @click="goHome"
        >
          ← 返回首页
        </el-button>
        <el-button class="settings-btn" @click="settingsOpen = true" title="显示与无障碍设置">
          ⚙️ 设置
        </el-button>
      </div>
    </header>

    <!-- 安心模式：极简主页，只留两个大入口 + 今日日程 -->
    <main v-if="view === 'calendar' && settings.minimalHome" class="care-home">
      <div class="care-cards">
        <div class="care-card talk" tabindex="0" role="button"
             @click="openAgent" @keyup.enter="openAgent">
          <div class="care-card-icon">💬</div>
          <div class="care-card-title">和小伴说话</div>
          <div class="care-card-sub">喊一声「小伴」，或点这里告诉我你想办什么</div>
        </div>
        <div class="care-card agenda" tabindex="0" role="button"
             @click="announceToday" @keyup.enter="announceToday">
          <div class="care-card-icon">📅</div>
          <div class="care-card-title">我的日程</div>
          <div class="care-card-sub">今天有 {{ todayCount }} 条安排，点这里念给你听</div>
        </div>
      </div>
      <section class="events-section care-events">
        <EventList />
      </section>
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

    <footer class="app-footer">
      <span>{{ projectInfo.competition }} · {{ projectInfo.stage }} · {{ projectInfo.category }}</span>
      <span>{{ projectInfo.name }}</span>
      <span>团队成员：{{ projectInfo.team }} ｜ 指导教师：{{ projectInfo.advisors }}</span>
    </footer>
  </div>
</template>

<script setup>
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import dayjs from 'dayjs'
import { useCalendarStore } from '@/stores/calendar'
import { useConversationsStore } from '@/stores/conversations'
import { useSettingsStore } from '@/stores/settings'
import { onEventsChanged } from '@/utils/eventChanges'
import { useReminder } from '@/composables/useReminder'
import { useSpeech } from '@/composables/useSpeech'
import { useCue } from '@/composables/useCue'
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
import projectInfo from '@/config/project'
import logoImg from '@/assets/shengxing-logo.png'

const store = useCalendarStore()
const convStore = useConversationsStore()   // 智能助手会话（桌宠/助手共用，跨窗口同步）
const settings = useSettingsStore()        // 显示与无障碍（标准 / 安心模式 + 独立开关）
const settingsOpen = ref(false)
const { speak } = useSpeech()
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

// 日程区麦克风解析拆不出时，把原文转交给智能助手对话理解
watch(() => store.agentPendingMessage, (val) => {
  if (val != null && val !== '') {
    agentAutoRecord.value = false
    agentDraft.value = val
    agentOpen.value = true
    store.clearAgentPendingMessage()
  }
})

// 视图切换不再控制唤醒（唤醒已移到桌宠，常驻桌面）

// 对话页：打开→切到 chat 视图并暂停桌宠唤醒（让麦给对话录音）；关闭→回首页并恢复唤醒
watch(agentOpen, (open) => {
  if (open) {
    view.value = 'chat'
    window.electron?.petWakePause?.()
  } else {
    if (view.value === 'chat') view.value = 'calendar'
    if (store.voiceState !== 'idle') store.setVoiceState('idle')
    window.electron?.petWakeResume?.()
  }
})

// 麦克风互斥：日程/对话录音时暂停桌宠唤醒，结束后恢复
watch(() => store.voiceState, (st) => {
  if (st === 'idle') window.electron?.petWakeResume?.()
  else window.electron?.petWakePause?.()
})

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
  agentOpen.value = false          // 若是从对话页返回，关闭对话（watch 会把 view 切回 calendar）
  if (view.value !== 'calendar') view.value = 'calendar'
}

// ─── 安心模式：极简主页「我的日程」今日条数 ────────────────────
const todayCount = computed(() => (store.dayEvents || []).length)
function announceToday() {
  const evs = store.dayEvents || []
  if (settings.auditoryFeedback) cue.tick()
  if (!evs.length) { speak('今天没有安排，你可以跟我说想办什么。'); return }
  const parts = evs.slice(0, 5).map(e => `${e.event_time}，${e.title}`)
  speak(`今天有${evs.length}条安排：${parts.join('；')}${evs.length > 5 ? '，还有更多' : ''}`)
}

// ─── ③「我在哪」上下文语音（安心模式默认开，标准模式可单独开） ──
// 每个分支说清"在哪 + 能干什么"，避免与前缀重复造成废话
function announceContext() {
  if (!settings.contextVoice) return
  let txt = ''
  if (view.value === 'calendar') {
    txt = `当前是首页，今天${dayjs().format('M月D号')}，有${todayCount.value}条日程`
  } else if (view.value === 'chat') {
    txt = '当前是智能助手对话页，跟我说你想办什么'
  } else if (view.value === 'intro') {
    txt = '当前是作品介绍页，展示作品信息、实时统计和常用快捷键说明'
  } else {
    txt = `当前是${VIEW_LABEL[view.value] || '首页'}`
  }
  speak(txt)
}
// 切页：提示音 + 上下文语音
watch(view, () => {
  if (settings.auditoryFeedback) cue.tick()
  announceContext()
})
// 模式切换：全局加 / 去 mode-care 类（控制大字等全局样式）
watch(() => settings.isCare, (v) => {
  document.body.classList.toggle('mode-care', !!v)
})

// F1：随时问「我在哪」（焦点在输入框时不拦截，避免影响打字）
function onGlobalKeydown(e) {
  if (e.key !== 'F1') return
  const tag = (e.target && e.target.tagName) || ''
  if (tag === 'INPUT' || tag === 'TEXTAREA') return
  e.preventDefault()
  if (settings.contextVoice) announceContext()
  else if (settings.auditoryFeedback) cue.tick()
}

onMounted(async () => {
  // 应用初始模式对应的全局样式
  document.body.classList.toggle('mode-care', !!settings.isCare)
  document.addEventListener('keydown', onGlobalKeydown)

  // 先从后端同步数据库到本地 IndexedDB
  const result = await store.syncDatabase()
  syncStatus.value = result.success ? 'ready' : 'error'

  // 如果后端无数据或同步失败，仍尝试加载本地已有数据
  if (!result.success && result.count === 0) {
    store.fetchDayEvents(store.selectedDate)
    store.fetchMonthEvents()
  }

  // [Day3] 首次进入申请系统通知权限（被拒也没关系，降级为应用内通知）
  if ('Notification' in window && Notification.permission === 'default') {
    Notification.requestPermission().catch(() => {})
  }

  // 设置监听必须在 await 后端初始化之前注册，并主动推送给后启动的桌宠。
  window.electron?.onSettingsChanged?.((payload) => settings.syncFromRemote(payload))
  window.electron?.onSettingsRequest?.(() => settings._broadcast())
  settings._broadcast()

  // 智能助手会话：拉取当前活跃会话 + 列表 + 消息，并注册跨窗口实时同步
  // （桌宠说的话实时进消息流；在助手页发的内容桌宠也接着同一会话聊）
  try {
    await convStore.init()
    const e = window.electron
    e?.onChatMessageAppended?.((p) => convStore.onRemoteMessage(p))
    e?.onChatActiveSessionChanged?.((id) => convStore.onRemoteActiveChanged(id))
    e?.onChatSessionsChanged?.(() => convStore.onRemoteSessionsChanged())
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
.header-actions {
  display: flex;
  align-items: center;
}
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
  font-size: 22px;
  margin: 0;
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

/* 智能助手整页：定高撑满首屏与页脚之间，内部消息列表自行滚动 */
.chat-main {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 200px);
  min-height: 480px;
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

/* 设置入口按钮 */
.settings-btn { margin-left: 8px; }

/* ── 安心模式：全局放大字号 ─────────────────────────────── */
body.mode-care { font-size: 18px; }
body.mode-care .app-title { font-size: 26px; }
body.mode-care .app-subtitle { font-size: 13px; }

/* ── 安心模式：极简主页（两大入口） ─────────────────────── */
.care-home {
  display: flex;
  flex-direction: column;
  gap: 24px;
}
.care-cards {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 24px;
}
.care-card {
  background: #fff;
  border-radius: 18px;
  padding: 40px 28px;
  text-align: center;
  cursor: pointer;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.06);
  border: 3px solid transparent;
  transition: transform 0.12s, box-shadow 0.12s, border-color 0.12s;
  min-height: 200px;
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
.care-card-icon { font-size: 56px; line-height: 1; margin-bottom: 14px; }
.care-card-title { font-size: 26px; font-weight: 700; color: #303133; margin-bottom: 8px; }
.care-card-sub { font-size: 16px; color: #6b7a90; line-height: 1.6; }
.care-events {
  background: #fff;
  border-radius: 14px;
  padding: 18px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.05);
}
@media (max-width: 700px) {
  .care-cards { grid-template-columns: 1fr; }
}
</style>
