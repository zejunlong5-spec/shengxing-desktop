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
    <template #header>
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
        <span role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" v-for="chip in dateChipsRow1" :key="chip.date" class="date-chip"
              :class="{ 'is-today':chip.isToday, 'is-start':chip.date===selStart,
                        'is-end':chip.date===selEnd, 'is-range':chip.inRange }"
              @click="onChipClick(chip.date)">{{ chip.label }}</span>
      </div>
      <div class="date-strip">
        <span role="button" tabindex="0" @keydown.enter.prevent="$event.currentTarget.click()" @keydown.space.prevent="$event.currentTarget.click()" v-for="chip in dateChipsRow2" :key="chip.date" class="date-chip"
              :class="{ 'is-today':chip.isToday, 'is-start':chip.date===selStart,
                        'is-end':chip.date===selEnd, 'is-range':chip.inRange }"
              @click="onChipClick(chip.date)">{{ chip.label }}</span>
      </div>
      <div class="range-hint">
        <span v-if="selStart && selEnd">已选 {{ mmdd(selStart) }} – {{ mmdd(selEnd) }}（{{ rangeDays.length }} 天）</span>
        <span v-else-if="selStart">起点 {{ mmdd(selStart) }}，再点一天选终点（最多 4 天）</span>
        <span v-else class="muted">点选日期：单日或区间，分析该范围日程</span>
        <el-button size="small" text :loading="store.agendaLoading"
                   @click="refreshReport" title="强制刷新报告">刷新</el-button>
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
              <span class="bar-name">{{ catLabel(cat) }}</span>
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
 
        <!-- ② 每日简报（独立加载，不阻塞统计/订票首屏） -->
        <section v-if="report.daily_briefing || store.briefingLoading" class="agenda-section">
          <div class="sec-head">
            <h3> 每日简报</h3>
            <span v-if="store.briefingLoading" class="muted small">AI 生成中…</span>
          </div>
          <div v-if="store.briefingLoading && !brief.briefs.length"
               v-loading="true" element-loading-text="正在生成每日简报…"
               class="brief-loading"></div>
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
        <section v-else-if="weatherUnavailable" class="agenda-section">
          <h3> 出发地天气</h3>
          <p class="w-hint">天气服务暂时连不上，这次没能查到天气；不影响日程和车次查询，稍后点刷新可重试。</p>
        </section>
 
      </template>
 
      <el-empty v-else-if="!store.agendaLoading" :description="store.agendaOffline ? '连不上本地服务，暂时做不了行程分析；日程本身仍可在首页查看，服务恢复后点刷新重试' : '选择范围后开始分析'" />

      <!-- ⑤ 独立火车/机票查询（入口 + 结果，与订票计划分离） -->
      <section class="agenda-section">
        <h3>🔍 火车机票查询</h3>

        <!-- 查询入口：火车/机场切换（航班状态已收进「机场」tab 内，不再顶层并列） -->
        <div class="query-mode">
          <el-radio-group v-model="transitMode" size="small" @change="onTransitModeChange">
            <el-radio-button value="train">火车站</el-radio-button>
            <el-radio-button value="airport">机场</el-radio-button>
          </el-radio-group>
        </div>

        <div v-if="transitMode === 'train'" class="trip-query">
          <div class="trip-row">
            <span class="trip-label">出发</span>
            <LetterSelect v-model="fromCountry" placeholder="国家" :options="trainCountryOptions" class="trip-ctrl" @change="onFromCountryChange" />
            <LetterSelect v-model="fromCity" placeholder="城市" :options="fromTrainCityOptions" class="trip-ctrl" @change="onFromCityChange" />
            <LetterSelect v-model="fromStation" placeholder="车站" :options="fromStationOptions" class="trip-ctrl" @change="onFromStationChange" />
            <el-date-picker v-model="trainDate" type="date" size="small" value-format="YYYY-MM-DD" placeholder="出发日期" class="trip-date" />
          </div>
          <div class="trip-row">
            <span class="trip-label">到达</span>
            <LetterSelect v-model="toCountry" placeholder="国家" :options="trainCountryOptions" class="trip-ctrl" @change="onToCountryChange" />
            <LetterSelect v-model="toCity" placeholder="城市" :options="toTrainCityOptions" class="trip-ctrl" @change="onToCityChange" />
            <LetterSelect v-model="toStation" placeholder="车站" :options="toStationOptions" class="trip-ctrl" @change="onToStationChange" />
            <el-button type="primary" size="small" :loading="store.trainQueryLoading" class="trip-btn" @click="doQuery">查询</el-button>
          </div>
        </div>

        <div v-else-if="transitMode === 'airport'" class="trip-query">
          <!-- 机场内二级切换：查机票 / 查航班状态（航班状态收进机场，不再与火车站/机场顶层并列） -->
          <div class="query-mode" style="margin-bottom:8px">
            <el-radio-group v-model="airportSubMode" size="small">
              <el-radio-button value="flight">查机票</el-radio-button>
              <el-radio-button value="status">查航班状态</el-radio-button>
            </el-radio-group>
          </div>

          <template v-if="airportSubMode === 'flight'">
            <div class="trip-row airport-row">
              <span class="trip-label">出发</span>
              <LetterSelect v-model="fromAirportCountry" placeholder="国家" :options="airportCountryOptions" class="trip-ctrl airport-country" @change="onFromAirportCountryChange" />
              <LetterSelect v-model="fromAirportCity" placeholder="城市" :options="fromAirportCityOptions" class="trip-ctrl airport-city" @change="onFromAirportCityChange" />
              <el-select v-model="fromAirport" placeholder="机场名/城市/三字码" size="small" clearable
                         filterable remote allow-create default-first-option class="trip-ctrl airport-name-input"
                         popper-class="airport-select-popper" :loading="airportSearching.from"
                         :remote-method="(q) => searchAirports(true, q)"
                         no-data-text="输入机场名、城市或三字码搜索"
                         @visible-change="(open) => onAirportDropdownVisible(true, open)"
                         @change="fromAirportResolved = null" @keyup.enter="doFlightQuery">
                <el-option v-for="a in fromAirportOptions" :key="a.value" :label="a.label" :value="a.value">
                  <span>{{ a.detailLabel }}</span>
                </el-option>
              </el-select>
              <el-date-picker v-model="flightDate" type="date" size="small" value-format="YYYY-MM-DD" placeholder="出发日期" class="trip-date" />
            </div>
            <div class="trip-row airport-row">
              <span class="trip-label">到达</span>
              <LetterSelect v-model="toAirportCountry" placeholder="国家" :options="airportCountryOptions" class="trip-ctrl airport-country" @change="onToAirportCountryChange" />
              <LetterSelect v-model="toAirportCity" placeholder="城市" :options="toAirportCityOptions" class="trip-ctrl airport-city" @change="onToAirportCityChange" />
              <el-select v-model="toAirport" placeholder="机场名/城市/三字码" size="small" clearable
                         filterable remote allow-create default-first-option class="trip-ctrl airport-name-input"
                         popper-class="airport-select-popper" :loading="airportSearching.to"
                         :remote-method="(q) => searchAirports(false, q)"
                         no-data-text="输入机场名、城市或三字码搜索"
                         @visible-change="(open) => onAirportDropdownVisible(false, open)"
                         @change="toAirportResolved = null" @keyup.enter="doFlightQuery">
                <el-option v-for="a in toAirportOptions" :key="a.value" :label="a.label" :value="a.value">
                  <span>{{ a.detailLabel }}</span>
                </el-option>
              </el-select>
              <el-button type="primary" size="small" :loading="store.flightLoading" class="trip-btn" @click="doFlightQuery">查询机票</el-button>
            </div>
            <div v-if="toAirportCityHint" class="trip-row airport-hint-row">
              <span class="trip-label"></span>
              <span class="muted small">{{ toAirportCityHint }}</span>
            </div>
            <div class="trip-row">
              <span class="trip-label">携程</span>
              <div class="trip-ctrl" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                <el-button size="small" type="warning" plain
                           :disabled="!fromAirportCode || !toAirportCode || !flightDate"
                           @click="openCtrip">
                  查看携程实时价
                </el-button>
                <span class="muted small">默认浏览器打开携程实时航班，可登录比价/下单</span>
              </div>
            </div>
          </template>

          <template v-else>
            <div class="trip-row">
              <span class="trip-label">航班</span>
              <el-input v-model="statusFlightNo" size="small" placeholder="航班号，如 MU5102" class="trip-ctrl" clearable @keyup.enter="doStatusQuery" />
              <el-date-picker v-model="statusDate" type="date" size="small" value-format="YYYY-MM-DD" placeholder="日期（默认今天）" class="trip-date" />
              <el-button type="primary" size="small" :loading="store.flightStatusLoading" class="trip-btn" @click="doStatusQuery">查状态</el-button>
            </div>
            <div class="trip-row">
              <span class="trip-label"></span>
              <span class="muted small">数据源：飞常准 · 实时延误 / 登机口 / 准点率 / 空中位置</span>
            </div>
          </template>
        </div>

        <template v-if="transitMode === 'train'">
        <el-alert v-if="trainQueryWarning" type="warning" :closable="false" show-icon
                  :title="trainQueryWarning"
                  style="margin-bottom:8px;font-size:12px" />
        <div v-for="(day, di) in trainQueryDays" :key="di" class="day-group">
          <div class="day-label">{{ mmdd(day.date) }} {{ weekdayOf(day.date) }}</div>
          <div v-if="!day.trains || !day.trains.length" class="muted small station-empty" style="padding:4px 0"
               :class="{ 'flight-error': day.query_error && day.query_error !== 'no_trains' }">
            <span>{{ trainEmptyText(day) }}</span>
            <el-button v-if="day.from_station_filtered_count" link type="primary" size="small"
                       @click="queryAllCityStations('from')">
              查看{{ fromCity }}全市各站出发（另有 {{ day.from_station_filtered_count }} 趟）
            </el-button>
            <el-button v-if="day.to_station_filtered_count" link type="primary" size="small"
                       @click="queryAllCityStations('to')">
              查看{{ toCity }}全市各站到达（另有 {{ day.to_station_filtered_count }} 趟）
            </el-button>
          </div>
          <div v-else class="trains">
            <div v-if="day.from_station_filtered_count || day.to_station_filtered_count" class="station-filter-hint">
              <span>已隐藏不属于所选车站的同城车次。</span>
              <el-button v-if="day.from_station_filtered_count" link type="primary" size="small"
                         @click="queryAllCityStations('from')">查看全市出发</el-button>
              <el-button v-if="day.to_station_filtered_count" link type="primary" size="small"
                         @click="queryAllCityStations('to')">查看全市到达</el-button>
            </div>
            <div v-for="(tr, k) in day.trains" :key="trainRowKey(tr, k)" class="train-row">
              <div class="train-main">
                <span class="train-no">{{ tr.train_no }}</span>
                <span class="train-time">{{ trainDepart(tr) }} → {{ trainArriveText(tr) }}</span>
                <span class="train-dur">{{ tr.duration }}</span>
                <el-button size="small" type="primary" plain
                           :loading="addingTrainKeys.has(day.date + '|' + trainRowKey(tr))"
                           @click="addToPlan(day, tr)" style="margin-left:auto;flex-shrink:0">
                  加入计划
                </el-button>
              </div>
              <div v-if="trainRoute(tr)" class="train-route">实际乘降：{{ trainRoute(tr) }}</div>
              <div class="train-seats">
                <span v-for="label in visibleSeatLabels(tr)" :key="label" class="seat-badge"
                      :class="seatClass(seatOf(tr, label))">{{ label }} {{ seatText(seatOf(tr, label)) }}<em v-if="seatPrice(tr, label)" class="seat-price">¥{{ seatPrice(tr, label) }}</em></span>
              </div>
            </div>
          </div>
        </div>
        </template>

        <template v-if="transitMode === 'airport' && airportSubMode === 'flight'">
        <!-- 机票查询结果（与火车同样的行式布局） -->
        <div v-if="store.flightQueried" class="day-group">
          <div class="day-label">{{ mmdd(flightDate) }} {{ weekdayOf(flightDate) }} · 航班</div>
          <div v-if="store.flightLoading" class="muted small" style="padding:4px 0">正在查询航班…</div>
          <div v-else-if="store.flightError" class="flight-error">{{ store.flightError }}</div>
          <template v-else>
          <el-alert v-if="store.flightWarning" type="warning" :closable="false" show-icon
                    :title="store.flightWarning" style="margin-bottom:8px;font-size:12px" />
          <div v-if="!store.flightResults.length" class="muted small" style="padding:4px 0">成功查询的航线未返回航班</div>
          <div v-else class="trains">
            <div v-for="(f, k) in store.flightResults" :key="(f.flightno || '') + '|' + (f.depart_time || '') + '|' + k" class="train-row">
              <div class="train-main">
                <span class="train-no">{{ f.flightno }}</span>
                <span class="train-time">{{ f.depart_time }}<em v-if="f.depart_date_add && f.depart_date_add !== '0'">+{{ f.depart_date_add }}</em>
                  → {{ f.arrive_time }}<em v-if="f.arrive_date_add && f.arrive_date_add !== '0'">+{{ f.arrive_date_add }}</em></span>
                <span class="train-dur">{{ f.costtime }}</span>
                <el-button size="small" type="primary" plain
                           :loading="addingFlightKeys.has(flightDate + '|' + f.flightno + '|' + f.depart_time)"
                           @click="addFlightToPlan(flightDate, f)" style="margin-left:auto;flex-shrink:0">
                  加入计划
                </el-button>
                <!-- 预订跳转按钮仅在「加入计划」后于计划卡片中显示，与火车票查询结果一致 -->
              </div>
              <div class="train-seats">
                <span class="seat-badge seat-has">{{ f.from_code }} → {{ f.to_code }}</span>
                <span v-if="f.airline" class="seat-badge">{{ f.airline }}</span>
                <span v-if="f.stopnum && f.stopnum !== '0'" class="seat-badge seat-wait">经停 {{ f.stopnum }} 次</span>
                <span v-else class="seat-badge seat-has">直飞</span>
                <span v-if="f.minprice" class="seat-badge seat-has">参考价 <em class="seat-price">¥{{ f.minprice }}</em></span>
              </div>
            </div>
          </div>
          </template>
        </div>
        </template>

        <template v-if="transitMode === 'airport' && airportSubMode === 'status'">
          <div v-if="!store.flightStatusQueried" class="muted small" style="padding:8px 0">输入航班号后点击「查状态」，可看实时延误、登机口、准点率与空中位置。</div>
          <div v-else-if="store.flightStatusLoading" class="muted small" style="padding:8px 0">正在查询航班实时状态…</div>
          <div v-else-if="store.flightStatusError" class="flight-error">{{ store.flightStatusError }}</div>
          <div v-else-if="store.flightStatus" class="flight-status-card">
            <div class="fs-head">
              <span class="fs-no">{{ store.flightStatus.flight_no }}</span>
              <span v-if="fsAirline" class="fs-airline">{{ fsAirline }}</span>
              <el-tag v-if="fsDetail.status" size="small" :type="statusTagType(fsDetail.status)" style="margin-left:auto">{{ fsDetail.status }}</el-tag>
            </div>
            <div class="fs-route">
              <div class="fs-leg">
                <div class="fs-airport">{{ fsAirportLabel(fsDepCode) }}<em v-if="fsRouteCity(fsDepCode)" class="fs-code"> {{ fsDepCode }}</em><em v-if="fsDetail.dep_terminal" class="fs-term"> {{ fsDetail.dep_terminal }}</em></div>
                <div class="fs-time">
                  <template v-if="fsHasTimes">{{ fmtHm(fsDetail.scheduled_dep) }}<em v-if="fsDetail.actual_dep && fsDetail.actual_dep !== fsDetail.scheduled_dep" class="fs-actual"> / 实际 {{ fmtHm(fsDetail.actual_dep) }}</em></template>
                  <span v-else class="muted small">开放数据没有起降时刻</span>
                </div>
              </div>
              <div class="fs-arrow">→</div>
              <div class="fs-leg">
                <div class="fs-airport">{{ fsAirportLabel(fsArrCode) }}<em v-if="fsRouteCity(fsArrCode)" class="fs-code"> {{ fsArrCode }}</em><em v-if="fsDetail.arr_terminal" class="fs-term"> {{ fsDetail.arr_terminal }}</em></div>
                <div class="fs-time">
                  <template v-if="fsHasTimes">{{ fmtHm(fsDetail.scheduled_arr) }}<em v-if="fsDetail.actual_arr && fsDetail.actual_arr !== fsDetail.scheduled_arr" class="fs-actual"> / 实际 {{ fmtHm(fsDetail.actual_arr) }}</em></template>
                  <span v-else class="muted small">开放数据没有起降时刻</span>
                </div>
              </div>
            </div>
            <div v-if="hasFsMeta" class="fs-meta">
              <span v-if="fsDetail.checkin_counter">值机柜台 {{ fsDetail.checkin_counter }}</span>
              <span v-if="fsDetail.gate">登机口 {{ fsDetail.gate }}</span>
              <span v-if="fsDetail.aircraft_type">机型 {{ fsDetail.aircraft_type }}</span>
              <span v-if="fsDetail.aircraft_number">注册号 {{ fsDetail.aircraft_number }}</span>
            </div>
            <div v-if="fsComfortItems.length" class="fs-punct">
              <span v-for="item in fsComfortItems" :key="item">{{ item }}</span>
            </div>
            <div v-if="fsBaggage.available" class="fs-baggage">
              <div class="fs-baggage-main">
                <span class="fs-baggage-label">行李额</span>
                <span>{{ fsBaggage.summary }}</span>
                <el-button v-if="fsBaggage.expandable" link type="primary" size="small"
                           :aria-expanded="baggageExpanded" @click="baggageExpanded = !baggageExpanded">
                  {{ baggageExpanded ? '收起' : '详细规则' }}
                </el-button>
              </div>
              <div v-if="baggageExpanded" class="fs-baggage-detail">
                <section v-for="group in fsBaggage.groups" :key="group.label">
                  <strong>{{ group.label }}</strong>
                  <p v-for="(item, index) in group.items" :key="index">{{ item }}</p>
                </section>
                <p class="fs-baggage-note">以上为机场/数据源提供的通用说明，实际额度以购票舱位和航司规定为准。</p>
              </div>
            </div>
            <div v-if="store.flightStatus.realtime_location" class="fs-loc">
              📡 实时位置：{{ store.flightStatus.realtime_location.latitude }}, {{ store.flightStatus.realtime_location.longitude }}
              <span v-if="store.flightStatus.realtime_location.altitude"> · 高度 {{ store.flightStatus.realtime_location.altitude }}<template v-if="fsIsOpen"> 米</template></span>
              <span v-if="store.flightStatus.realtime_location.ground_speed"> · 地速 {{ store.flightStatus.realtime_location.ground_speed }}<template v-if="fsIsOpen"> 公里/时</template></span>
            </div>
            <div v-if="fsIsOpen" class="fs-open">
              <div v-if="store.flightStatus.spoken" class="fs-open-spoken">{{ store.flightStatus.spoken }}</div>
              <div v-if="store.flightStatus.remaining_km" class="muted small">
                离目的地约 {{ store.flightStatus.remaining_km }} 公里<template v-if="fsEtaText"> · 按当前地速估算还要约 {{ fsEtaText }}</template>
              </div>
              <div v-if="store.flightStatus.fallback_reason" class="muted small">飞常准当前不可用：{{ store.flightStatus.fallback_reason }}</div>
              <div v-if="store.flightStatus.limitations" class="muted small">{{ store.flightStatus.limitations }}</div>
            </div>
            <div class="fs-foot muted small">数据来源{{ fsSourceLabel }} · 更新于 {{ store.flightStatus.fetched_at }}<span v-if="store.flightStatus.cached">（缓存）</span></div>
          </div>
        </template>
      </section>

      <!-- ④ 12306 订票计划 —— 纯展示后端 booking_plan.trips -->
      <section v-if="report && (report.booking_plan || manualFlights.length)" class="agenda-section">
        <h3> 订票计划</h3>
 
        <el-empty v-if="!trips.length && !visibleManualFlights.length" description="本时段无需出行" :image-size="60" />
 
        <template v-else>
          <div v-for="(trip, ti) in trips" :key="tripKey(trip)" class="trip-card">
 
            <!-- 去程 -->
            <div v-if="trip.outbound" class="leg-block">
              <div class="leg-head">去程 · {{ legDate(trip.outbound) }}</div>
              <div class="leg-route">
                {{ trip.outbound.from_station }} → {{ trip.outbound.to_station }}
                <span v-if="trip.outbound.arrive_by" class="muted small">（{{ hhmm(trip.outbound.arrive_by) }} 前到）</span>
              </div>
 
              <!-- 去程候选车次（后端已带） -->
              <div v-if="legTrains(trip.outbound).length" class="trains">
                <div v-for="(tr, k) in legTrains(trip.outbound)" :key="trainRowKey(tr, k)"
                     class="train-row" :class="{ conflict: tr.has_conflict, best: k === 0 }">
                  <div class="train-main">
                    <span v-if="k === 0" class="best-badge">推荐</span>
                    <span class="train-no">{{ tr.train_no }}</span>
                    <span class="train-time">{{ trainDepart(tr) }} → {{ trainArriveText(tr) }}</span>
                    <span class="train-dur">{{ tr.duration }}</span>
                  </div>
                  <div v-if="trainRoute(tr)" class="train-route">实际乘降：{{ trainRoute(tr) }}</div>
                  <div class="train-seats">
                    <span v-for="label in visibleSeatLabels(tr)" :key="label" class="seat-badge"
                          :class="seatClass(seatOf(tr, label))">{{ label }} {{ seatText(seatOf(tr, label)) }}<em v-if="seatPrice(tr, label)" class="seat-price">¥{{ seatPrice(tr, label) }}</em></span>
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
                <el-button size="small" type="danger" plain @click="cancelTrip(trip)">取消计划</el-button>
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
                <div v-for="(tr, k) in legTrains(trip.return)" :key="trainRowKey(tr, k)" class="train-row" :class="{ conflict: tr.has_conflict }">
                  <div class="train-main">
                    <span class="train-no">{{ tr.train_no }}</span>
                    <span class="train-time">{{ trainDepart(tr) }} → {{ trainArriveText(tr) }}</span>
                    <span class="train-dur">{{ tr.duration }}</span>
                  </div>
                  <div v-if="trainRoute(tr)" class="train-route">实际乘降：{{ trainRoute(tr) }}</div>
                  <div class="train-seats">
                    <span v-for="label in visibleSeatLabels(tr)" :key="label" class="seat-badge"
                          :class="seatClass(seatOf(tr, label))">{{ label }} {{ seatText(seatOf(tr, label)) }}<em v-if="seatPrice(tr, label)" class="seat-price">¥{{ seatPrice(tr, label) }}</em></span>
                  </div>
                </div>
              </div>
              <div class="leg-actions">
                <el-button type="primary" size="small" @click="go(legDeeplink(trip.return, trip))">去 12306 预订</el-button>
              </div>
            </div>
 
            <div v-if="trip.notes" class="trip-note">{{ trip.notes }}</div>
          </div>

          <!-- 手动加入计划的航班 -->
          <div v-for="(fl, fi) in visibleManualFlights" :key="flightKey(fl)" class="trip-card">
            <div class="leg-block">
              <div class="leg-head">航班 · {{ fl.date }}</div>
              <div class="leg-route">
                {{ fl.from_city || fl.from_code }}<span v-if="fl.from_city" class="muted small">（{{ fl.from_code }}）</span>
                → {{ fl.to_city || fl.to_code }}<span v-if="fl.to_city" class="muted small">（{{ fl.to_code }}）</span>
                <span v-if="fl.airline" class="muted small">{{ fl.airline }}</span>
              </div>
              <div class="trains">
                <div class="train-row">
                  <div class="train-main">
                    <span class="train-no">{{ fl.flightno }}</span>
                    <span class="train-time">{{ fl.depart_time }} → {{ fl.arrive_time }}<em v-if="fl.arrive_date_add && fl.arrive_date_add !== '0'">+{{ fl.arrive_date_add }}</em></span>
                    <span class="train-dur">{{ fl.costtime }}</span>
                  </div>
                  <div class="train-seats">
                    <span v-if="fl.stopnum && fl.stopnum !== '0'" class="seat-badge seat-wait">经停 {{ fl.stopnum }} 次</span>
                    <span v-else class="seat-badge seat-has">直飞</span>
                    <span v-if="fl.price" class="seat-badge seat-has">参考价 <em class="seat-price">¥{{ fl.price }}</em></span>
                  </div>
                </div>
              </div>
              <div v-if="isManualAirlineBooking(fl)" class="booking-manual-hint muted small">
                该航司官网暂不支持自动填写，可复制行程后手动选择航线和日期；也可优先使用已带航线、日期的携程查询。
              </div>
              <div class="leg-actions">
                <el-button v-if="ctripUrl(fl, fl.date)"
                           :type="isCtripPrimary(fl) ? 'primary' : 'warning'"
                           :plain="!isCtripPrimary(fl)"
                           size="small" @click="openCtripFlight(fl)">
                  去携程查航班并预订
                </el-button>
                <el-button v-if="airlineSite(fl.flightno)"
                           :type="isCtripPrimary(fl) ? 'default' : 'primary'"
                           :plain="isCtripPrimary(fl)"
                           size="small" @click="openAirlineBooking(fl, fl.date)">
                  {{ airlineButtonText(fl) }}
                </el-button>
                <el-button size="small" type="danger" plain @click="cancelFlight(fl)">取消计划</el-button>
              </div>
            </div>
          </div>
 
          <!-- 免责提示按交通方式分开：火车计划显示 12306 文案，机票计划显示航司/携程文案，避免串味 -->
          <el-alert v-if="trips.length" type="info" :closable="false"
                    :title="bookingDisclaimer" style="margin-top: 10px" />
          <el-alert v-if="visibleManualFlights.length" type="info" :closable="false"
                    :title="FLIGHT_DISCLAIMER" style="margin-top: 10px" />
        </template>
      </section>
    </div>
  </el-drawer>
