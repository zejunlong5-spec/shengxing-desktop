<!-- src/components/AgendaPanel.vue
     抽屉式「行程安排」报告面板：范围切换 + 三段展示 + 简报播报 + 12306 跳转/复制。
     设计决策：
     - 用 el-drawer 而非整页：分析是"看一眼就走"的辅助动作，抽屉不打断主日历上下文。
     - 数据分析不引图表库：Element Plus + 纯 CSS 柱条已足够表达分布；需要更强可视化再引 ECharts。
     - 订票区只跳转不代订：每张卡片"去 12306 预订"开官方页 + 可复制计划 + 常驻免责声明。 -->
<template>
  <el-drawer
    :model-value="store.agendaVisible"
    title="行程安排 · AI 日程分析"
    size="520px"
    @close="onDrawerClose"
    :custom-class="isMobile ? 'agenda-drawer-mobile' : ''"
  >
    <!-- 头部：15天日期（两行） -->
    <div class="agenda-toolbar">
      <div class="date-strip">
        <span v-for="chip in dateChipsRow1" :key="chip.date" class="date-chip"
              :class="{ 'is-today':chip.isToday, 'is-start':chip.date===selStart,
                        'is-end':chip.date===selEnd, 'is-range':chip.inRange }"
              @click="onChipClick(chip.date)">{{ chip.label }}</span>
      </div>
      <div class="date-strip">
        <span v-for="chip in dateChipsRow2" :key="chip.date" class="date-chip"
              :class="{ 'is-today':chip.isToday, 'is-start':chip.date===selStart,
                        'is-end':chip.date===selEnd, 'is-range':chip.inRange }"
              @click="onChipClick(chip.date)">{{ chip.label }}</span>
      </div>

      <!-- [Day4 增强] 火车票查询：城市级联 + 车站下拉 -->
      <div class="train-query-row">
        <div class="train-query-group">
          <el-select v-model="fromCity" filterable clearable size="small" style="width:100px"
                     placeholder="出发城市" @change="onFromCityChange">
            <el-option v-for="c in store.trainCities" :key="c" :label="c" :value="c" />
          </el-select>
          <el-select v-model="fromStation" filterable clearable size="small" style="width:120px"
                     placeholder="出发站" :disabled="!fromCity" :loading="fromStationsLoading">
            <el-option v-for="s in fromStations" :key="s.station_code || s.station_name"
                       :label="s.station_name" :value="s.station_name" />
          </el-select>
        </div>

        <span class="arrow">→</span>

        <div class="train-query-group">
          <el-select v-model="toCity" filterable clearable size="small" style="width:100px"
                     placeholder="目的城市" @change="onToCityChange">
            <el-option v-for="c in store.trainCities" :key="c" :label="c" :value="c" />
          </el-select>
          <el-select v-model="toStation" filterable clearable size="small" style="width:120px"
                     placeholder="目的站" :disabled="!toCity" :loading="toStationsLoading">
            <el-option v-for="s in toStations" :key="s.station_code || s.station_name"
                       :label="s.station_name" :value="s.station_name" />
          </el-select>
        </div>

        <el-button type="primary" size="small" :loading="store.trainQueryLoading"
                   :disabled="!fromStation || !toStation" @click="runTrainQuery">
          查询车次
        </el-button>
      </div>
    </div>

    <div v-loading="store.agendaLoading" class="agenda-body">
      <template v-if="report">
        <!-- ① 数据分析 -->
        <section v-if="report.data_analysis" class="agenda-section">
          <h3> 数据分析</h3>
          <div class="stat-row">
            <div class="stat"><span class="num">{{ a.total_events }}</span><span>事件</span></div>
            <div class="stat"><span class="num">{{ a.days_with_events }}</span><span>有安排的天</span></div>
            <div class="stat">
              <span class="num">{{ a.busiest_day ? a.busiest_day.count : 0 }}</span>
              <span>最忙一天{{ a.busiest_day ? '（' + mmdd(a.busiest_day.date) + '）' : '' }}</span>
            </div>
            <div class="stat"><span class="num">{{ a.reminders_on }}</span><span>已开提醒</span></div>
          </div>

          <div v-if="catEntries.length" class="bars">
            <div class="bar-label">分类分布</div>
            <div v-for="[cat, n] in catEntries" :key="cat" class="bar">
              <span class="bar-name">{{ cat }}</span>
              <span class="bar-track"><span class="bar-fill" :style="{ width: pct(n) }" /></span>
              <span class="bar-num">{{ n }}</span>
            </div>
          </div>

          <el-alert
            v-if="a.tight_pairs && a.tight_pairs.length"
            type="warning" :closable="false" show-icon style="margin-top: 10px"
            :title="`有 ${a.tight_pairs.length} 处时间紧凑`"
          >
            <template #default>
              <div v-for="(t, i) in a.tight_pairs" :key="i" class="tight">
                {{ mmdd(t.date) }}：{{ t.a_time }}{{ t.a }} → {{ t.b_time }}{{ t.b }}（间隔 {{ t.gap_minutes }} 分钟）
              </div>
            </template>
          </el-alert>
        </section>

        <!-- ② 每日简报 -->
        <section v-if="report.daily_briefing" class="agenda-section">
          <div class="sec-head">
            <h3> 每日简报</h3>
            <el-tag size="small" :type="brief.method === 'llm' ? 'success' : 'info'">
              {{ brief.method === 'llm' ? 'AI 生成' : '本地生成' }}
            </el-tag>
          </div>
          <div v-for="b in brief.briefs" :key="b.date" class="brief-card">
            <div class="brief-date">
              {{ mmdd(b.date) }} {{ b.weekday }}
              <el-button text size="small" @click="speakBrief(b)" title="播报">🔊 播报</el-button>
            </div>
            <p class="brief-summary">{{ b.summary }}</p>
            <p v-for="(tip, i) in b.tips" :key="i" class="brief-tip">💡 {{ tip }}</p>
          </div>
        </section>

        <!-- ③ 12306 订票计划 -->
        <section v-if="report.booking_plan" class="agenda-section">
          <h3> 12306 订票计划</h3>

          <el-empty v-if="!plan.trips.length" description="本时段无需出行" :image-size="60" />

          <template v-else>
            <div v-for="(t, i) in plan.trips" :key="i" class="trip-card">
              <div class="trip-title">前往 {{ t.destination }}</div>

              <div class="leg">
                <div class="leg-head">去程 · {{ t.outbound.suggest_depart_date }}</div>
                <div class="leg-route">{{ t.outbound.from_station }} → {{ t.outbound.to_station }}</div>
                <div class="leg-cons">请在 <b>{{ hhmm(t.outbound.arrive_by) }}</b> 前抵达（赶「{{ t.outbound.anchor_event.title }}」）</div>
                <div class="leg-actions">
                  <el-button type="primary" size="small" @click="go(t.outbound.deeplink)">去 12306 预订</el-button>
                  <el-button size="small" @click="copyLeg(t, t.outbound, '去程')">复制</el-button>
                </div>
              </div>

              <div class="leg" v-if="t.return">
                <div class="leg-head">返程 · {{ t.return.suggest_depart_date }}</div>
                <div class="leg-route">{{ t.return.from_station }} → {{ t.return.to_station }}</div>
                <div class="leg-cons"><b>{{ hhmm(t.return.depart_after) }}</b> 之后出发（「{{ t.return.anchor_event.title }}」结束后）</div>
                <div class="leg-actions">
                  <el-button type="primary" size="small" @click="go(t.return.deeplink)">去 12306 预订</el-button>
                  <el-button size="small" @click="copyLeg(t, t.return, '返程')">复制</el-button>
                </div>
              </div>

              <div class="trip-note">{{ t.notes }}</div>
            </div>

            <el-alert type="info" :closable="false" :title="plan.disclaimer" style="margin-top: 10px" />
          </template>
        </section>

        <!-- ④ 火车票实时查询结果（Day4 增强） -->
        <section v-if="trainResult" class="agenda-section">
          <div class="sec-head">
            <h3> 车次查询</h3>
            <el-tag v-if="trainResult.method === 'live'" size="small" type="success">
              实时数据
            </el-tag>
          </div>
          <div class="train-route">
            {{ trainResult.from_station }} → {{ trainResult.to_station }}
          </div>

          <el-empty v-if="!trainResult.days.length" description="未找到车次" :image-size="50" />

          <div v-for="day in sortedDays" :key="day.date" class="day-train-card">
            <div class="dtc-head">
              <span class="dtc-date">{{ mmdd(day.date) }}</span>
              <span class="dtc-count">空闲 {{ day.available_count }} / {{ day.total_count }} 趟</span>
            </div>

            <div v-if="!day.trains.length" class="dtc-empty">当天无空闲车次</div>

            <div v-for="(t, j) in day.trains" :key="j" class="train-item" :class="{ 'has-conflict': t.has_conflict }">
              <div class="train-main">
                <span class="train-no">{{ t.train_no }}</span>
                <span class="train-time">{{ t.depart_time }} → {{ t.arrive_time }}</span>
                <span class="train-dur">{{ t.duration }}</span>
              </div>
              <div class="train-seats">
                <span v-for="label in seatLabels" :key="label" class="seat-badge" :class="seatClass(t.seats[label])">
                  {{ label }}{{ t.seats[label] }}
                </span>
              </div>
              <div v-if="t.has_conflict" class="conflict-warn">
                ⚠️ 冲突：{{ t.conflict_titles.join('、') }}
              </div>
              <div class="train-actions" v-if="t.available">
                <el-button type="primary" size="small" @click="go(t.deeplink)">去 12306 预订</el-button>
              </div>
            </div>
          </div>
        </section>
      </template>

      <el-empty v-else-if="!store.agendaLoading" description="选择范围后开始分析" />
    </div>
  </el-drawer>
