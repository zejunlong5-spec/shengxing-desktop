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
 * 本地优先保存：先写 IndexedDB（离线也能增/改，本地 UUID 日程也能编辑），
 * 后端同步由 store 尽力推送、失败入队上线回放。
 * 旧实现直连后端 API：后端一离线表单就存不了；本地新建的 UUID 日程编辑时
 * 把 UUID 当后端整数 id 发过去必然 422；后端返回的整数 id 还被裸写进
 * IndexedDB，与已有的字符串 id 记录重复成两条。
 * 冲突判定与后端一致：同日另一事件与目标时间相差 <30 分钟。
 */
async function findLocalConflicts(fields) {
  const sameDay = await calendarDB.getEventsByDate(fields.event_date).catch(() => [])
  const toMin = (t) => {
    const [h, m] = String(t || '').slice(0, 5).split(':').map(Number)
    return Number.isFinite(h) && Number.isFinite(m) ? h * 60 + m : null
  }
  const target = toMin(fields.event_time)
  if (target == null) return []
  return sameDay.filter((ev) => {
    if (isEdit.value && String(ev.id) === String(store.editingEvent.id)) return false
    const other = toMin(ev.event_time)
    return other != null && Math.abs(target - other) < 30
  })
}

async function handleSubmit() {
  // 先做前端校验
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return

  const fields = {
    title: form.value.title,
    event_date: form.value.event_date,
    event_time: String(form.value.event_time || '').slice(0, 5),
    description: form.value.description || '',
    category: form.value.category || 'default',
    reminder: !!form.value.reminder,
  }

  submitting.value = true
  try {
    let force = false
    const conflicts = await findLocalConflicts(fields)
    if (conflicts.length) {
      const desc = '该时段已有安排：' + conflicts.map(c => `${String(c.event_time).slice(0, 5)} ${c.title}`).join('，')
      try {
        await ElMessageBox.confirm(
          `${desc}。仍要保存吗？`,
          '时段冲突',
          { confirmButtonText: '仍然保存', cancelButtonText: '取消', type: 'warning' }
        )
        force = true
      } catch {
        return // 用户取消，不保存
      }
    }
    if (isEdit.value) {
      const res = await store.updateEvent(store.editingEvent.id, fields, { force })
      if (!res?.data) {
        ElMessage.error('这条日程已不存在，可能已被删除')
        store.closeForm()
        return
      }
    } else {
      await store.createEvent(fields, { force })
    }
    ElMessage.success(isEdit.value ? '已更新' : '已添加')
    store.closeForm()
    store.fetchDayEvents(fields.event_date)
    store.fetchMonthEvents()
  } catch {
    ElMessage.error('保存失败：本机存储暂时不可用，请稍后重试')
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
    ElMessage.error('删除失败，请稍后重试')
  } finally {
    submitting.value = false
  }
}
</script>
