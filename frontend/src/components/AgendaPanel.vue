<!-- src/components/AgendaPanel.vue
     抽屉式「行程安排」报告面板 —— 纯展示版。
     订票计划：直接渲染后端 report.booking_plan.trips（每条已含车次/路线），
       前端不做查询/手动添加/选定/去重，后端给什么显什么。
     保留：日期区间触发 runAgenda（主刷新）、起止站只用于"独立查车次"（可选，见底部）。 -->
<template>
  <el-drawer
    :model-value="store.agendaVisible"
    :size="isMobile ? '100%' : '520px'"
    @close="onDrawerClose"
  >
    <template #title>
      <div class="drawer-title-row">
        <span>行程安排 · 日程分析</span>
        <el-button size="default" circle
                   :type="tripVoiceState === 'recording' ? 'danger' : 'default'"
                   :loading="tripVoiceState === 'processing'"
                   @click="onTripVoiceClick"
                   title="语音输入行程信息"
                   class="trip-voice-btn">
          <span v-if="tripVoiceState === 'idle'" class="mic-icon-large">🎤</span>
          <span v-else-if="tripVoiceState === 'recording'" class="mic-icon-large pulse">🔴</span>
        </el-button>
      </div>
    </template>
    <!-- ===== 顶部：日期区间（触发报告刷新） ===== -->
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
      <div class="range-hint">
        <span v-if="selStart && selEnd">已选 {{ mmdd(selStart) }} – {{ mmdd(selEnd) }}（{{ rangeDays.length }} 天）</span>
        <span v-else-if="selStart">起点 {{ mmdd(selStart) }}，再点一天选终点（最多 4 天）</span>
        <span v-else class="muted">点选日期：单日或区间，分析该范围日程与出行</span>
        <el-button size="small" text :loading="store.agendaLoading"
                   @click="store.refreshAgenda()" title="强制刷新报告">刷新</el-button>
      </div>

      <!-- 独立车次查询：起止站二级联动 + 查询按钮 -->
      <div class="query-row">
        <el-select v-model="fromCity" placeholder="出发城市" size="small" clearable filterable
                   @change="onFromCityChange" style="flex:1;min-width:80px">
          <el-option v-for="c in store.trainCities" :key="c" :label="c" :value="c" />
        </el-select>
        <el-select v-model="fromStation" placeholder="出发站" size="small" clearable filterable
                   @change="onFromStationChange" style="flex:1;min-width:90px">
          <el-option v-for="s in fromStations" :key="s.station_code" :label="s.station_name" :value="s.station_name" />
        </el-select>
        <span class="query-arrow">→</span>
        <el-select v-model="toCity" placeholder="到达城市" size="small" clearable filterable
                   @change="onToCityChange" style="flex:1;min-width:80px">
          <el-option v-for="c in store.trainCities" :key="c" :label="c" :value="c" />
        </el-select>
        <el-select v-model="toStation" placeholder="到达站" size="small" clearable filterable
                   @change="onToStationChange" style="flex:1;min-width:90px">
          <el-option v-for="s in toStations" :key="s.station_code" :label="s.station_name" :value="s.station_name" />
        </el-select>
        <el-button type="primary" size="small" :loading="store.trainQueryLoading" @click="doQuery">
           查询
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
          <el-alert v-if="a.tight_pairs && a.tight_pairs.length" type="warning" :closable="false"
                    show-icon style="margin-top: 10px" :title="`有 ${a.tight_pairs.length} 处时间紧凑`">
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
 
        <!-- ③ 出发地天气（逐天） -->
        <section v-if="weatherDays.length" class="agenda-section">
          <div class="sec-head">
            <h3> 出发地天气</h3>
            <span class="muted small">{{ departCityLabel }}</span>
          </div>
          <div class="weather-row">
            <div v-for="w in weatherDays" :key="w.date" class="w-card" :class="{ extreme: w.extreme }">
              <div class="w-date">{{ mmdd(w.date) }} {{ weekdayOf(w.date) }}</div>
              <div class="w-temp">{{ fmtTemp(w.low) }}–{{ fmtTemp(w.high) }}℃</div>
              <div class="w-cond">{{ w.condition }}</div>
              <div class="w-precip" :class="{ wet: (w.precip_prob || 0) >= 50 }">降水 {{ Math.round(w.precip_prob || 0) }}%</div>
            </div>
          </div>
          <p v-for="(h, i) in weatherHints" :key="i" class="w-hint">💡 {{ h }}</p>
        </section>
 
        <!-- ④ 12306 订票计划 —— 纯展示后端 booking_plan.trips -->
        <section v-if="report.booking_plan" class="agenda-section">
          <h3> 12306 订票计划</h3>
 
          <el-empty v-if="!trips.length" description="本时段无需出行" :image-size="60" />
 
          <template v-else>
            <div v-for="(trip, ti) in trips" :key="ti" class="trip-card">
 
              <!-- 去程 -->
              <div v-if="trip.outbound" class="leg-block">
                <div class="leg-head">去程 · {{ legDate(trip.outbound) }}</div>
                <div class="leg-route">
                  {{ trip.outbound.from_station }} → {{ trip.outbound.to_station }}
                  <span v-if="trip.outbound.arrive_by" class="muted small">（{{ hhmm(trip.outbound.arrive_by) }} 前到）</span>
                </div>
 
                <!-- 去程候选车次（后端已带） -->
                <div v-if="legTrains(trip.outbound).length" class="trains">
                  <div v-for="(tr, k) in legTrains(trip.outbound)" :key="tr.train_no || k"
                       class="train-row" :class="{ conflict: tr.has_conflict, best: k === 0 }">
                    <div class="train-main">
                      <span v-if="k === 0" class="best-badge">推荐</span>
                      <span class="train-no">{{ tr.train_no }}</span>
                      <span class="train-time">{{ trainDepart(tr) }} → {{ trainArrive(tr) }}</span>
                      <span class="train-dur">{{ tr.duration }}</span>
                    </div>
                    <div class="train-seats">
                      <span v-for="label in SEAT_LABELS" :key="label" class="seat-badge"
                            :class="seatClass(seatOf(tr, label))">{{ label }} {{ seatText(seatOf(tr, label)) }}</span>
                    </div>
                    <div v-if="tr.has_conflict" class="conflict-warn">
                       与日程冲突{{ tr.conflict_titles && tr.conflict_titles.length ? '：' + tr.conflict_titles.join('、') : '' }}
                    </div>
                  </div>
                </div>
 
                <!-- 去程路线（直达不显示路线行；中转才显示，中转站跟在标签后） -->
                <div v-if="transferRoutes(trip.outbound).length" class="routes">
                  <div v-for="(r, j) in transferRoutes(trip.outbound)" :key="j" class="route-card transfer">
                    <el-tag size="small" type="info"> 中转：{{ (r.transfers || []).join('、') }}</el-tag>
                    <span v-if="routeScoreText(r)" class="muted small">{{ routeScoreText(r) }}</span>
                  </div>
                </div>
 
                <div class="leg-actions">
                  <el-button type="primary" size="small" @click="go(legDeeplink(trip.outbound, trip))">去 12306 预订</el-button>
                  <el-button v-if="trip.outbound.manual_hint" size="small" link @click="copyHint(trip.outbound)">复制检索说明</el-button>
                </div>
              </div>
 
              <!-- 返程（后端若给了 return 才显示） -->
              <div v-if="trip.return" class="leg-block">
                <div class="leg-head">返程 · {{ legDate(trip.return) }}</div>
                <div class="leg-route">
                  {{ trip.return.from_station }} → {{ trip.return.to_station }}
                  <span v-if="trip.return.depart_after" class="muted small">（{{ hhmm(trip.return.depart_after) }} 后走）</span>
                </div>
                <div v-if="legTrains(trip.return).length" class="trains">
                  <div v-for="(tr, k) in legTrains(trip.return)" :key="tr.train_no || k" class="train-row" :class="{ conflict: tr.has_conflict }">
                    <div class="train-main">
                      <span class="train-no">{{ tr.train_no }}</span>
                      <span class="train-time">{{ trainDepart(tr) }} → {{ trainArrive(tr) }}</span>
                      <span class="train-dur">{{ tr.duration }}</span>
                    </div>
                    <div class="train-seats">
                      <span v-for="label in SEAT_LABELS" :key="label" class="seat-badge"
                            :class="seatClass(seatOf(tr, label))">{{ label }} {{ seatText(seatOf(tr, label)) }}</span>
                    </div>
                  </div>
                </div>
                <div class="leg-actions">
                  <el-button type="primary" size="small" @click="go(legDeeplink(trip.return, trip))">去 12306 预订</el-button>
                </div>
              </div>
 
              <div v-if="trip.notes" class="trip-note">{{ trip.notes }}</div>
            </div>
 
            <el-alert v-if="bookingDisclaimer" type="info" :closable="false"
                      :title="bookingDisclaimer" style="margin-top: 10px" />
          </template>
        </section>
 
      </template>
 
      <el-empty v-else-if="!store.agendaLoading" description="选择范围后开始分析" />

      <!-- ⑤ 独立车次查询结果（与订票计划分离） -->
      <section v-if="store.trainQueryResults" class="agenda-section">
        <h3>🔍 车次查询结果</h3>
        <el-alert v-if="store.trainQueryResults.method === 'fallback'" type="warning" :closable="false" show-icon
                  title="12306 查询失败，当前显示占位数据。请检查网络连接。"
                  style="margin-bottom:8px;font-size:12px" />
        <div v-for="(day, di) in store.trainQueryResults.days" :key="di" class="day-group">
          <div class="day-label">{{ mmdd(day.date) }} {{ weekdayOf(day.date) }}</div>
          <div v-if="!day.trains || !day.trains.length" class="muted small" style="padding:4px 0">当日无车次</div>
          <div v-else class="trains">
            <div v-for="(tr, k) in day.trains" :key="tr.train_no || k" class="train-row">
              <div class="train-main">
                <span class="train-no">{{ tr.train_no }}</span>
                <span class="train-time">{{ trainDepart(tr) }} → {{ trainArrive(tr) }}</span>
                <span class="train-dur">{{ tr.duration }}</span>
                <el-button size="small" type="primary" plain
                           :loading="addingTrainKeys.has(day.date + '|' + tr.train_no)"
                           @click="addToPlan(day, tr)" style="margin-left:auto;flex-shrink:0">
                  加入计划
                </el-button>
              </div>
              <div class="train-seats">
                <span v-for="label in SEAT_LABELS" :key="label" class="seat-badge"
                      :class="seatClass(seatOf(tr, label))">{{ label }} {{ seatText(seatOf(tr, label)) }}</span>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  </el-drawer>
