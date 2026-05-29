# Day2 设计思路文档

> 范围：前端从零搭建到"语音添加事件"跑通
> 前置条件：Day1 后端全部 API 已可用（curl 验证通过）
> 产出：上午 — 页面可用、手动增删改查完成；下午 — 语音添加事件端到端跑通

---

## 上午（4h）：前端日历 + 事件列表 + 手动 CRUD

### 一、项目初始化

#### 1.1 脚手架

```bash
npm create vite@latest frontend -- --template vue
cd frontend
npm install
npm install element-plus @element-plus/icons-vue
npm install pinia axios
npm install dayjs          # 日期计算，比原生 Date 好用且体积小
```

**为什么用 dayjs 而非 date-fns 或 moment？**

moment 已停止维护且体积 200KB+。date-fns 是函数式 API，写日历格子需要大量日期计算（月初星期几、补齐前后月的灰色格子），链式调用比纯函数更直观。dayjs API 和 moment 几乎一样，但只有 2KB。

#### 1.2 项目结构

```
src/
├── api/
│   └── index.js          # Axios 实例 + 所有请求函数
├── composables/
│   ├── useCalendar.js    # 日历格子计算逻辑
│   └── useRecorder.js    # 录音逻辑（下午实现）
├── stores/
│   └── calendar.js       # Pinia 全局状态
├── components/
│   ├── CalendarGrid.vue  # 月历网格
│   ├── EventList.vue     # 事件列表
│   ├── EventForm.vue     # 添加/编辑弹窗
│   └── VoiceButton.vue   # 语音按钮（下午实现）
├── App.vue               # 根布局
└── main.js               # 入口
```

**为什么这么拆？**

原方案只提了"月历组件 + 事件列表 + 语音按钮"三块，但没有分离逻辑层和视图层。`composables/` 下放纯逻辑（日历计算、录音控制），`components/` 下放纯视图。好处是 `useCalendar.js` 可以在任何组件中复用，不和 CalendarGrid 的 DOM 结构耦合。

#### 1.3 入口配置

```javascript
// main.js

import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/dist/locale/zh-cn.mjs'  // 中文化
import 'element-plus/dist/index.css'
import App from './App.vue'

const app = createApp(App)
app.use(createPinia())
app.use(ElementPlus, { locale: zhCn })
app.mount('#app')
```

```javascript
// vite.config.js

import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    proxy: {
      // 开发时代理到后端，避免 CORS 问题
      '/api': 'http://127.0.0.1:8000',
      '/sse': 'http://127.0.0.1:8000',
    }
  }
})
```

**为什么用 Vite 代理而非只靠后端 CORS？**

两道保险。开发时 Vite 代理更稳（同源，不需要 preflight OPTIONS 请求）；生产部署时后端 CORS 兜底。代理规则只对 `/api` 和 `/sse` 前缀生效，不影响前端静态资源。

---

### 二、API 封装层

#### 2.1 设计原则

所有 HTTP 请求集中在一个文件，组件里只调函数名、不写 URL。接口变了只改一处。

```javascript
// api/index.js

import axios from 'axios'
import { ElMessage } from 'element-plus'

const http = axios.create({
  baseURL: '/api',
  timeout: 10000,
})

// ---- 响应拦截器：统一错误处理 ----
http.interceptors.response.use(
  (res) => {
    // 后端统一返回 { status, message, data }
    if (res.data.status === 'error') {
      ElMessage.error(res.data.message || '操作失败')
      return Promise.reject(res.data)
    }
    return res.data  // 直接返回 { status, message, data }
  },
  (err) => {
    // 网络错误 / 后端 4xx 5xx
    const msg = err.response?.data?.detail?.message || '网络异常，请稍后重试'
    ElMessage.error(msg)
    return Promise.reject(err)
  }
)

// ---- 事件接口 ----

/** 查某天事件 */
export const getEventsByDate = (date) =>
  http.get('/events', { params: { date } })

/** 查某月事件（日历标记用） */
export const getEventsByMonth = (year, month) =>
  http.get('/events', { params: { year, month } })

/** 创建事件 */
export const createEvent = (data) =>
  http.post('/events', data)

/** 修改事件 */
export const updateEvent = (id, data) =>
  http.put(`/events/${id}`, data)

/** 删除事件 */
export const deleteEvent = (id) =>
  http.delete(`/events/${id}`)

/** 搜索事件 */
export const searchEvents = (keyword, date) =>
  http.get('/events', { params: { keyword, date } })

// ---- 语音接口（下午用） ----

/** 上传音频 → 识别文字 */
export const recognizeVoice = (audioBlob) => {
  const form = new FormData()
  form.append('file', audioBlob, 'recording.webm')
  return http.post('/voice/recognize', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 30000,  // Whisper 识别可能比较慢
  })
}

/** 文字 → 意图 + 时间 + 标题 */
export const parseVoiceText = (text) =>
  http.post('/voice/parse', { text })
```

**为什么 `recognizeVoice` 超时设 30 秒？**

Whisper base 模型在 CPU 上处理 10 秒音频约需 5-15 秒（取决于机器性能）。加上录音上传时间，10 秒超时不够用。30 秒覆盖绝大多数场景，如果真超了说明机器跑不动，该提示用户换手动输入。

---

### 三、Pinia 状态管理

#### 3.1 为什么需要全局状态

日历和事件列表共享"当前选中日期"和"当前日期的事件列表"。语音按钮的状态（录音中/处理中/播报中）需要全局可见，因为录音时日历要禁止点击、事件列表要禁止操作。

如果不用 Pinia，这些数据只能通过 props/emit 层层传递，App.vue 会变成"状态中转站"，很快失控。

