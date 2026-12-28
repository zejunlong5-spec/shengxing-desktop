<template>
  <div class="search-box" :class="{ 'is-expanded': isExpanded }" ref="rootEl">
    <!-- 输入区域（展开时显示） -->
    <transition name="search-expand">
      <div v-if="isExpanded" class="search-input-wrap">
        <svg
          class="input-icon"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <circle cx="10.5" cy="10.5" r="6.5" />
          <line x1="16" y1="16" x2="21" y2="21" />
        </svg>
        <input
          ref="inputEl"
          v-model="query"
          class="search-input"
          type="text"
          placeholder="搜索事件…"
          @input="onInput"
          @keydown.escape="onEscape"
          @keydown.enter="onEnter"
        />
        <!-- 清除按钮 -->
        <button
          v-if="query"
          class="clear-btn"
          @click="onClear"
          title="清除搜索" aria-label="清除搜索"
        >
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <line x1="18" y1="6" x2="6" y2="18" />
            <line x1="6" y1="6" x2="18" y2="18" />
          </svg>
        </button>
      </div>
    </transition>

    <!-- 放大镜按钮 -->
    <button
      class="search-trigger"
      :class="{ 'is-active': isExpanded }"
      @click="toggle"
      :title="isExpanded ? '关闭搜索' : '搜索事件'" :aria-label="isExpanded ? '关闭搜索' : '搜索事件'"
    >
      <svg
        viewBox="0 0 24 24"
        class="search-icon"
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        stroke-linecap="round"
        stroke-linejoin="round"
      >
        <circle cx="10.5" cy="10.5" r="6.5" />
        <line x1="16" y1="16" x2="21" y2="21" />
      </svg>
    </button>

    <!-- 输入中预览下拉（Enter 确认前） -->
    <transition name="dropdown">
      <div
        v-if="isExpanded && !store.isSearching && results.length > 0"
        class="search-results"
      >
        <div role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" v-for="event in results"
          :key="event.id"
          class="search-result-item"
          @click="goToEvent(event)"
        >
          <span class="result-date">{{ event.event_date }}</span>
          <span class="result-time">{{ event.event_time }}</span>
          <span class="result-title">{{ event.title }}</span>
          <el-tag
            v-if="event.category !== 'default'"
            size="small"
            type="info"
            class="result-tag"
          >
            {{ catLabel(event.category) }}
          </el-tag>
        </div>
      </div>
      <div
        v-else-if="isExpanded && !store.isSearching && query.length > 0 && searched"
        class="search-results search-empty"
      >
        <span>无匹配事件，按 Enter 全局搜索</span>
      </div>
    </transition>
  </div>
</template>

<script setup>
import { ref, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useCalendarStore } from '@/stores/calendar'
import { catLabel } from '@/config/categories'
import dayjs from 'dayjs'

const store = useCalendarStore()

const rootEl = ref(null)
const inputEl = ref(null)
const isExpanded = ref(false)
const query = ref('')
const results = ref([])
const searched = ref(false)

let debounceTimer = null

function toggle() {
  if (isExpanded.value) {
    collapse()
  } else {
    expand()
  }
}

async function expand() {
  // 如果处于搜索模式，预填上次关键词
  if (store.isSearching) {
    query.value = store.searchKeyword
  }
  isExpanded.value = true
  await nextTick()
  inputEl.value?.focus()
}

function collapse() {
  isExpanded.value = false
  query.value = ''
  results.value = []
  searched.value = false
}

// 输入时实时预览（下拉）
function onInput() {
  clearTimeout(debounceTimer)
  const q = query.value.trim()
  if (!q) {
    results.value = []
    searched.value = false
    return
  }
  debounceTimer = setTimeout(() => doPreview(q), 200)
}

async function doPreview(q) {
  try {
    const events = await store.searchEvents(q)
    results.value = events.slice(0, 6)
    searched.value = true
  } catch {
    results.value = []
    searched.value = true
  }
}

// Enter → 确认搜索，在列表区展示结果
function onEnter() {
  clearTimeout(debounceTimer)
  const q = query.value.trim()
  if (!q) return
  store.enterSearchMode(q)
}

// Escape → 如果有搜索关键词则退出搜索模式，否则收起输入框
function onEscape() {
  if (store.isSearching) {
    store.exitSearchMode()
    collapse()
  } else {
    collapse()
  }
}

