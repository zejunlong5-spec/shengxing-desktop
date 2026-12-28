<template>
  <el-dialog
    :model-value="store.batchVisible"
    :title="dialogTitle"
    width="440px"
    :close-on-click-modal="false"
    :close-on-press-escape="false"
    @close="handleCancel"
  >
    <!-- 进度条 -->
    <div class="batch-progress">
      <el-progress
        :percentage="progressPercent"
        :stroke-width="6"
        :show-text="true"
      >
        <span class="progress-text">
          正在处理第 {{ currentIndex + 1 }}/{{ totalCount }} 个
        </span>
      </el-progress>
    </div>

    <!-- 当前事件卡片 -->
    <div class="batch-event-card" v-if="currentEvent">
      <div class="event-row">
        <span class="event-label">日期</span>
        <span class="event-value">{{ currentEvent.event_date }}</span>
      </div>
      <div class="event-row">
        <span class="event-label">时间</span>
        <span class="event-value">{{ currentEvent.event_time }}</span>
      </div>
      <div class="event-row">
        <span class="event-label">标题</span>
        <span class="event-value event-title">{{ currentEvent.title }}</span>
      </div>
      <!-- update 模式：显示修改预览 -->
      <template v-if="isUpdate && (currentEvent.new_date || currentEvent.new_time)">
        <div class="update-arrow">↓ 修改为 ↓</div>
        <div class="event-row" v-if="currentEvent.new_date">
          <span class="event-label">新日期</span>
          <span class="event-value event-new">{{ currentEvent.new_date }}</span>
        </div>
        <div class="event-row" v-if="currentEvent.new_time">
          <span class="event-label">新时间</span>
          <span class="event-value event-new">{{ currentEvent.new_time }}</span>
        </div>
      </template>
    </div>

    <!-- 完成汇总 -->
    <div class="batch-summary" v-if="isComplete">
      <el-alert
        :type="summaryType"
        :title="summaryText"
        :closable="false"
        show-icon
      />
    </div>

    <template #footer>
      <div class="batch-footer" v-if="!isComplete">
        <div class="footer-row">
          <el-button @click="handleCancel" :disabled="processing">
            取消全部
          </el-button>
          <el-button
            v-if="totalCount - currentIndex > 1"
            @click="handleDeleteAllRemaining"
            :loading="processing"
            type="danger"
            plain
          >
            全部删除（剩余 {{ totalCount - currentIndex }} 个）
          </el-button>
        </div>
        <div class="footer-row">
          <el-button @click="handleSkip" :disabled="processing">
            跳过
          </el-button>
          <el-button
            type="primary"
            :loading="processing"
            @click="handleConfirm"
          >
            {{ isUpdate ? '确认修改' : '确认删除' }}
          </el-button>
        </div>
      </div>
      <div class="batch-footer" v-else>
        <el-button type="primary" @click="handleFinish">
          完成
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, computed } from 'vue'
import { ElMessage } from 'element-plus'
import { useCalendarStore } from '@/stores/calendar'
import { calendarDB } from '@/db'

const store = useCalendarStore()
const processing = ref(false)

// ── 计算属性 ──────────────────────────────────────────────────────
const currentIndex = computed(() => store.batchIndex)
const totalCount = computed(() => store.batchCandidates.length)
const isUpdate = computed(() => store.batchAction === 'update')
const isComplete = computed(() =>
  store.batchVisible && currentIndex.value >= totalCount.value && totalCount.value > 0
)

const currentEvent = computed(() => {
  if (isComplete.value) return null
  return store.batchCandidates[currentIndex.value] || null
})

const dialogTitle = computed(() => {
  if (isComplete.value) return '处理完成'
  const action = isUpdate.value ? '确认修改' : '确认删除'
  return `${action}（${currentIndex.value + 1}/${totalCount.value}）`
})

const progressPercent = computed(() => {
  if (totalCount.value === 0) return 100
  return Math.round((currentIndex.value / totalCount.value) * 100)
})

const summaryType = computed(() => {
  const deleted = store.batchResults.filter(r => r.action === 'deleted').length
  return deleted > 0 ? 'success' : 'info'
})

const summaryText = computed(() => {
  const deleted = store.batchResults.filter(r => r.action === 'deleted').length
  const skipped = store.batchResults.filter(r => r.action === 'skipped').length
  if (isUpdate.value) {
    return `已修改 ${deleted} 个事件，跳过 ${skipped} 个`
  }
  if (deleted === 0) return '未删除任何事件'
  return `已删除 ${deleted} 个事件，跳过 ${skipped} 个`
})

