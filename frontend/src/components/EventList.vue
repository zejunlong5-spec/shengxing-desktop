<template>
  <div class="event-list">
    <!-- 搜索模式：显示搜索结果 -->
    <template v-if="store.isSearching">
      <div class="list-header">
        <span class="date-label">
          搜索「{{ store.searchKeyword }}」
          <span class="search-count">（{{ store.searchResults.length }} 条）</span>
        </span>
        <div class="list-actions">
          <el-button text size="small" :icon="Close" @click="store.exitSearchMode()">
            清除
          </el-button>
          <SearchBox />
          <el-button
            type="primary"
            size="small"
            :icon="Plus"
            :disabled="store.isBusy"
            @click="store.openCreateForm(store.selectedDate)"
          >
            添加
          </el-button>
        </div>
      </div>

      <!-- 搜索加载态 -->
      <div v-if="store.loading" class="list-empty">
        <el-icon class="is-loading"><Loading /></el-icon>
      </div>

      <!-- 搜索无结果 -->
      <div v-else-if="store.searchResults.length === 0" class="list-empty">
        <p>未找到包含「{{ store.searchKeyword }}」的事件</p>
      </div>

      <!-- 搜索结果列表 -->
      <TransitionGroup v-else name="list" tag="div" class="event-cards">
        <div
          v-for="event in store.searchResults"
          :key="event.id"
          class="event-card"
          :class="{ 'is-past': isPast(event) }"
        >
          <div role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" class="event-main" @click="goToSearchResult(event)">
            <span class="event-date-badge">{{ event.event_date }}</span>
            <span class="event-time">{{ event.event_time }}</span>
            <div class="event-info">
              <span class="event-title">{{ event.title }}</span>
              <el-tag
                v-if="event.category !== 'default'"
                size="small"
                type="info"
              >
                {{ catLabel(event.category) }}
              </el-tag>
            </div>
            <el-icon v-if="event.reminder" class="reminder-icon" title="已开启提醒">
              <Bell />
            </el-icon>
          </div>
          <el-popconfirm
            title="确定要删除这个事件吗？"
            confirm-button-text="删除"
            cancel-button-text="取消"
            @confirm="handleDelete(event.id)"
          >
            <template #reference>
              <el-button text type="danger" size="small" :icon="Delete" :aria-label="`删除日程：${event.title}`" title="删除这条日程" />
            </template>
          </el-popconfirm>
        </div>
      </TransitionGroup>
    </template>

    <!-- 普通模式：显示当日事件 -->
    <template v-else>
      <div class="list-header">
        <span class="date-label">{{ formattedDate }}</span>
        <div class="list-actions">
          <SearchBox />
          <el-button
            type="primary"
            size="small"
            :icon="Plus"
            :disabled="store.isBusy"
            @click="store.openCreateForm(store.selectedDate)"
          >
            添加
          </el-button>
        </div>
      </div>

      <div v-if="store.loading" class="list-empty">
        <el-icon class="is-loading"><Loading /></el-icon>
      </div>

      <div v-else-if="store.dayEvents.length === 0" class="list-empty">
        <p v-if="backendChecked && !backendOnline">连不上本地服务，暂时读不到日程——这不代表当天没安排，正在重试…</p>
        <p v-else>当天暂无事件</p>
      </div>

      <TransitionGroup v-else name="list" tag="div" class="event-cards">
        <div
          v-for="event in store.dayEvents"
          :key="event.id"
          class="event-card"
          :class="{ 'is-past': isPast(event) }"
        >
          <div role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" class="event-main" @click="store.openEditForm(event)">
            <span class="event-time">{{ event.event_time }}</span>
            <div class="event-info">
              <span class="event-title">{{ event.title }}</span>
              <el-tag
                v-if="event.category !== 'default'"
                size="small"
                type="info"
              >
                {{ catLabel(event.category) }}
              </el-tag>
            </div>
            <el-icon v-if="event.reminder" class="reminder-icon" title="已开启提醒">
              <Bell />
            </el-icon>
          </div>
          <el-popconfirm
            title="确定要删除这个事件吗？"
            confirm-button-text="删除"
            cancel-button-text="取消"
            @confirm="handleDelete(event.id)"
          >
            <template #reference>
              <el-button text type="danger" size="small" :icon="Delete" :aria-label="`删除日程：${event.title}`" title="删除这条日程" />
            </template>
          </el-popconfirm>
        </div>
      </TransitionGroup>
    </template>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { Plus, Delete, Bell, Loading, Close } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { useCalendarStore } from '@/stores/calendar'
