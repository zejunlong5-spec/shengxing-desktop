<template>
  <el-dialog
    v-model="visible"
    title="🎬 工作流录制与回放"
    width="720px"
    :close-on-click-modal="false"
    @close="handleClose"
  >
    <!-- 顶部：录制控制区 -->
    <div class="wf-record-bar">
      <template v-if="!recording">
        <el-input
          v-model="newName"
          placeholder="工作流名称"
          style="width: 200px; margin-right: 8px"
          :disabled="loading"
          @keyup.enter="startRecording"
        />
        <el-button type="primary" :loading="loading" @click="startRecording">
          ● 开始录制
        </el-button>
      </template>
      <template v-else>
        <el-tag type="danger" effect="dark" class="pulse">
          ● 录制中
        </el-tag>
        <span class="wf-meta">已录 {{ recordStatus.steps }} 步 · {{ formatMs(recordStatus.elapsed_ms) }}</span>
        <el-button type="danger" :loading="loading" @click="stopRecording">■ 停止录制</el-button>
      </template>
      <el-button :disabled="loading || recording" @click="refreshList" style="float:right">
        🔄 刷新
      </el-button>
    </div>

    <!-- 列表区 -->
    <el-table :data="workflows" v-loading="loadingList" stripe style="margin-top:12px">
      <el-table-column prop="id" label="#" width="60" />
      <el-table-column prop="name" label="名称" min-width="160">
        <template #default="{ row }">
          <strong>{{ row.name }}</strong>
          <div v-if="row.description" class="wf-desc">{{ row.description }}</div>
        </template>
      </el-table-column>
      <el-table-column prop="step_count" label="步数" width="80" align="center" />
      <el-table-column label="总时长" width="100" align="center">
        <template #default="{ row }">{{ formatMs(row.duration_ms) }}</template>
      </el-table-column>
      <el-table-column label="更新时间" width="160">
        <template #default="{ row }">{{ row.updated_at }}</template>
      </el-table-column>
      <el-table-column label="操作" width="280" fixed="right">
        <template #default="{ row }">
          <el-button size="small" @click="playWorkflow(row)">▶ 回放</el-button>
          <el-button size="small" @click="showDetail(row)">详情</el-button>
          <el-button size="small" @click="exportWf(row)">导出</el-button>
          <el-popconfirm title="确定删除？" @confirm="deleteWf(row)">
            <template #reference>
              <el-button size="small" type="danger" plain>删除</el-button>
            </template>
          </el-popconfirm>
        </template>
      </el-table-column>
    </el-table>

    <!-- 回放结果 -->
    <el-alert v-if="playResult"
      :title="`回放完成: ${playResult.succeeded}/${playResult.total} 成功`"
      :type="playResult.failed > 0 ? 'warning' : 'success'"
      :closable="false"
      style="margin-top: 12px">
    </el-alert>

    <!-- 详情抽屉 -->
    <el-drawer v-model="detailVisible" title="工作流详情" size="480px">
      <h4>{{ detailWf?.name }}</h4>
      <p class="wf-sub">{{ detailWf?.description }} · {{ detailWf?.step_count }} 步 · {{ detailWf?.duration_ms }}ms</p>
      <el-timeline v-if="detailWf?.steps">
        <el-timeline-item
          v-for="s in detailWf.steps"
          :key="s.step_index"
          :timestamp="`#${s.step_index}`"
          :type="s.action === 'click_control' ? 'primary' : 'info'"
        >
          <div><strong>{{ s.action }}</strong></div>
          <div class="wf-desc">{{ JSON.stringify(s.params) }}</div>
          <div v-if="s.window_title" class="wf-desc">窗口: {{ s.window_title }}</div>
          <div class="wf-desc">delay: {{ s.delay_ms }}ms</div>
        </el-timeline-item>
      </el-timeline>
    </el-drawer>

    <!-- 回放设置 Dialog -->
    <el-dialog v-model="playDialogVisible" title="回放设置" width="360px">
      <el-form>
        <el-form-item label="回放速度">
          <el-slider v-model="playSpeed" :min="0.1" :max="5" :step="0.1" show-input />
        </el-form-item>
        <el-form-item label="失败时停止">
          <el-switch v-model="playStopOnError" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="playDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="playing" @click="confirmPlay">开始回放</el-button>
      </template>
    </el-dialog>
  </el-dialog>
</template>

<script setup>
import { ref, watch, onMounted, onBeforeUnmount } from 'vue'
import { ElMessage } from 'element-plus'
import {
  workflowStart, workflowStop, workflowStatus, workflowList,
  workflowGet, workflowDelete, workflowExport, workflowPlay,
} from '../api/index.js'

const props = defineProps({ modelValue: Boolean })
const emit = defineEmits(['update:modelValue'])

const visible = ref(false)
watch(visible, (v) => emit('update:modelValue', v))
watch(() => props.modelValue, (v) => {
  visible.value = v
  if (v) {
    refreshList()
    // 录制中关掉再打开：状态已过期且轮询已停，必须重新拉状态并恢复轮询
    refreshStatus().then(() => {
      if (recording.value && !statusTimer) statusTimer = setInterval(refreshStatus, 1000)
    })
  }
})

const newName = ref('')
const loading = ref(false)
const loadingList = ref(false)
const recording = ref(false)
const recordStatus = ref({ steps: 0, elapsed_ms: 0 })
const workflows = ref([])

const detailVisible = ref(false)
const detailWf = ref(null)