#### 3.2 实现

```javascript
// stores/calendar.js

import { defineStore } from 'pinia'
import { getEventsByDate, getEventsByMonth } from '@/api'
import dayjs from 'dayjs'

export const useCalendarStore = defineStore('calendar', {
  state: () => ({
    // ---- 日期状态 ----
    today: dayjs().format('YYYY-MM-DD'),
    selectedDate: dayjs().format('YYYY-MM-DD'),  // 当前选中的日期
    viewYear: dayjs().year(),                     // 日历视图的年
    viewMonth: dayjs().month() + 1,               // 日历视图的月（1-12）

    // ---- 事件数据 ----
    dayEvents: [],          // 选中日期的事件列表
    monthEvents: [],        // 当月所有事件（用于日历上标小圆点）

    // ---- UI 状态 ----
    loading: false,
    voiceState: 'idle',     // idle | recording | processing | speaking
    formVisible: false,     // 添加/编辑弹窗
    editingEvent: null,     // 正在编辑的事件（null 表示新建）
  }),

  getters: {
    /**
     * 计算每个日期有几个事件，用于日历格子上标圆点。
     * 返回: { "2026-06-01": 2, "2026-06-14": 1, ... }
     *
     * 设计决策：用 getter 而非在模板中 filter。
     * 日历有 42 个格子，每个格子 filter 一遍 monthEvents 是 O(42n)。
     * 预先算好 map 后每个格子 O(1) 查找。
     */
    eventCountMap(state) {
      const map = {}
      for (const e of state.monthEvents) {
        map[e.event_date] = (map[e.event_date] || 0) + 1
      }
      return map
    },

    /** 语音相关操作是否应该禁用 UI */
    isBusy(state) {
      return state.voiceState !== 'idle'
    },
  },

  actions: {
    // ---- 数据加载 ----

    async fetchDayEvents(date) {
      /**
       * 加载选中日期的事件。
       * 每次选中日期、增删改事件后都要调一次。
       */
      this.selectedDate = date
      this.loading = true
      try {
        const res = await getEventsByDate(date)
        this.dayEvents = res.data || []
      } catch {
        this.dayEvents = []
      } finally {
        this.loading = false
      }
    },

    async fetchMonthEvents() {
      /**
       * 加载当前视图月份的所有事件。
       * 切换月份时调用。
       *
       * 为什么不复用 dayEvents？
       * 日历视图需要整月数据标圆点，但事件列表只显示选中那天的。
       * 两个数据粒度不同，分开请求、分开缓存。
       */
      try {
        const res = await getEventsByMonth(this.viewYear, this.viewMonth)
        this.monthEvents = res.data || []
      } catch {
        this.monthEvents = []
      }
    },

    // ---- 视图导航 ----

    goToPrevMonth() {
      if (this.viewMonth === 1) {
        this.viewMonth = 12
        this.viewYear--
      } else {
        this.viewMonth--
      }
      this.fetchMonthEvents()
    },

    goToNextMonth() {
      if (this.viewMonth === 12) {
        this.viewMonth = 1
        this.viewYear++
      } else {
        this.viewMonth++
      }
      this.fetchMonthEvents()
    },

    goToToday() {
      const now = dayjs()
      this.viewYear = now.year()
      this.viewMonth = now.month() + 1
      this.fetchDayEvents(now.format('YYYY-MM-DD'))
      this.fetchMonthEvents()
    },

    // ---- 弹窗控制 ----

    openCreateForm(date = null) {
      this.editingEvent = null
      this.formVisible = true
      // 如果从日历格子点击进来，预填日期
      if (date) this.selectedDate = date
    },

    openEditForm(event) {
      this.editingEvent = { ...event }  // 浅拷贝，避免修改时污染列表
      this.formVisible = true
    },

    closeForm() {
      this.formVisible = false
      this.editingEvent = null
    },

    // ---- 语音状态 ----

    setVoiceState(state) {
      this.voiceState = state
    },
  },
})
```

---

### 四、日历组件

#### 4.1 格子计算逻辑

日历月视图固定 6 行 × 7 列 = 42 个格子。核心问题是：第一个格子是几号？最后一个格子是几号？

```javascript
// composables/useCalendar.js

import dayjs from 'dayjs'
import { computed } from 'vue'
import { useCalendarStore } from '@/stores/calendar'

export function useCalendar() {
  const store = useCalendarStore()

  /**
   * 生成 42 个日期格子。
   *
   * 算法：
   * 1. 算出本月 1 号是周几（0=周日，1=周一...）
   * 2. 往前补到周一（中国习惯周一开头）
   * 3. 从这个起始日连续填 42 天
   *
   * 每个格子的数据结构：
   * {
   *   date: "2026-06-01",   → 用于查询和 key
   *   day: 1,               → 格子上显示的数字
   *   isCurrentMonth: true, → 灰色 or 正常色
   *   isToday: false,       → 今天高亮
   *   isSelected: false,    → 选中态
   *   eventCount: 0,        → 圆点数量
   * }
   */
  const cells = computed(() => {
    const year = store.viewYear
    const month = store.viewMonth

    // 本月 1 号
    const firstDay = dayjs(`${year}-${String(month).padStart(2, '0')}-01`)
    // 周几（dayjs: 0=周日，转换为 0=周一 方便计算）
    let weekday = firstDay.day()  // 0-6, 0=Sunday
    weekday = weekday === 0 ? 6 : weekday - 1  // 转为 0=Mon

    // 日历起始日 = 1号往前推 weekday 天
    const startDate = firstDay.subtract(weekday, 'day')

    const result = []
    for (let i = 0; i < 42; i++) {
      const d = startDate.add(i, 'day')
      const dateStr = d.format('YYYY-MM-DD')
      result.push({
        date: dateStr,
        day: d.date(),
        isCurrentMonth: d.month() + 1 === month,
        isToday: dateStr === store.today,
        isSelected: dateStr === store.selectedDate,
        eventCount: store.eventCountMap[dateStr] || 0,
      })
    }
    return result
  })

  /** 星期表头 */
  const weekHeaders = ['一', '二', '三', '四', '五', '六', '日']

  return { cells, weekHeaders }
}
```