</template>

<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import dayjs from 'dayjs'
import { ElMessage } from 'element-plus'
import { useCalendarStore } from '@/stores/calendar'
import { useSpeech } from '@/composables/useSpeech'   // Day3

const store = useCalendarStore()
const { speak } = useSpeech()

// 抽屉关闭时处理
function onDrawerClose() {
  store.closeAgenda()
}

const homeCityInput = ref(store.homeCity)
const today = dayjs()

// 15天日期chip（两行：前8后7）
const WEEK = ['日','一','二','三','四','五','六']
function _makeChips(start, count) {
  const chips = []
  for (let i = start; i < start + count; i++) {
    const d = today.add(i, 'day'); const ds = d.format('YYYY-MM-DD')
    chips.push({ date: ds, label: i===0?'今天':d.month()+1+'/'+d.date()+' 周'+WEEK[d.day()],
                 isToday: i===0, inRange: selStart.value&&selEnd.value&&ds>=selStart.value&&ds<=selEnd.value })
  }
  return chips
}
const dateChipsRow1 = computed(() => _makeChips(0, 8))
const dateChipsRow2 = computed(() => _makeChips(8, 7))
const selStart = ref('')
const selEnd = ref('')

function onChipClick(date) {
  if (!selStart.value || (selStart.value && selEnd.value)) { selStart.value = date; selEnd.value = '' }
  else { const [a,b] = [selStart.value, date].sort(); selStart.value = a; selEnd.value = b; store.runAgenda({ start_date: a, end_date: b }) }
}