const playDialogVisible = ref(false)
const playTarget = ref(null)
const playSpeed = ref(1.0)
const playStopOnError = ref(false)
const playing = ref(false)
const playResult = ref(null)

let statusTimer = null
let statusInFlight = false

function formatMs(ms) {
  ms = ms || 0
  if (ms < 1000) return `${ms}ms`
  const s = Math.floor(ms / 1000)
  if (s < 60) return `${s}s`
  return `${Math.floor(s / 60)}m ${s % 60}s`
}

// 返回形态兼容：数组 / {workflows|items|list|data:[...]} 都能显示，其它形态当空列表，
// 绝不把对象塞给 el-table（曾导致 Ut is not iterable 报错、列表空白）。
function normalizeWorkflowList(data) {
  if (Array.isArray(data)) return data
  if (data && typeof data === 'object') {
    for (const key of ['workflows', 'items', 'list', 'data']) {
      if (Array.isArray(data[key])) return data[key]
    }
  }
  return []
}

async function refreshList() {
  loadingList.value = true
  try {
    const r = await workflowList()
    workflows.value = normalizeWorkflowList(r?.data)
  } catch { /* api 层已 toast；保留旧列表，不把刷新失败伪装成「暂无工作流」 */ }
  loadingList.value = false
}

async function refreshStatus() {
  if (statusInFlight) return // 1 秒轮询 + 后端卡住时不叠请求（axios 超时 10 秒，最多能叠 10 个）
  statusInFlight = true
  try {
    const r = await workflowStatus()
    recording.value = !!r.data?.recording
    if (recording.value) recordStatus.value = r.data
  } catch { /* ignore */ } finally { statusInFlight = false }
}

async function startRecording() {
  if (!newName.value.trim()) {
    ElMessage.warning('请先输入工作流名称')
    return
  }
  loading.value = true
  try {
    const r = await workflowStart(newName.value.trim())
    if (r.data?.ok) {
      recording.value = true
      ElMessage.success('开始录制——执行完操作后点「停止录制」')
      if (statusTimer) clearInterval(statusTimer)
      statusTimer = setInterval(refreshStatus, 1000)
      refreshList()
    } else {
      ElMessage.error(r.data?.error || '启动失败')
    }
  } catch { /* toast */ }
  loading.value = false
}

async function stopRecording() {
  loading.value = true
  try {
    const r = await workflowStop()
    if (r.data?.ok) {
      recording.value = false
      clearInterval(statusTimer)
      statusTimer = null
      ElMessage.success(`录制完成: ${r.data.steps} 步 / ${formatMs(r.data.duration_ms)}`)
      newName.value = ''
      refreshList()
    } else {
      ElMessage.error(r.data?.error || '停止录制失败，请重试')
    }
  } catch { /* toast */ }
  loading.value = false
}

function showDetail(row) {
  workflowGet(row.id).then(r => {
    const wf = r.data?.workflow || r.data || null
    // steps 非数组时不渲染时间线，避免详情页再崩一次
    detailWf.value = wf ? { ...wf, steps: Array.isArray(wf.steps) ? wf.steps : [] } : null
    if (!detailWf.value) { ElMessage.error('没读到这个工作流的详情'); return }
    detailVisible.value = true
  }).catch(() => { /* api 层已 toast */ })
}

function exportWf(row) {
  workflowExport(row.id).then(r => {
    const text = r.data?.json
    if (!text) { ElMessage.error('导出失败：后端没有返回工作流内容'); return }
    const blob = new Blob([text], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `workflow-${row.id}.json`
    a.click()
    URL.revokeObjectURL(url)
    ElMessage.success('已导出')
  }).catch(() => { /* api 层已 toast */ })
}

function deleteWf(row) {
  workflowDelete(row.id).then(r => {
    if (r.data?.ok) {
      ElMessage.success('已删除')
      refreshList()
    } else {
      ElMessage.error(r.data?.error || '删除失败，请重试')
    }
  }).catch(() => { /* api 层已 toast */ })
}

function playWorkflow(row) {
  playTarget.value = row
  playSpeed.value = 1.0
  playStopOnError.value = false
  playResult.value = null
  playDialogVisible.value = true
}

async function confirmPlay() {
  const id = playTarget.value?.id
  if (!id) return
  playDialogVisible.value = false
  playing.value = true
  playResult.value = null
  try {
    const r = await workflowPlay(id, playSpeed.value, playStopOnError.value)
    if (!r.data || typeof r.data.total !== 'number') {
      ElMessage.error('回放没有返回结果，请确认后端正常后重试')
      return
    }
    playResult.value = r.data
    ElMessage.success(`回放完成: ${r.data.succeeded}/${r.data.total} 成功`)
  } catch { /* toast */ }
  playing.value = false
}

function handleClose() {
  if (statusTimer) { clearInterval(statusTimer); statusTimer = null }
}

onBeforeUnmount(handleClose) // 组件被销毁（切页/关窗）时别让 1 秒轮询永生

// 不在挂载时请求列表：面板默认关闭，后端离线时白白报错；打开时 watch 会刷新
</script>

<style scoped>
.wf-record-bar {
  display: flex;
  align-items: center;
  gap: 8px;
}
.wf-meta {
  color: #909399;
  font-size: 13px;
  margin-right: 8px;
}
.wf-desc {
  color: #909399;
  font-size: 12px;
  margin-top: 2px;
}
.wf-sub {
  color: #909399;
  font-size: 13px;
}
.pulse {
  animation: pulse 1.2s infinite;
}
@keyframes pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.5; }
}
</style>