**为什么用 computed 而非方法？**

`cells` 依赖 `viewYear`、`viewMonth`、`selectedDate`、`eventCountMap` 四个响应式数据。用 `computed` 会自动缓存结果，只在依赖变化时重算。如果用方法，每次渲染都会重算 42 个格子。

#### 4.2 日历视图

```vue
<!-- components/CalendarGrid.vue -->

<template>
  <div class="calendar">
    <!-- 顶部导航 -->
    <div class="calendar-header">
      <el-button text @click="store.goToPrevMonth">
        <el-icon><ArrowLeft /></el-icon>
      </el-button>

      <span
        class="calendar-title"
        @click="store.goToToday"
        title="点击回到今天"
      >
        {{ store.viewYear }}年{{ store.viewMonth }}月
      </span>

      <el-button text @click="store.goToNextMonth">
        <el-icon><ArrowRight /></el-icon>
      </el-button>
    </div>

    <!-- 星期表头 -->
    <div class="calendar-weekdays">
      <div
        v-for="w in weekHeaders"
        :key="w"
        class="weekday-cell"
      >
        {{ w }}
      </div>
    </div>

    <!-- 日期格子 -->
    <div class="calendar-grid">
      <div
        v-for="cell in cells"
        :key="cell.date"
        class="date-cell"
        :class="{
          'other-month': !cell.isCurrentMonth,
          'is-today': cell.isToday,
          'is-selected': cell.isSelected,
        }"
        @click="handleCellClick(cell)"
      >
        <span class="date-number">{{ cell.day }}</span>

        <!-- 事件圆点指示器 -->
        <div v-if="cell.eventCount > 0" class="event-dots">
          <!--
            最多显示 3 个点。设计决策：
            不显示具体数字是因为格子空间有限，
            3 个点已经传达了"这天很忙"的信息。
          -->
          <span
            v-for="n in Math.min(cell.eventCount, 3)"
            :key="n"
            class="dot"
          />
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ArrowLeft, ArrowRight } from '@element-plus/icons-vue'
import { useCalendarStore } from '@/stores/calendar'
import { useCalendar } from '@/composables/useCalendar'

const store = useCalendarStore()
const { cells, weekHeaders } = useCalendar()

function handleCellClick(cell) {
  if (store.isBusy) return  // 语音处理中禁止操作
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

.date-cell {
  position: relative;
  padding: 10px 0;
  cursor: pointer;
  border-radius: 8px;
  transition: background 0.15s;
  min-height: 50px;
  display: flex;
  flex-direction: column;
  align-items: center;
}
.date-cell:hover {
  background: var(--el-fill-color-light);
}

.other-month .date-number {
  color: #c0c4cc;
}
.is-today .date-number {
  background: var(--el-color-primary);
  color: #fff;
  border-radius: 50%;
  width: 28px;
  height: 28px;
  line-height: 28px;
  display: inline-block;
}
.is-selected {
  background: var(--el-color-primary-light-9);
}

.event-dots {
  display: flex;
  gap: 3px;
  margin-top: 4px;
}
.dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--el-color-primary);
}
</style>
```

---

### 五、事件列表组件

#### 5.1 设计决策

列表需要同时支持三种操作：查看详情（展开描述）、编辑（打开弹窗）、删除（二次确认）。原方案只有"时间 + 标题 + 删除按钮"，缺少编辑入口。

列表按时间升序排列，已过期事件灰色显示但不隐藏（用户可能想回看）。

```vue
<!-- components/EventList.vue -->

<template>
  <div class="event-list">
    <!-- 日期标题 + 添加按钮 -->
    <div class="list-header">
      <span class="date-label">{{ formattedDate }}</span>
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

    <!-- 加载态 -->
    <div v-if="store.loading" class="list-empty">
      <el-icon class="is-loading"><Loading /></el-icon>
    </div>

    <!-- 空态 -->
    <div v-else-if="store.dayEvents.length === 0" class="list-empty">
      <p>当天暂无事件</p>
      <el-button text type="primary" @click="store.openCreateForm(store.selectedDate)">
        点击添加
      </el-button>
    </div>

    <!-- 事件卡片 -->
    <TransitionGroup v-else name="list" tag="div" class="event-cards">
      <div
        v-for="event in store.dayEvents"
        :key="event.id"
        class="event-card"
        :class="{ 'is-past': isPast(event) }"
      >
        <div class="event-main" @click="store.openEditForm(event)">
          <!-- 时间 -->
          <span class="event-time">{{ event.event_time }}</span>

          <!-- 标题 + 分类标签 -->
          <div class="event-info">
            <span class="event-title">{{ event.title }}</span>
            <el-tag
              v-if="event.category !== 'default'"
              size="small"
              type="info"
            >
              {{ event.category }}
            </el-tag>
          </div>

          <!-- 提醒状态 -->
          <el-icon v-if="event.reminder" class="reminder-icon" title="已开启提醒">
            <Bell />
          </el-icon>
        </div>

        <!-- 删除按钮（点击需二次确认） -->
        <el-popconfirm
          title="确定要删除这个事件吗？"
          confirm-button-text="删除"
          cancel-button-text="取消"
          @confirm="handleDelete(event.id)"
        >
          <template #reference>
            <el-button text type="danger" size="small" :icon="Delete" />
          </template>
        </el-popconfirm>
      </div>
    </TransitionGroup>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { Plus, Delete, Bell, Loading } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { useCalendarStore } from '@/stores/calendar'
import { deleteEvent } from '@/api'
import dayjs from 'dayjs'

const store = useCalendarStore()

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

async function handleDelete(id) {
  try {
    await deleteEvent(id)
    ElMessage.success('已删除')
    // 同时刷新日列表和月数据（圆点要更新）
    store.fetchDayEvents(store.selectedDate)
    store.fetchMonthEvents()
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
</style>
```

