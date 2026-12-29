<template>
  <div class="mp-panel">
    <!-- 输入行 -->
    <div class="mp-input-row">
      <el-input v-model="newMemory" placeholder="添加记忆：如「我喜欢周杰伦」"
                size="small" @keyup.enter="addMemory" class="mp-input" />
      <el-select v-model="newCategory" size="small" class="mp-cat">
        <el-option label="偏好" value="preference" />
        <el-option label="地点" value="location" />
        <el-option label="路线" value="route" />
        <el-option label="人物" value="person" />
        <el-option label="其他" value="other" />
      </el-select>
      <el-button size="small" type="primary" aria-label="添加记忆" title="添加记忆" @click="addMemory">➕</el-button>
    </div>

    <!-- Tab 切换 -->
    <el-tabs v-model="tab" size="small" class="mp-tabs">
      <el-tab-pane label="🔍 向量搜索" name="search" />
      <el-tab-pane label="📋 全部记忆" name="list" />
    </el-tabs>

    <!-- 搜索面板 -->
    <div class="mp-search-row" v-if="tab === 'search'">
      <el-input v-model="query" placeholder="用自然语言搜相似记忆（cosine）..."
                size="small" @keyup.enter="doSearch" class="mp-input">
        <template #append>
          <el-button @click="doSearch">搜索</el-button>
        </template>
      </el-input>
      <el-select v-model="topK" size="small" class="mp-topk">
        <el-option :value="3" label="精简 (3条)" />
        <el-option :value="5" label="标准 (5条)" />
        <el-option :value="10" label="详细 (10条)" />
      </el-select>
    </div>

    <!-- 搜索结果 -->
    <div class="mp-results" v-if="tab === 'search' && results.length">
      <div class="mp-result" v-for="(r, i) in results" :key="i">
        <span class="mp-rank">{{ i + 1 }}</span>
        <span class="mp-cat-tag" :class="'cat-' + r.category">{{ catLabel(r.category) }}</span>
        <span class="mp-key">{{ r.key }}</span>
        <span class="mp-eq">=</span>
        <span class="mp-value">{{ r.value }}</span>
        <div class="mp-score-box" v-if="scoreOf(r) != null">
          <div class="mp-score-bar" :style="{ width: (scoreOf(r) * 100) + '%', background: scoreColor(scoreOf(r)) }"></div>
          <span class="mp-score-num">{{ scoreOf(r).toFixed(2) }}</span>
        </div>
      </div>
    </div>
    <div class="mp-empty" v-else-if="tab === 'search' && searched">
      <span>没找到 😅 试试换个说法</span>
    </div>
    <div class="mp-empty" v-else-if="tab === 'search' && !searched && loadError">
      <span>连不上本地服务，暂时读不到记忆（不代表没有记忆）。请确认声行已完整启动后再打开这里。</span>
    </div>

    <!-- 全部记忆面板 -->
    <div class="mp-list" v-if="tab === 'list'">
      <div class="mp-list-item" v-for="(m, i) in allMemories" :key="i">
        <span class="mp-cat-tag" :class="'cat-' + m.category">{{ catLabel(m.category) }}</span>
        <span class="mp-key">{{ m.key }}</span>
        <span class="mp-eq">=</span>
        <span class="mp-value">{{ m.value }}</span>
        <el-button link size="small" type="danger" @click="forget(m.category, m.key)">删</el-button>
      </div>
      <div class="mp-empty" v-if="!allMemories.length">
        <span v-if="loadError">连不上本地服务，暂时读不到记忆（不代表没有记忆）。</span>
        <span v-else>还没有记忆，说一句「我家在长沙」让小伴记住</span>
      </div>
    </div>

    <!-- 状态 -->
    <div class="mp-status" v-if="status && status.total != null">
      <el-tag size="small" :type="vecCount === status.total ? 'success' : 'warning'">
        {{ providerLabel }}
      </el-tag>
      <span>
        <b>{{ status.total }}</b> 条 · 语义向量覆盖 <b>{{ status.coverage }}</b>
        <span v-if="status.db_path" class="mp-dbpath">{{ shortPath(status.db_path) }}</span>
      </span>
      <el-button link size="small" :loading="reindexing" @click="reindex">重建向量</el-button>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { unwrapEnvelope, memoryScore, memoryVectorCount, memoryProviderLabel } from '@/utils/apiEnvelope'
// 与 api/index.js 相同的后端地址规则（Electron file:// 直连本地后端），避免相对路径在打包版失效
const API_BASE = String(import.meta.env.VITE_API_BASE || '').replace(/\/+$/, '')
  || (import.meta.env.DEV ? '/api' : (window.location.protocol === 'file:' ? 'http://127.0.0.1:8000/api' : '/api'))

const newMemory = ref('')
const newCategory = ref('preference')
const query = ref('')
const topK = ref(5)
const results = ref([])
const searched = ref(false)
const status = ref(null)
const tab = ref('search')
const allMemories = ref([])
const loadError = ref(false)
const reindexing = ref(false)

const unwrap = unwrapEnvelope
const scoreOf = memoryScore
const providerLabel = computed(() => memoryProviderLabel(status.value))
const vecCount = computed(() => memoryVectorCount(status.value))

const catMap = { preference: '偏好', location: '地点', route: '路线', person: '人物', other: '其他' }
const catLabel = c => catMap[c] || c
const scoreColor = s => s >= 0.55 ? '#22c55e' : s >= 0.42 ? '#f59e0b' : '#ef4444'
const shortPath = p => p ? p.split(/[\\/]/).slice(-2).join('/') : ''