</template>
 
<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import dayjs from 'dayjs'
import { ElMessage } from 'element-plus'
import { useCalendarStore } from '@/stores/calendar'
import { useSpeech } from '@/composables/useSpeech'
import { recognizeTripVoice } from '@/api'
 
const store = useCalendarStore()
const { speak } = useSpeech()
const today = dayjs()
 
const SEAT_LABELS = ['二等座', '一等座', '商务座']
 
const WEEK = ['日', '一', '二', '三', '四', '五', '六']
const selStart = ref('')
const selEnd = ref('')
 
function _makeChips(start, count) {
  const chips = []
  for (let i = start; i < start + count; i++) {
    const d = today.add(i, 'day'); const ds = d.format('YYYY-MM-DD')
    chips.push({
      date: ds,
      label: i === 0 ? '今天' : `${d.month() + 1}/${d.date()} 周${WEEK[d.day()]}`,
      isToday: i === 0,
      inRange: selStart.value && selEnd.value && ds >= selStart.value && ds <= selEnd.value,
    })
  }
  return chips
}
const dateChipsRow1 = computed(() => _makeChips(0, 8))
const dateChipsRow2 = computed(() => _makeChips(8, 7))
 
const rangeDays = computed(() => {
  if (!selStart.value) return []
  const end = selEnd.value || selStart.value
  const out = []; let d = dayjs(selStart.value); const e = dayjs(end)
  while (d.isBefore(e) || d.isSame(e, 'day')) { out.push(d.format('YYYY-MM-DD')); d = d.add(1, 'day') }
  return out
})
 