---

### 六、事件表单组件

#### 6.1 设计决策

同一个弹窗处理"新建"和"编辑"两种场景。区分方式：`store.editingEvent` 为 null 就是新建，否则是编辑。

表单校验放在前端做一次（即时反馈），后端 Pydantic 再做一次（安全保障）。两层校验规则一致。

```vue
<!-- components/EventForm.vue -->

<template>
  <el-dialog
    :model-value="store.formVisible"
    :title="isEdit ? '编辑事件' : '添加事件'"
    width="420px"
    @close="store.closeForm"
    :close-on-click-modal="false"
  >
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
      <el-button @click="store.closeForm">取消</el-button>
      <el-button type="primary" @click="handleSubmit" :loading="submitting">
        {{ isEdit ? '保存' : '添加' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, computed, watch, nextTick } from 'vue'
import { ElMessage } from 'element-plus'
import { useCalendarStore } from '@/stores/calendar'
import { createEvent, updateEvent } from '@/api'

const store = useCalendarStore()
const formRef = ref(null)
const titleInput = ref(null)
const submitting = ref(false)

const isEdit = computed(() => store.editingEvent !== null)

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

// 弹窗打开时：新建用默认值，编辑用已有数据
watch(() => store.formVisible, async (visible) => {
  if (visible) {
    if (store.editingEvent) {
      form.value = { ...store.editingEvent }
    } else {
      form.value = getDefaultForm()
    }
    await nextTick()
    titleInput.value?.focus()  // 打开弹窗自动聚焦标题
  }
})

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

async function handleSubmit() {
  // 先做前端校验
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    if (isEdit.value) {
      await updateEvent(store.editingEvent.id, form.value)
      ElMessage.success('已更新')
    } else {
      await createEvent(form.value)
      ElMessage.success('已添加')
    }
    store.closeForm()
    // 刷新列表和月数据
    store.fetchDayEvents(form.value.event_date)
    store.fetchMonthEvents()
  } catch {
    // 错误在拦截器中已处理
  } finally {
    submitting.value = false
  }
}
</script>
```

---

### 七、根布局

```vue
<!-- App.vue -->

<template>
  <div class="app-container">
    <header class="app-header">
      <h1 class="app-title">📅 语音日历</h1>
      <VoiceButton />
    </header>

    <main class="app-main">
      <!--
        布局：左日历 右列表，中间分割。
        窄屏时堆叠（日历在上，列表在下）。

        设计决策：不用 Element Plus 的 el-calendar。
        el-calendar 的 cell 自定义能力有限，
        不支持自定义圆点、不支持周一开头，
        自己写 grid 反而更可控。
      -->
      <section class="calendar-section">
        <CalendarGrid />
      </section>

      <section class="events-section">
        <EventList />
      </section>
    </main>

    <EventForm />
  </div>
</template>

<script setup>
import { onMounted } from 'vue'
import { useCalendarStore } from '@/stores/calendar'
import CalendarGrid from '@/components/CalendarGrid.vue'
import EventList from '@/components/EventList.vue'
import EventForm from '@/components/EventForm.vue'
import VoiceButton from '@/components/VoiceButton.vue'

const store = useCalendarStore()

onMounted(() => {
  store.fetchDayEvents(store.selectedDate)
  store.fetchMonthEvents()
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
```

#### 7.1 上午验证清单

手动验证以下流程：

```
1. 页面加载 → 日历显示当月，今天有蓝色圆圈，事件列表显示今天事件
2. 点击日历某天 → 该天高亮，事件列表切换到那天
3. 切换月份 → 日历刷新，有事件的天显示圆点
4. 点"年月"标题 → 回到今天
5. 点"添加" → 弹窗，日期预填为选中天，时间默认 09:00
6. 填写并提交 → 列表多出一条，日历格子多一个圆点
7. 点击事件卡片 → 弹窗变成编辑模式，显示已有数据
8. 修改标题并保存 → 列表即时更新
9. 点删除图标 → 弹出确认框 → 确认后消失，圆点同步更新
10. 连续快速操作 → 不出现请求堆积或数据不一致
```

---

## 下午（4h）：前端录音 + 后端 Whisper + 语音链路

### 八、录音模块

#### 8.1 技术选型

浏览器端录音用 `MediaRecorder` API，这是唯一不需要额外库的录音方案。

录音格式选 `audio/webm;codecs=opus`，原因有三：
- Chromium 和 Firefox 都原生支持，不需要 polyfill
- Opus 编码压缩率高，10 秒录音约 30-50KB，上传快
- Whisper 通过 ffmpeg 处理输入，支持 webm/opus

**不用 WAV 的原因：** WAV 是无压缩格式，10 秒 16kHz 单声道约 320KB，上传慢且没必要——Whisper 内部会重采样到 16kHz mono，上传前压缩过的 webm 解码后质量完全够用。

#### 8.2 实现