</template>
 
<script setup>
import { ref, computed, watch, nextTick, onMounted, onUnmounted } from 'vue'
import dayjs from 'dayjs'
import { ElMessage } from 'element-plus'
import { useCalendarStore } from '@/stores/calendar'
import { useSpeech } from '@/composables/useSpeech'
import { recognizeTripVoice, resolveStation, listStations } from '@/api'
import { catLabel } from '@/config/categories'
import { getUserMediaWithPreferredMic } from '@/utils/micDevice'
import { useCalendarDay } from '@/composables/useCalendarDay'
import LetterSelect from './LetterSelect.vue'
import {
  airlineSite,
  flightBookUrl,
  airlineBookingMode,
  airlineBookingButtonText,
  flightRouteText,
  ctripFlightUrl,
} from '@/config/flightBooking'
import { summarizeBaggage, compactStatusText, compactAirlineName } from '@/utils/flightStatusDisplay'
 
const store = useCalendarStore()
const { speak } = useSpeech()
// 使用响应式 store.today，而不是组件创建时的 dayjs()，跨午夜后日期条才会前进。
const today = computed(() => dayjs(store.today))
 
const SEAT_LABELS = ['二等座', '一等座', '商务座', '软卧/动卧', '高级软卧', '硬卧', '软座', '硬座', '无座']
 