function onChipClick(date) {
  if (!selStart.value || (selStart.value && selEnd.value)) {
    selStart.value = date; selEnd.value = ''
  } else {
    const [a, b] = [selStart.value, date].sort()
    if (dayjs(b).diff(dayjs(a), 'day') > 3) {
      ElMessage.warning('区间最多 4 天，请缩小范围')
      selStart.value = date; selEnd.value = ''
      return
    }
    selStart.value = a; selEnd.value = b
    store.runAgenda({ start_date: a, end_date: b })   // 主功能刷新
  }
}

/* ---------- 独立车次查询 ---------- */
const fromCity = ref(store.trainFromCity || '')
const toCity = ref(store.trainToCity || '')
const fromStation = ref(store.trainFromStation || '')
const toStation = ref(store.trainToStation || '')
const fromStations = ref([])
const toStations = ref([])
const addingTrainKeys = ref(new Set())
const manualTrips = ref([])

// 出发城市变更 → 加载该城市车站列表
async function onFromCityChange(city) {
  store.setTrainCities(city, toCity.value)
  fromStations.value = []
  fromStation.value = ''
  if (city) {
    fromStations.value = await store.fetchStationsForCity(city)
    if (fromStations.value.length) {
      fromStation.value = fromStations.value[0].station_name
      store.setTrainStations(fromStation.value, toStation.value)
    }
  }
}