```javascript
// composables/useRecorder.js

import { ref } from 'vue'
import { useCalendarStore } from '@/stores/calendar'
import { recognizeVoice } from '@/api'
import { ElMessage } from 'element-plus'

/**
 * 录音组合式逻辑。
 *
 * 对外暴露：
 *   startRecording() - 开始录音
 *   stopRecording()  - 停止录音并返回识别结果
 *   cancelRecording() - 取消录音（不提交）
 *
 * 不直接操作 DOM，不依赖特定组件，可以在任何地方使用。
 */
export function useRecorder() {
  const store = useCalendarStore()

  let mediaRecorder = null
  let chunks = []
  let recordingStream = null

  // 录音时长限制
  let maxDurationTimer = null
  const MAX_DURATION = 15_000  // 15 秒

  async function startRecording() {
    // 状态守卫：防止重复触发
    if (store.voiceState !== 'idle') return

    try {
      recordingStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,       // 单声道
          sampleRate: 16000,     // Whisper 最佳采样率
          echoCancellation: true,
          noiseSuppression: true,
        }
      })
    } catch (err) {
      /**
       * getUserMedia 失败的常见原因：
       * - 用户拒绝授权 → 提示去设置里打开
       * - 没有麦克风 → 提示检查设备
       * - HTTP 页面 → 必须 HTTPS 或 localhost
       */
      if (err.name === 'NotAllowedError') {
        ElMessage.warning('请允许麦克风权限后重试')
      } else {
        ElMessage.error('无法访问麦克风，请检查设备')
      }
      return
    }

    chunks = []
    mediaRecorder = new MediaRecorder(recordingStream, {
      mimeType: getSupportedMimeType(),
    })

    mediaRecorder.ondataavailable = (e) => {
      if (e.data.size > 0) chunks.push(e.data)
    }

    mediaRecorder.start()
    store.setVoiceState('recording')

    // 超时自动停止
    maxDurationTimer = setTimeout(() => {
      if (store.voiceState === 'recording') {
        ElMessage.info('录音已达最长时间')
        stopRecording()
      }
    }, MAX_DURATION)
  }


  function stopRecording() {
    /**
     * 返回 Promise<{text, intent} | null>
     *
     * 流程：停止录音 → 合成 Blob → 上传后端 → 返回识别结果
     * 如果识别失败或为空，返回 null
     */
    return new Promise((resolve) => {
      if (!mediaRecorder || store.voiceState !== 'recording') {
        resolve(null)
        return
      }

      clearTimeout(maxDurationTimer)

      mediaRecorder.onstop = async () => {
        releaseStream()

        const blob = new Blob(chunks, { type: mediaRecorder.mimeType })

        // 过滤过短录音（< 0.3秒 大概率是误触）
        if (blob.size < 1000) {
          store.setVoiceState('idle')
          resolve(null)
          return
        }

        store.setVoiceState('processing')

        try {
          const res = await recognizeVoice(blob)
          const { text, intent } = res.data

          if (!text) {
            ElMessage.info('没有听到您说什么，请再试一次')
            store.setVoiceState('idle')
            resolve(null)
            return
          }

          resolve({ text, intent })
          // 注意：不在这里设 idle，由调用方决定后续流程
        } catch {
          store.setVoiceState('idle')
          resolve(null)
        }
      }

      mediaRecorder.stop()
    })
  }


  function cancelRecording() {
    clearTimeout(maxDurationTimer)
    if (mediaRecorder && mediaRecorder.state === 'recording') {
      mediaRecorder.stop()
    }
    releaseStream()
    chunks = []
    store.setVoiceState('idle')
  }


  function releaseStream() {
    /** 释放麦克风占用，否则浏览器会一直显示录音指示器 */
    if (recordingStream) {
      recordingStream.getTracks().forEach(t => t.stop())
      recordingStream = null
    }
  }


  function getSupportedMimeType() {
    /**
     * 浏览器兼容性处理。
     * Chrome 支持 webm/opus，Firefox 支持 webm/opus，
     * Safari 17+ 支持 webm，旧 Safari 只能用 mp4/aac。
     */
    const types = [
      'audio/webm;codecs=opus',
      'audio/webm',
      'audio/mp4',
    ]
    for (const t of types) {
      if (MediaRecorder.isTypeSupported(t)) return t
    }
    return ''  // 让浏览器自己选默认格式
  }

  return { startRecording, stopRecording, cancelRecording }
}
```

**关键设计点：**

`stopRecording` 返回 Promise 而非触发事件。调用方可以 `const result = await stopRecording()`，控制后续流程更直观。如果用事件，VoiceButton 要监听事件再分发，多一层间接。

`cancelRecording` 独立于 `stopRecording`。用户按住后滑走（移动端常见交互）应该取消而不是提交。

---

### 九、语音按钮组件

#### 9.1 状态机设计

```
                ┌──── 异常/超时(10s) ────┐
                ▼                         │
            ┌────────┐   按下   ┌───────────┐
            │  idle  │ ───────→ │ recording │
            └────────┘          └───────────┘
                ▲                     │ 松开
                │                     ▼
            ┌────────┐  完成   ┌──────────────┐
            │speaking│ ◀───── │  processing  │
            └────────┘         └──────────────┘
                │                     │
                │ 播完                │ 失败
                ▼                     ▼
            ┌────────┐          ┌────────┐
            │  idle  │          │  idle  │
            └────────┘          └────────┘
```

每个状态对应不同 UI：

| 状态 | 按钮外观 | 文字提示 | 其他组件 |
|------|----------|----------|----------|
| idle | 麦克风图标，默认色 | "按住说话" | 可操作 |
| recording | 红色脉动动画 | "松开结束" | 全部禁用 |
| processing | 旋转加载 | "识别中…" | 全部禁用 |
| speaking | 声波动画 | "播报中…" | 全部禁用 |