// 批量修改走本地优先：候选 id 可能是后端整数 id，本地记录可能是 UUID+backend_id，
// 先定位本地记录再走 store.updateEvent（本地立即生效、后端尽力同步）。
// 旧实现直连后端 API：改完本地 IndexedDB 仍是旧值，日历显示不更新，离线则直接失败。
async function resolveLocal(ev) {
  const all = await calendarDB.getAllEvents()
  return all.find(e => String(e.id) === String(ev.id))
    || all.find(e => e.backend_id != null && String(e.backend_id) === String(ev.id))
    || null
}

async function applyBatchDelete(ev) {
  const local = await resolveLocal(ev)
  await store.deleteEvent(local ? local.id : ev.id)
}

async function applyBatchUpdate(ev) {
  const payload = {
    event_date: ev.new_date || ev.event_date,
    event_time: ev.new_time || ev.event_time,
    title: ev.title,
  }
  const local = await resolveLocal(ev)
  if (!local) throw new Error('local event not found')
  const res = await store.updateEvent(local.id, payload, { force: true })
  if (!res?.data) throw new Error('local event not found')
}

// ── 操作方法 ──────────────────────────────────────────────────────

/** 确认当前事件 */
async function handleConfirm() {
  const ev = currentEvent.value
  if (!ev) return

  processing.value = true
  try {
    if (isUpdate.value) {
      await applyBatchUpdate(ev)
    } else {
      // 删除
      await applyBatchDelete(ev)
    }
    store.advanceBatch('deleted')
  } catch (err) {
    const title = ev.title || '事件'
    ElMessage.error(`${isUpdate.value ? '修改' : '删除'}"${title}"失败，已自动跳过`)
    // 失败也前进，不阻塞批量流程
    store.advanceBatch('skipped')
  } finally {
    processing.value = false
  }
}

/** 跳过当前事件 */
function handleSkip() {
  store.advanceBatch('skipped')
}

/** 批量处理剩余全部（逐个删除） */
async function handleDeleteAllRemaining() {
  processing.value = true
  const remaining = store.batchCandidates.slice(currentIndex.value)

  for (const ev of remaining) {
    try {
      if (isUpdate.value) {
        await applyBatchUpdate(ev)
      } else {
        await applyBatchDelete(ev)
      }
      store.advanceBatch('deleted')
    } catch (err) {
      ElMessage.error(`${isUpdate.value ? '修改' : '删除'}"${ev.title}"失败，已自动跳过`)
      store.advanceBatch('skipped')
    }
  }

  processing.value = false
}

/** 取消：关闭弹窗，保留未处理的 */
function handleCancel() {
  if (processing.value) return // 处理中不允许取消
  const unprocessed = totalCount.value - currentIndex.value
  if (unprocessed > 0 && store.batchResults.length > 0) {
    // 已经有部分处理过的，提示一下
    const done = store.batchResults.length
    ElMessage.info(`已处理 ${done} 个，剩余 ${unprocessed} 个未处理`)
  }
  store.cancelBatch()
}

/** 完成：关闭弹窗，刷新视图 */
function handleFinish() {
  store.finishBatch()
}
</script>

<style scoped>
.batch-progress {
  margin-bottom: 18px;
}

.progress-text {
  font-size: 13px;
  color: #606266;
}

.batch-event-card {
  background: #f5f7fa;
  border-radius: 8px;
  padding: 16px 20px;
  margin-bottom: 16px;
}

.event-row {
  display: flex;
  align-items: center;
  margin-bottom: 8px;
}

.event-row:last-child {
  margin-bottom: 0;
}

.event-label {
  width: 56px;
  color: #909399;
  font-size: 13px;
  flex-shrink: 0;
}

.event-value {
  color: #303133;
  font-size: 14px;
}

.event-title {
  font-weight: 600;
  font-size: 15px;
}

.event-new {
  color: #409eff;
  font-weight: 500;
}

.update-arrow {
  text-align: center;
  color: #409eff;
  font-size: 13px;
  margin: 8px 0;
  padding: 4px 0;
  border-top: 1px dashed #dcdfe6;
  border-bottom: 1px dashed #dcdfe6;
}

.batch-summary {
  margin-bottom: 8px;
}

.batch-footer {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 12px;
}

.footer-row {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  width: 100%;
}
</style>