async function refreshStatus() {
  try {
    const r = await fetch(`${API_BASE}/memory/status`, { signal: AbortSignal.timeout(8000) })
    if (!r.ok) throw new Error('memory status failed')
    status.value = unwrap(await r.json())
    loadError.value = false
  } catch { loadError.value = true }
}

async function reindex() {
  reindexing.value = true
  try {
    const r = await fetch(`${API_BASE}/memory/reindex`, { method: 'POST', signal: AbortSignal.timeout(30000) })
    if (!r.ok) throw new Error('memory reindex failed')
    const d = unwrap(await r.json())
    ElMessage.success(`已重建 ${d.reindexed ?? 0} 条语义向量`)
    await refreshStatus()
  } catch { ElMessage.error('重建失败') } finally { reindexing.value = false }
}

async function refreshList() {
  try {
    const r = await fetch(`${API_BASE}/memory/list`, { signal: AbortSignal.timeout(8000) })
    if (!r.ok) throw new Error('memory list failed')
    const d = unwrap(await r.json())
    allMemories.value = Array.isArray(d.items) ? d.items : (Array.isArray(d) ? d : [])
    loadError.value = false
  } catch { loadError.value = true }
}

onMounted(async () => {
  await refreshStatus()
  await refreshList()
})

watch(tab, v => { if (v === 'list') refreshList() })

async function addMemory() {
  if (!newMemory.value.trim()) return
  try {
    const r = await fetch(`${API_BASE}/memory/add`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: newMemory.value.trim(), category: newCategory.value }),
      signal: AbortSignal.timeout(8000)
    })
    if (!r.ok) throw new Error('memory add failed') // 否则后端报错也弹「已记住」假成功
    const data = unwrap(await r.json())
    ElMessage.success(`✅ 已记住 (id=${data.id})`)
    newMemory.value = ''
    newCategory.value = 'preference'
    await refreshStatus()
    if (tab.value === 'list') refreshList()
  } catch (e) {
    ElMessage.error('添加失败')
  }
}

async function doSearch() {
  if (!query.value.trim()) return
  searched.value = true
  try {
    const r = await fetch(`${API_BASE}/memory/search`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query: query.value.trim(), top_k: topK.value }),
      signal: AbortSignal.timeout(8000)
    })
    if (!r.ok) throw new Error('memory search failed')
    const data = unwrap(await r.json())
    results.value = Array.isArray(data.results) ? data.results : []
  } catch (e) {
    ElMessage.error('搜索失败')
  }
}

async function forget(category, key) {
  try {
    await ElMessageBox.confirm(`删除记忆 [${category}] ${key}?`, '确认', { type: 'warning' })
    const r = await fetch(`${API_BASE}/memory/forget/${category}/${encodeURIComponent(key)}`, { method: 'DELETE', signal: AbortSignal.timeout(8000) })
    if (r.ok) {
      ElMessage.success('已删除')
      await refreshStatus()
      refreshList()
    }
  } catch {}
}
</script>

<style scoped>
.mp-panel { display: flex; flex-direction: column; gap: 8px; }
.mp-input-row { display: flex; gap: 6px; align-items: center; }
.mp-input { flex: 1; }
.mp-cat { width: 80px; }
.mp-tabs { margin-bottom: -4px; }
.mp-search-row { display: flex; gap: 6px; }
.mp-topk { width: 90px; }

.mp-results, .mp-list {
  display: flex; flex-direction: column; gap: 5px; max-height: 340px; overflow-y: auto;
}
.mp-result, .mp-list-item {
  display: flex; align-items: center; gap: 8px; padding: 7px 10px;
  background: linear-gradient(135deg, #f8fafc 0%, #f1f5f9 100%);
  border-radius: 8px; font-size: 13px; transition: background .2s;
}
.mp-result:hover, .mp-list-item:hover { background: #e0f2fe; }

.mp-rank {
  width: 20px; height: 20px; border-radius: 50%; background: #42a5f5;
  color: white; font-size: 11px; font-weight: 600;
  display: flex; align-items: center; justify-content: center; flex-shrink: 0;
}
.mp-cat-tag {
  padding: 1px 8px; border-radius: 10px; font-size: 11px; font-weight: 500; flex-shrink: 0;
}
.cat-preference { background: #fce7f3; color: #be185d; }
.cat-location   { background: #dbeafe; color: #1d4ed8; }
.cat-route      { background: #fef3c7; color: #b45309; }
.cat-person     { background: #dcfce7; color: #15803d; }
.cat-other      { background: #f3f4f6; color: #6b7280; }

.mp-key { color: #334155; font-weight: 600; }
.mp-eq  { color: #94a3b8; }
.mp-value { color: #0f172a; flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.mp-score-box { position: relative; width: 72px; height: 14px; background: #e2e8f0; border-radius: 4px; overflow: hidden; }
.mp-score-bar { position: absolute; left: 0; top: 0; bottom: 0; transition: width .3s; }
.mp-score-num {
  position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
  font-size: 10px; font-family: monospace; color: #1e293b; font-weight: 700;
}

.mp-empty { text-align: center; color: #94a3b8; padding: 24px; font-size: 13px; }
.mp-status { display: flex; gap: 8px; align-items: center; color: #475569; font-size: 12px; }
.mp-status b { color: #0f172a; }
.mp-dbpath { color: #94a3b8; font-size: 10px; margin-left: auto; }
</style>