// 到达城市变更 → 加载该城市车站列表
async function onToCityChange(city) {
  store.setTrainCities(fromCity.value, city)
  toStations.value = []
  toStation.value = ''
  if (city) {
    toStations.value = await store.fetchStationsForCity(city)
    if (toStations.value.length) {
      toStation.value = toStations.value[0].station_name
      store.setTrainStations(fromStation.value, toStation.value)
    }
  }
}

function onFromStationChange(code) {
  store.setTrainStations(code, toStation.value)
}

function onToStationChange(code) {
  store.setTrainStations(fromStation.value, code)
}

async function doQuery() {
  if (!fromStation.value || !toStation.value) {
    ElMessage.warning('请选择起止车站')
    return
  }
  if (!selStart.value) {
    ElMessage.warning('请选择查询日期')
    return
  }
  await store.runTrainQuery({
    from_station: fromStation.value,
    to_station: toStation.value,
    start_date: selStart.value,
    end_date: selEnd.value || selStart.value,
  })
}

/* ---------- 行程语音（Day5）：独立于主语音 VoiceButton）---------- */
const tripVoiceState = ref('idle')  // idle | recording | processing
let tripMediaRecorder = null
let tripAudioChunks = []

async function onTripVoiceClick() {
  if (tripVoiceState.value === 'idle') {
    await startTripRecording()
  } else if (tripVoiceState.value === 'recording') {
    await stopTripRecording()
  }
}

async function startTripRecording() {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { sampleRate: 16000, channelCount: 1, echoCancellation: true, noiseSuppression: true }
    })
    tripAudioChunks = []
    const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
      ? 'audio/webm;codecs=opus' : 'audio/webm'
    tripMediaRecorder = new MediaRecorder(stream, { mimeType })
    tripMediaRecorder.ondataavailable = (e) => { if (e.data.size > 0) tripAudioChunks.push(e.data) }
    tripMediaRecorder.onerror = () => { tripVoiceState.value = 'idle'; ElMessage.error('录音失败') }
    tripMediaRecorder.start()
    tripVoiceState.value = 'recording'
    // 清空日期，语音返回值将作为唯一日期来源
    selStart.value = ''
    selEnd.value = ''
    ElMessage.info('正在录音，请说出行程信息（如"明天从上海到北京的高铁"），再次点击停止')
  } catch (e) {
    ElMessage.error('无法访问麦克风：' + (e.message || '请检查权限'))
    tripVoiceState.value = 'idle'
  }
}

async function stopTripRecording() {
  if (!tripMediaRecorder || tripVoiceState.value !== 'recording') return
  return new Promise((resolve) => {
    tripMediaRecorder.onstop = async () => {
      // 释放麦克风
      tripMediaRecorder.stream.getTracks().forEach(t => t.stop())
      if (tripAudioChunks.length === 0) {
        tripVoiceState.value = 'idle'
        ElMessage.warning('录音太短，请重试')
        resolve()
        return
      }
      tripVoiceState.value = 'processing'

      // 构建 WAV blob
      const blob = new Blob(tripAudioChunks, { type: 'audio/webm' })
      let wavBlob
      try {
        wavBlob = await _webmToWav(blob)
      } catch {
        wavBlob = blob  // fallback: send raw webm
      }

      // 调用行程语音 API
      try {
        const res = await recognizeTripVoice(wavBlob)
        const data = res.data || res
        handleTripVoiceResult(data)
      } catch (e) {
        const msg = e?.response?.data?.message || e?.message || '识别失败'
        ElMessage.error('行程语音识别失败：' + msg)
      } finally {
        tripVoiceState.value = 'idle'
      }
      resolve()
    }
    tripMediaRecorder.stop()
  })
}

