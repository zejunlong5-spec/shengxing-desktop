# Day2 设计思路文档（修订版）

> 📌 **历史设计留档（非当前操作手册）**：本文记录 Day2 阶段的前端与语音方案，当前已升级为 Electron 桌宠、Sherpa-ONNX 唤醒、faster-whisper/Vosk 多后端 ASR 与 Agent 工具调用。现状以 [README.md](README.md) 和源码为准。

> 范围：前端从零搭建到"语音添加事件"跑通
> 前置条件：Day1 后端全部 API 已可用（curl 验证通过）
> 产出：上午 — 页面可用、手动增删改查完成；下午 — 语音四种意图（add/query/delete/update）端到端跑通
>
> **修订说明（相对原 Day2 草稿）**
> - 适配 Day1 的嵌套 ParseResult 结构（`{intent, add, query, delete, update, ...}`）
> - 对接 Day1 的语音识别响应（`action` 三分支 + `confidence` + `warning`）
> - 删除原"后端 Whisper 适配"章节（Day1 已用三层降级链 + 预校验替代）
> - 新增 `RecognitionConfirm` 组件，处理低置信度需用户确认的场景
> - 补全 `update` 意图的语音流水线（Day1 后端已支持，无需推迟）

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
│   └── index.js              # Axios 实例 + 所有请求函数
├── composables/
│   ├── useCalendar.js        # 日历格子计算逻辑
│   ├── useRecorder.js        # 录音逻辑（下午实现）
│   └── useVoicePipeline.js   # 语音结果处理流水线（下午实现）
├── stores/
│   └── calendar.js           # Pinia 全局状态
├── components/
│   ├── CalendarGrid.vue      # 月历网格
│   ├── EventList.vue         # 事件列表
│   ├── EventForm.vue         # 添加/编辑弹窗
│   ├── RecognitionConfirm.vue # [新增] 低置信度识别文本确认框
│   └── VoiceButton.vue       # 语音按钮（下午实现）
├── App.vue                   # 根布局
└── main.js                   # 入口
```

**为什么这么拆？**

原方案只提了"月历组件 + 事件列表 + 语音按钮"三块，但没有分离逻辑层和视图层。`composables/` 下放纯逻辑（日历计算、录音控制、语音流水线），`components/` 下放纯视图。好处是 `useCalendar.js` 可以在任何组件中复用，不和 CalendarGrid 的 DOM 结构耦合。

`RecognitionConfirm.vue` 是新增组件，专门处理 Day1 后端返回的 `action: "confirm_required"` 场景——识别出文字但置信度偏低时，弹一个可编辑的文本框让用户确认或修改再继续。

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
    // 网络错误 / 后端 4xx 5xx（HTTPException detail）
    const msg = err.response?.data?.detail?.message
             || err.response?.data?.message
             || '网络异常，请稍后重试'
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

/** 搜索事件（按关键词，可选附加日期） */
export const searchEvents = (keyword, date) =>
  http.get('/events', { params: { keyword, date } })

// ---- 语音接口（下午用） ----

/**
 * 上传音频 → 识别文字
 *
 * 响应 data 字段（Day1 RecognizeResponse）：
 *   text          string  识别文本（可能为空字符串）
 *   confidence    number  置信度 0–1
 *   model_used    string  small / base / tiny / none
 *   fallback_used boolean 是否触发了模型降级
 *   warning       string? 需展示给用户的提示（如"置信度偏低"）
 *   action        string  proceed | confirm_required | manual_input
 *   intent        string? 仅 action=proceed 时有值（粗判意图）
 */
export const recognizeVoice = (audioBlob) => {
  const form = new FormData()
  form.append('file', audioBlob, 'recording.webm')
  return http.post('/voice/recognize', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 30000,  // Whisper 识别可能比较慢
  })
}

/**
 * 文字 → 结构化意图
 *
 * 响应 data 字段（Day1 ParseResult）：
 *   intent     "add" | "query" | "delete" | "update"
 *   add        { date, time, title, description }     仅 intent=add 时非空
 *   query      { start_date, end_date, keyword }      仅 intent=query 时非空
 *   delete     { date, keyword }                       仅 intent=delete 时非空
 *   update     { search_date, keyword, new_date, new_time, new_title }
 *   confidence number  0–1
 *   ambiguity  string? 歧义说明（如"未指定具体年份"）
 *   method     "llm" | "fallback"
 *
 * 注意：后端嵌套结构，前端要根据 intent 取对应子对象。
 */
export const parseVoiceText = (text) =>
  http.post('/voice/parse', { text })
```

**为什么 `recognizeVoice` 超时设 30 秒？**

Whisper small/base 模型在 CPU 上处理 10 秒音频约需 5-15 秒（取决于机器性能）。Day1 用了三层降级链，最坏情况要跑三个模型，加上录音上传时间，10 秒超时不够用。30 秒覆盖绝大多数场景，如果真超了说明机器跑不动，该提示用户换手动输入。