// 移动端适配
const isMobile = ref(false)
let resizeTimer = null

function checkMobile() {
  isMobile.value = window.innerWidth <= 768
}

onMounted(() => {
  checkMobile()
  window.addEventListener('resize', () => {
    clearTimeout(resizeTimer)
    resizeTimer = setTimeout(checkMobile, 200)
  })
})

onUnmounted(() => {
  window.removeEventListener('resize', () => {})
  clearTimeout(resizeTimer)
})

// [Day4 增强] 火车票查询
const fromCity = ref(store.trainFromCity)
const fromStation = ref(store.trainFromStation)
const toCity = ref(store.trainToCity)
const toStation = ref(store.trainToStation)
const fromStations = ref([])
const toStations = ref([])
const fromStationsLoading = ref(false)
const toStationsLoading = ref(false)
const seatLabels = ['二等座', '一等座', '商务座']

// 级联：选出发城市 → 加载出发车站
async function onFromCityChange(city) {
  fromStation.value = ''
  fromStations.value = []
  if (!city) return
  fromStationsLoading.value = true
  store.setTrainCities(city, toCity.value)
  const stations = await store.fetchStationsForCity(city)
  fromStations.value = stations
  fromStationsLoading.value = false
}

// 级联：选目的城市 → 加载目的车站
async function onToCityChange(city) {
  toStation.value = ''
  toStations.value = []
  if (!city) return
  toStationsLoading.value = true
  store.setTrainCities(fromCity.value, city)
  const stations = await store.fetchStationsForCity(city)
  toStations.value = stations
  toStationsLoading.value = false
}