/** 简易 WebM → WAV 转换（单声道 16kHz 16-bit PCM） */
async function _webmToWav(blob) {
  const audioCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 })
  const arrayBuffer = await blob.arrayBuffer()
  const audioBuffer = await audioCtx.decodeAudioData(arrayBuffer)
  const pcm = audioBuffer.getChannelData(0)
  const int16 = new Int16Array(pcm.length)
  for (let i = 0; i < pcm.length; i++) {
    int16[i] = Math.max(-32768, Math.min(32767, Math.round(pcm[i] * 32767)))
  }
  const wavBuffer = new ArrayBuffer(44 + int16.length * 2)
  const view = new DataView(wavBuffer)
  const writeStr = (off, s) => { for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i)) }
  writeStr(0, 'RIFF'); view.setUint32(4, 36 + int16.length * 2, true); writeStr(8, 'WAVE')
  writeStr(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true)
  view.setUint16(22, 1, true); view.setUint32(24, 16000, true)
  view.setUint32(28, 32000, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true)
  writeStr(36, 'data'); view.setUint32(40, int16.length * 2, true)
  const int8 = new Uint8Array(wavBuffer)
  int8.set(new Uint8Array(int16.buffer), 44)
  audioCtx.close()
  return new Blob([wavBuffer], { type: 'audio/wav' })
}

/** 将语音识别的行程参数填入表单（plan_trip 和 need_trip_info 共用） */
function _applyTripParams(data) {
  if (data.from_station) {
    fromStation.value = data.from_station
    store.setTrainStations(data.from_station, data.to_station || '')
  }
  if (data.to_station) toStation.value = data.to_station
  if (data.from_city) fromCity.value = data.from_city
  if (data.to_city) toCity.value = data.to_city
  if (data.from_city || data.to_city) {
    store.setTrainCities(data.from_city || fromStation.value, data.to_city || toStation.value)
  }
  // 语音日期：支持多天范围（dates 数组）和单日（date）
  const dates = data.dates || []
  if (dates.length >= 2) {
    selStart.value = dates[0]
    selEnd.value = dates[dates.length - 1]
  } else if (data.date) {
    selStart.value = data.date
    selEnd.value = ''
  }
}

/** 处理行程语音识别结果（扁平 trip 格式） */
function handleTripVoiceResult(data) {
  if (!data) return

  const { action, date, speech, dates } = data

  _applyTripParams(data)

  if (action === 'plan_trip') {
    const dList = (dates && dates.length) ? dates : [date || dayjs().format('YYYY-MM-DD')]
    const qStart = dList[0]
    const qEnd   = dList[dList.length - 1]
    if (fromStation.value && toStation.value) {
      store.runTrainQuery({
        from_station: fromStation.value,
        to_station: toStation.value,
        start_date: qStart,
        end_date: qEnd,
      })
    }
    if (speech) ElMessage.success(speech)
  } else {
    ElMessage.warning(speech || '请补充出发地、目的地和日期信息')
  }
}

function addToPlan(day, train) {
  const key = day.date + '|' + train.train_no
  if (addingTrainKeys.value.has(key)) return
  addingTrainKeys.value.add(key)
  const trip = {
    from_city: fromCity.value,
    to_city: toCity.value,
    source: 'manual',
    outbound: {
      from_station: fromStation.value,
      to_station: toStation.value,
      suggest_depart_date: day.date,
      trains: [{ ...train, depart: trainDepart(train), arrive: trainArrive(train) }],
    },
  }
  manualTrips.value.push(trip)
  ElMessage.success('已添加到订票计划')
  setTimeout(() => addingTrainKeys.value.delete(key), 600)
}