**为什么把后端返回的字段都列在注释里？**

前端代码会反复用到 `res.data.action`、`res.data.add.title` 这种深层字段。在调用处写注释来回查文档很慢，集中在 `api/index.js` 一处，IDE 跳转过来就能看到字段说明，对开发体验影响很大。

---

### 三、Pinia 状态管理

#### 3.1 为什么需要全局状态

日历和事件列表共享"当前选中日期"和"当前日期的事件列表"。语音按钮的状态（录音中/处理中/播报中）需要全局可见，因为录音时日历要禁止点击、事件列表要禁止操作。

此外，识别确认弹窗（低置信度场景）需要在 VoiceButton 触发、在另一个组件 RecognitionConfirm 中渲染——典型的跨组件状态。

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
    voicePrefill: null,     // 语音预填数据（供 EventForm 读取后清空）

    // ---- 语音识别确认（Day1 action=confirm_required 时用） ----
    confirmVisible: false,
    pendingRecognition: null,  // { text, confidence, warning }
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
      return state.voiceState !== 'idle' || state.confirmVisible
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
      this.voicePrefill = null
      this.formVisible = true
      // 如果从日历格子点击进来，预填日期
      if (date) this.selectedDate = date
    },

    openEditForm(event) {
      this.editingEvent = { ...event }  // 浅拷贝，避免修改时污染列表
      this.voicePrefill = null
      this.formVisible = true
    },

    /** 语音添加：用解析得到的字段预填 EventForm */
    openVoiceForm(prefill) {
      this.editingEvent = null
      this.voicePrefill = prefill
      this.selectedDate = prefill.event_date
      this.formVisible = true
    },

    /** 语音修改：以编辑模式打开 EventForm，并预填新值 */
    openVoiceUpdateForm(event, newFields) {
      this.editingEvent = { ...event, ...newFields }
      this.voicePrefill = null
      this.formVisible = true
    },

    closeForm() {
      this.formVisible = false
      this.editingEvent = null
      this.voicePrefill = null
    },

    // ---- 语音状态 ----

    setVoiceState(state) {
      this.voiceState = state
    },

    /** 弹出识别文本确认框（action=confirm_required） */
    openRecognitionConfirm(recognition) {
      this.pendingRecognition = recognition
      this.confirmVisible = true
    },

    closeRecognitionConfirm() {
      this.confirmVisible = false
      this.pendingRecognition = null
    },
  },
})
```

**为什么 `voicePrefill` 和 `editingEvent` 都放 store 而不是用事件传递？**

EventForm 是被 App.vue 挂载的，触发预填的代码可能在 VoiceButton 内或 useVoicePipeline 内——这是典型的"远房组件通信"，跨好几层。Pinia 把状态拍平后，任意位置都能 `store.openVoiceForm(...)`，调用方完全不需要知道 EventForm 在哪儿。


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

同一个弹窗处理"新建"、"编辑"、"语音预填"三种场景。区分方式：
- `store.editingEvent` 非 null → 编辑模式
- `store.voicePrefill` 非 null → 语音预填新建
- 都为 null → 默认新建

表单校验放在前端做一次（即时反馈），后端 Pydantic 再做一次（安全保障）。两层校验规则一致。

```vue
<!-- components/EventForm.vue -->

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
watch(() => store.formVisible, async (visible) => {
  if (visible) {
    if (store.editingEvent) {
      form.value = { ...store.editingEvent }
    } else if (store.voicePrefill) {
      form.value = { ...store.voicePrefill }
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

**为什么去掉了原 Day2 中通过 `store._voicePrefill` 临时下划线字段传值的写法？**

下划线开头的属性表示"私有"，但放在 Pinia state 之外（直接挂在 store 实例上）破坏了响应式追踪，且容易在 DevTools 里看漏。改成正式的 `voicePrefill` state 字段，访问方式一致、可追踪、可在 DevTools 中查看。

---

### 七、根布局

```vue
<!-- App.vue -->

<template>
  <div class="app-container">
    <header class="app-header">
      <h1 class="app-title">📅 声行</h1>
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
    <RecognitionConfirm />
  </div>
</template>

<script setup>
import { onMounted } from 'vue'
import { useCalendarStore } from '@/stores/calendar'
import CalendarGrid from '@/components/CalendarGrid.vue'
import EventList from '@/components/EventList.vue'
import EventForm from '@/components/EventForm.vue'
import RecognitionConfirm from '@/components/RecognitionConfirm.vue'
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

## 下午（4h）：前端录音 + 与 Day1 后端对接 + 语音四意图链路

> **关键变化（相对原 Day2 草稿）**：
> 删除"后端 Whisper 适配"章节——Day1 已用三层降级链 (`small→base→tiny`) +
> `voice_validator` 预校验 + `_calc_confidence` 置信度评分取代了简单的单模型加载。
> 本节专注前端如何对接 Day1 已经实现的 `/voice/recognize` 和 `/voice/parse` 两个接口。

### 八、录音模块

#### 8.1 技术选型

浏览器端录音用 `MediaRecorder` API，这是唯一不需要额外库的录音方案。

录音格式选 `audio/webm;codecs=opus`，原因有三：
- Chromium 和 Firefox 都原生支持，不需要 polyfill
- Opus 编码压缩率高，10 秒录音约 30-50KB，上传快
- Whisper 通过 ffmpeg 处理输入，支持 webm/opus
- Day1 的 `voice_validator.py` 已在 `FORMAT_MAP` 中显式声明支持 `audio/webm`

**不用 WAV 的原因：** WAV 是无压缩格式，10 秒 16kHz 单声道约 320KB，上传慢且没必要——Whisper 内部会重采样到 16kHz mono，上传前压缩过的 webm 解码后质量完全够用。

**与 Day1 voice_validator 的契约：**

| 维度 | Day1 阈值 | 前端配合 |
|------|----------|---------|
| 最短时长 | 300 ms | 前端 < 0.3 秒不提交（双层保险） |
| 最长时长 | 60 秒 | 前端 15 秒自动停止 |
| 静音检测 | < -50dBFS 的非静音段需 ≥ 250ms | 前端无需关心 |
| 格式 | webm/ogg/wav/mp4/m4a/mp3/flac | 前端用 webm |

#### 8.2 实现

```javascript
// composables/useRecorder.js

import { useCalendarStore } from '@/stores/calendar'
import { recognizeVoice } from '@/api'
import { ElMessage } from 'element-plus'

/**
 * 录音组合式逻辑。
 *
 * 对外暴露：
 *   startRecording()   - 开始录音
 *   stopRecording()    - 停止录音并返回完整识别结果（含 action 等）
 *   cancelRecording()  - 取消录音（不提交）
 *
 * 重要变化（相对原 Day2 草稿）：
 *   stopRecording 返回的是 Day1 RecognizeResponse 全量字段，
 *   而不是只挑 {text, intent}。原因是上层 VoiceButton 需要
 *   根据 action（proceed/confirm_required/manual_input）走不同分支。
 */
export function useRecorder() {
  const store = useCalendarStore()

  let mediaRecorder = null
  let chunks = []
  let recordingStream = null

  // 录音时长限制
  let maxDurationTimer = null
  const MAX_DURATION = 15_000  // 15 秒，留 45 秒给 Day1 voice_validator 的上限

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
     * 返回 Promise<RecognizeResponse | null>
     *
     * 流程：停止录音 → 合成 Blob → 上传后端 → 返回完整识别结果
     *
     * 返回值是 Day1 后端的完整字段：
     *   { text, confidence, model_used, fallback_used,
     *     warning, action, intent }
     *
     * 如果上传失败或录音异常，返回 null（让上层决定 UI 提示）。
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

        // 过滤过短录音（< 0.3秒 大概率是误触，与 Day1 voice_validator 一致）
        if (blob.size < 1000) {
          store.setVoiceState('idle')
          resolve(null)
          return
        }

        store.setVoiceState('processing')

        try {
          const res = await recognizeVoice(blob)
          // 整个 data 透传给上层，不在这里挑字段
          resolve(res.data)
          // 注意：不在这里切 idle，由调用方根据 action 决定后续流程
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
     * Chrome/Firefox 支持 webm/opus，
     * Safari 17+ 支持 webm，旧 Safari 只能用 mp4/aac。
     * 这四种格式都在 Day1 voice_validator 的 FORMAT_MAP 中。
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

`stopRecording` 返回的是 Day1 后端原始响应（`RecognizeResponse`），而非简化的 `{text, intent}`。这是相对原 Day2 草稿的核心改动——只有拿到 `action`、`confidence`、`warning` 这些字段，上层 VoiceButton 才能正确分流到"直接处理 / 弹确认框 / 提示手动输入"三条路径。

`cancelRecording` 独立于 `stopRecording`。用户按住后滑走（移动端常见交互）应该取消而不是提交。

---

### 九、识别文本确认组件（新增）

#### 9.1 为什么需要这个组件

Day1 后端返回的 `action` 有三种：

| action | 触发条件 | 前端处理 |
|--------|---------|---------|
| `proceed` | confidence ≥ 0.65 | 直接进入解析+处理流水线 |
| `confirm_required` | 0.40 ≤ confidence < 0.65 | **弹文本框让用户确认/修改** |
| `manual_input` | confidence < 0.40 或识别失败 | 提示用户手动输入 |

原 Day2 草稿完全没有处理 `confirm_required` 这条路径。但 Day1 的置信度评分综合了 Whisper 的 `avg_logprob` 和 `no_speech_prob`，在嘈杂环境或方言场景下 0.40-0.65 区间命中率不低，必须有兜底 UI。

#### 9.2 实现

```vue
<!-- components/RecognitionConfirm.vue -->

<template>
  <el-dialog
    :model-value="store.confirmVisible"
    title="确认识别内容"
    width="420px"
    @close="onCancel"
    :close-on-click-modal="false"
  >
    <!--
      置信度偏低时显示警告条。
      Day1 warning 字段在 confidence < 0.65 时会带文本提示。
    -->
    <el-alert
      v-if="warning"
      :title="warning"
      type="warning"
      :closable="false"
      show-icon
      style="margin-bottom: 12px"
    />

    <p class="confirm-hint">请确认或修改下方文本，再继续：</p>

    <el-input
      v-model="editedText"
      type="textarea"
      :rows="3"
      maxlength="500"
      show-word-limit
      ref="textInput"
    />

    <div class="confirm-meta" v-if="confidence !== null">
      识别置信度：{{ (confidence * 100).toFixed(0) }}%
    </div>

    <template #footer>
      <el-button @click="onCancel">取消</el-button>
      <el-button type="primary" @click="onConfirm" :disabled="!editedText.trim()">
        确认并继续
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, computed, watch, nextTick } from 'vue'
import { useCalendarStore } from '@/stores/calendar'
import { useVoicePipeline } from '@/composables/useVoicePipeline'

const store = useCalendarStore()
const { handleVoiceText } = useVoicePipeline()

const textInput = ref(null)
const editedText = ref('')

const warning = computed(() => store.pendingRecognition?.warning)
const confidence = computed(() => store.pendingRecognition?.confidence ?? null)

// 弹窗打开时填入待确认文本，并自动聚焦
watch(() => store.confirmVisible, async (visible) => {
  if (visible) {
    editedText.value = store.pendingRecognition?.text || ''
    await nextTick()
    textInput.value?.focus()
  }
})

function onCancel() {
  store.closeRecognitionConfirm()
  store.setVoiceState('idle')
}

async function onConfirm() {
  const text = editedText.value.trim()
  if (!text) return
  store.closeRecognitionConfirm()
  // 用户确认后的文本进入正常流水线
  await handleVoiceText(text)
  store.setVoiceState('idle')
}
</script>

<style scoped>
.confirm-hint {
  margin: 0 0 8px;
  font-size: 14px;
  color: #606266;
}
.confirm-meta {
  margin-top: 8px;
  font-size: 12px;
  color: #909399;
  text-align: right;
}
</style>
```

**为什么不让用户在确认框里直接选择意图（add/query/delete）？**

意图判断是 `/voice/parse` 的工作（LLM 主路径），前端只负责"把对的文本送过去"。让用户选意图反而违背了语音交互"少操作"的初衷——用户的负担应该是"文本对不对"这一个判断，不是"对了之后又要点一次按钮"。

---

### 十、语音按钮组件

#### 10.1 状态机设计

```
                ┌──── 异常/超时(15s) ────┐
                ▼                         │
            ┌────────┐   按下   ┌───────────┐
            │  idle  │ ───────→ │ recording │
            └────────┘          └───────────┘
                ▲                     │ 松开
                │                     ▼
            ┌────────┐  完成   ┌──────────────┐
            │speaking│ ◀───── │  processing  │
            └────────┘         └──────┬───────┘
                │                     │ 按 action 分发
                │ 播完          ┌─────┼───────────┐
                ▼               ▼     ▼           ▼
            ┌────────┐    proceed  confirm   manual
            │  idle  │     →pipe   →弹窗     →提示
            └────────┘
```

每个状态对应不同 UI：

| 状态 | 按钮外观 | 文字提示 | 其他组件 |
|------|----------|----------|----------|
| idle | 麦克风图标，默认色 | "按住说话" | 可操作 |
| recording | 红色脉动动画 | "松开结束" | 全部禁用 |
| processing | 旋转加载 | "识别中…" | 全部禁用 |
| speaking | 声波动画 | "播报中…" | 全部禁用 |

#### 10.2 实现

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
import { ElMessage } from 'element-plus'
import { useCalendarStore } from '@/stores/calendar'
import { useRecorder } from '@/composables/useRecorder'
import { useVoicePipeline } from '@/composables/useVoicePipeline'

const store = useCalendarStore()
const { startRecording, stopRecording, cancelRecording } = useRecorder()
const { handleVoiceText } = useVoicePipeline()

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

  const recognition = await stopRecording()
  if (!recognition) {
    // 录音失败或为空，stopRecording 内部已切回 idle
    return
  }

  // 按 Day1 action 分发
  await dispatchByAction(recognition)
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

/**
 * 根据 Day1 后端返回的 action 分流：
 *   proceed          → 直接进入解析+处理流水线
 *   confirm_required → 弹文本框让用户确认
 *   manual_input     → 提示用户手动输入
 */
async function dispatchByAction(rec) {
  const { text, action, warning } = rec

  if (action === 'manual_input' || !text) {
    ElMessage.warning(warning || '没有听清，请手动输入或重新录制')
    store.setVoiceState('idle')
    return
  }

  if (action === 'confirm_required') {
    // 交给 RecognitionConfirm 组件处理
    store.openRecognitionConfirm(rec)
    // 注意：保持 voiceState=processing 直到用户确认或取消
    // （RecognitionConfirm 的回调会切回 idle）
    return
  }

  // action === 'proceed'
  if (warning) ElMessage.info(warning)  // 偶尔置信度刚过线时也给提示
  await handleVoiceText(text)
  store.setVoiceState('idle')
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

**为什么把 dispatchByAction 留在 VoiceButton 而非 useVoicePipeline？**

`action` 是识别层的概念，`useVoicePipeline` 是处理"已识别+已确认的文本"的逻辑，二者职责清晰。按 action 选择"直接处理 / 弹确认框 / 提示用户" 这个决策依赖 UI 组件（要打开弹窗、显示 toast），放在按钮组件里更直观。


---

### 十一、语音处理流水线

#### 11.1 为什么要独立成模块

语音按钮只负责"录音 → 拿到识别结果 → 按 action 分流"，后续的"解析意图 → 操作事件 → 反馈"是业务逻辑，不应该塞在按钮组件里。

RecognitionConfirm 组件在用户确认低置信度文本后，也要走同一套处理逻辑——独立成 composable 才能复用。

独立成 `useVoicePipeline` 后：
- VoiceButton 保持简单（录音 + action 分流）
- 流水线逻辑可以被其他入口复用（VoiceButton 直通 / RecognitionConfirm 确认后 / 未来的文字输入框）
- 每个意图的处理逻辑可以独立测试

#### 11.2 实现

```javascript
// composables/useVoicePipeline.js

import { useCalendarStore } from '@/stores/calendar'
import {
  parseVoiceText, searchEvents, deleteEvent, updateEvent
} from '@/api'
import { ElMessage, ElMessageBox } from 'element-plus'

/**
 * 语音结果处理流水线。
 *
 * 入口：handleVoiceText(text)
 *   text 为已经过用户确认（或置信度足够高）的识别文本。
 *
 * 输出：完成事件操作 + 刷新 UI
 *
 * 重要变化（相对原 Day2 草稿）：
 *   1. 适配 Day1 嵌套 ParseResult：从 parsed.add / parsed.query /
 *      parsed.delete / parsed.update 取子对象，而非扁平字段。
 *   2. 增加 update 意图处理（Day1 后端已支持）。
 *   3. method 字段值为 "llm" / "fallback"（而非原草稿写错的
 *      "dateparser/festival/composite"）。
 *
 * 各意图完整流程：
 *
 *   add:
 *     text → parse → 得到 parsed.add = {date, time, title, description}
 *     → 打开预填表单 → 用户确认 → 创建事件
 *
 *   query:
 *     text → parse → 得到 parsed.query = {start_date, end_date, keyword}
 *     → 跳转日历到该日 → 加载事件列表 → toast 提示
 *
 *   delete:
 *     text → parse → 得到 parsed.delete = {date, keyword}
 *     → 搜索匹配事件 → 用户确认 → 删除
 *
 *   update:
 *     text → parse → 得到 parsed.update = {search_date, keyword,
 *                                          new_date, new_time, new_title}
 *     → 搜索原事件 → 打开编辑表单预填新值 → 用户确认 → 更新
 */

export function useVoicePipeline() {
  const store = useCalendarStore()

  /**
   * 主入口：接收已确认的文本，调后端解析后按意图分发。
   */
  async function handleVoiceText(text) {
    if (!text) return

    // 第一步：调后端 LLM 解析（fallback 由后端内部完成）
    let parsed
    try {
      const res = await parseVoiceText(text)
      parsed = res.data
    } catch {
      // 拦截器已弹错误提示
      return
    }

    // method=llm 是主路径，fallback 是降级路径
    // 降级路径置信度通常较低，给用户一个隐式提示
    if (parsed.method === 'fallback') {
      ElMessage.info('已使用本地解析，建议核对预填信息')
    }

    // 后端识别到的歧义（如"3号"未指定月份）
    if (parsed.ambiguity) {
      ElMessage.warning(parsed.ambiguity)
    }

    // 第二步：按 intent 分发到对应处理器
    switch (parsed.intent) {
      case 'add':    return handleAdd(parsed.add)
      case 'query':  return handleQuery(parsed.query)
      case 'delete': return handleDelete(parsed.delete)
      case 'update': return handleUpdate(parsed.update)
      default:
        ElMessage.warning('无法识别您的意图，请换种说法')
    }
  }

  // ---- 添加事件 ----
  async function handleAdd(add) {
    /**
     * 不直接创建，而是打开预填表单让用户确认。
     *
     * 为什么要确认？
     * 即便 Day1 用了 LLM 解析，时间和标题仍可能有偏差
     * （如"开会"识别为"开门"）。确认步骤成本很低
     * （看一眼 + 点一下），但能避免绝大多数错误。
     */
    if (!add || !add.date) {
      ElMessage.warning('没有识别到具体日期，请说得更清楚')
      return
    }

    store.openVoiceForm({
      title: add.title || '',
      event_date: add.date,
      event_time: add.time || '09:00',
      description: add.description || '',
      category: 'default',
      reminder: true,
    })
  }

  // ---- 查询事件 ----
  async function handleQuery(query) {
    if (!query) {
      ElMessage.warning('查询参数解析失败')
      return
    }

    // Day1 query 字段是 start_date / end_date / keyword
    // 优先用 start_date 作为跳转日期
    const targetDate = query.start_date
    if (!targetDate) {
      // 关键词查询（无日期）
      if (query.keyword) {
        try {
          const res = await searchEvents(query.keyword)
          const list = res.data || []
          if (list.length === 0) {
            ElMessage.info(`没有找到包含「${query.keyword}」的事件`)
          } else {
            ElMessage.success(`找到 ${list.length} 个相关事件`)
            // 跳转到第一条所在日期
            const first = list[0]
            store.selectedDate = first.event_date
            const [y, m] = first.event_date.split('-')
            store.viewYear = parseInt(y)
            store.viewMonth = parseInt(m)
            await store.fetchMonthEvents()
            await store.fetchDayEvents(first.event_date)
          }
        } catch {
          // 拦截器已处理
        }
        return
      }
      ElMessage.warning('没有识别到查询条件')
      return
    }

    // 切换到该日并加载
    await store.fetchDayEvents(targetDate)

    // 日历视图也跳过去
    const [y, m] = targetDate.split('-')
    store.viewYear = parseInt(y)
    store.viewMonth = parseInt(m)
    await store.fetchMonthEvents()

    // 反馈
    const count = store.dayEvents.length
    if (count === 0) {
      ElMessage.info('这天没有事件')
    } else {
      const titles = store.dayEvents
        .map(e => e.event_time + ' ' + e.title).join('、')
      ElMessage.success(`共 ${count} 个事件：${titles}`)
    }
  }

  // ---- 删除事件 ----
  async function handleDelete(del) {
    if (!del || !del.date) {
      ElMessage.warning('没有识别到日期')
      return
    }

    // 用 keyword 在该日期下搜索
    const keyword = del.keyword || ''
    let candidates = []
    try {
      const res = await searchEvents(keyword, del.date)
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
        store.fetchDayEvents(del.date)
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
    store.selectedDate = del.date
    store.fetchDayEvents(del.date)
  }

  // ---- 修改事件 ----
  async function handleUpdate(upd) {
    /**
     * Day1 update 字段：
     *   search_date  原事件所在日期（用于搜索）
     *   keyword      原事件关键词
     *   new_date     新日期（可为 null）
     *   new_time     新时间（可为 null）
     *   new_title    新标题（可为 null）
     *
     * 处理策略：搜出唯一匹配 → 打开编辑表单预填新值 → 用户确认
     * 多匹配时让用户手动选择，与删除链路一致。
     */
    if (!upd || !upd.search_date) {
      ElMessage.warning('没有识别到要修改的事件日期')
      return
    }

    let candidates = []
    try {
      const res = await searchEvents(upd.keyword || '', upd.search_date)
      candidates = res.data || []
    } catch {
      return
    }

    if (candidates.length === 0) {
      ElMessage.warning('没有找到匹配的事件')
      return
    }

    if (candidates.length > 1) {
      const listText = candidates
        .map((e, i) => `${i + 1}. ${e.event_time} ${e.title}`)
        .join('\n')
      ElMessage.warning({
        message: `找到多个匹配事件，请在列表中手动编辑：\n${listText}`,
        duration: 5000,
      })
      store.selectedDate = upd.search_date
      store.fetchDayEvents(upd.search_date)
      return
    }

    // 唯一匹配 → 预填到编辑表单
    const event = candidates[0]
    const newFields = {}
    if (upd.new_date)  newFields.event_date = upd.new_date
    if (upd.new_time)  newFields.event_time = upd.new_time
    if (upd.new_title) newFields.title       = upd.new_title

    if (Object.keys(newFields).length === 0) {
      ElMessage.info('没有识别到要修改的内容，已为您打开编辑窗口')
    }

    // 打开编辑表单（预填新值，原事件 id 保留以便 PUT）
    store.openVoiceUpdateForm(event, newFields)
  }

  return { handleVoiceText }
}
```

**为什么 update 不像 add 那样静默写入，而是必须打开编辑表单？**

修改是覆盖型操作（旧值会丢），加上 LLM 解析"把开会改到后天下午两点"时可能漏掉用户没说出来的字段（比如只改了时间但保留了原日期）。让用户在表单里看到"原值 + 新值"的对比再确认，避免误操作。EventForm 的 watch 已经把 `editingEvent` 当作完整数据源，复用现成逻辑即可。

**为什么 query 在关键词查询没找到结果时不报错而是 info 提示？**

"明天有什么事"返回空列表是合理结果，不是错误。`ElMessage.info` 比 `ElMessage.warning` 语气更轻，符合"询问然后告知"的对话感。

---

### 十二、与 Day1 后端的对接说明

> 这一节替代了原 Day2 草稿中"后端 Whisper 适配"章节。Day1 已经完整实现了
> 三层降级链 + 预校验 + 置信度评分，前端只需正确解析响应字段即可。

#### 12.1 接口契约清单

| 方法 | 路径 | 前端调用处 | Day1 响应字段（data） |
|------|------|----------|---------------------|
| POST | `/api/voice/recognize` | `useRecorder.stopRecording` | text, confidence, model_used, fallback_used, warning, action, intent |
| POST | `/api/voice/parse` | `useVoicePipeline.handleVoiceText` | intent, add, query, delete, update, confidence, ambiguity, method |
| GET  | `/api/events?date=` | `getEventsByDate` | 事件数组 |
| GET  | `/api/events?year=&month=` | `getEventsByMonth` | 事件数组 |
| GET  | `/api/events?keyword=&date=` | `searchEvents` | 事件数组 |
| POST | `/api/events` | `createEvent` | 单条事件 |
| PUT  | `/api/events/{id}` | `updateEvent` | 单条事件 |
| DELETE | `/api/events/{id}` | `deleteEvent` | 仅状态 |
| GET  | `/sse/reminders` | EventSource（Day3 接入） | event: reminder |

#### 12.2 前端处理 Day1 action 三分支的速查

```
recognize 返回 → 看 action 字段：
  proceed           → handleVoiceText(text)
                       │
                       └→ parse 返回 → 看 intent：
                          add    → handleAdd(parsed.add)
                          query  → handleQuery(parsed.query)
                          delete → handleDelete(parsed.delete)
                          update → handleUpdate(parsed.update)

  confirm_required  → openRecognitionConfirm({text, confidence, warning})
                       └→ 用户编辑后 → handleVoiceText(editedText)

  manual_input      → ElMessage.warning(warning)，回到 idle
```

#### 12.3 性能预期（基于 Day1 三层降级链）

| 场景 | 期望耗时 | 命中模型 |
|------|---------|---------|
| 5 秒清晰中文 | 3-6 秒 | small（一次命中） |
| 5 秒含噪音 | 6-12 秒 | small 不达标 → base 命中 |
| 5 秒严重失真 | 10-18 秒 | small/base 都不达标 → tiny 兜底 |
| 首次请求 | 额外 +5-10 秒 | 三个模型首次加载 |

`processing` 状态下前端给"识别中…"提示已足够。如果未来想做更细粒度的进度反馈，可以让 Day1 后端通过 SSE 推送"正在尝试 base 模型"——但当前 MVP 不需要。

---

### 十三、端到端验证

#### 13.1 语音添加事件全流程

```
1. 页面加载，语音按钮显示麦克风图标，状态 idle
2. 按住按钮 → 按钮变红脉动，提示"松开结束录音"
3. 说"提醒我后天下午三点开会"
4. 松开 → 按钮变灰旋转，提示"识别中…"
5. 后端返回 action=proceed（置信度 ≥0.65）
6. 前端调 /voice/parse → 收到 {intent:"add", add:{date:"2026-XX-XX", time:"15:00", title:"开会"}}
7. 弹出事件表单（带"已根据语音内容预填"提示）：
     标题 = "开会"
     日期 = 后天的日期
     时间 = 15:00
     提醒 = 开启
8. 确认 → 事件列表多一条，日历圆点更新
```

#### 13.2 语音查询全流程

```
1. 按住语音按钮，说"明天有什么事"
2. 松开 → 识别 → action=proceed
3. parse 返回 {intent:"query", query:{start_date:"2026-XX-XX"}}
4. 日历自动跳到明天，事件列表加载明天的事件
5. toast 显示 "共 2 个事件：10:00 周会、14:30 看医生"
```

#### 13.3 语音删除全流程

```
1. 按住语音按钮，说"取消明天的开会"
2. 识别 → parse 返回 {intent:"delete", delete:{date:"...", keyword:"开会"}}
3. 后端搜索 → 找到 1 条匹配
4. 弹确认框 "要删除「10:00 开会」吗？"
5. 确认 → DELETE /api/events/{id} → 列表刷新
```

#### 13.4 语音修改全流程

```
1. 按住语音按钮，说"把明天的开会改到后天下午两点"
2. 识别 → parse 返回 {intent:"update", update:{
     search_date:"明天", keyword:"开会",
     new_date:"后天", new_time:"14:00", new_title:null}}
3. 后端搜索 → 找到 1 条匹配
4. 弹编辑表单，预填新日期+新时间，标题保持原值
5. 用户确认 → PUT /api/events/{id} → 列表刷新
```

#### 13.5 低置信度场景

```
1. 在嘈杂环境录音，说"提醒我明天下午三点开会"
2. 后端返回 action=confirm_required, text="提醒我明天下午三点开汇",
            confidence=0.52, warning="识别置信度偏低（52%），请确认结果"
3. 弹出 RecognitionConfirm 文本框，警告条显示"识别置信度偏低"
4. 用户把"开汇"改成"开会"
5. 点"确认并继续" → 走正常流水线
```

#### 13.6 异常场景验证

| 场景 | 预期行为 |
|------|----------|
| 按住 < 0.3秒松开（< 1KB） | 不提交，回到 idle |
| 按住滑出按钮 | 取消录音，回到 idle |
| 静音录音 | Day1 voice_validator 拦截 → action=manual_input → toast 提示 |
| 录音超过 15 秒 | 前端自动停止并提交 |
| 录音超过 60 秒 | Day1 voice_validator 拦截 → toast "录音超过 60 秒" |
| 识别置信度 0.40-0.65 | 弹 RecognitionConfirm，用户可编辑 |
| 识别置信度 < 0.40 | toast 提示重录 |
| LLM 解析超时/失败 | Day1 自动 fallback 到规则解析，前端 toast 提示 |
| 时间字段未识别（add/delete/update） | Day1 返回 400，前端弹错误提示 |
| 处理中点击日历 | 日历不响应（isBusy 禁用） |
| 后端未启动 | 网络错误提示，回到 idle |
| 第一次语音请求 | 稍慢（模型加载 5-10s），后续正常 |
| update 多匹配 | toast 列出候选，跳转到日期让用户手动编辑 |
| delete 多匹配 | toast 列出候选，跳转到日期让用户手动删除 |

#### 13.7 Day2 完成标志

上午结束：
- 页面可访问，日历和事件列表正常显示
- 手动增删改查全部跑通
- 切换月份、选中日期、圆点标记正常
- Element Plus 中文化生效

下午结束：
- 语音按钮四状态切换正常
- **action=proceed 路径**：录音→识别→解析→预填表单→确认，跑通 add/query/delete/update 四种意图
- **action=confirm_required 路径**：弹 RecognitionConfirm，用户编辑后继续流水线
- **action=manual_input 路径**：toast 提示后回到 idle，不卡死
- LLM 解析（method=llm）和规则降级（method=fallback）两条路径都可通过 toast 区分
- 异常场景全部有兜底处理，不会卡死在某个状态
- 提醒推送（SSE）保持 Day1 的实现不动，Day3 再接入前端通知

---

## 附录 A：与原 Day2 草稿的差异汇总

| # | 类别 | 原草稿 | 修订版 | 原因 |
|---|------|--------|--------|------|
| 1 | API 层 | `parseVoiceText` 用扁平字段 | 嵌套 `{intent, add, query, delete, update}` | Day1 schemas.ParseResult |
| 2 | API 层 | `recognizeVoice` 只用 `{text, intent}` | 含 `action/confidence/warning/...` 全字段 | Day1 RecognizeResponse |
| 3 | Pinia | 用 `store._voicePrefill` 临时下划线属性 | 正式 `voicePrefill` state 字段 | 响应式 & DevTools 可见 |
| 4 | Pinia | 无识别确认相关状态 | 新增 `confirmVisible` + `pendingRecognition` | confirm_required 场景 |
| 5 | useRecorder | 返回 `{text, intent}` | 返回完整 RecognizeResponse | 上层需要 action 分流 |
| 6 | VoiceButton | 录完直接进流水线 | 按 action 三分支分发 | Day1 置信度分级 |
| 7 | 组件 | 缺失 | 新增 RecognitionConfirm | confirm_required UI |
| 8 | useVoicePipeline | 扁平字段 + 三意图 | 嵌套字段 + 四意图（含 update） | Day1 已实现 update |
| 9 | useVoicePipeline | method 值写为 dateparser/festival/composite | 顶层 method 只有 llm/fallback | Day1 nlp_parser 顶层字段 |
| 10 | 后端章节 | 含完整 voice.py 实现 | 删除，改为对接说明 | Day1 已用三层降级链替代 |

## 附录 B：Day3 衔接清单

Day3 上午（提醒功能）需要接入：
- SSE `/sse/reminders` 长连接：用 `EventSource` 监听
- 前端通知：浏览器 Notification API + 应用内 toast
- 提醒状态管理：Pinia 中新增 `reminders` 数组（最近触发的 N 条）

Day3 下午（打磨）：
- TTS 播报（前端 SpeechSynthesis 或继续后端 pyttsx3）
- 离线缓存（IndexedDB 缓存最近 30 天事件）
- 移动端适配优化（触屏交互、安全区）

本文档涉及的所有 Day2 模块已为这些扩展预留接口（`voiceState` 已含 `speaking` 状态，Pinia 已含 `reminder` 字段读取链路）。