const report = computed(() => store.agendaReport)
const a     = computed(() => report.value?.data_analysis  || {})
const brief = computed(() => report.value?.daily_briefing || { briefs: [], method: 'fallback' })
const plan  = computed(() => report.value?.booking_plan   || { trips: [], disclaimer: '' })
const trainResult = computed(() => store.trainQueryResults)

// 按可用数量降序（已是后端排序，这里做前端兜底）
const sortedDays = computed(() => {
  if (!trainResult.value?.days) return []
  return [...trainResult.value.days].sort((a, b) => b.available_count - a.available_count)
})

const catEntries = computed(() => Object.entries(a.value.by_category || {}))
const maxCat = computed(() => Math.max(1, ...catEntries.value.map(([, n]) => n)))
const pct = (n) => `${Math.round((n / maxCat.value) * 100)}%`

const mmdd = (d) => (d ? dayjs(d).format('M月D日') : '')
const hhmm = (dt) => (dt ? dt.slice(11, 16) : '')   // "YYYY-MM-DD HH:MM" → "HH:MM"

const seatClass = (val) => {
  if (!val || val === '售罄') return 'seat-none'
  if (val === '候补') return 'seat-wait'
  if (val === '有') return 'seat-has'
  return 'seat-count'  // "X张" 等数字
}

function onHomeCityChange() {
  store.setHomeCity(homeCityInput.value)
  if (selStart.value && selEnd.value) store.runAgenda({ start_date: selStart.value, end_date: selEnd.value })
}

// [Day4] 火车票查询
function runTrainQuery() {
  if (!fromStation.value || !toStation.value) { ElMessage.warning('请选择出发站和目的站'); return }
  const sd = selStart.value || today.format('YYYY-MM-DD')
  const ed = selEnd.value || today.format('YYYY-MM-DD')
  store.setTrainStations(fromStation.value, toStation.value)
  store.setTrainCities(fromCity.value, toCity.value)
  store.runTrainQuery({ from_station: fromStation.value, to_station: toStation.value, start_date: sd, end_date: ed })
}

function speakBrief(b) {
  const text = `${mmdd(b.date)}${b.weekday}。${b.summary}${(b.tips || []).join('。')}`
  store.setVoiceState('speaking')
  speak(text)
  setTimeout(() => store.setVoiceState('idle'), 300)
}

function go(url) {
  window.open(url, '_blank', 'noopener')   // 跳官方 12306，由用户本人完成实名/支付
}

