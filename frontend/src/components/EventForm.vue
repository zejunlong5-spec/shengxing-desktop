<template>
  <el-dialog
    :model-value="store.formVisible"
    :title="dialogTitle"
    width="420px"
    @close="store.closeForm"
    :close-on-click-modal="false"
  >
    <!-- 语音预填来源提示 -->
    <el-alert
      v-if="store.voicePrefill"
      type="info"
      :closable="false"
      show-icon
      style="margin-bottom: 12px"
    >
      已根据语音内容预填，请确认后保存
    </el-alert>

    <el-form
      ref="formRef"
      :model="form"
      :rules="rules"
      label-width="70px"
      @submit.prevent="handleSubmit"
    >
      <el-form-item label="标题" prop="title">
        <el-input
          v-model="form.title"
          placeholder="事件名称"
          maxlength="100"
          show-word-limit
          ref="titleInput"
        />
      </el-form-item>

      <el-form-item label="日期" prop="event_date">
        <el-date-picker
          v-model="form.event_date"
          type="date"
          format="YYYY-MM-DD"
          value-format="YYYY-MM-DD"
          placeholder="选择日期"
          style="width: 100%"
        />
      </el-form-item>

      <el-form-item label="时间" prop="event_time">
        <el-time-picker
          v-model="form.event_time"
          format="HH:mm"
          value-format="HH:mm"
          placeholder="选择时间"
          style="width: 100%"
        />
      </el-form-item>

      <el-form-item label="描述">
        <el-input
          v-model="form.description"
          type="textarea"
          :rows="2"
          maxlength="500"
          placeholder="补充说明（可选）"
        />
      </el-form-item>

      <el-form-item label="分类">
        <el-select v-model="form.category" style="width: 100%">
          <el-option label="默认" value="default" />
          <el-option label="工作" value="work" />
          <el-option label="生活" value="life" />
          <el-option label="学习" value="study" />
        </el-select>
      </el-form-item>

      <el-form-item label="提醒">
        <el-switch v-model="form.reminder" />
      </el-form-item>
    </el-form>

    <template #footer>
      <div style="display: flex; align-items: center">
        <el-button @click="store.closeForm">取消</el-button>
        <el-popconfirm
          v-if="isEdit"
          title="确定要删除这个事件吗？"
          confirm-button-text="删除"
          cancel-button-text="取消"
          @confirm="handleDelete"
        >
          <template #reference>
            <el-button type="danger" :loading="submitting">删除</el-button>
          </template>
        </el-popconfirm>
        <el-button
          type="primary"
          @click="handleSubmit"
          :loading="submitting"
          style="margin-left: auto"
        >
          {{ isEdit ? '保存' : '添加' }}
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, computed, watch, nextTick } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useCalendarStore } from '@/stores/calendar'
import { createEvent, updateEvent } from '@/api'
import { calendarDB } from '@/db'

const store = useCalendarStore()
const formRef = ref(null)
const titleInput = ref(null)
const submitting = ref(false)

const isEdit = computed(() => store.editingEvent !== null)
const dialogTitle = computed(() => {
  if (isEdit.value) return '编辑事件'
  if (store.voicePrefill) return '确认语音添加'
  return '添加事件'
})

// 表单数据
const form = ref(getDefaultForm())

function getDefaultForm() {
  return {
    title: '',
    event_date: store.selectedDate,
    event_time: '09:00',
    description: '',
    category: 'default',
    reminder: true,
  }
}

// 弹窗打开时：按优先级填充表单
// 1. editingEvent → 编辑模式
// 2. voicePrefill → 语音预填
// 3. 默认值
watch(
  () => store.formVisible,
  async (visible) => {
    if (visible) {
      if (store.editingEvent) {
        form.value = { ...store.editingEvent }
      } else if (store.voicePrefill) {
        form.value = { ...store.voicePrefill }
      } else {
        form.value = getDefaultForm()
      }
      await nextTick()
      titleInput.value?.focus() // 打开弹窗自动聚焦标题
    }
  },
)

// 校验规则
const rules = {
  title: [
    { required: true, message: '请输入事件名称', trigger: 'blur' },
    { max: 100, message: '最多 100 个字', trigger: 'change' },
  ],
  event_date: [
    { required: true, message: '请选择日期', trigger: 'change' },
  ],
  event_time: [
    { required: true, message: '请选择时间', trigger: 'change' },
  ],
}

/**
 * 包一层冲突处理：先正常提交，命中 409 则弹确认，确认后带 force 重试。
 * fn 形如 (force) => createEvent(payload, force)
 * 返回 { data } 或 null（用户取消/失败）
 */
async function submitWithConflict(fn) {
  try {
    const res = await fn(false)
    return res   // { status, message, data }
  } catch (e) {
    if (e?.response?.status === 409) {
      try {
        await ElMessageBox.confirm(
          `${e.response.data.detail.message}。仍要保存吗？`,
          '时段冲突',
          { confirmButtonText: '仍然保存', cancelButtonText: '取消', type: 'warning' }
        )
        const res = await fn(true)          // 用户确认 → 强制写入
        return res
      } catch {
        return null            // 用户取消
      }
    }
    return null                // 非冲突错误（拦截器已 toast）
  }
}

async function handleSubmit() {
  // 先做前端校验
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    const res = isEdit.value
      ? await submitWithConflict((force) => updateEvent(store.editingEvent.id, form.value, force))
      : await submitWithConflict((force) => createEvent(form.value, force))
    if (!res) return

    // 写入本地 IndexedDB，确保 fetchDayEvents 能立即读到
    const ev = res.data
    if (ev) {
      await calendarDB.putEvent(ev)
    }

    ElMessage.success(isEdit.value ? '已更新' : '已添加')
    store.closeForm()
    store.fetchDayEvents(form.value.event_date)
    store.fetchMonthEvents()
  } finally {
    submitting.value = false
  }
}

async function handleDelete() {
  submitting.value = true
  try {
    await store.deleteEvent(store.editingEvent.id)
    ElMessage.success('已删除')
    store.closeForm()
  } catch {
    // 错误在拦截器中已处理
  } finally {
    submitting.value = false
  }
}
</script>
