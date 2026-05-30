<template>
  <div class="app-container">
    <header class="app-header">
      <h1 class="app-title">📅 语音日历</h1>
      <VoiceButton />
    </header>

    <main class="app-main">
      <section class="calendar-section">
        <CalendarGrid />
      </section>

      <section class="events-section">
        <EventList />
      </section>
    </main>

    <EventForm />
    <RecognitionConfirm />
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useCalendarStore } from '@/stores/calendar'
import CalendarGrid from '@/components/CalendarGrid.vue'
import EventList from '@/components/EventList.vue'
import EventForm from '@/components/EventForm.vue'
import RecognitionConfirm from '@/components/RecognitionConfirm.vue'
import VoiceButton from '@/components/VoiceButton.vue'

const store = useCalendarStore()
const syncStatus = ref('syncing') // syncing | ready | error

onMounted(async () => {
  // 先从后端同步数据库到本地 IndexedDB
  const result = await store.syncDatabase()
  syncStatus.value = result.success ? 'ready' : 'error'

  // 如果后端无数据或同步失败，仍尝试加载本地已有数据
  if (!result.success && result.count === 0) {
    store.fetchDayEvents(store.selectedDate)
    store.fetchMonthEvents()
  }
})
</script>

<style>
/* 全局样式 */
:root {
  --app-max-width: 900px;
}

body {
  margin: 0;
  font-family: -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif;
  background: #f5f7fa;
}

.app-container {
  max-width: var(--app-max-width);
  margin: 0 auto;
  padding: 16px;
}

.app-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 0;
  margin-bottom: 16px;
}
.app-title {
  font-size: 22px;
  margin: 0;
}

.app-main {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 24px;
  align-items: start;
}

.calendar-section,
.events-section {
  background: #fff;
  border-radius: 12px;
  padding: 16px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.05);
}

/* 窄屏堆叠 */
@media (max-width: 700px) {
  .app-main {
    grid-template-columns: 1fr;
  }
}
</style>