async function copyLeg(trip, leg, label) {
  const when = leg.arrive_by ? `${hhmm(leg.arrive_by)} 前到` : `${hhmm(leg.depart_after)} 后走`
  const text = [
    `【${trip.destination} · ${label}】${leg.suggest_depart_date}`,
    `${leg.from_station} → ${leg.to_station}（${when}）`,
    leg.manual_hint,
  ].join('\n')
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('已复制订票计划')
  } catch {
    ElMessage.warning('复制失败，请手动选择文本')
  }
}

// 抽屉打开时：加载城市列表 + 恢复上次选择 + 自动加载对应车站
watch(() => store.agendaVisible, async (v) => {
  if (!v) return
  // 首次打开加载城市列表
  await store.fetchTrainCities()
  // 恢复上次选择的城市 → 自动加载车站
  if (fromCity.value) await onFromCityChange(fromCity.value)
  if (toCity.value) await onToCityChange(toCity.value)
  // 恢复上次选择的车站
  if (store.trainFromStation) fromStation.value = store.trainFromStation
  if (store.trainToStation) toStation.value = store.trainToStation
  // 首次打开自动跑一次分析
  if (!store.agendaReport) {
    selStart.value = today.format('YYYY-MM-DD')
    selEnd.value = today.add(6, 'day').format('YYYY-MM-DD')
    store.runAgenda({ start_date: selStart.value, end_date: selEnd.value })
  }
})
</script>