/* ---------- 移动端 ---------- */
const isMobile = ref(false)
let resizeHandler = null
function checkMobile() { isMobile.value = window.innerWidth <= 768 }
onMounted(() => {
  checkMobile()
  let t = null
  resizeHandler = () => { clearTimeout(t); t = setTimeout(checkMobile, 200) }
  window.addEventListener('resize', resizeHandler)
})
onUnmounted(() => { if (resizeHandler) window.removeEventListener('resize', resizeHandler) })
 
/* ---------- 报告派生 ---------- */
const report = computed(() => store.agendaReport)
const a = computed(() => report.value?.data_analysis || {})
const brief = computed(() => report.value?.daily_briefing || { briefs: [], method: 'fallback' })
 
// 订票计划：纯展示后端 trips（兼容 trips / trips_v2）
const trips = computed(() => {
  const bp = report.value?.booking_plan || {}
  const backend = bp.trips_v2 || bp.trips || []
  return [...backend, ...manualTrips.value]
})
const bookingDisclaimer = computed(() => report.value?.booking_plan?.disclaimer || '')
 
/* ---------- 出发地天气逐天（兼容 by_date / 旧 by_city）---------- */
const weatherRaw = computed(() => report.value?.weather || null)
const departCityLabel = computed(() => weatherRaw.value?.depart_city || store.homeCity || '')
const weatherDays = computed(() => {
  const w = weatherRaw.value
  if (!w || w.method === 'unavailable') return []
  if (w.by_date && typeof w.by_date === 'object') {
    return Object.keys(w.by_date).sort().map(date => ({ date, ...(w.by_date[date] || {}) }))
      .filter(x => x.high != null || x.condition)
  }
  if (w.by_city && departCityLabel.value && w.by_city[departCityLabel.value]) {
    const c = w.by_city[departCityLabel.value]
    return c ? [{ date: c.date, ...c }] : []
  }
  return []
})
const weatherHints = computed(() => weatherRaw.value?.hints || [])
 
/* ---------- 分类柱状 ---------- */
const catEntries = computed(() => Object.entries(a.value.by_category || {}))
const maxCat = computed(() => Math.max(1, ...catEntries.value.map(([, n]) => n)))
const pct = (n) => `${Math.round((n / maxCat.value) * 100)}%`
 
/* ---------- 工具 ---------- */
const mmdd = (d) => (d ? dayjs(d).format('M月D日') : '')
const weekdayOf = (d) => (d ? '周' + WEEK[dayjs(d).day()] : '')
const fmtTemp = (t) => (t == null ? '–' : Math.round(t))
const hhmm = (dt) => {
  if (!dt) return ''
  // 兼容 "YYYY-MM-DD HH:MM" 或 "HH:MM"
  return dt.length > 5 ? dt.slice(11, 16) : dt
}
 
/* ---------- trip 字段兜底（对齐 build_booking_plan 结构）---------- */
function tripTitle(trip) {
  const from = trip.from_city || trip.outbound?.from_city || trip.outbound?.from_station || ''
  const to = trip.to_city || trip.destination || trip.outbound?.to_city || trip.outbound?.to_station || ''
  return `${from} → ${to}`
}
function legDate(leg) {
  return mmdd(leg?.suggest_depart_date || (leg?.arrive_by || leg?.depart_after || '').slice(0, 10))
}
// 候选车次：兼容 candidate_trains / trains
function legTrains(leg) {
  return (leg?.candidate_trains && leg.candidate_trains.length ? leg.candidate_trains
        : leg?.trains || []).slice(0, 3)
}
// 路线里只取中转（直达不展示路线行）
function transferRoutes(leg) {
  return (leg?.routes || []).filter(r => r.type === 'transfer' && (r.transfers || []).length)
}
function routeScoreText(r) {
  return (r.seat_score && r.seat_score > 0) ? `余票较多` : ''
}
// 车次时刻字段兼容 depart/depart_time
const trainDepart = (tr) => tr.depart || tr.depart_time || ''
const trainArrive = (tr) => tr.arrive || tr.arrive_time || ''
function seatOf(tr, label) { return (tr.seats || {})[label] }
function seatText(val) { return (val == null || val === '') ? '—' : val }
const seatClass = (val) => {
  if (!val || val === '售罄' || val === '无' || val === '--') return 'seat-none'
  if (val === '候补') return 'seat-wait'
  if (val === '有') return 'seat-has'
  return 'seat-count'
}
 
