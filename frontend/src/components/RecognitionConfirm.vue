<template>
  <el-dialog
    :model-value="store.confirmVisible"
    title="确认识别内容"
    width="420px"
    @close="onCancel"
    :close-on-click-modal="false"
  >
    <el-alert
      v-if="warning"
      :title="warning"
      type="warning"
      :closable="false"
      show-icon
      style="margin-bottom: 12px"
    />

    <p class="confirm-hint">请确认或修改下方文本，再继续：</p>

    <el-input
      v-model="editedText"
      type="textarea"
      :rows="3"
      maxlength="500"
      show-word-limit
      ref="textInput"
    />

    <div class="confirm-meta" v-if="confidence !== null">
      识别置信度：{{ (confidence * 100).toFixed(0) }}%
    </div>

    <template #footer>
      <el-button @click="onCancel">取消</el-button>
      <el-button type="primary" @click="onConfirm" :disabled="!editedText.trim()">
        确认并继续
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, computed, watch, nextTick } from 'vue'
import { useCalendarStore } from '@/stores/calendar'
import { useVoicePipeline } from '@/composables/useVoicePipeline'

const store = useCalendarStore()
const { handleVoiceText } = useVoicePipeline()

const textInput = ref(null)
const editedText = ref('')

const warning = computed(() => store.pendingRecognition?.warning)
const confidence = computed(() => store.pendingRecognition?.confidence ?? null)

// 弹窗打开时填入待确认文本，并自动聚焦
watch(
  () => store.confirmVisible,
  async (visible) => {
    if (visible) {
      editedText.value = store.pendingRecognition?.text || ''
      await nextTick()
      textInput.value?.focus()
    }
  },
)

function onCancel() {
  store.closeRecognitionConfirm()
  store.setVoiceState('idle')
}

async function onConfirm() {
  const text = editedText.value.trim()
  if (!text) return
  store.closeRecognitionConfirm()
  // 用户确认后的文本进入正常流水线
  try {
    await handleVoiceText(text)
  } finally {
    store.setVoiceState('idle')
  }
}
</script>

<style scoped>
.confirm-hint {
  margin: 0 0 8px;
  font-size: 14px;
  color: #606266;
}
.confirm-meta {
  margin-top: 8px;
  font-size: 12px;
  color: #909399;
  text-align: right;
}
</style>