<style scoped>
.agenda-toolbar { display: flex; flex-direction: column; gap: 6px; margin-bottom: 14px; }
.date-strip { display: flex; gap: 4px; }
.date-chip {
  flex: 1; min-width: 0; padding: 4px 2px; border-radius: 5px; font-size: 11px; cursor: pointer;
  background: var(--el-fill-color-light); color: #606266; user-select: none; text-align: center;
  transition: all .15s; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.date-chip:hover { background: var(--el-color-primary-light-9); }
.date-chip.is-today { color: var(--el-color-primary); font-weight: 700; box-shadow: inset 0 0 0 1px var(--el-color-primary); }
.date-chip.is-start, .date-chip.is-end { background: var(--el-color-primary); color: #fff; font-weight: 700; }
.date-chip.is-range { background: var(--el-color-primary-light-8); color: var(--el-color-primary); }
.home-city { font-size: 13px; color: #606266; display: flex; align-items: center; gap: 6px; }
.agenda-body { min-height: 200px; }
.agenda-section { margin-bottom: 22px; }
.agenda-section h3 { margin: 0 0 10px; font-size: 15px; }
.sec-head { display: flex; align-items: center; gap: 8px; }

.stat-row { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; }
.stat { background: var(--el-fill-color-light); border-radius: 8px; padding: 10px 12px; display: flex; flex-direction: column; }
.stat .num { font-size: 22px; font-weight: 700; color: var(--el-color-primary); }
.stat span:last-child { font-size: 12px; color: #909399; }

.bars { margin-top: 12px; }
.bar-label { font-size: 12px; color: #909399; margin-bottom: 6px; }
.bar { display: flex; align-items: center; gap: 8px; margin: 4px 0; font-size: 13px; }
.bar-name { width: 56px; text-align: right; color: #606266; }
.bar-track { flex: 1; height: 10px; background: var(--el-fill-color); border-radius: 5px; overflow: hidden; }
.bar-fill { display: block; height: 100%; background: var(--el-color-primary); }
.bar-num { width: 24px; color: #909399; }
.tight { font-size: 13px; }

.brief-card { background: var(--el-fill-color-light); border-radius: 8px; padding: 10px 12px; margin-bottom: 8px; }
.brief-date { font-weight: 600; font-size: 13px; display: flex; align-items: center; justify-content: space-between; }
.brief-summary { margin: 6px 0 0; font-size: 13px; line-height: 1.6; color: #303133; }
.brief-tip { margin: 4px 0 0; font-size: 12px; color: #e6a23c; }

.trip-card { border: 1px solid var(--el-border-color-light); border-radius: 10px; padding: 12px; margin-bottom: 10px; }
.trip-title { font-weight: 700; margin-bottom: 8px; }
.leg { background: var(--el-fill-color-light); border-radius: 8px; padding: 8px 10px; margin-bottom: 8px; }
.leg-head { font-size: 12px; color: #909399; }
.leg-route { font-weight: 600; margin: 2px 0; }
.leg-cons { font-size: 13px; color: #303133; }
.leg-actions { margin-top: 8px; display: flex; gap: 8px; }
.trip-note { font-size: 12px; color: #909399; }

/* [Day4 增强] 火车查询 */
.train-query-row { display: flex; align-items: center; gap: 4px; margin-top: 8px; width: 100%; flex-wrap: wrap; }
.train-query-group { display: flex; align-items: center; gap: 4px; }
.train-query-row .arrow { color: #909399; font-weight: 600; margin: 0 2px; }
.train-route { font-size: 14px; font-weight: 600; color: #303133; margin-bottom: 10px; }

.day-train-card { border: 1px solid var(--el-border-color-light); border-radius: 10px; padding: 10px 12px; margin-bottom: 10px; }
.dtc-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.dtc-date { font-weight: 700; font-size: 14px; }
.dtc-count { font-size: 12px; color: var(--el-color-primary); }
.dtc-empty { font-size: 13px; color: #909399; padding: 4px 0; }

.train-item { background: var(--el-fill-color-light); border-radius: 8px; padding: 8px 10px; margin-bottom: 6px; }
.train-item.has-conflict { border-left: 3px solid var(--el-color-warning); }
.train-main { display: flex; align-items: center; gap: 10px; }
.train-no { font-weight: 700; font-size: 15px; color: var(--el-color-primary); }
.train-time { font-size: 13px; color: #303133; }
.train-dur { font-size: 12px; color: #909399; }

.train-seats { display: flex; gap: 6px; margin-top: 6px; }
.seat-badge { font-size: 11px; padding: 2px 6px; border-radius: 4px; }
.seat-none { background: #f0f0f0; color: #c0c4cc; }
.seat-wait { background: #fdf6ec; color: #e6a23c; }
.seat-has { background: #e1f3d8; color: #67c23a; }
.seat-count { background: #d9ecff; color: #409eff; }

.conflict-warn { font-size: 12px; color: #e6a23c; margin-top: 4px; }
.train-actions { margin-top: 6px; }

/* 移动端适配 */
:deep(.agenda-drawer-mobile) {
  width: 100% !important;
  max-width: 480px;
}

@media (max-width: 768px) {
  .agenda-toolbar {
    flex-direction: column;
    align-items: stretch;
    gap: 10px;
  }

  .date-chip { font-size: 10px; padding: 3px 1px; }

  .train-query-row {
    flex-direction: column;
    align-items: stretch;
    gap: 8px;
  }

  .train-query-group {
    flex-wrap: wrap;
  }

  .train-query-group .el-select {
    flex: 1;
    min-width: 0;
    width: auto !important;
  }

  .train-query-row .arrow {
    display: none;
  }

  .train-query-row .el-button {
    width: 100%;
  }

  .stat-row {
    grid-template-columns: 1fr 1fr;
  }

  .bar {
    flex-wrap: wrap;
  }

  .bar-name {
    width: auto;
  }

  .train-main {
    flex-wrap: wrap;
  }

  .train-no {
    width: 100%;
  }

  .train-seats {
    flex-wrap: wrap;
  }

  .leg-actions {
    flex-direction: column;
  }

  .leg-actions .el-button {
    width: 100%;
  }
}

@media (max-width: 480px) {
  .stat-row {
    grid-template-columns: 1fr;
  }

  :deep(.el-drawer) {
    width: 100% !important;
  }
}
</style>