const WEEK = ['日', '一', '二', '三', '四', '五', '六']
const selStart = ref('')
const selEnd = ref('')
 
function _makeChips(start, count) {
  const chips = []
  for (let i = start; i < start + count; i++) {
    const d = today.value.add(i, 'day'); const ds = d.format('YYYY-MM-DD')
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

/** 刷新按钮：按当前已选区间重新生成报告 */
function refreshReport() {
  const s = selStart.value || today.value.format('YYYY-MM-DD')
  const e = selEnd.value || s
  if (!selStart.value) selStart.value = s
  if (!selEnd.value) selEnd.value = e
  store.runAgenda({ start_date: s, end_date: e })
}

/* ---------- 独立车次查询（国家 → 城市 → 站点 三级联动） ---------- */
const LS = (k, d = '') => (typeof localStorage !== 'undefined' && localStorage.getItem(k)) || d
const fromCountry = ref(LS('trainFromCountry', '中国'))
const toCountry = ref(LS('trainToCountry', '中国'))
const fromCity = ref(store.trainFromCity || store.homeCity || '')
const toCity = ref(store.trainToCity || '')
const fromStation = ref(store.trainFromStation || '')
const toStation = ref(store.trainToStation || '')
const fromStations = ref([])
const toStations = ref([])
const addingTrainKeys = ref(new Set())
const MANUAL_TRIPS_LS = 'shengxing.manualTripPlans.v1'
const CANCELLED_TRIP_KEYS_LS = 'shengxing.cancelledTripKeys.v1'
function loadStoredList(key) {
  try {
    const parsed = JSON.parse(localStorage.getItem(key) || '[]')
    return Array.isArray(parsed) ? parsed.filter(x => x && typeof x === 'object') : []
  } catch {
    return []
  }
}
const manualTrips = ref(loadStoredList(MANUAL_TRIPS_LS + '.trains'))
const manualFlights = ref(loadStoredList(MANUAL_TRIPS_LS + '.flights'))
function persistManualPlans() {
  try {
    localStorage.setItem(MANUAL_TRIPS_LS + '.trains', JSON.stringify(manualTrips.value.slice(-100)))
    localStorage.setItem(MANUAL_TRIPS_LS + '.flights', JSON.stringify(manualFlights.value.slice(-100)))
  } catch { /* 存储不可用时仍保留当前页面内的计划 */ }
}
function loadCancelledTripKeys() {
  try {
    const parsed = JSON.parse(localStorage.getItem(CANCELLED_TRIP_KEYS_LS) || '[]')
    return new Set(Array.isArray(parsed) ? parsed.filter(x => typeof x === 'string') : [])
  } catch {
    return new Set()
  }
}
// 取消是用户的持久选择：日期切换会重算 report，不能因此让卡片复活。
const cancelledTripKeys = ref(loadCancelledTripKeys())
function persistCancelledTripKeys() {
  try {
    localStorage.setItem(CANCELLED_TRIP_KEYS_LS, JSON.stringify([...cancelledTripKeys.value]))
  } catch { /* 隐私模式/存储不可用时仍保留本次会话内的取消 */ }
}

/* ---------- 机场查询（国家 → 城市 → 机场，与火车站同构） ---------- */
const transitMode = ref('train')
// 机场 tab 内二级切换：查机票 / 查航班状态（航班状态不再与火车站/机场顶层并列）
const airportSubMode = ref('flight')
const fromAirportCountry = ref('中国')
const toAirportCountry = ref('中国')
const fromAirportCity = ref(store.airportFromCity || store.homeCity || '')
const toAirportCity = ref('')
// 到达机场城市若为「自动带入」（跟随火车到达 / 系统默认），记下这个自动值；
// 用户手动改过之后（清空该标记）就不再被自动逻辑覆盖。
const airportToAuto = ref('')
// 火车到达城市没有民航机场时的提示（如东莞 → 建议广州/深圳/惠州）
const toAirportCityHint = ref('')
const fromAirport = ref('')
const toAirport = ref('')
const fromAirports = ref([])
const toAirports = ref([])
// 直接输入机场名/代码时保存解析结果，避免只能从当前城市列表反查 IATA。
const fromAirportResolved = ref(null)
const toAirportResolved = ref(null)

/* ---------- 带字母索引的下拉选项 ---------- */
const trainCountryOptions = computed(() =>
  store.trainCountries.map((c) => ({ label: `${c.name}（${c.count}）`, value: c.name, initial: c.initial }))
)
const airportCountryOptions = computed(() =>
  store.airportCountries.map((c) => ({ label: `${c.name}（${c.count}）`, value: c.name, initial: c.initial }))
)
// 出发 / 目的地各自读取所选国家对应的城市缓存，互不干扰（修复国家串数据）
const fromTrainCityOptions = computed(() =>
  (store.trainCitiesByCountry[fromCountry.value] || []).map((c) => ({ label: c.name, value: c.name, initial: c.initial }))
)
const toTrainCityOptions = computed(() =>
  (store.trainCitiesByCountry[toCountry.value] || []).map((c) => ({ label: c.name, value: c.name, initial: c.initial }))
)
const fromAirportCityOptions = computed(() =>
  (store.airportCitiesByCountry[fromAirportCountry.value] || []).map((c) => ({ label: c.name, value: c.name, initial: c.initial }))
)
const toAirportCityOptions = computed(() =>
  (store.airportCitiesByCountry[toAirportCountry.value] || []).map((c) => ({ label: c.name, value: c.name, initial: c.initial }))
)
const ALL_CITY_STATIONS = '__all_city_stations__'
const fromStationOptions = computed(() => [
  ...(fromCity.value ? [{ label: `全市各站（${fromCity.value}）`, value: ALL_CITY_STATIONS, initial: '全' }] : []),
  ...fromStations.value.map((s) => ({ label: s.station_name, value: s.station_name, initial: s.initial })),
])
const toStationOptions = computed(() => [
  ...(toCity.value ? [{ label: `全市各站（${toCity.value}）`, value: ALL_CITY_STATIONS, initial: '全' }] : []),
  ...toStations.value.map((s) => ({ label: s.station_name, value: s.station_name, initial: s.initial })),
])
// 查询优先用电报码，避免“南京站”规范化为“南京”后又被当成城市默认站。
// “全市各站”必须把城市名交给后端；若传默认枢纽电报码，会被当成具体站并过滤。
const fromStationCode = computed(() =>
  fromStation.value === ALL_CITY_STATIONS ? '' : (fromStations.value.find((s) => s.station_name === fromStation.value) || {}).station_code || ''
)
const toStationCode = computed(() =>
  toStation.value === ALL_CITY_STATIONS ? '' : (toStations.value.find((s) => s.station_name === toStation.value) || {}).station_code || ''
)
const fromStationQuery = computed(() =>
  fromStation.value === ALL_CITY_STATIONS ? fromCity.value : (fromStationCode.value || fromStation.value)
)
const toStationQuery = computed(() =>
  toStation.value === ALL_CITY_STATIONS ? toCity.value : (toStationCode.value || toStation.value)
)
function airportOptionLabel(a) {
  const code = a.station_code ? `（${a.station_code}）` : ''
  const city = a.city && a.city !== a.station_name ? `${a.city} · ` : ''
  return `${city}${a.station_name}${code}`
}

const fromAirportOptions = computed(() =>
  fromAirports.value.map((a) => ({
    ...a,
    label: `${a.station_name}${a.station_code ? `（${a.station_code}）` : ''}`,
    detailLabel: airportOptionLabel(a),
    value: a.station_name,
    initial: a.initial,
  }))
)
const toAirportOptions = computed(() =>
  toAirports.value.map((a) => ({
    ...a,
    label: `${a.station_name}${a.station_code ? `（${a.station_code}）` : ''}`,
    detailLabel: airportOptionLabel(a),
    value: a.station_name,
    initial: a.initial,
  }))
)

const airportSearching = ref({ from: false, to: false })
const airportSearchSeq = { from: 0, to: 0 }

async function searchAirports(isFrom, keyword = '') {
  const role = isFrom ? 'from' : 'to'
  const seq = ++airportSearchSeq[role]
  const country = isFrom ? fromAirportCountry.value : toAirportCountry.value
  const city = (isFrom ? fromAirportCity.value : toAirportCity.value) || ''
  airportSearching.value[role] = true
  try {
    const q = String(keyword || '').trim()
    let rows = []
    // 没输关键词时先列「当前城市的机场」：北京→首都/大兴、上海→虹桥/浦东、成都→双流/天府……
    // 多机场城市一眼就能选，不会再甩一份全国机场大列表让人翻。
    // 城市没机场 / 城市为空时，才退回当前国家的机场列表（可继续输入关键词全球搜）。
    if (!q && city) {
      rows = await store.fetchAirportsForCity(city, country)
    }
    if (!q) {
      if (!rows.length) {
        // 无输入时优先当前国家；有关键词时全球检索，避免国家/城市未选导致无结果。
        const params = { type: 'airport' }
        if (country) params.country = country
        const res = await listStations(params)
        rows = (res.data || []).slice(0, 100)
      }
    } else {
      const res = await listStations({ type: 'airport', keyword: q })
      rows = (res.data || []).slice(0, 80)
    }
    if (seq !== airportSearchSeq[role]) return
    if (isFrom) fromAirports.value = rows
    else toAirports.value = rows
  } catch {
    // 保留已选城市的列表；后端离线时仍允许手工输入，由查询时解析/提示。
  } finally {
    if (seq === airportSearchSeq[role]) airportSearching.value[role] = false
  }
}

async function onAirportDropdownVisible(isFrom, open) {
  if (!open) return
  const city = (isFrom ? fromAirportCity.value : toAirportCity.value) || ''
  const airports = isFrom ? fromAirports.value : toAirports.value
  // 有城市：每次展开都回到「该城市的机场」（避免上次关键词搜索的全局结果残留）；
  // 没城市且列表为空的才去拉国家列表。
  if (city || !airports.length) await searchAirports(isFrom, '')
}

/* ---------- 火车查询日期 ---------- */
const trainDate = ref(store.today)
// 顶部日期条点选后，火车查询日期跟随所选起点
watch(selStart, (v) => { if (v) trainDate.value = v })

/* ---------- 机票查询 ---------- */
const flightDate = ref(store.today)
let previousCalendarToday = store.today
useCalendarDay((next) => {
  const old = previousCalendarToday
  previousCalendarToday = next
  // 日期条仍停在旧今天时整体前进；用户手动选择的区间/出发日期保持不动。
  if (!selStart.value || selStart.value === old) {
    selStart.value = next
    if (!selEnd.value || selEnd.value === dayjs(old).add(3, 'day').format('YYYY-MM-DD')) {
      selEnd.value = dayjs(next).add(3, 'day').format('YYYY-MM-DD')
    }
  }
  if (trainDate.value === old) trainDate.value = next
  if (flightDate.value === old) flightDate.value = next
})
const fromAirportCode = computed(() =>
  fromAirportResolved.value?.station_code
  || (fromAirports.value.find((a) => a.station_name === fromAirport.value) || {}).station_code
  || ''
)
const toAirportCode = computed(() =>
  toAirportResolved.value?.station_code
  || (toAirports.value.find((a) => a.station_name === toAirport.value) || {}).station_code
  || ''
)

async function resolveAirportEndpoint(raw, { isFrom, role, requestSeq = tripApplySeq } = {}) {
  if (!raw) return null
  const previousCountry = isFrom ? fromAirportCountry.value : toAirportCountry.value
  let result
  try {
    const res = await resolveStation(raw, 'airport', { country: previousCountry })
    result = res.data || {}
  } catch {
    return null
  }
  if (requestSeq !== tripApplySeq) return null
  if (result.status === 'ambiguous'
      || (result.status === 'city' && (result.candidates || []).length > 1)) {
    const names = (result.candidates || []).slice(0, 6)
      .map((a) => `${a.city || ''}${a.station_name}(${a.station_code || '无代码'})`).join('、')
    ElMessage.warning(`${role}地「${raw}」有多个机场，请直接选择具体机场：${names}`)
    return null
  }
  // 合法 IATA 码可能对应尚未收录的新机场；后端航班接口同样允许直接查询。
  if (result.status === 'not_found' && /^[A-Za-z]{3}$/.test(raw)) {
    const selected = {
      city: '', station_name: raw.toUpperCase(), station_code: raw.toUpperCase(),
      country: previousCountry,
    }
    if (isFrom) {
      fromAirport.value = selected.station_name
      fromAirportResolved.value = selected
    } else {
      toAirport.value = selected.station_name
      toAirportResolved.value = selected
    }
    return selected
  }

  const selected = result.selected
  if ((result.status !== 'station' && result.status !== 'city') || !selected) {
    ElMessage.warning(`未识别${role}机场「${raw}」，请输入完整机场名、城市或 IATA 三字码`)
    return null
  }
  if (!selected.station_code || String(selected.station_code).length !== 3) {
    ElMessage.warning(`${selected.station_name || raw}没有 IATA 三字码，暂时无法在线查询机票`)
    return null
  }

  const city = selected.city || raw
  const country = selected.country || previousCountry
  await store.fetchAirportCountries()
  await store.fetchAirportCities(country)
  const airports = await store.fetchAirportsForCity(city, country)
  if (requestSeq !== tripApplySeq) return null

  if (isFrom) {
    fromAirportCountry.value = country
    fromAirportCity.value = city
    fromAirports.value = airports
    fromAirport.value = selected.station_name
    fromAirportResolved.value = selected
  } else {
    toAirportCountry.value = country
    toAirportCity.value = city
    toAirports.value = airports
    toAirport.value = selected.station_name
    toAirportResolved.value = selected
  }
  return selected
}

async function doFlightQuery() {
  if (!fromAirport.value.trim() || !toAirport.value.trim()) {
    ElMessage.warning('请填写出发和到达机场')
    return
  }
  const seq = ++tripApplySeq
  const [from, to] = await Promise.all([
    resolveAirportEndpoint(fromAirport.value.trim(), { isFrom: true, role: '出发', requestSeq: seq }),
    resolveAirportEndpoint(toAirport.value.trim(), { isFrom: false, role: '到达', requestSeq: seq }),
  ])
  if (seq !== tripApplySeq || !from || !to) return
  if (from.station_code === to.station_code) {
    ElMessage.warning('出发和到达机场不能相同')
    return
  }
  if (!flightDate.value) {
    ElMessage.warning('请选择出发日期')
    return
  }
  await store.searchFlights(from.station_code, to.station_code, flightDate.value)
}

async function applyAirportVoice(data, requestId = 0) {
  const seq = ++tripApplySeq
  transitMode.value = 'airport'
  airportSubMode.value = 'flight'
  const [from, to] = await Promise.all([
    data.from_station || data.from_city || data.from_code
      ? resolveAirportEndpoint(data.from_code || data.from_station || data.from_city,
        { isFrom: true, role: '出发', requestSeq: seq })
      : null,
    data.to_station || data.to_city || data.to_code
      ? resolveAirportEndpoint(data.to_code || data.to_station || data.to_city,
        { isFrom: false, role: '到达', requestSeq: seq })
      : null,
  ])
  if (seq !== tripApplySeq) return
  const dates = data.dates || []
  const firstDate = data.date || dates[0]
  if (firstDate) flightDate.value = firstDate
  store.clearTripVoiceRequest(requestId)

  if (from && to && data.action === 'plan_trip' && flightDate.value) {
    await store.searchFlights(from.station_code, to.station_code, flightDate.value)
  }
  if (data.speech) {
    if (data.action === 'plan_trip') ElMessage.success(data.speech)
    else ElMessage.warning(data.speech)
  }
}

/* ---------- 航班实时状态（飞常准） ---------- */
const statusFlightNo = ref('')
const statusDate = ref(dayjs().format('YYYY-MM-DD'))
const fsDetail = computed(() => store.flightStatus?.detail || {})
const fsRawFlight = computed(() => store.flightStatus?.raw?.punctuality?.data?.[0] || {})
const fsDepCode = computed(() => fsDetail.value.dep || fsRawFlight.value.FlightDepcode || '')
const fsArrCode = computed(() => fsDetail.value.arr || fsRawFlight.value.FlightArrcode || '')
const hasFsMeta = computed(() => !!(fsDetail.value.checkin_counter || fsDetail.value.gate || fsDetail.value.aircraft_type || fsDetail.value.aircraft_number))
const fsComfortItems = computed(() => {
  const punctuality = store.flightStatus?.punctuality
  if (!punctuality) return []
  const items = []
  const rate = compactStatusText(punctuality.on_time_rate)
  const seat = compactStatusText(punctuality.seat)
  const meal = compactStatusText(punctuality.meal)
  if (rate) items.push(`准点率 ${rate}`)
  if (seat) items.push(`座位 ${seat}`)
  if (meal) items.push(`餐食 ${meal}`)
  return items
})
const fsBaggage = computed(() => summarizeBaggage(store.flightStatus?.punctuality?.baggage))
const fsAirline = computed(() => compactAirlineName(fsDetail.value.airline, store.flightStatus?.flight_no))
// 飞常准不可用（没配 key / 余额不足 / 上游无数据）时，后端会落到免 key 的开放 ADS-B 数据。
// 这时没有延误/登机口/准点率，来源与边界必须如实显示，不能继续写「数据来源飞常准」。
const fsIsOpen = computed(() => store.flightStatus?.source === 'open_adsb')
const fsSourceLabel = computed(() => (fsIsOpen.value ? '开放 ADS-B 数据（adsbdb + adsb.lol）' : '飞常准'))
const fsHasTimes = computed(() => !!(fsDetail.value.scheduled_dep || fsDetail.value.scheduled_arr))
const fsEtaText = computed(() => {
  const m = Number(store.flightStatus?.eta_minutes || 0)
  if (!m) return ''
  if (m >= 60) return `${Math.floor(m / 60)} 小时 ${m % 60} 分钟`
  return `${m} 分钟`
})
const fsCities = ref({})
const fsRouteCity = code => fsCities.value[String(code || '').toUpperCase()] || ''
const fsAirportLabel = code => {
  const city = fsRouteCity(code)
  return city || code || '—'
}
const baggageExpanded = ref(false)
watch(() => store.flightStatus?.flight_no, () => { baggageExpanded.value = false })
watch([fsDepCode, fsArrCode], async ([dep, arr]) => {
  const codes = [...new Set([dep, arr].map(c => String(c || '').toUpperCase()).filter(c => /^[A-Z0-9]{3}$/.test(c) && !fsCities.value[c]))]
  if (!codes.length) return
  const resolved = {}
  await Promise.all(codes.map(async code => {
    try {
      const res = await resolveStation(code, 'airport')
      const selected = res?.data?.selected
      if (selected?.city) resolved[code] = selected.city
    } catch {
      // 城市名只是辅助显示；失败时保留机场代码。
    }
  }))
  fsCities.value = { ...fsCities.value, ...resolved }
}, { immediate: true })

function fmtHm(v) {
  if (!v) return ''
  const m = String(v).match(/(\d{2}:\d{2})/)
  return m ? m[1] : String(v)
}
function statusTagType(s) {
  s = String(s || '')
  if (/到达|落地/.test(s)) return 'success'
  if (/起飞|空中|航行/.test(s)) return 'primary'
  if (/延误|晚点/.test(s)) return 'warning'
  if (/取消|返航|备降/.test(s)) return 'danger'
  return 'info'
}
async function doStatusQuery() {
  const no = (statusFlightNo.value || '').trim().toUpperCase()
  if (!no) { ElMessage.warning('请输入航班号，如 MU5102'); return }
  if (!/^[A-Z0-9]{2}[A-Z0-9]*\d+[A-Z0-9]*$/.test(no)) {
    ElMessage.warning('航班号格式应为航司二字码 + 数字，如 MU5102'); return
  }
  await store.queryFlightStatus(no, statusDate.value)
}

async function onTransitModeChange(mode) {
  if (mode === 'airport') {
    await store.fetchAirportCountries(true)
    await Promise.all([
      store.fetchAirportCities(fromAirportCountry.value),
      store.fetchAirportCities(toAirportCountry.value),
    ])
    const airportCityValues = fromAirportCityOptions.value.map((c) => c.value)
    const hasFrom = !!fromAirportCity.value && airportCityValues.includes(fromAirportCity.value)
    if (!hasFrom && airportCityValues.length) {
      // 出发城市默认跟随「我的城市」（机场城市表里有就用它），否则取列表第一个
      const home = store.homeCity
      const pick = (home && airportCityValues.includes(home)) ? home : airportCityValues[0]
      fromAirportCity.value = pick
      await onFromAirportCityChange(pick)
    } else if (fromAirportCity.value && !fromAirports.value.length) {
      // 已有出发城市：只补拉机场列表，不清掉用户已选的机场
      fromAirports.value = await store.fetchAirportsForCity(fromAirportCity.value, fromAirportCountry.value)
      if (!fromAirport.value && fromAirports.value.length) fromAirport.value = fromAirports.value[0].station_name
    }
    // 到达城市跟随火车票的到达城市（该城市有机场才用；没有就给提示，不默认塞「阿坝」这类首个城市）
    await syncToAirportCityFromTrain()
  } else {
    await store.fetchTrainCountries(true)
    await store.fetchTrainCities(fromCountry.value)
  }
}

// 常见无民航机场城市 → 附近可替代的机场城市（仅用于提示，最终以机场城市表为准）
const AIRPORT_NEARBY_CITIES = {
  '东莞': ['广州', '深圳', '惠州'],
  '佛山': ['广州', '珠海'],
  '中山': ['珠海', '广州'],
  '江门': ['珠海', '广州'],
  '苏州': ['上海', '无锡', '常州'],
  '嘉兴': ['上海', '杭州'],
  '绍兴': ['杭州', '宁波'],
  '湖州': ['杭州'],
  '潍坊': ['青岛', '济南'],
  '株洲': ['长沙'],
  '湘潭': ['长沙'],
  '廊坊': ['北京', '天津'],
  '保定': ['北京', '石家庄'],
}
function airportCityHintFor(city) {
  const opts = toAirportCityOptions.value
  const near = (AIRPORT_NEARBY_CITIES[city] || []).filter((c) => opts.some((o) => o.value === c))
  return near.length
    ? `${city}没有民航机场，可改选附近城市：${near.join(' / ')}`
    : `${city}没有民航机场，请改选有机场的城市`
}

// 到达城市联动：优先跟随火车票的到达城市；该城市无机场时给提示（提示里附附近机场城市）。
// 上次自动带入的值（airportToAuto）可被重算；用户手动选过的城市（@change 里清掉标记）不覆盖。
async function syncToAirportCityFromTrain() {
  const trainTo = (toCity.value || '').trim()
  const opts = toAirportCityOptions.value
  const hasCity = (c) => !!c && opts.some((o) => o.value === c)
  const auto = !toAirportCity.value || toAirportCity.value === airportToAuto.value
  if (!auto) return
  if (hasCity(trainTo)) {
    if (toAirportCity.value !== trainTo || !toAirports.value.length) {
      toAirportCity.value = trainTo
      await onToAirportCityChange(trainTo, true)
      airportToAuto.value = trainTo
      toAirportCityHint.value = ''
    }
    return
  }
  if (trainTo) {
    toAirportCityHint.value = airportCityHintFor(trainTo)
    // 清掉上次自动带入的城市（例如「阿坝」），不让它冒充目的地
    toAirportCity.value = ''
    toAirport.value = ''
    toAirports.value = []
    airportToAuto.value = ''
    return
  }
  toAirportCityHint.value = ''
  if (!toAirportCity.value && opts.length) {
    toAirportCity.value = opts[0].value
    await onToAirportCityChange(toAirportCity.value, true)
    airportToAuto.value = toAirportCity.value
  }
}

/* ---- 国家变更 → 重置城市/站点，并加载该国城市（默认选第一个） ---- */
async function onFromCountryChange(country) {
  try { localStorage.setItem('trainFromCountry', country) } catch {}
  fromCity.value = ''; fromStation.value = ''; fromStations.value = []
  await store.fetchTrainCities(country)
  if (fromTrainCityOptions.value.length) {
    // 出发城市优先用「我的城市」（该国家有才行），否则取列表第一个
    const home = store.homeCity
    const pick = (home && fromTrainCityOptions.value.some((c) => c.value === home))
      ? home : fromTrainCityOptions.value[0].value
    fromCity.value = pick
    await onFromCityChange(pick)
  }
}

async function onToCountryChange(country) {
  try { localStorage.setItem('trainToCountry', country) } catch {}
  toCity.value = ''; toStation.value = ''; toStations.value = []
  await store.fetchTrainCities(country)
  if (toTrainCityOptions.value.length) {
    toCity.value = toTrainCityOptions.value[0].value
    await onToCityChange(toCity.value)
  }
}

async function onFromAirportCountryChange(country) {
  fromAirportResolved.value = null
  fromAirportCity.value = ''; fromAirport.value = ''; fromAirports.value = []
  await store.fetchAirportCities(country)
  if (fromAirportCityOptions.value.length) {
    fromAirportCity.value = fromAirportCityOptions.value[0].value
    await onFromAirportCityChange(fromAirportCity.value)
  }
}

async function onToAirportCountryChange(country) {
  toAirportResolved.value = null
  toAirportCity.value = ''; toAirport.value = ''; toAirports.value = []
  await store.fetchAirportCities(country)
  if (toAirportCityOptions.value.length) {
    toAirportCity.value = toAirportCityOptions.value[0].value
    await onToAirportCityChange(toAirportCity.value)
  }
}

async function onFromAirportCityChange(city) {
  fromAirportResolved.value = null
  fromAirports.value = []
  fromAirport.value = ''
  store.setAirportFromCity(city)
  if (city) {
    fromAirports.value = await store.fetchAirportsForCity(city, fromAirportCountry.value)
    if (fromAirports.value.length) fromAirport.value = fromAirports.value[0].station_name
  }
}

async function onToAirportCityChange(city, auto = false) {
  toAirportResolved.value = null
  toAirports.value = []
  toAirport.value = ''
  toAirportCityHint.value = ''
  if (!auto) airportToAuto.value = ''   // 用户手动选的到达城市，下次切 tab 不覆盖
  if (city) {
    toAirports.value = await store.fetchAirportsForCity(city, toAirportCountry.value)
    if (toAirports.value.length) toAirport.value = toAirports.value[0].station_name
  }
}

// 出发城市变更 → 加载该城市车站列表
async function onFromCityChange(city) {
  store.setTrainCities(city, toCity.value)
  fromStations.value = []
  fromStation.value = city ? ALL_CITY_STATIONS : ''
  store.setTrainStations(fromStation.value, toStation.value)
  if (city) {
    fromStations.value = await store.fetchStationsForCity(city, fromCountry.value)
  }
}

// 到达城市变更 → 加载该城市车站列表
async function onToCityChange(city) {
  store.setTrainCities(fromCity.value, city)
  toStations.value = []
  toStation.value = city ? ALL_CITY_STATIONS : ''
  store.setTrainStations(fromStation.value, toStation.value)
  if (city) {
    toStations.value = await store.fetchStationsForCity(city, toCountry.value)
  }
}

function onFromStationChange(name) {
  store.setTrainStations(name, toStation.value)
}

function onToStationChange(name) {
  store.setTrainStations(fromStation.value, name)
}

async function doQuery() {
  if (!fromStation.value || !toStation.value) {
    ElMessage.warning('请选择起止车站')
    return
  }
  const d = trainDate.value || selStart.value
  if (!d) {
    ElMessage.warning('请选择出发日期')
    return
  }
  // runTrainQuery 只负责查询，不能用城市名/电报码覆盖“全市各站”等下拉选择；
  // 手动查询前在这里单独持久化当前控件值。
  store.setTrainStations(fromStation.value, toStation.value)
  await store.runTrainQuery({
    from_station: fromStationQuery.value,
    to_station: toStationQuery.value,
    start_date: d,
    end_date: d,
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
    const stream = await getUserMediaWithPreferredMic({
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
        const voiceMode = transitMode.value === 'airport' && airportSubMode.value === 'flight'
          ? 'airport' : 'train'
        const res = await recognizeTripVoice(wavBlob, voiceMode)
        const data = res.data || res
        await handleTripVoiceResult(data)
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

/** 将语音识别的行程参数解析为标准站点并填入表单。
 *  返回 true 表示起止站都可用于查询；歧义/未知时提示用户补充。 */
let tripApplySeq = 0

async function _applyTripParams(data, requestSeq = ++tripApplySeq) {
  const warnings = []
  const isCurrent = () => requestSeq === tripApplySeq
  const applyOne = async ({ raw, code, role, isFrom }) => {
    if (!raw) return false
    const previousCountry = isFrom ? fromCountry.value : toCountry.value
    let result
    try {
      const res = await resolveStation(code || raw, 'train', { country: previousCountry })
      result = res.data || {}
    } catch {
      // 后端离线时不伪造标准站点，保留原文供用户核对/修改。
      result = { status: 'not_found', query: raw }
    }
    if (!isCurrent()) return false

    if (result.status === 'ambiguous') {
      const names = (result.candidates || []).slice(0, 6)
        .map((s) => `${s.city || ''}${s.station_name}`).join('、')
      warnings.push(`${role}地「${raw}」有多个车站，请选择：${names}`)
      return false
    }
    if (result.status === 'not_found' || !result.selected) {
      warnings.push(`未识别${role}地车站「${raw}」，请从下拉框选择或使用完整站名/电报码`)
      return false
    }

    const selected = result.selected
    const city = selected.city || raw
    const country = selected.country || previousCountry
    await store.fetchTrainCities(country)
    const stations = await store.fetchStationsForCity(city, country)
    if (!isCurrent()) return false

    const selectedStation = result.status === 'city' ? ALL_CITY_STATIONS : selected.station_name
    if (isFrom) {
      fromCountry.value = country
      fromCity.value = city
      fromStations.value = stations
      fromStation.value = selectedStation
    } else {
      toCountry.value = country
      toCity.value = city
      toStations.value = stations
      toStation.value = selectedStation
    }
    return true
  }

  // 起止两个请求独立解析，避免一边慢阻塞另一边；全部完成后统一持久化。
  const [fromReady, toReady] = await Promise.all([
    applyOne({ raw: data.from_station || data.from_city || data.from_code, code: data.from_code, role: '出发', isFrom: true }),
    applyOne({ raw: data.to_station || data.to_city || data.to_code, code: data.to_code, role: '到达', isFrom: false }),
  ])
  if (!isCurrent()) return false

  store.setTrainStations(fromStation.value, toStation.value)
  store.setTrainCities(fromCity.value, toCity.value)

  if (data.date || (data.dates || []).length) {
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
  for (const warning of warnings) ElMessage.warning(warning)
  return fromReady && toReady
}

/** 处理行程语音识别结果（扁平 trip 格式） */
async function handleTripVoiceResult(data, requestId = 0) {
  if (!data) return
  if (data.mode === 'airport') {
    await applyAirportVoice(data, requestId)
    return
  }

  const { action, date, speech, dates } = data
  const applySeq = ++tripApplySeq
  const stationsReady = await _applyTripParams(data, applySeq)
  if (applySeq !== tripApplySeq) return
  // 请求已消费；歧义/未识别已通过 warning 提示，不留下会重复执行的旧请求。
  store.clearTripVoiceRequest(requestId)

  if (action === 'plan_trip') {
    const dList = (dates && dates.length) ? dates : [date || dayjs().format('YYYY-MM-DD')]
    const qStart = dList[0]
    const qEnd   = dList[dList.length - 1]
    if (stationsReady && fromStationQuery.value && toStationQuery.value) {
      await store.runTrainQuery({
        from_station: fromStationQuery.value,
        to_station: toStationQuery.value,
        start_date: qStart,
        end_date: qEnd,
      })
    }
    if (speech) ElMessage.success(speech)
  } else {
    ElMessage.warning(speech || '请补充出发地、目的地和日期信息')
  }
}

function trainRowKey(train, index = 0) {
  return [
    train.train_no || '', train.from_code || '', train.to_code || '',
    train.from_no || '', train.to_no || '', train.depart_time || '', index,
  ].join('|')
}
function trainArriveText(train) {
  const offset = Number(train.arrive_day_offset || 0)
  return trainArrive(train) + (offset > 0 ? ` +${offset}日` : '')
}
function trainRoute(train) {
  const from = train.from_station || ''
  const to = train.to_station || ''
  return from && to && `${from} → ${to}`
}
async function queryAllCityStations(side) {
  if (side === 'from') fromStation.value = ALL_CITY_STATIONS
  else toStation.value = ALL_CITY_STATIONS
  await doQuery()
}
function addToPlan(day, train) {
  const rowKey = trainRowKey(train)
  const key = day.date + '|' + rowKey
  if (addingTrainKeys.value.has(key)) return
  addingTrainKeys.value.add(key)
  const actualFrom = train.from_station || fromStationQuery.value
  const actualTo = train.to_station || toStationQuery.value
  const trip = {
    from_city: fromCity.value,
    to_city: toCity.value,
    source: 'manual',
    outbound: {
      // 必须保存本趟车的实际乘降站；城市查询时表单值可能是“全市各站”。
      from_station: actualFrom,
      from_code: train.from_code || '',
      to_station: actualTo,
      to_code: train.to_code || '',
      suggest_depart_date: day.date,
      deeplink: train.deeplink || '',
      trains: [{ ...train, depart: trainDepart(train), arrive: trainArriveText(train) }],
    },
  }
  const keyTrip = tripKey(trip)
  if (!manualTrips.value.some(t => tripKey(t) === keyTrip)) manualTrips.value.push(trip)
  persistManualPlans()
  const nk = new Set(cancelledTripKeys.value); nk.delete(tripKey(trip)); cancelledTripKeys.value = nk
  persistCancelledTripKeys()
  ElMessage.success('已添加到订票计划')
  setTimeout(() => addingTrainKeys.value.delete(key), 600)
}

/* ---------- 航班加入计划 ---------- */
const addingFlightKeys = ref(new Set())
function addFlightToPlan(date, f) {
  const key = date + '|' + f.flightno + '|' + f.depart_time
  if (addingFlightKeys.value.has(key)) return
  addingFlightKeys.value.add(key)
  const fl = {
    date,
    flightno: f.flightno,
    airline: f.airline,
    from_code: f.from_code,
    to_code: f.to_code,
    from_city: f.from_city || '',
    to_city: f.to_city || '',
    from_station: f.from_station || f.from_airport || '',
    to_station: f.to_station || f.to_airport || '',
    depart_time: f.depart_time,
    arrive_time: f.arrive_time,
    arrive_date_add: f.arrive_date_add,
    costtime: f.costtime,
    stopnum: f.stopnum,
    price: f.minprice,
  }
  const keyFlight = flightKey(fl)
  if (!manualFlights.value.some(f => flightKey(f) === keyFlight)) manualFlights.value.push(fl)
  persistManualPlans()
  const nk = new Set(cancelledTripKeys.value); nk.delete(flightKey(fl)); cancelledTripKeys.value = nk
  persistCancelledTripKeys()
  ElMessage.success('已添加到订票计划')
  setTimeout(() => addingFlightKeys.value.delete(key), 600)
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
 
// 后端 trips + 本地手动计划统一展示。取消 key 持久保存，报告刷新/切日期不清除；
// 只有用户重新添加同一车次/航班时才移除对应取消标记。
function tripKey(trip) {
  const ob = trip?.outbound || {}
  const t = (ob.trains || [])[0] || {}
  return ['trip', ob.from_station || '', ob.to_station || '', ob.suggest_depart_date || '', t.train_no || ''].join('|')
}
function flightKey(fl) {
  return ['flight', fl?.date || '', fl?.flightno || '', fl?.depart_time || ''].join('|')
}
function cancelTrip(trip) {
  cancelledTripKeys.value = new Set([...cancelledTripKeys.value, tripKey(trip)])
  persistCancelledTripKeys()
  ElMessage.success('已取消该车程计划')
}
function cancelFlight(fl) {
  cancelledTripKeys.value = new Set([...cancelledTripKeys.value, flightKey(fl)])
  persistCancelledTripKeys()
  ElMessage.success('已取消该航班计划')
}
const trips = computed(() => {
  const bp = report.value?.booking_plan || {}
  const backend = bp.trips_v2 || bp.trips || []
  return [...backend, ...manualTrips.value].filter(t => !cancelledTripKeys.value.has(tripKey(t)))
})
const visibleManualFlights = computed(() =>
  manualFlights.value.filter(fl => !cancelledTripKeys.value.has(flightKey(fl)))
)
const bookingDisclaimer = computed(() => report.value?.booking_plan?.disclaimer || '')
// 机票版免责提示：只在有手动加入的航班计划时显示，与火车票的 12306 提示分开，避免订机票却看到 12306 文案
const FLIGHT_DISCLAIMER = '本计划仅做出行规划与官方跳转，不代订票、不抓取实时票价、不保存任何账号信息。实际购票需在航司官网或携程等官方渠道完成实名登录与支付。航班号、起降时刻与票价以航司/携程现行页面为准，跳转链接仅作快速入口。'
 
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
const weatherUnavailable = computed(() => weatherRaw.value?.method === 'unavailable')
 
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

const trainQueryWarning = computed(() => {
  const result = store.trainQueryResults
  if (!result) return ''
  if (result.query_status === 'query_failed') {
    return result.hint || '12306 查询失败，未能确认是否有车次；请稍后重试'
  }
  if (result.query_status === 'partial_failure') {
    return result.hint || '部分日期查询失败，失败日期尚未确认'
  }
  if (result.method === 'fallback') {
    return result.hint || '12306 查询失败，当前结果可能不完整'
  }
  return ''
})

function trainEmptyText(day) {
  if (day?.query_error && day.query_error !== 'no_trains') {
    return '该日期查询失败，是否有车次尚未确认；请稍后重试'
  }
  return '成功响应中未查询到直达车次'
}

/** 出行查询结果：按日期升序、同一天内按发车时间升序 */
const trainQueryDays = computed(() => {
  const days = (store.trainQueryResults && store.trainQueryResults.days) || []
  const dep = (tr) => String(trainDepart(tr) || '').slice(0, 5)
  return days
    .slice()
    .sort((a, b) => String(a.date || '').localeCompare(String(b.date || '')))
    .map((d) => ({
      ...d,
      trains: (d.trains || []).slice().sort((x, y) => dep(x).localeCompare(dep(y))),
    }))
})
function visibleSeatLabels(tr) {
  const seats = tr?.seats || {}
  const labels = SEAT_LABELS.filter(label => seats[label] && seats[label] !== '无此席别')
  // 兼容旧缓存/旧后端：没有任何有效席别时仍展示常见三类，而不是留下空白。
  return labels.length ? labels : SEAT_LABELS.slice(0, 3)
}
function seatOf(tr, label) { return (tr.seats || {})[label] }
function seatPrice(tr, label) { return (tr.prices || {})[label] || '' }
function seatText(val) { return (val == null || val === '') ? '—' : val }
const seatClass = (val) => {
  if (!val || val === '售罄' || val === '无' || val === '--' || val === '无此席别') return 'seat-none'
  if (val === '候补') return 'seat-wait'
  if (val === '有') return 'seat-has'
  return 'seat-count'
}
 
/* ---------- 跳转 / 复制 ---------- */
function go(url) { if (url) window.open(url, '_blank', 'noopener') }

/** 在应用内打开携程航班列表子窗口（航线 + 日期预填）；非 Electron 环境退化为外部浏览器 */
function openCtrip() {
  const from = String(fromAirportCode.value || '').toLowerCase()
  const to = String(toAirportCode.value || '').toLowerCase()
  const dt = flightDate.value
  if (!from || !to || !dt) {
    ElMessage.warning('请选择出发/到达机场和日期')
    return
  }
  // 实测 2026-12-12：必须用不带 0 的连字符格式，否则携程重定向到首页并显示无关默认机场
  const url = `https://flights.ctrip.com/online/list/oneway-${from}-${to}?depdate=${dt}&cabin=y_s_c_f&adult=1&child=0&infant=0`
  const electron = window['electron']
  if (electron && typeof electron.openCtripWindow === 'function') {
    electron.openCtripWindow({ from, to, date: dt })
  } else {
    window.open(url, '_blank', 'noopener')
  }
}

function hasElectronAirlineForm() {
  return Boolean(window['electron'] && typeof window['electron'].openAirlineBooking === 'function')
}

function bookingMode(f) {
  return airlineBookingMode(f, f.date, hasElectronAirlineForm())
}

function airlineButtonText(f) {
  return airlineBookingButtonText(f, f.date, hasElectronAirlineForm())
}

// 所有只能手动填写、或尚未收录官网的航司，统一优先展示带航线日期的携程入口。
function isCtripPrimary(f) {
  const mode = bookingMode(f)
  return (mode === 'manual' || mode === 'none') && Boolean(ctripUrl(f, f.date))
}

function isManualAirlineBooking(f) {
  return isCtripPrimary(f) && bookingMode(f) === 'manual'
}

function openCtripFlight(f) {
  const url = ctripUrl(f, f.date)
  if (!url) {
    ElMessage.warning('缺少有效的机场代码或日期，请在携程手动选择航线和日期')
    return
  }
  const from = String(f.from_code || '').toLowerCase()
  const to = String(f.to_code || '').toLowerCase()
  const electron = window['electron']
  if (electron && typeof electron.openCtripWindow === 'function') {
    electron.openCtripWindow({ from, to, date: f.date })
  } else {
    go(url)
  }
}

async function airportCityForBooking(f, endpoint) {
  if (f[`${endpoint}_city`]) return f[`${endpoint}_city`]
  const code = f[`${endpoint}_code`]
  if (!code) return ''
  try {
    const res = await resolveStation(code, 'airport')
    const selected = res?.data?.selected
    return selected?.city || ''
  } catch {
    return ''
  }
}

async function openAirlineBooking(f, date) {
  const direct = flightBookUrl(f, date)
  if (direct) {
    go(direct)
    return
  }
  const site = airlineSite(f.flightno)
  if (!site) return

  if (bookingMode(f) === 'form') {
    const [fromCity, toCity] = await Promise.all([
      airportCityForBooking(f, 'from'),
      airportCityForBooking(f, 'to'),
    ])
    if (!fromCity || !toCity) {
      const copied = await copyFlightRoute(f, date, false)
      ElMessage.warning(copied ? '缺少城市名，已复制行程并打开官网；请粘贴后手动选择' : '缺少城市名，请根据计划在官网手动选择')
      go(site)
      return
    }
    const electron = window['electron']
    if (electron && typeof electron.openAirlineBooking === 'function') {
      const result = await electron.openAirlineBooking({
        code: String(f.flightno).slice(0, 2).toUpperCase(),
        from: fromCity,
        to: toCity,
        fromCode: f.from_code,
        toCode: f.to_code,
        date: date || f.date,
      })
      if (result?.ok) {
        ElMessage.success('已填写出发地、目的地和日期，请在官网核对后点击“立即查询”')
        return
      }
      const copied = await copyFlightRoute(f, date, false)
      ElMessage.warning(copied ? '官网未能自动填入，已复制行程；请粘贴并手动选择航线和日期' : '官网未能自动填入，请根据计划手动选择航线和日期')
      if (result?.url && /^https:\/\/www\.csair\.com\//.test(result.url)) return
      go(site)
      return
    }
  }

  const copied = await copyFlightRoute(f, date, false)
  if (copied) {
    ElMessage.warning('已复制行程，但官网不会自动填写；请手动选择出发地、目的地和日期，复制内容用于核对')
  } else {
    ElMessage.warning('请根据计划在官网手动选择出发地、目的地和日期')
  }
  go(site)
}

async function copyFlightRoute(f, date, notify = true) {
  const text = flightRouteText(f, date)
  try {
    await navigator.clipboard.writeText(text)
    if (notify) ElMessage.success('已复制完整行程')
    return true
  } catch {
    // 剪贴板权限失败时仍打开官网；不把失败误报成“已复制”。
    if (notify) ElMessage.warning('复制失败，请根据计划中的航线和日期手动填写')
    return false
  }
}
function ctripUrl(f, date) {
  return ctripFlightUrl(f, date)
}
function legDeeplink(leg, trip) {
  if (leg?.deeplink) return leg.deeplink
  const date = leg?.suggest_depart_date || (leg?.arrive_by || '').slice(0, 10) || ''
  // 12306 官方格式：只对汉字站名做 URL 编码，逗号与车站代码保持原始字符；
  // 若把整个「站名,代码」编码，逗号会变成 %2C，12306 页面不会还原，导致站名后多显示 %2C。
  const fs = `${encodeURIComponent(leg?.from_station || '')},${leg?.from_code || ''}`
  const ts = `${encodeURIComponent(leg?.to_station || '')},${leg?.to_code || ''}`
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
let agendaReady = false
let handledTripRequestId = 0

async function consumeStoreTripRequest() {
  const request = store.tripVoiceRequest
  if (!request || request.requestId <= handledTripRequestId) return
  handledTripRequestId = request.requestId
  await nextTick()
  await handleTripVoiceResult({
    ...request.params,
    action: request.action || request.params.action,
    speech: request.speech || request.params.speech,
  }, request.requestId)
}

watch(() => store.tripVoiceRequest, () => {
  if (agendaReady) consumeStoreTripRequest()
})

// 设置面板改「我的城市」→ 立刻同步车次/机票的出发城市。
// AgendaPanel 是常驻组件，fromCity/fromAirportCity 是 setup 时读一次 store 的 ref，
// 不 watch 的话改完设置这里还停在旧城市（用户看到的就是"改了还是北京"）。
watch(() => store.trainFromCity, async (v) => {
  if (!v || v === fromCity.value) return
  const opts = fromTrainCityOptions.value
  if (opts.length && !opts.some((c) => c.value === v)) return   // 当前国家没这个城市，不动
  fromCity.value = v
  if (opts.length) await onFromCityChange(v)
})

watch(() => store.airportFromCity, async (v) => {
  if (!v || v === fromAirportCity.value) return
  fromAirportCity.value = v
  fromAirport.value = ''
  fromAirports.value = []
  if (transitMode.value !== 'airport') return
  if (!fromAirportCityOptions.value.length) await store.fetchAirportCities(fromAirportCountry.value)
  if (fromAirportCityOptions.value.some((c) => c.value === v)) await onFromAirportCityChange(v)
})

watch(() => store.agendaVisible, async (v) => {
  if (!v) { agendaReady = false; return }
  agendaReady = false
  await store.fetchTrainCountries(true)
  // 校验持久化的国家仍存在（数据刷新后可能被移除），否则回落中国并清空下级选择
  const countryNames = store.trainCountries.map((c) => c.name)
  if (countryNames.length && !countryNames.includes(fromCountry.value)) {
    fromCountry.value = '中国'; fromCity.value = ''; fromStation.value = ''; fromStations.value = []
    try { localStorage.setItem('trainFromCountry', '中国') } catch {}
    store.setTrainCities('', toCity.value)
  }
  if (countryNames.length && !countryNames.includes(toCountry.value)) {
    toCountry.value = '中国'; toCity.value = ''; toStation.value = ''; toStations.value = []
    try { localStorage.setItem('trainToCountry', '中国') } catch {}
    store.setTrainCities(fromCity.value, '')
  }
  await store.fetchTrainCities(fromCountry.value)
  await store.fetchTrainCities(toCountry.value)
  // 「我的城市」= 默认出发地：没存过出发城市（或存的城市已不在当前国家列表里）时回落到它
  if (store.homeCity && fromTrainCityOptions.value.length
      && !fromTrainCityOptions.value.some((c) => c.value === fromCity.value)
      && fromTrainCityOptions.value.some((c) => c.value === store.homeCity)) {
    fromCity.value = store.homeCity
    store.setTrainCities(fromCity.value, toCity.value)
  }
  if (transitMode.value === 'airport') {
    store.fetchAirportCountries(true)
    store.fetchAirportCities(fromAirportCountry.value)
  }
  // 恢复已持久化的城市 → 加载对应车站列表（v-model 不会触发 @change）
  // 同时把旧的 station_code 值修正为 station_name，保证可以匹配
  if (fromCity.value) {
    if (!fromTrainCityOptions.value.some((c) => c.value === fromCity.value)) {
      // 城市不再属于当前国家 → 清空，避免出现「国家下没有车站」
      fromCity.value = ''; fromStation.value = ''; fromStations.value = []
      store.setTrainCities('', toCity.value)
    } else {
      fromStations.value = await store.fetchStationsForCity(fromCity.value, fromCountry.value)
      const match = fromStations.value.find(s =>
        s.station_name === fromStation.value || s.station_code === fromStation.value)
      if (match && fromStation.value !== match.station_name) {
        fromStation.value = match.station_name
        store.setTrainStations(fromStation.value, toStation.value)
      } else if (!match && fromStation.value !== ALL_CITY_STATIONS) {
        // 旧版本会保存默认第一站；无法匹配时回到“全市”，不要再次静默选中某一个站。
        fromStation.value = ALL_CITY_STATIONS
        store.setTrainStations(fromStation.value, toStation.value)
      }
    }
  }
  if (toCity.value) {
    if (!toTrainCityOptions.value.some((c) => c.value === toCity.value)) {
      toCity.value = ''; toStation.value = ''; toStations.value = []
      store.setTrainCities(fromCity.value, '')
    } else {
      toStations.value = await store.fetchStationsForCity(toCity.value, toCountry.value)
      const match = toStations.value.find(s =>
        s.station_name === toStation.value || s.station_code === toStation.value)
      if (match && toStation.value !== match.station_name) {
        toStation.value = match.station_name
        store.setTrainStations(fromStation.value, toStation.value)
      } else if (!match && toStation.value !== ALL_CITY_STATIONS) {
        toStation.value = ALL_CITY_STATIONS
        store.setTrainStations(fromStation.value, toStation.value)
      }
    }
  }
  if (!selStart.value) {
    selStart.value = today.value.format('YYYY-MM-DD')
    selEnd.value = today.value.add(3, 'day').format('YYYY-MM-DD')
  }
  agendaReady = true
  await consumeStoreTripRequest()
}, { immediate: true })

// 每次打开面板都基于最新 IndexedDB 重算，避免显示上一次的旧统计/简报
watch(() => store.agendaVisible, (visible) => {
  if (!visible) return
  if (!selStart.value) {
    selStart.value = today.value.format('YYYY-MM-DD')
    selEnd.value = today.value.add(3, 'day').format('YYYY-MM-DD')
  }
  store.runAgenda({
    start_date: selStart.value,
    end_date: selEnd.value || selStart.value,
  })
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
.brief-loading { min-height: 96px; margin-bottom: 8px; border-radius: 8px; background: var(--el-fill-color-lighter); }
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
.booking-manual-hint { margin-top: 6px; line-height: 1.5; color: #b26a00; }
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
.train-time em { font-style: normal; color: #b26a00; font-size: 11px; margin-left: 2px; }
.train-route { margin-top: 3px; font-size: 11px; color: #606266; }
.station-filter-hint { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin: 2px 0 6px; font-size: 11px; color: #909399; }
.station-empty { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.train-seats { display: flex; gap: 6px; margin-top: 4px; flex-wrap: wrap; }
.seat-badge { font-size: 11px; padding: 2px 6px; border-radius: 4px; }
.seat-price { margin-left: 3px; font-style: normal; font-size: 10px; color: #e6a23c; }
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
@media (max-width: 480px) { .stat-row { grid-template-columns: 1fr; } .trip-row { flex-wrap: wrap; } .trip-row > * { flex: 1 1 100% !important; min-width: 100% !important; } .trip-label { flex: 0 0 auto !important; min-width: auto !important; } .query-arrow { display: none; } }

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
.query-mode { display: flex; align-items: center; gap: 8px; padding: 4px 0 0; }
/* 出发/到达 两行式布局：国家 → 城市 → 站点（+日期/查询） */
.trip-query { display: flex; flex-direction: column; gap: 6px; padding: 6px 0 2px; }
.trip-row { display: flex; align-items: center; gap: 6px; flex-wrap: nowrap; }
.trip-label { flex: 0 0 30px; font-size: 12px; color: var(--el-text-color-secondary); font-weight: 600; text-align: center; }
.trip-ctrl { flex: 1 1 0; min-width: 0; }
.trip-date { flex: 0 0 128px; min-width: 128px; }
.trip-btn { flex: 0 0 auto; }

/* 机场行：国家/城市与日期或查询按钮保持首行，机场全称单独占一整行。 */
.airport-row { flex-wrap: wrap; row-gap: 6px; }
.airport-country, .airport-city { order: 1; flex: 1 1 88px; }
.airport-city { order: 2; }
.airport-row .trip-date, .airport-row .trip-btn { order: 3; }
.airport-name-input { order: 4; flex: 1 0 100% !important; width: 100%; }
.airport-row .trip-date { flex: 1 1 128px; min-width: 128px; width: auto; }
.airport-row .trip-btn { flex: 0 0 auto; margin-left: auto; }
.airport-name-input :deep(.el-select__selected-item),
.airport-name-input :deep(.el-select__placeholder),
.airport-name-input :deep(.el-select__input-wrapper),
.airport-name-input :deep(.el-select__selection) { min-width: 0; }
.airport-name-input :deep(.el-select__wrapper) { min-height: 24px; height: auto; }
.airport-name-input :deep(.el-select__selected-item) {
  overflow: visible;
  text-overflow: clip;
  white-space: normal;
  overflow-wrap: anywhere;
  line-height: 1.35;
  padding: 3px 0;
}

/* 机票结果 */
:global(.airport-select-popper) { z-index: 4000 !important; }
:global(.airport-select-popper .el-select-dropdown__wrap) { max-height: 320px; }
:global(.airport-select-popper .el-select-dropdown__item) {
  height: auto;
  min-height: 34px;
  padding-top: 6px;
  padding-bottom: 6px;
  line-height: 1.35;
  white-space: normal;
}

.flight-panel { margin: 4px 0 2px; max-height: 220px; overflow-y: auto; }
.flight-error { color: #f56c6c; font-size: 12px; padding: 6px 0; }

/* 航班实时状态卡片（飞常准） */
.flight-status-card {
  margin-top: 6px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #f5f9ff;
  border: 1px solid #e3efff;
  font-size: 12px;
}
.fs-head { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.fs-no { font-size: 15px; font-weight: 700; color: #1f6feb; }
.fs-airline { color: #555; }
.fs-route { display: flex; align-items: center; gap: 12px; margin-bottom: 6px; }
.fs-leg { flex: 1; }
.fs-airport { font-size: 14px; font-weight: 600; color: #222; }
.fs-code { font-style: normal; color: #8a96a3; font-weight: 400; font-size: 11px; letter-spacing: .2px; }
.fs-term { font-style: normal; color: #888; font-weight: 400; font-size: 11px; }
.fs-time { color: #333; margin-top: 2px; }
.fs-actual { font-style: normal; color: #e6a23c; font-size: 11px; }
.fs-arrow { color: #aaa; font-size: 16px; }
.fs-meta, .fs-punct, .fs-loc { color: #555; margin-top: 5px; display: flex; flex-wrap: wrap; gap: 10px; }
.fs-meta span, .fs-punct span { background: #fff; padding: 2px 7px; border-radius: 4px; border: 1px solid #e8eef5; }
.fs-baggage { margin-top: 7px; padding: 6px 8px; background: #fff; border: 1px solid #e8eef5; border-radius: 5px; color: #555; font-size: 12px; }
.fs-baggage-main { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; line-height: 1.5; }
.fs-baggage-label { flex: none; color: #1f6feb; font-weight: 600; }
.fs-baggage-main .el-button { margin-left: auto; }
.fs-baggage-detail { max-height: 190px; overflow-y: auto; margin-top: 6px; padding-top: 6px; border-top: 1px dashed #e4eaf1; line-height: 1.55; }
.fs-baggage-detail section + section { margin-top: 6px; }
.fs-baggage-detail strong { color: #444; }
.fs-baggage-detail p { margin: 2px 0 0; color: #777; overflow-wrap: anywhere; }
.fs-baggage-note { color: #999 !important; margin-top: 7px !important; }
.fs-loc { color: #1f6feb; }
.fs-open { margin-top: 7px; padding: 6px 8px; background: #f6f9ff; border: 1px solid #e3ecfa; border-radius: 5px; line-height: 1.6; }
.fs-open-spoken { color: #333; font-size: 13px; }
.fs-open .muted { margin-top: 3px; }
.fs-foot { margin-top: 8px; color: #999; border-top: 1px dashed #d6e2f0; padding-top: 5px; }
.flight-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 8px;
  border-radius: 6px;
  font-size: 12px;
  background: #fafbfc;
  margin-bottom: 4px;
}
.flight-item:hover { background: #f0f7ff; }
.fi-left { display: flex; align-items: center; gap: 8px; min-width: 150px; }
.fi-no { font-weight: 600; color: #303133; }
.fi-time { color: #409eff; }
.fi-time em { font-style: normal; font-size: 10px; color: #e6a23c; }
.fi-mid { flex: 1; color: #606266; }
.fi-price { color: #f56c6c; font-weight: 600; white-space: nowrap; }
.fi-discount { margin-left: 4px; font-size: 10px; color: #909399; font-weight: 400; }
.query-arrow { font-weight: 700; color: var(--el-color-primary); font-size: 14px; }
.day-group { border-top: 1px dashed var(--el-border-color-light); padding: 10px 0; }
.day-group:first-child { border-top: none; padding-top: 0; }
.day-label { font-weight: 600; font-size: 14px; color: var(--el-color-primary); margin-bottom: 6px; }
/* 查询结果每条车次独立卡片灰底 */
.day-group .train-row { background: var(--el-fill-color-light); }
</style>