#### 9.2 实现

```vue
<!-- components/VoiceButton.vue -->

<template>
  <div class="voice-wrapper">
    <!-- 状态提示文字 -->
    <transition name="fade">
      <span v-if="hintText" class="voice-hint">{{ hintText }}</span>
    </transition>

    <!-- 按钮主体 -->
    <button
      class="voice-btn"
      :class="[`state-${store.voiceState}`]"
      :disabled="store.voiceState === 'processing' || store.voiceState === 'speaking'"
      @pointerdown.prevent="onPointerDown"
      @pointerup.prevent="onPointerUp"
      @pointerleave="onPointerLeave"
    >
      <!--
        用 pointer 事件而非 touch/mouse：
        pointer 事件统一了鼠标和触屏，不需要分别处理。
        .prevent 阻止默认行为（移动端长按弹出菜单）。
      -->

      <!-- idle 状态：麦克风图标 -->
      <svg v-if="store.voiceState === 'idle'"
           viewBox="0 0 24 24" class="btn-icon">
        <path d="M12 14a3 3 0 003-3V5a3 3 0 00-6 0v6a3 3 0 003 3z" fill="currentColor"/>
        <path d="M19 11a7 7 0 01-14 0" stroke="currentColor"
              stroke-width="2" fill="none" stroke-linecap="round"/>
        <line x1="12" y1="19" x2="12" y2="22"
              stroke="currentColor" stroke-width="2" stroke-linecap="round"/>
      </svg>

      <!-- recording 状态：脉动圆点 -->
      <span v-if="store.voiceState === 'recording'" class="pulse-dot" />

      <!-- processing 状态：旋转加载 -->
      <el-icon v-if="store.voiceState === 'processing'" class="is-loading" :size="22">
        <Loading />
      </el-icon>

      <!-- speaking 状态：声波 -->
      <span v-if="store.voiceState === 'speaking'" class="sound-wave">
        <span /><span /><span />
      </span>
    </button>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { Loading } from '@element-plus/icons-vue'
import { useCalendarStore } from '@/stores/calendar'
import { useRecorder } from '@/composables/useRecorder'
import { useVoicePipeline } from '@/composables/useVoicePipeline'

const store = useCalendarStore()
const { startRecording, stopRecording, cancelRecording } = useRecorder()
const { handleVoiceResult } = useVoicePipeline()

const hintText = computed(() => {
  const map = {
    idle: '',
    recording: '松开结束录音',
    processing: '识别中…',
    speaking: '播报中…',
  }
  return map[store.voiceState]
})

// ---- 交互逻辑 ----

let pointerActive = false

function onPointerDown() {
  if (store.voiceState !== 'idle') return
  pointerActive = true
  startRecording()
}

async function onPointerUp() {
  if (!pointerActive) return
  pointerActive = false

  const result = await stopRecording()
  if (result) {
    // 交给语音流水线处理（解析 → 确认 → 创建/查询/删除）
    await handleVoiceResult(result)
  }
  store.setVoiceState('idle')
}

function onPointerLeave() {
  /**
   * 手指滑出按钮 → 取消录音。
   * 移动端常见手势：按住说话，滑走取消。
   */
  if (pointerActive && store.voiceState === 'recording') {
    pointerActive = false
    cancelRecording()
  }
}
</script>

<style scoped>
.voice-wrapper {
  display: flex;
  align-items: center;
  gap: 10px;
}

.voice-hint {
  font-size: 13px;
  color: #909399;
  white-space: nowrap;
}

.voice-btn {
  width: 44px;
  height: 44px;
  border-radius: 50%;
  border: 2px solid var(--el-color-primary);
  background: #fff;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.2s;
  color: var(--el-color-primary);
}
.voice-btn:hover {
  background: var(--el-color-primary-light-9);
}

.btn-icon {
  width: 22px;
  height: 22px;
}

/* ---- recording 状态：红色 + 脉动 ---- */
.state-recording {
  border-color: #f56c6c;
  background: #f56c6c;
  animation: btn-pulse 1s ease-in-out infinite;
}
.pulse-dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #fff;
  animation: dot-blink 0.6s ease-in-out infinite alternate;
}
@keyframes btn-pulse {
  0%, 100% { box-shadow: 0 0 0 0 rgba(245, 108, 108, 0.4); }
  50%      { box-shadow: 0 0 0 12px rgba(245, 108, 108, 0); }
}
@keyframes dot-blink {
  from { opacity: 1; }
  to   { opacity: 0.3; }
}

/* ---- processing 状态 ---- */
.state-processing {
  border-color: #909399;
  cursor: wait;
}

/* ---- speaking 状态：声波动画 ---- */
.state-speaking {
  border-color: var(--el-color-success);
}
.sound-wave {
  display: flex;
  gap: 3px;
  align-items: center;
  height: 20px;
}
.sound-wave span {
  width: 3px;
  border-radius: 2px;
  background: var(--el-color-success);
  animation: wave 0.8s ease-in-out infinite;
}
.sound-wave span:nth-child(1) { height: 8px; animation-delay: 0s; }
.sound-wave span:nth-child(2) { height: 16px; animation-delay: 0.15s; }
.sound-wave span:nth-child(3) { height: 8px; animation-delay: 0.3s; }
@keyframes wave {
  0%, 100% { transform: scaleY(1); }
  50%      { transform: scaleY(0.4); }
}

/* ---- 提示文字过渡 ---- */
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.2s;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}
</style>
```