/* ---------- 跳转 / 复制 ---------- */
function go(url) { if (url) window.open(url, '_blank', 'noopener') }
function legDeeplink(leg, trip) {
  if (leg?.deeplink) return leg.deeplink
  const date = leg?.suggest_depart_date || (leg?.arrive_by || '').slice(0, 10) || ''
  const fs = encodeURIComponent(`${leg?.from_station || ''},${leg?.from_code || ''}`)
  const ts = encodeURIComponent(`${leg?.to_station || ''},${leg?.to_code || ''}`)
  return `https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc&fs=${fs}&ts=${ts}&date=${date}&flag=N,N,Y`
}
async function copyHint(leg) {
  try { await navigator.clipboard.writeText(leg.manual_hint || ''); ElMessage.success('已复制') }
  catch { ElMessage.warning('复制失败，请手动选择') }
}
 
/* ---------- 简报播报 ---------- */
function speakBrief(b) {
  const text = `${mmdd(b.date)}${b.weekday}。${b.summary}${(b.tips || []).join('。')}`
  store.setVoiceState('speaking')
  speak(text)
  setTimeout(() => store.setVoiceState('idle'), 300)
}
 
function onDrawerClose() { store.closeAgenda() }
 
/* ---------- 打开抽屉初始化 ---------- */
watch(() => store.agendaVisible, async (v) => {
  if (!v) return
  store.fetchTrainCities()
  // 恢复已持久化的城市 → 加载对应车站列表（v-model 不会触发 @change）
  // 同时把旧的 station_code 值修正为 station_name，保证可以匹配
  if (fromCity.value) {
    fromStations.value = await store.fetchStationsForCity(fromCity.value)
    const match = fromStations.value.find(s => s.station_name === fromStation.value)
    if (!match && fromStations.value.length) {
      fromStation.value = fromStations.value[0].station_name
      store.setTrainStations(fromStation.value, toStation.value)
    }
  }
  if (toCity.value) {
    toStations.value = await store.fetchStationsForCity(toCity.value)
    const match = toStations.value.find(s => s.station_name === toStation.value)
    if (!match && toStations.value.length) {
      toStation.value = toStations.value[0].station_name
      store.setTrainStations(fromStation.value, toStation.value)
    }
  }
  if (!store.agendaReport) {
    selStart.value = today.format('YYYY-MM-DD')
    selEnd.value = today.add(3, 'day').format('YYYY-MM-DD')
    store.runAgenda({ start_date: selStart.value, end_date: selEnd.value })
  }
})
</script>
 
