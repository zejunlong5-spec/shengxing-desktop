<template>
  <div class="voice-wrapper">
    <!-- 状态提示文字 -->
    <transition name="fade">
      <span v-if="hintText" class="voice-hint">{{ hintText }}</span>
    </transition>

    <!-- 按钮主体 -->
    <button
      type="button"
      class="voice-btn"
      :class="[`state-${store.voiceState}`]"
      :disabled="store.voiceState === 'processing' || store.voiceState === 'speaking'"
      :aria-label="store.voiceState === 'recording' ? '停止录音' : '语音输入：点一下开始说话'"
      :title="store.voiceState === 'recording' ? '停止录音' : '点一下说话'"
      @click.prevent="onClick"
    >
      <!-- idle 状态：麦克风图标 -->
      <svg
        v-if="store.voiceState === 'idle'"
        viewBox="0 0 24 24"
        class="btn-icon"
      >
        <path
          d="M12 14a3 3 0 003-3V5a3 3 0 00-6 0v6a3 3 0 003 3z"
          fill="currentColor"
        />
        <path
          d="M19 11a7 7 0 01-14 0"
          stroke="currentColor"
          stroke-width="2"
          fill="none"
          stroke-linecap="round"
        />
        <line
          x1="12" y1="19" x2="12" y2="22"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
        />
      </svg>

      <!-- recording 状态：脉动圆点 -->
      <span v-if="store.voiceState === 'recording'" class="pulse-dot" />

      <!-- processing 状态：旋转加载 -->
      <el-icon v-if="store.voiceState === 'processing'" class="is-loading" :size="22">
        <Loading />
      </el-icon>

      <!-- speaking 状态：声波 -->
      <span v-if="store.voiceState === 'speaking'" class="sound-wave">
        <span /><span /><span />
      </span>
    </button>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { Loading } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { useCalendarStore } from '@/stores/calendar'
import { useRecorder } from '@/composables/useRecorder'
import { useVoicePipeline } from '@/composables/useVoicePipeline'
import { parseModeCommand } from '@/utils/modeVoiceCommand'

const store = useCalendarStore()
// onResult：VAD 静音自动停止时，识别结果通过回调送达（手动停止仍走 stopRecording 的 Promise）
const { startRecording, stopRecording } = useRecorder({ onResult: (r) => handleRecognition(r) })
const { handleStructuredResult } = useVoicePipeline()

const hintText = computed(() => {
  const map = {
    idle: '',
    recording: '点击结束录音',
    processing: '识别中…',
    speaking: '播报中…',
  }
  return map[store.voiceState]
})

// ---- 交互逻辑：点一次开始，再点一次结束；VAD 静音自动停止 ----

// 手动停止（Promise）和 VAD 自动停止（onResult 回调）统一走这里，避免状态不一致
function handleRecognition(data) {
  if (!data) {
    store.setVoiceState('idle')
    return
  }
  dispatchByAction(data)
}

async function onClick() {
  if (store.voiceState === 'idle') {
    startRecording()
  } else if (store.voiceState === 'recording') {
    const recognition = await stopRecording()
    handleRecognition(recognition)
  }
}

/**
 * 根据置信度分流：
 *   confidence >= HIGH (0.65) → 直接执行结构化结果
 *   confidence >= MED  (0.40) 且解析有效 → 弹确认框
 *   拆不出（置信度低 / 意图不明 / 建日程没拆出日期）→ 转 AI 对话理解
 */
function dispatchByAction(data) {
  const { text, confidence, action, params } = data
  // 模式切换不依赖日程结构化解析，优先转交 App.vue 本地执行，避免弹识别确认。
  if (parseModeCommand(text)) {
    store.setVoiceState('idle')
    store.openAgentWithMessage(text)
    return
  }
  const HIGH = 0.65
  const MED = 0.40

  // 判定"拆不出"：置信度低、意图不明、或建日程但没拆出日期/标题等于整句
  const cantParse =
    !text ||
    confidence < MED ||
    !action ||
    (action === 'prefill_create' && (!params || !params.date)) ||
    (action === 'prefill_create' && params && params.title && params.title === text)

  if (cantParse) {
    if (text) {
      // 转 AI 对话：让智能助手理解整句意图（盲人无需手动输入）
      ElMessage.info('我来帮你问问智能助手')
      store.setVoiceState('idle')
      store.openAgentWithMessage(text)
    } else {
      ElMessage.warning('没有听清，请重新录制')
      store.setVoiceState('idle')
    }
    return
  }

  if (confidence < HIGH) {
    // 中置信度：交 RecognitionConfirm 确认
    store.openRecognitionConfirm({
      text,
      confidence,
      warning: data.speech || '识别置信度偏低，请确认文本',
      structured: data,
    })
    return
  }

  // 高置信度：直接执行
  try {
    handleStructuredResult(data)
  } finally {
    store.setVoiceState('idle')
  }
}
</script>

<style scoped>
.voice-wrapper {
  display: flex;
  align-items: center;
  gap: 10px;
}

.voice-hint {
  font-size: 13px;
  color: #909399;
  white-space: nowrap;
}

.voice-btn {
  width: 44px;
  height: 44px;
  border-radius: 50%;
  border: 2px solid var(--el-color-primary);
  background: #fff;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.2s;
  color: var(--el-color-primary);
}
.voice-btn:hover {
  background: var(--el-color-primary-light-9);
}

.btn-icon {
  width: 22px;
  height: 22px;
}

/* ---- recording 状态：红色 + 脉动 ---- */
.state-recording {
  border-color: #f56c6c;
  background: #f56c6c;
  animation: btn-pulse 1s ease-in-out infinite;
}
.pulse-dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #fff;
  animation: dot-blink 0.6s ease-in-out infinite alternate;
}
@keyframes btn-pulse {
  0%, 100% { box-shadow: 0 0 0 0 rgba(245, 108, 108, 0.4); }
  50%      { box-shadow: 0 0 0 12px rgba(245, 108, 108, 0); }
}
@keyframes dot-blink {
  from { opacity: 1; }
  to   { opacity: 0.3; }
}

/* ---- processing 状态 ---- */
.state-processing {
  border-color: #909399;
  cursor: wait;
}

/* ---- speaking 状态：声波动画 ---- */
.state-speaking {
  border-color: var(--el-color-success);
}
.sound-wave {
  display: flex;
  gap: 3px;
  align-items: center;
  height: 20px;
}
.sound-wave span {
  width: 3px;
  border-radius: 2px;
  background: var(--el-color-success);
  animation: wave 0.8s ease-in-out infinite;
}
.sound-wave span:nth-child(1) { height: 8px; animation-delay: 0s; }
.sound-wave span:nth-child(2) { height: 16px; animation-delay: 0.15s; }
.sound-wave span:nth-child(3) { height: 8px; animation-delay: 0.3s; }
@keyframes wave {
  0%, 100% { transform: scaleY(1); }
  50%      { transform: scaleY(0.4); }
}

/* ---- 提示文字过渡 ---- */
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.2s;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}
</style>