---

### 十、语音处理流水线

#### 10.1 为什么要独立成模块

语音按钮只负责"录音 → 拿到 {text, intent}"，后续的"解析时间 → 操作事件 → 播报反馈"是业务逻辑，不应该塞在按钮组件里。

独立成 `useVoicePipeline` 后：
- VoiceButton 保持简单（录音 + 状态展示）
- 流水线逻辑可以被其他入口复用（比如以后加文字输入框）
- 每个意图的处理逻辑可以独立测试

```javascript
// composables/useVoicePipeline.js

import { useCalendarStore } from '@/stores/calendar'
import {
  parseVoiceText, createEvent, searchEvents, deleteEvent
} from '@/api'
import { ElMessage, ElMessageBox } from 'element-plus'

/**
 * 语音结果处理流水线。
 *
 * 输入：{ text: "提醒我明天下午3点开会", intent: "add" }
 * 输出：完成事件操作 + 刷新 UI
 *
 * 每种意图的完整流程：
 *
 *   add:
 *     text → parse → 得到 {date, time, title}
 *     → 打开预填表单 → 用户确认 → 创建事件
 *
 *   query:
 *     text → parse → 得到 {date}
 *     → 跳转日历到该日 → 加载事件列表
 *
 *   delete:
 *     text → parse → 得到 {date, title}
 *     → 搜索匹配事件 → 用户确认 → 删除
 *
 *   update:
 *     暂不实现（Day3 上午），此处只做意图提示
 */

export function useVoicePipeline() {
  const store = useCalendarStore()

  async function handleVoiceResult({ text, intent }) {
    // 第一步：调后端解析
    let parsed
    try {
      const res = await parseVoiceText(text)
      parsed = res.data  // { intent, date, time, title, method }
    } catch {
      store.setVoiceState('idle')
      return
    }

    // 用后端返回的 intent（比前端初判更准，因为后端看到完整文本）
    const finalIntent = parsed.intent

    // 第二步：分发到对应处理器
    switch (finalIntent) {
      case 'add':
        await handleAdd(parsed)
        break
      case 'query':
        await handleQuery(parsed)
        break
      case 'delete':
        await handleDelete(parsed, text)
        break
      case 'update':
        ElMessage.info('语音修改功能将在后续版本支持，请手动编辑')
        break
    }
  }

  // ---- 添加事件 ----
  async function handleAdd(parsed) {
    /**
     * 不直接创建，而是打开预填表单让用户确认。
     *
     * 为什么要确认？
     * 语音识别和时间解析都可能出错。直接写入的话，
     * 用户说"明天"被识别成"每天"就会创建错误事件。
     * 确认步骤成本很低（看一眼 + 点一下），但能避免绝大多数错误。
     */
    store.editingEvent = null
    store.selectedDate = parsed.date
    store.formVisible = true

    // 在 store 中设置预填数据，EventForm 的 watch 会读取
    store._voicePrefill = {
      title: parsed.title || '',
      event_date: parsed.date,
      event_time: parsed.time || '09:00',
      description: '',
      category: 'default',
      reminder: true,
    }

    // 给用户一个来源提示
    const methodHint = {
      dateparser: '',
      festival: `（识别为${parsed.title || '节日'}）`,
      composite: '（已自动补全时间）',
    }
    const hint = methodHint[parsed.method] || ''
    if (hint) ElMessage.info(hint)
  }

  // ---- 查询事件 ----
  async function handleQuery(parsed) {
    if (!parsed.date) {
      ElMessage.warning('没有识别到日期，请说清楚要查哪天')
      return
    }

    // 切换到该日
    store.selectedDate = parsed.date
    await store.fetchDayEvents(parsed.date)

    // 反馈
    const count = store.dayEvents.length
    if (count === 0) {
      ElMessage.info('这天没有事件')
    } else {
      const titles = store.dayEvents.map(e => e.event_time + ' ' + e.title).join('、')
      ElMessage.success(`共 ${count} 个事件：${titles}`)
    }

    // 日历视图也跳过去
    const [y, m] = parsed.date.split('-')
    store.viewYear = parseInt(y)
    store.viewMonth = parseInt(m)
    store.fetchMonthEvents()
  }

  // ---- 删除事件 ----
  async function handleDelete(parsed, originalText) {
    if (!parsed.date) {
      ElMessage.warning('没有识别到日期')
      return
    }

    // 用标题关键词搜索
    const keyword = parsed.title || ''
    let candidates = []
    try {
      const res = await searchEvents(keyword, parsed.date)
      candidates = res.data || []
    } catch {
      return
    }

    if (candidates.length === 0) {
      ElMessage.warning('没有找到匹配的事件')
      return
    }

    if (candidates.length === 1) {
      // 唯一匹配 → 直接确认
      const event = candidates[0]
      try {
        await ElMessageBox.confirm(
          `要删除「${event.event_time} ${event.title}」吗？`,
          '确认删除',
          { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' }
        )
        await deleteEvent(event.id)
        ElMessage.success('已删除')
        store.fetchDayEvents(parsed.date)
        store.fetchMonthEvents()
      } catch {
        // 用户点了取消
      }
      return
    }

    // 多个匹配 → 列出让用户选
    /**
     * 设计决策：多匹配时不自动选"最相似的"。
     * 删除是破坏性操作，宁可多问一步也不要删错。
     */
    const listText = candidates
      .map((e, i) => `${i + 1}. ${e.event_time} ${e.title}`)
      .join('\n')

    ElMessage.warning({
      message: `找到多个匹配事件，请手动选择删除：\n${listText}`,
      duration: 5000,
    })
    // 同时跳转到该日期，用户可以在列表中手动删除
    store.selectedDate = parsed.date
    store.fetchDayEvents(parsed.date)
  }

  return { handleVoiceResult }
}
```