import SearchBox from '@/components/SearchBox.vue'
import { catLabel } from '@/config/categories'
import { useBackend } from '@/composables/useBackend'
import dayjs from 'dayjs'

const store = useCalendarStore()
const { checked: backendChecked, online: backendOnline } = useBackend()

const formattedDate = computed(() => {
  const d = dayjs(store.selectedDate)
  const weekMap = ['日', '一', '二', '三', '四', '五', '六']
  return `${d.format('M月D日')} 周${weekMap[d.day()]}`
})

function isPast(event) {
  const now = dayjs()
  const eventTime = dayjs(`${event.event_date} ${event.event_time}`)
  return eventTime.isBefore(now)
}

function goToSearchResult(event) {
  store.selectedDate = event.event_date
  const d = dayjs(event.event_date)
  store.viewYear = d.year()
  store.viewMonth = d.month() + 1
  store.fetchDayEvents(event.event_date)
  store.fetchMonthEvents()
  store.exitSearchMode()
}

async function handleDelete(id) {
  try {
    await store.deleteEvent(id)
    ElMessage.success('已删除')
  } catch {
    // 错误在拦截器中已处理
  }
}
</script>

<style scoped>
.list-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
}
.date-label {
  font-size: 16px;
  font-weight: 600;
}
.list-actions {
  display: flex;
  align-items: center;
  gap: 4px;
}

.list-empty {
  text-align: center;
  padding: 40px 0;
  color: #909399;
}

.event-card {
  display: flex;
  align-items: center;
  padding: 12px;
  border-radius: 8px;
  margin-bottom: 8px;
  background: var(--el-fill-color-blank);
  border: 1px solid var(--el-border-color-lighter);
  transition: box-shadow 0.15s;
}
.event-card:hover {
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.06);
}
.event-card.is-past {
  opacity: 0.5;
}

.event-main {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 12px;
  cursor: pointer;
}
.event-time {
  font-size: 15px;
  font-weight: 500;
  color: var(--el-color-primary);
  min-width: 50px;
}
.event-date-badge {
  font-size: 12px;
  color: #909399;
  background: var(--el-fill-color);
  padding: 2px 8px;
  border-radius: 4px;
  min-width: 70px;
  text-align: center;
  flex-shrink: 0;
}
.event-info {
  display: flex;
  align-items: center;
  gap: 8px;
}
.event-title {
  font-size: 14px;
}
.reminder-icon {
  color: var(--el-color-warning);
}
.search-count {
  font-size: 13px;
  color: #909399;
  font-weight: 400;
}

/* 列表过渡动画 */
.list-enter-active,
.list-leave-active {
  transition: all 0.2s ease;
}
.list-enter-from {
  opacity: 0;
  transform: translateX(-20px);
}
.list-leave-to {
  opacity: 0;
  transform: translateX(20px);
}

/* 手机：事件卡片紧凑排版，避免横向溢出 */
@media (max-width: 480px) {
  .event-card {
    padding: 10px;
  }
  .event-main {
    gap: 8px;
    min-width: 0;
  }
  .event-date-badge {
    min-width: 0;
    padding: 2px 5px;
    font-size: 11px;
  }
  .event-title {
    font-size: 13px;
    word-break: break-all;
  }
}
</style>
