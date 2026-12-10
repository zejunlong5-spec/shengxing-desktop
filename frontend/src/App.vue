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
      </div>
    </header>

    <main v-if="view === 'calendar'" class="app-main">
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

    <footer class="app-footer">
      <span>{{ projectInfo.competition }} · {{ projectInfo.stage }} · {{ projectInfo.category }}</span>
      <span>{{ projectInfo.name }}</span>
      <span>团队成员：{{ projectInfo.team }} ｜ 指导教师：{{ projectInfo.advisors }}</span>
    </footer>
  </div>
</template>

<script setup>
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { useCalendarStore } from '@/stores/calendar'
import { useConversationsStore } from '@/stores/conversations'
import { useReminder } from '@/composables/useReminder'
import CalendarGrid from '@/components/CalendarGrid.vue'
import EventList from '@/components/EventList.vue'
import EventForm from '@/components/EventForm.vue'
import RecognitionConfirm from '@/components/RecognitionConfirm.vue'
import BatchConfirmDialog from '@/components/BatchConfirmDialog.vue'
import VoiceButton from '@/components/VoiceButton.vue'
import AgendaPanel from '@/components/AgendaPanel.vue'        // Day4
import ProjectIntro from '@/components/ProjectIntro.vue'      // 参赛作品介绍页
import AgentChat from '@/components/AgentChat.vue'           // 智能助手（LLM agent）
import projectInfo from '@/config/project'
import logoImg from '@/assets/shengxing-logo.png'

const store = useCalendarStore()
const convStore = useConversationsStore()   // 智能助手会话（桌宠/助手共用，跨窗口同步）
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

onMounted(async () => {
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

onBeforeUnmount(() => {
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
</style>
