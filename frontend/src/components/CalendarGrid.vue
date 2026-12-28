<template>
  <div class="calendar">
    <!-- 顶部导航 -->
    <div class="calendar-header">
      <el-button text aria-label="上个月" title="上个月" @click="store.goToPrevMonth">
        <el-icon><ArrowLeft /></el-icon>
      </el-button>

      <span
        class="calendar-title"
        role="button" tabindex="0" aria-label="回到今天"
        @click="store.goToToday" @keyup.enter="store.goToToday" @keyup.space.prevent="store.goToToday"
        title="点击回到今天"
      >
        {{ store.viewYear }}年{{ store.viewMonth }}月
      </span>

      <el-button text aria-label="下个月" title="下个月" @click="store.goToNextMonth">
        <el-icon><ArrowRight /></el-icon>
      </el-button>
    </div>

    <!-- 星期表头 -->
    <div class="calendar-weekdays">
      <div v-for="w in weekHeaders" :key="w" class="weekday-cell">
        {{ w }}
      </div>
    </div>

    <!-- 日期格子 -->
    <div class="calendar-grid">
      <el-tooltip
        v-for="cell in cells"
        :key="cell.date"
        :content="tooltipContent(cell)"
        placement="top"
        :show-after="400"
        :hide-after="0"
        effect="light"
        :disabled="!cell.lunar && !cell.holiday"
      >
        <div
          class="date-cell"
          :class="{
            'other-month': !cell.isCurrentMonth,
            'is-today': cell.isToday,
            'is-selected': cell.isSelected,
            'is-weekend': cell.weekend && cell.isCurrentMonth,
            'is-holiday': cell.highlight && cell.isCurrentMonth,
            'is-term': cell.term && !cell.holiday && cell.isCurrentMonth,
          }"
          role="button" tabindex="0"
          :aria-label="`${cell.date}${cell.isToday ? '，今天' : ''}${cell.eventCount ? `，${cell.eventCount} 条日程` : '，暂无日程'}`"
          @click="handleCellClick(cell)" @keyup.enter="handleCellClick(cell)" @keyup.space.prevent="handleCellClick(cell)"
        >
          <span class="date-number">{{ cell.day }}</span>

          <!-- 农历/节假日/节气 下标 -->
          <span
            v-if="cell.isCurrentMonth"
            class="date-sub"
            :class="{
              'sub-holiday': cell.holiday && cell.highlight,
              'sub-term': cell.term && !cell.holiday,
            }"
          >
            {{ subscriptText(cell) }}
          </span>

          <!-- 事件圆点指示器 -->
          <div v-if="cell.eventCount > 0" class="event-dots">
            <span
              v-for="n in Math.min(cell.eventCount, 4)"
              :key="n"
              class="dot"
            />
          </div>
        </div>
      </el-tooltip>
    </div>
  </div>
</template>

<script setup>
import { ArrowLeft, ArrowRight } from '@element-plus/icons-vue'
import { useCalendarStore } from '@/stores/calendar'
import { useCalendar } from '@/composables/useCalendar'
import dayjs from 'dayjs'

const store = useCalendarStore()
const { cells, weekHeaders } = useCalendar()

function subscriptText(cell) {
  // 优先级：节假日 > 节气 > 农历
  if (cell.holiday) return cell.holiday
  if (cell.term) return cell.term
  return cell.lunar
}

function tooltipContent(cell) {
  const parts = [cell.date]
  if (cell.lunar) parts.push(`农历 ${cell.lunar}`)
  if (cell.holiday) parts.push(cell.holiday)
  if (cell.term && cell.term !== cell.holiday) parts.push(cell.term)
  if (cell.weekend) parts.push('周末')
  if (cell.eventCount > 0) parts.push(`${cell.eventCount} 个事件`)
  return parts.join(' · ')
}

function handleCellClick(cell) {
  if (store.isBusy) return
  store.fetchDayEvents(cell.date)
}
</script>

<style scoped>
.calendar {
  user-select: none;
}

.calendar-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 0;
}
.calendar-title {
  font-size: 18px;
  font-weight: 600;
  cursor: pointer;
}

.calendar-weekdays,
.calendar-grid {
  display: grid;
  grid-template-columns: repeat(7, 1fr);
  text-align: center;
}

.weekday-cell {
  padding: 8px 0;
  font-size: 13px;
  color: #909399;
}

/* ─── 日期格子 ─── */
.date-cell {
  position: relative;
  padding: 6px 2px 8px;
  cursor: pointer;
  border-radius: 8px;
  transition: background 0.15s;
  min-height: 52px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
}
.date-cell:hover {
  background: var(--el-fill-color-light);
}

/* ─── 日期数字 ─── */
.date-number {
  font-size: 15px;
  font-weight: 500;
  line-height: 1;
}
.other-month .date-number {
  color: #c0c4cc;
}

/* ─── 今天 ─── */
.is-today .date-number {
  background: var(--el-color-primary);
  color: #fff;
  border-radius: 50%;
  width: 28px;
  height: 28px;
  line-height: 28px;
  display: inline-block;
}

/* ─── 选中态 ─── */
.is-selected {
  background: var(--el-color-primary-light-9);
}

/* ─── 农历/节假日下标 ─── */
.date-sub {
  font-size: 11px;
  line-height: 1.2;
  color: #b0b5bd;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 100%;
  padding: 2px 2px 0;
  margin-top: 10px;
}

/* 节日高亮 */
.sub-holiday {
  color: #e74c3c;
  font-weight: 500;
}

/* 节气 */
.sub-term {
  color: #27ae60;
  font-weight: 500;
}

/* ─── 周末 ─── */
.is-weekend .date-number {
  color: #e67e22;
}

/* ─── 节日/节气格子底色 ─── */
.is-holiday {
  background: linear-gradient(135deg, #fff5f5 0%, #ffebeb 100%);
}
.is-holiday.is-selected {
  background: var(--el-color-primary-light-9);
}
.is-term {
  background: linear-gradient(135deg, #f0faf5 0%, #e8f5e9 100%);
}
.is-term.is-selected {
  background: var(--el-color-primary-light-9);
}

/* ─── 事件圆点 ─── */
.event-dots {
  display: flex;
  gap: 3px;
  margin-top: 2px;
}
.dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--el-color-primary);
}

/* 大屏 / 全屏：日历格子随之放大，避免整页空旷 */
@media (min-width: 1440px) {
  .date-cell {
    min-height: 78px;
    padding: 8px 4px 10px;
    gap: 3px;
  }
  .date-number {
    font-size: 16px;
  }
  .date-sub {
    font-size: 12px;
  }
  .weekday-cell {
    font-size: 14px;
    padding: 10px 0;
  }
  .event-dots {
    gap: 4px;
  }
  .dot {
    width: 6px;
    height: 6px;
  }
}
</style>