// 清除按钮 → 退出搜索模式
function onClear() {
  store.exitSearchMode()
  collapse()
}

function goToEvent(event) {
  store.selectedDate = event.event_date
  const d = dayjs(event.event_date)
  store.viewYear = d.year()
  store.viewMonth = d.month() + 1
  store.fetchDayEvents(event.event_date)
  store.fetchMonthEvents()
  collapse()
}

// 点击外部关闭
function onClickOutside(e) {
  if (rootEl.value && !rootEl.value.contains(e.target)) {
    collapse()
  }
}

onMounted(() => {
  document.addEventListener('click', onClickOutside)
})

onBeforeUnmount(() => {
  document.removeEventListener('click', onClickOutside)
  clearTimeout(debounceTimer)
})
</script>

<style scoped>
.search-box {
  display: flex;
  align-items: center;
  position: relative;
}

/* ─── 放大镜触发按钮 ─── */
.search-trigger {
  width: 32px;
  height: 32px;
  border-radius: 6px;
  border: none;
  background: transparent;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: background 0.15s, color 0.15s;
  color: #909399;
  flex-shrink: 0;
}
.search-trigger:hover {
  background: var(--el-fill-color-light);
  color: #606266;
}
.search-trigger.is-active {
  color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
}

.search-icon {
  width: 18px;
  height: 18px;
}

/* ─── 输入区域 ─── */
.search-input-wrap {
  display: flex;
  align-items: center;
  margin-right: 4px;
}

.input-icon {
  width: 14px;
  height: 14px;
  color: #c0c4cc;
  margin-right: -22px;
  z-index: 1;
  margin-left: 8px;
}

.search-input {
  width: 180px;
  padding: 4px 28px 4px 28px;
  border: 1px solid var(--el-color-primary);
  border-radius: 6px;
  font-size: 13px;
  outline: none;
  background: #fff;
  color: #303133;
  box-shadow: 0 0 0 2px var(--el-color-primary-light-7);
}
.search-input::placeholder {
  color: #c0c4cc;
}

/* ─── 清除按钮 ─── */
.clear-btn {
  position: absolute;
  right: 36px; /* 给放大镜让位 */
  width: 18px;
  height: 18px;
  border: none;
  background: transparent;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #c0c4cc;
  padding: 0;
  transition: color 0.15s;
}
.clear-btn:hover {
  color: #909399;
}
.clear-btn svg {
  width: 14px;
  height: 14px;
}

/* ─── 展开过渡 ─── */
.search-expand-enter-active {
  transition: all 0.2s ease;
}
.search-expand-leave-active {
  transition: all 0.15s ease;
}
.search-expand-enter-from {
  opacity: 0;
  width: 0;
}
.search-expand-leave-to {
  opacity: 0;
  width: 0;
}

/* ─── 预览下拉 ─── */
.search-results {
  position: absolute;
  top: calc(100% + 8px);
  right: 0;
  width: 320px;
  max-width: calc(100vw - 24px);
  max-height: 280px;
  overflow-y: auto;
  background: #fff;
  border-radius: 10px;
  box-shadow: 0 4px 20px rgba(0, 0, 0, 0.12);
  padding: 6px;
  z-index: 100;
}

@media (max-width: 480px) {
  .search-input {
    width: 132px;
  }
}

.search-result-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.12s;
}
.search-result-item:hover {
  background: var(--el-fill-color-light);
}

.result-date {
  font-size: 12px;
  color: #909399;
  min-width: 72px;
  flex-shrink: 0;
}
.result-time {
  font-size: 13px;
  font-weight: 500;
  color: var(--el-color-primary);
  min-width: 40px;
  flex-shrink: 0;
}
.result-title {
  font-size: 14px;
  color: #303133;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.search-empty {
  padding: 16px;
  text-align: center;
  color: #c0c4cc;
  font-size: 13px;
}

/* ─── 下拉过渡 ─── */
.dropdown-enter-active {
  transition: all 0.2s ease;
}
.dropdown-leave-active {
  transition: all 0.15s ease;
}
.dropdown-enter-from {
  opacity: 0;
  transform: translateY(-6px);
}
.dropdown-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}
</style>