#### 10.2 语音预填与 EventForm 的衔接

EventForm 需要一个小改动，支持语音预填数据：

```javascript
// EventForm.vue 的 watch 中追加：
watch(() => store.formVisible, async (visible) => {
  if (visible) {
    if (store.editingEvent) {
      form.value = { ...store.editingEvent }
    } else if (store._voicePrefill) {
      // 语音识别的预填数据
      form.value = { ...store._voicePrefill }
      store._voicePrefill = null  // 用完即清
    } else {
      form.value = getDefaultForm()
    }
    await nextTick()
    titleInput.value?.focus()
  }
})
```

---

### 十一、后端 Whisper 适配

Day1 已定义了 `/api/voice/recognize` 接口，这里补充实现细节。

#### 11.1 模型加载策略

```python
# voice.py

import whisper
import tempfile
import os
from fastapi import UploadFile
from loguru import logger

_model = None

def _get_model():
    """
    懒加载 Whisper 模型。

    为什么懒加载而非启动时加载？
    Whisper base 模型约 140MB，加载需要 3-5 秒。
    如果启动时加载，每次改代码 uvicorn 热重载都要等。
    懒加载只在第一次语音请求时触发，开发体验更好。

    生产环境可以改为 lifespan 中预加载。
    """
    global _model
    if _model is None:
        logger.info("正在加载 Whisper 模型（首次请求，约需数秒）…")
        _model = whisper.load_model("base")
        logger.info("Whisper 模型加载完成")
    return _model


async def recognize(file: UploadFile) -> str:
    """
    接收上传的音频文件，返回识别文本。

    处理流程：
    1. 保存到临时文件（Whisper 需要文件路径输入）
    2. 调用 transcribe
    3. 删除临时文件
    4. 返回文本

    关于临时文件：
    不用内存 BytesIO 是因为 Whisper 内部调 ffmpeg 读取文件，
    ffmpeg 需要真实的文件路径或可 seek 的文件描述符。
    """
    audio_bytes = await file.read()

    # 保留原始扩展名，让 ffmpeg 正确识别格式
    suffix = _guess_suffix(file.filename)
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    try:
        tmp.write(audio_bytes)
        tmp.close()

        model = _get_model()
        result = model.transcribe(
            tmp.name,
            language="zh",           # 锁定中文，加速解码
            fp16=False,              # CPU 模式必须关闭 fp16
            initial_prompt="这是一段中文语音日历指令。",
            # ↑ 引导词提高中文识别准确率
        )

        text = result["text"].strip()
        logger.info(f"识别结果: '{text}'")
        return text

    except Exception as e:
        logger.error(f"Whisper 识别失败: {e}")
        return ""

    finally:
        os.unlink(tmp.name)  # 清理临时文件


def _guess_suffix(filename: str) -> str:
    if filename and '.' in filename:
        return '.' + filename.rsplit('.', 1)[-1]
    return '.webm'  # 默认
```

**`initial_prompt` 的作用：**

Whisper 的 initial_prompt 相当于给模型一个上下文提示。设置为"中文语音日历指令"后，模型会倾向于输出中文日历相关的词汇，减少把"三点"识别成"three o'clock"的概率。这是 Whisper 官方推荐的提升特定领域准确率的技巧。

#### 11.2 性能预估

| 音频长度 | CPU 耗时（base 模型） | 内存 |
|----------|----------------------|------|
| 3 秒 | 1-3 秒 | ~500MB |
| 10 秒 | 4-10 秒 | ~500MB |
| 15 秒 | 6-15 秒 | ~500MB |

如果目标机器性能不足，可以换 `tiny` 模型（体积 39MB，速度快一倍，准确率略低）。只需改一处：`whisper.load_model("tiny")`。

---

### 十二、端到端验证

#### 12.1 语音添加事件全流程

```
1. 页面加载，语音按钮显示麦克风图标，状态 idle
2. 按住按钮 → 按钮变红脉动，提示"松开结束录音"
3. 说"提醒我后天下午三点开会"
4. 松开 → 按钮变灰旋转，提示"识别中…"
5. 2-5秒后，弹出事件表单：
     标题 = "开会"
     日期 = 后天的日期
     时间 = 15:00
     提醒 = 开启
6. 确认 → 事件列表多一条，日历圆点更新
```

#### 12.2 异常场景验证

| 场景 | 预期行为 |
|------|----------|
| 按住 < 0.3秒松开 | 不提交，回到 idle |
| 按住滑出按钮 | 取消录音，回到 idle |
| 说了但 Whisper 没识别出内容 | 提示"没有听到"，回到 idle |
| 识别出文字但时间解析失败 | 提示"无法识别时间"，回到 idle |
| 录音超过 15 秒 | 自动停止并提交 |
| 处理中点击日历 | 日历不响应（isBusy 禁用） |
| 后端未启动 | 网络错误提示，回到 idle |
| 第一次语音请求 | 稍慢（模型加载），后续正常 |

#### 12.3 Day2 完成标志

上午结束：
- 页面可访问，日历和事件列表正常显示
- 手动增删改查全部跑通
- 切换月份、选中日期、圆点标记正常
- Element Plus 中文化生效

下午结束：
- 语音按钮四状态切换正常
- 按住录音 → 松开 → 识别 → 弹出预填表单 → 确认创建，全流程跑通
- 语音查询能跳转到对应日期并显示事件
- 语音删除能找到匹配事件并二次确认
- 异常场景全部有兜底处理，不会卡死在某个状态
