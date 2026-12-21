<template>
  <div class="mp-panel">
    <!-- 记忆输入 -->
    <div class="mp-input-row">
      <el-input v-model="newMemory" placeholder="添加一条记忆（如：用户喜欢周杰伦）"
                size="small" @keyup.enter="addMemory" />
      <el-button size="small" type="primary" @click="addMemory">添加</el-button>
    </div>

    <!-- 搜索 -->
    <div class="mp-search-row">
      <el-input v-model="query" placeholder="🔍 用自然语言搜索相似记忆..."
                size="small" @keyup.enter="doSearch">
        <template #append>
          <el-button @click="doSearch">搜索</el-button>
        </template>
      </el-input>
      <el-select v-model="topK" size="small" class="mp-topk">
        <el-option :value="3" label="Top 3" />
        <el-option :value="5" label="Top 5" />
        <el-option :value="10" label="Top 10" />
      </el-select>
    </div>

    <!-- 结果 -->
    <div class="mp-results" v-if="results.length">
      <div class="mp-result" v-for="(r, i) in results" :key="i">
        <span class="mp-rank">{{ i + 1 }}</span>
        <span class="mp-score">{{ r.score.toFixed(3) }}</span>
        <span class="mp-text">{{ r.text }}</span>
      </div>
    </div>
    <div class="mp-empty" v-else-if="searched">
      <span>没找到相似记忆 😅</span>
    </div>

    <!-- 状态 -->
    <div class="mp-status">
      <el-tag size="small" :type="status?.available ? 'success' : 'danger'">
        {{ status?.available ? '向量搜索 OK' : '不可用' }}
      </el-tag>
      <span v-if="status">嵌入器: {{ status.embedder }} | 记忆数: {{ status.embedding_count }}</span>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'

const newMemory = ref('')
const query = ref('')
const topK = ref(5)
const results = ref([])
const searched = ref(false)
const status = ref(null)

onMounted(async () => {
  try {
    status.value = await fetch('/api/memory/status').then(r => r.json())
  } catch {}
})

async function addMemory() {
  if (!newMemory.value.trim()) return
  try {
    const r = await fetch('/api/memory/add', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: newMemory.value.trim() })
    })
    const data = await r.json()
    ElMessage.success('已添加记忆 #' + data.id)
    newMemory.value = ''
    // 刷新状态
    status.value = await fetch('/api/memory/status').then(r => r.json())
  } catch (e) {
    ElMessage.error('添加失败: ' + e.message)
  }
}

async function doSearch() {
  if (!query.value.trim()) return
  searched.value = true
  try {
    const r = await fetch('/api/memory/search', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query: query.value.trim(), top_k: topK.value })
    })
    const data = await r.json()
    results.value = data.results || []
  } catch (e) {
    ElMessage.error('搜索失败')
  }
}
</script>

<style scoped>
.mp-panel { display: flex; flex-direction: column; gap: 10px; }
.mp-input-row { display: flex; gap: 8px; }
.mp-search-row { display: flex; gap: 8px; }
.mp-search-row :deep(.el-input-group) { flex: 1; }
.mp-topk { width: 100px; }
.mp-results { display: flex; flex-direction: column; gap: 6px; max-height: 320px; overflow-y: auto; }
.mp-result { display: flex; align-items: center; gap: 10px; padding: 8px 12px; background: #f8f8fc; border-radius: 8px; }
.mp-rank { width: 24px; height: 24px; border-radius: 50%; background: #42a5f5; color: white; font-size: 12px; display: flex; align-items: center; justify-content: center; }
.mp-score { color: #888; font-size: 12px; font-family: monospace; width: 56px; }
.mp-text { flex: 1; font-size: 14px; }
.mp-empty { text-align: center; color: #aaa; padding: 24px; }
.mp-status { display: flex; gap: 8px; align-items: center; color: #666; font-size: 12px; }
</style>
