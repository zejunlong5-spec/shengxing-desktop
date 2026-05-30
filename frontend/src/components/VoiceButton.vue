<template>
  <div class="voice-wrapper">
    <!-- 状态提示文字 -->
    <transition name="fade">
      <span v-if="hintText" class="voice-hint">{{ hintText }}</span>
    </transition>

    <!-- 按钮主体 -->
    <button
      class="voice-btn"
      :class="[`state-${store.voiceState}`]"
      :disabled="store.voiceState === 'processing' || store.voiceState === 'speaking'"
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

const store = useCalendarStore()
const { startRecording, stopRecording } = useRecorder()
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

// ---- 交互逻辑：点一次开始，再点一次结束 ----

async function onClick() {
  if (store.voiceState === 'idle') {
    startRecording()
  } else if (store.voiceState === 'recording') {
    const recognition = await stopRecording()
    if (!recognition) return // 录音过短被过滤，stopRecording 内部已切回 idle
    await dispatchByAction(recognition)
  }
}

/**
 * 根据置信度分流（Day3 统一管道）：
 *   confidence >= HIGH (0.65) → 直接执行结构化结果
 *   confidence >= MED  (0.40) → 弹文本框让用户确认后再执行
 *   confidence <  MED          → 提示用户手动输入
 */
async function dispatchByAction(data) {
  const { text, confidence } = data
  const HIGH = 0.65
  const MED = 0.40

  if (!text || confidence < MED) {
    ElMessage.warning('没有听清，请手动输入或重新录制')
    store.setVoiceState('idle')
    return
  }

  if (confidence < HIGH) {
    // 中置信度：交 RecognitionConfirm 确认
    store.openRecognitionConfirm({
      text,
      confidence,
      warning: data.speech || '识别置信度偏低，请确认文本',
      // 保存完整结构化结果，确认后直接使用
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