<style scoped>
.agenda-toolbar { display: flex; flex-direction: column; gap: 6px; margin-bottom: 14px; }
.date-strip { display: flex; gap: 4px; }
.date-chip { flex: 1; min-width: 0; padding: 4px 2px; border-radius: 5px; font-size: 11px; cursor: pointer;
  background: var(--el-fill-color-light); color: #606266; user-select: none; text-align: center;
  transition: all .15s; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.date-chip:hover { background: var(--el-color-primary-light-9); }
.date-chip.is-today { color: var(--el-color-primary); font-weight: 700; box-shadow: inset 0 0 0 1px var(--el-color-primary); }
.date-chip.is-start, .date-chip.is-end { background: var(--el-color-primary); color: #fff; font-weight: 700; }
.date-chip.is-range { background: var(--el-color-primary-light-8); color: var(--el-color-primary); }
.range-hint { font-size: 12px; color: var(--el-color-primary); padding: 2px 0; display: flex; align-items: center; gap: 8px; }
.range-hint .muted { color: #909399; }
 
.agenda-body { min-height: 200px; }
.agenda-section { margin-bottom: 22px; }
.agenda-section h3 { margin: 0 0 10px; font-size: 15px; }
.sec-head { display: flex; align-items: center; gap: 8px; }
.muted { color: #909399; }
.small { font-size: 12px; }
 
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
 
.weather-row { display: flex; gap: 8px; flex-wrap: wrap; }
.w-card { flex: 1; min-width: 92px; background: var(--el-fill-color-light); border-radius: 8px; padding: 8px 10px; text-align: center; }
.w-card.extreme { box-shadow: inset 0 0 0 1px var(--el-color-warning); }
.w-date { font-size: 12px; color: #909399; }
.w-temp { font-size: 16px; font-weight: 700; color: var(--el-color-primary); margin: 2px 0; }
.w-cond { font-size: 12px; color: #606266; }
.w-precip { font-size: 11px; color: #909399; margin-top: 2px; }
.w-precip.wet { color: #409eff; font-weight: 600; }
.w-hint { font-size: 13px; color: #e6a23c; margin: 8px 0 0; }
 
/* 出行卡片 */
.trip-card { border: 1px solid var(--el-border-color-light); border-radius: 10px; padding: 12px; margin-bottom: 10px; }
.trip-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.trip-title { font-weight: 700; font-size: 15px; }
.leg-block { background: var(--el-fill-color-light); border-radius: 8px; padding: 10px; margin-bottom: 8px; }
.leg-head { font-size: 12px; color: #909399; }
.leg-route { font-weight: 600; margin: 2px 0 6px; }
.leg-actions { margin-top: 8px; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.trip-note { font-size: 12px; color: #909399; margin-top: 4px; }
 
.trains { margin-top: 4px; }
.train-row { padding: 6px 8px; border-radius: 6px; background: var(--el-bg-color); margin-bottom: 4px; }
.train-row.best { box-shadow: inset 0 0 0 1px var(--el-color-primary); }
.train-row.conflict { opacity: .65; }
.train-main { display: flex; align-items: center; gap: 8px; }
.best-badge { font-size: 10px; background: var(--el-color-primary); color: #fff; padding: 1px 6px; border-radius: 4px; }
.train-no { font-weight: 700; font-size: 14px; color: var(--el-color-primary); }
.train-time { font-size: 13px; color: #303133; }
.train-dur { font-size: 12px; color: #909399; }
.train-seats { display: flex; gap: 6px; margin-top: 4px; flex-wrap: wrap; }
.seat-badge { font-size: 11px; padding: 2px 6px; border-radius: 4px; }
.seat-none { background: #f0f0f0; color: #c0c4cc; }
.seat-wait { background: #fdf6ec; color: #e6a23c; }
.seat-has { background: #e1f3d8; color: #67c23a; }
.seat-count { background: #d9ecff; color: #409eff; }
.conflict-warn { font-size: 12px; color: #e6a23c; margin-top: 4px; }
 
.routes { margin-top: 6px; }
.route-card { border: 1px dashed var(--el-border-color-light); border-radius: 8px; padding: 6px 10px; margin: 6px 0;
  display: flex; align-items: center; gap: 8px; }
 
@media (max-width: 768px) {
  .agenda-toolbar { gap: 10px; }
  .date-chip { font-size: 10px; padding: 3px 1px; }
  .stat-row { grid-template-columns: 1fr 1fr; }
  .bar { flex-wrap: wrap; }
  .bar-name { width: auto; }
  .train-main { flex-wrap: wrap; }
  .train-no { width: 100%; }
  .w-card { min-width: 80px; }
}
@media (max-width: 480px) { .stat-row { grid-template-columns: 1fr; } .query-row > * { flex: 1 1 100% !important; min-width: 100% !important; } .query-arrow { display: none; } }

/* ---- 抽屉标题行（含语音按钮）---- */
.drawer-title-row { display: flex; align-items: center; justify-content: space-between; width: 100%; }
.trip-voice-btn { width: 44px; height: 44px; font-size: 22px; flex-shrink: 0; }
.mic-icon-large { line-height: 1; }
.mic-icon-large.pulse { animation: mic-pulse 1.2s ease-in-out infinite; }
@keyframes mic-pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.5; transform: scale(1.15); }
}

/* ---- 独立车次查询 ---- */
.query-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 6px 0 2px; }
.query-arrow { font-weight: 700; color: var(--el-color-primary); font-size: 14px; }
.day-group { border-top: 1px dashed var(--el-border-color-light); padding: 10px 0; }
.day-group:first-child { border-top: none; padding-top: 0; }
.day-label { font-weight: 600; font-size: 14px; color: var(--el-color-primary); margin-bottom: 6px; }
/* 查询结果每条车次独立卡片灰底 */
.day-group .train-row { background: var(--el-fill-color-light); }
</style>