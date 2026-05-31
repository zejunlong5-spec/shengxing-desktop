# Day5 §十二：出行计划贯通链路（双源汇流 + 选定生成路线 + 进订票计划）

> **解决三个问题（来自实际运行截图）**
> - **问题①**：车次查询区的车次卡片只能看/跳转，**无法"选中"生成路线进计划**。
> - **问题②**：手动查的"上海虹桥→深圳北"和"12306 订票计划"是两套数据，手动结果**进不了订票计划的出行板块**（计划区永远显示"本时段无需出行"）。
> - **问题③**：缺一条**贯通的实现顺序**，把"填站→查→筛→选→进计划"串起来。
>
> **病根（一句话）**：现在有两条**互不交汇**的线——
> `detect_trips` 从日历**自动探测**出的"计划"（你没出差事件 → 空），和车次查询区**手动查**出的"车次"（孤立、只读）。
> 二者没有共同的落点，所以手动查的东西到不了计划区。
>
> **解法（一句话）**：定义一个**统一出行对象 `Trip`**，让**自动探测**和**手动补充**两条来源都产出同构的 `Trip` 并汇进**同一个出行列表**；订票计划区只渲染这个列表；车次"选定"写回对应 `Trip` 的 `selected_train` 并触发路线生成。三个问题在同一条链路上一并解决。
>
> **本章承接**：§3.x 多路线/真实车次源、§4 后端、§十存储（`set_event_trip`）、§十一 智能筛选（`select_outbound`/出发地天气）。**边界不变**：只查询、只规划、不代订；车次只来自 `train_query`；LLM 只解释不决策。

---

## 12.1 统一出行对象 `Trip`（两条来源的共同落点）

```python
# 一个 Trip 描述"一段待规划/已规划的出行"，无论它来自自动探测还是手动添加。
Trip = {
    "id":            str,            # 稳定标识（auto: 关联事件id；manual: 自增/uuid）
    "source":        "auto" | "manual",
    "from_city":     str,            # 出发城市（手动 trip 用出发站反查的城，见 12.2）
    "to_city":       str,            # 目的城市
    "from_station":  str, "from_code": str,   # 出发站 + 电报码
    "to_station":    str, "to_code":   str,   # 到达站 + 电报码
    "date_range":    [str, str],     # [起, 止]；单日则 [d, d]；≤4 天（§11.5）
    "period":        "am" | "pm" | "any",
    "anchor_event_id": Optional[int],# auto：探测到的出差事件；manual：用户可选绑定某事件
    "candidates":    [TrainOption],  # 查到的候选车次（查了才有；§3.2 真实数据）
    "routes":        [RouteOption],  # 直达+中转路线（选定/查询后生成；§3.3）
    "selected_train": Optional[TrainOption],  # 选定的那趟（选了才有）
    "weather_by_day": {date: weather|None},   # 出发地区间天气（§11，出发城=from_city）
    "explanation":   Optional[str],  # 选定后 LLM/模板的人话（§11.7）
}
```

> **为什么必须有这个对象？** 现在"自动计划"和"手动车次"是**异构**的两坨数据，存在不同地方、长得不一样，所以无法合并显示。`Trip` 是**唯一契约**：两条来源都填它、计划区只认它、选定只改它。有了它，"自动探测打底 + 手动补充"才能落在同一个出行板块，而不是各画各的。
>
> **持久化分工（承接 §十）**：`selected_train` 一旦确定 → 写进**关联事件**的 `trip_*` 字段（`set_event_trip`）。`candidates`/`routes`/`weather` 是**实时算出来的**，不入库（余票易变、天气现查）。手动 `Trip` 若**未绑定事件**，则只活在本次会话/前端状态里；绑定事件后才落库——这保持了"只存稳定决策"的原则。

---

## 12.2 站 → 城 反查（手动 trip 必需的新函数）

> **截图暴露的矛盾**：你在南京（home_city），却手动查"**上海虹桥→深圳北**"。这趟的出发城是**上海**（你已拍板：手动 trip 的出发地天气用**它自己的出发站所在城**，不是 home_city）。
> 但现有 `_station_of` 是**城→站**单向（`_station_of("上海") → ("上海虹桥","AOH")`），缺**站→城**反查。补一个。

```python
# agenda/travel.py 增量 —— 站名 → 城市（供手动 trip 推出发城，喂天气）
# 复用现有 STATION_MAP（城→(站,码)），反建一张 站→城 索引。

_STATION_TO_CITY = None

def station_to_city(station_name: str) -> Optional[str]:
    """
    '上海虹桥' → '上海'。用于手动 trip：从出发站反推出发城，再查该城天气（§11）。
    反查不到 → None（天气将退化为中性 60，不影响筛选，见 §11.3）。
    """
    global _STATION_TO_CITY
    if _STATION_TO_CITY is None:
        _STATION_TO_CITY = {}
        for city, (sta, code) in STATION_MAP.items():
            _STATION_TO_CITY[sta] = city          # 站名 → 城
    # 精确命中；命中不到尝试"去掉方位后缀"（虹桥/北/东/南/西）做一次模糊
    if station_name in _STATION_TO_CITY:
        return _STATION_TO_CITY[station_name]
    for sta, city in _STATION_TO_CITY.items():
        if station_name and (station_name in sta or sta in station_name):
            return city
    return None
```

> 这张反查表也是 §11"出发地天气"在手动场景下的关键拼图：`from_city = station_to_city(from_station)` → `collect_weather([(from_city, 区间每天)])` → 喂 `select_outbound`。**自动 trip** 的 `from_city` 直接就是 home_city，不需要反查。

---

## 12.3 双源汇流：两条来源 → 同一个出行列表

```
┌─────────────────────────── 来源 A：自动探测（打底，Day4 已有）──────────────────────────┐
│ 日历有"6/3 深圳出差"事件                                                                │
│   detect_trips(events, home_city) → {深圳: [事件...]}                                  │
│   → 造 Trip{ source:"auto", from_city=home_city(南京), to_city=深圳,                    │
│             date_range 由事件推, anchor_event_id=事件id }                              │
│   → append 到 trips[]                                                                  │
└────────────────────────────────────────────────────────────────────────────────────┘
                                         │
                                         ▼  汇入同一个 trips[]
┌─────────────────────────── 来源 B：手动补充（截图在做的）─────────────────────────────┐
│ 车次查询区填 上海虹桥→深圳北 + 区间(≤4天) + 时段                                         │
│   from_city = station_to_city("上海虹桥") = 上海   ← 12.2 反查                          │
│   to_city   = station_to_city("深圳北")   = 深圳                                       │
│   → 造 Trip{ source:"manual", from_city=上海, to_city=深圳,                            │
│             from_station/code, to_station/code, date_range, period }                  │
│   → append 到同一个 trips[]                                                            │
└────────────────────────────────────────────────────────────────────────────────────┘
                                         │
                                         ▼
                      trips[] = [auto trip, manual trip, ...]   ← 【问题②解决】
                      订票计划"出行板块"渲染整个 trips[]，不再只认 detect_trips
```

> **去重**：若手动加的 `to_city` 与某 auto trip 相同（你手动补一条系统已探测到的城），按 `(from_city,to_city,date_range)` 合并，优先保留**手动**的起止站（更精确）。这避免同一目的城出现两条。

---

## 12.4 完整贯通链路（填→查→筛→选→进计划）

```
① 发起（两选一）
   A 自动：进入行程分析 → detect_trips 出 auto trips（打底）
   B 手动：车次查询区填 起止站 + 区间 + 时段 →「加入出行计划」
         → station_to_city 反查出发/目的城 → 造 manual trip
        │
        ▼ 两者都 append 到 trips[]
        │
② 对每个 trip 查候选车次（§3.2 真实数据 + §11.5 并发）
   gather_candidates(from_city/to_city via 站码, date_range, source=TrainQuerySource(events))
   → trip.candidates 填真车次（截图里 D2287/G2784 那批）   ← 【问题①的数据基础】
        │
        ▼
③ 查出发地天气（§11，出发城 = trip.from_city）
   collect_weather([(trip.from_city, 区间每天)]) → trip.weather_by_day
        │
        ▼
④ 智能筛选 top3（§11.4，硬筛时段+有票 → 软排 出发地天气>行程）
   select_outbound(按天分组的 candidates, trip.weather_by_day, mode, period)
   → 展示 top3，第1默认高亮
        │
        ▼
⑤ 选定（点某趟车的「选定」按钮）          ← 【问题①解决】
   trip.selected_train = 该趟
   → enumerate_routes(from_city, to_city, 该趟日期, source) → trip.routes（直达+中转）
   → 若 trip 绑定了事件(anchor_event_id)：set_event_trip 写库（§十）
   → explain_selection 生成 trip.explanation（§11.7，LLM 只解释）
        │
        ▼
⑥ 订票计划出行板块展示该 trip：       ← 【问题②最终呈现】
   目的地 + 选定车次(车次/时刻/席别) + 路线(直达/🔄中转站) + 出发地天气提示
   + 「去 12306 预订」(deeplink) + 「替换」「取消」+ "计划，非已订"
```

**三个问题在这条链路上的对应位置：**

| 问题 | 在链路哪一步解决 | 关键动作 |
|------|------------------|----------|
| ② 手动结果进计划 | ①→③ 汇流 + ⑥ 渲染 | `station_to_city` 造 manual trip → 进同一个 `trips[]` → 计划区渲染整个列表 |
| ① 选中车次生成路线 | ⑤ 选定 | 车次卡片加「选定」→ 写 `selected_train` → `enumerate_routes` 出 `routes` |
| ③ 完整顺序 | ①–⑥ 整条 | 本节即答案 |

---

## 12.5 后端改动（在 §4 / §十一 基础上增量）

**A. 端点扩展**（`routes/agenda.py`）

```python
# 把 §11.8 的 select-trains 扩成"造 trip + 查 + 筛"，并支持手动起止站。
# POST /api/agenda/plan-trip
# body: {
#   mode: "manual" | "auto",
#   from_station?, to_station?,       # manual 必填（站名）
#   dates: [...], period: "am"|"pm"|"any",
#   anchor_event_id?: int             # 可选：把这趟绑到某事件（绑了才落库）
# }
from agenda.travel import station_to_city, _station_of, enumerate_routes, TrainQuerySource
from agenda.trip_select import gather_candidates, select_outbound, explain_selection
from agenda.weather import collect_weather
from crud import get_events_by_range

@router.post("/plan-trip")
def plan_trip(body: dict):
    # —— 造 trip 的起止城 / 站 ——
    if body.get("mode") == "manual":
        from_station = body["from_station"]; to_station = body["to_station"]
        from_city = station_to_city(from_station) or from_station
        to_city   = station_to_city(to_station)   or to_station
        # 站码：优先从 _station_of(城) 拿；手动站名也可直接走 train_query 内部 _find_station_code
        from_code = _station_of(from_city)[1] if _station_of(from_city) else ""
        to_code   = _station_of(to_city)[1]   if _station_of(to_city)   else ""
    else:
        # auto：由 detect_trips 在编排里产生（见 12.6），此端点也可单独传 from/to 城
        from_city = body["from_city"]; to_city = body["to_city"]
        from_station, from_code = _station_of(from_city)
        to_station, to_code     = _station_of(to_city)

    dates = body.get("dates", [])[:4]                       # ≤4 天（§11.5）
    period = body.get("period", "any")
    events = get_events_by_range(dates[0], dates[-1]) if dates else []

    # ② 查候选（并发，真实数据）
    source = TrainQuerySource(events)
    cand_by_day, skipped = gather_candidates(from_city, to_city, dates, source)

    # ③ 出发地天气（出发城）
    weather = collect_weather([(from_city, d) for d in dates])

    # ④ 筛 top3
    ranked = select_outbound(cand_by_day, weather["by_city"] if False else
                             {d: weather["by_city"].get(from_city) for d in dates},
                             mode=("range" if len(dates) > 1 else "day"), period=period)

    return ok({
        "trip": {
            "source": body.get("mode", "manual"),
            "from_city": from_city, "to_city": to_city,
            "from_station": from_station, "from_code": from_code,
            "to_station": to_station, "to_code": to_code,
            "date_range": [dates[0], dates[-1]] if dates else [],
            "period": period,
            "anchor_event_id": body.get("anchor_event_id"),
            "candidates": [t for day in cand_by_day.values() for t in day],
            "weather_by_day": {d: weather["by_city"].get(from_city) for d in dates},
        },
        "ranked": ranked["trains"],          # top3
        "extreme_days": ranked["extreme_days"],
        "skipped_dates": skipped,
    })
```

> **天气喂筛选的细节**：`select_outbound` 的 `weather_by_day` 要求 `{date: weather}`。这里把"出发城在每一天的天气"摊成按天字典 `{d: weather(from_city)}` 喂进去——因为出发城固定、不同的是日期，正好对应 §11"区间内挑出发最顺的那天"。（上面那行 `if False` 只是占位示意，落地时直接写 `{d: weather["by_city"].get(from_city) for d in dates}`。）

**B. 选定端点**（`routes/agenda.py`）

```python
# POST /api/agenda/select-train  —— 用户点「选定」后调用
# body: { trip:{...}, train:{...}, anchor_event_id?: int }
@router.post("/select-train")
def select_train(body: dict):
    trip = body["trip"]; train = body["train"]
    # ⑤ 生成路线（直达 + 中转）
    routes = enumerate_routes(trip["from_city"], trip["to_city"],
                              train.get("depart_date") or trip["date_range"][0],
                              TrainQuerySource([]))
    # 绑定了事件才落库（§十）
    eid = body.get("anchor_event_id") or trip.get("anchor_event_id")
    if eid:
        from crud import set_event_trip
        set_event_trip(eid, {
            "train_no": train["train_no"], "date": train.get("depart_date") or trip["date_range"][0],
            "from": trip["from_station"], "to": trip["to_station"],
            "depart": train["depart"], "arrive": train["arrive"],
        })
    # 人话解释（LLM 只解释）
    w = (trip.get("weather_by_day") or {}).get(train.get("depart_date") or trip["date_range"][0])
    explanation = explain_selection(train, w, {"to_city": trip["to_city"]})
    return ok({"routes": routes, "explanation": explanation, "selected_train": train})
```

---

## 12.6 编排器：auto trips 也走同一条链路（§4.3 增量）

```python
# orchestrator.build_agenda_report 里，把 detect_trips 的结果造成 Trip 列表，
# 与手动 trip 同构（前端把手动 trip 也并进来一起渲染）。
# 关键：auto trip 的 from_city = home_city；手动 trip 的 from_city = 出发站反查城。

def _auto_trips(events, home_city):
    from agenda.travel import detect_trips, _station_of
    out = []
    for city, evs in detect_trips(events, home_city).items():
        evs_sorted = sorted(evs, key=lambda e: (e["event_date"], e["event_time"]))
        first = evs_sorted[0]
        f_sta, f_code = _station_of(home_city)
        t_sta, t_code = _station_of(city)
        out.append({
            "source": "auto",
            "from_city": home_city, "to_city": city,
            "from_station": f_sta, "from_code": f_code,
            "to_station": t_sta, "to_code": t_code,
            "date_range": [first["event_date"], first["event_date"]],
            "period": "any",
            "anchor_event_id": first.get("id"),
            "candidates": [], "routes": [], "selected_train": None,
        })
    return out

# build_agenda_report 中：report["booking_plan"]["trips_v2"] = _auto_trips(events, home_city)
# （保留 Day4 既有 build_booking_plan 输出做兼容；前端优先用 trips_v2 渲染出行板块）
```

> auto trip 此时 `candidates=[]`（还没查车次）——前端渲染出行板块时，对每个 auto trip 提供「查车次」按钮，点了才走 12.5 的 `plan-trip` 流程填充。这样**自动探测打底**（先列出"你 6/3 要去深圳"），**用户点查**才消耗 12306 请求，不在报告生成时就批量打 12306（避免拖慢整份报告）。

---

## 12.7 前端改动（`AgendaPanel.vue`，对应截图三块）

**① 车次查询区：每张车次卡加「选定」按钮 + 顶部「加入出行计划」**

```vue
<!-- 车次查询区（截图下半部分）-->
<div class="train-query">
  <!-- 起止站输入 + 区间日期条(≤4天) + 时段，已有 -->
  <el-button type="primary" @click="addManualTrip">加入出行计划</el-button>

  <!-- 查到的车次卡片（截图 D2287/G2784...）-->
  <div v-for="tr in queryResult.trains" :key="tr.train_no" class="train-card">
    <div>{{ tr.train_no }} {{ tr.depart }}→{{ tr.arrive }} {{ tr.duration }}</div>
    <span v-for="(v,k) in tr.seats" :key="k" class="seat" :class="{sold:isSold(v)}">{{ k }}{{ v }}</span>
    <el-button size="small" @click="goOfficial(tr)">去 12306 预订</el-button>
    <!-- 【问题①】新增选定 -->
    <el-button size="small" type="primary" @click="selectTrain(currentTrip, tr)">选定</el-button>
  </div>
</div>
```

```javascript
// 【问题②】手动查的起止站 → 造 trip → 进 trips[]（汇流）
async function addManualTrip() {
  const res = await planTrip({
    mode: 'manual',
    from_station: fromStation.value, to_station: toStation.value,
    dates: selectedDates.value.slice(0, 4), period: period.value,
  })
  store.addTrip(res.data.trip)            // 进统一 trips[]
  store.setRanked(res.data.trip.id, res.data.ranked, res.data.extreme_days)
}

// 【问题①】选定 → 生成路线 → 写回 trip → 落库(若绑事件)
async function selectTrain(trip, train) {
  const res = await selectTrainApi({ trip, train, anchor_event_id: trip.anchor_event_id })
  store.updateTrip(trip.id, {
    selected_train: res.data.selected_train,
    routes: res.data.routes,
    explanation: res.data.explanation.text,
  })
}
```

**② 订票计划出行板块：渲染统一 `trips[]`（auto + manual 都在这）**

```vue
<!-- 12306 订票计划 → 出行板块（截图上半，原来空的"本时段无需出行"）-->
<section class="booking-plan">
  <h3>🚆 12306 订票计划</h3>
  <el-empty v-if="!store.trips.length" description="本时段无需出行" />
  <div v-for="trip in store.trips" :key="trip.id" class="trip-card">
    <div class="trip-head">
      {{ trip.from_city }} → {{ trip.to_city }}
      <el-tag size="small">{{ trip.source === 'auto' ? '日程探测' : '手动添加' }}</el-tag>
    </div>

    <!-- auto trip 还没查车次 → 给查按钮 -->
    <el-button v-if="!trip.candidates.length" size="small" @click="queryForTrip(trip)">查车次</el-button>

    <!-- 已选定 → 显示车次 + 路线 + 解释 -->
    <template v-if="trip.selected_train">
      <div class="selected">✅ 计划乘坐 {{ trip.selected_train.train_no }}
        {{ trip.selected_train.depart }}→{{ trip.selected_train.arrive }}</div>
      <div v-for="(r,i) in trip.routes" :key="i" class="route">
        <el-tag size="small" :type="r.type==='direct'?'success':'info'">
          {{ r.type==='direct' ? '直达' : '🔄 中转：'+r.transfers.join('、') }}
        </el-tag>
      </div>
      <p class="explain">{{ trip.explanation }}</p>
      <el-button size="small" @click="goOfficial(trip.selected_train)">去 12306 预订</el-button>
      <el-button size="small" link @click="replaceTrain(trip)">替换</el-button>
      <el-button size="small" link @click="cancelTrain(trip)">取消</el-button>
      <span class="note">计划，非已订</span>
    </template>

    <!-- 查了但没选 → 展示 top3 让选 -->
    <template v-else-if="trip.candidates.length">
      <div v-for="tr in store.rankedOf(trip.id).slice(0,3)" :key="tr.train_no" class="rank-card"
           :class="{best: tr===store.rankedOf(trip.id)[0]}">
        {{ tr.train_no }} {{ tr.depart }}→{{ tr.arrive }}
        <el-button size="small" type="primary" @click="selectTrain(trip, tr)">选定</el-button>
      </div>
    </template>
  </div>
</section>
```

**③ 出发地天气板块**（截图已有，确认数据源）：渲染 `trip.weather_by_day`（出发城区间天气），手动 trip 用上海、auto trip 用南京——各 trip 显示自己出发城的天气。

---

## 12.8 实现顺序（问题③：按这个顺序做，每步可独立验证）

> 从"数据契约"到"汇流"到"选定"，逐层往上，每步做完都能单独测，不一次性铺开。

```
第 1 步｜后端：站→城反查（12.2）
  - travel.py 加 station_to_city + _STATION_TO_CITY
  - 单测：station_to_city("上海虹桥")=="上海"、("深圳北")=="深圳"、未知→None
  ✅ 验证点：纯函数，3 行测试即过

第 2 步｜后端：plan-trip 端点（12.5-A）
  - 手动 mode：站→城 → 查候选(gather_candidates) → 出发地天气 → select_outbound → 返回 trip+ranked
  - curl 验证：POST /api/agenda/plan-trip {mode:manual, from_station:上海虹桥, to_station:深圳北, dates:[...]}
  ✅ 验证点：返回 trip.candidates 有真车次、ranked 有 top3、weather_by_day 是上海的天气

第 3 步｜前端：手动 trip 汇流（12.7-①+②的 addManualTrip + store.trips）
  - store 加 trips[] / addTrip / updateTrip / rankedOf
  - 车次查询区加「加入出行计划」→ 调 plan-trip → store.addTrip
  - 订票计划出行板块从渲染 detect_trips 改为渲染 store.trips
  ✅ 验证点【问题②】：手动查上海→深圳，订票计划区出现这条 trip（不再"本时段无需出行"）

第 4 步｜后端：select-train 端点（12.5-B）
  - 选定 → enumerate_routes 出路线 → (绑事件则)set_event_trip → explain_selection
  - curl 验证：POST /api/agenda/select-train {trip, train}
  ✅ 验证点：返回 routes(直达+中转)、explanation 人话

第 5 步｜前端：选定按钮（12.7-① selectTrain）
  - 车次卡 + top3 卡都加「选定」→ 调 select-train → store.updateTrip 写 selected_train/routes/explanation
  ✅ 验证点【问题①】：点选定，该 trip 显示选定车次 + 路线 + 人话

第 6 步｜编排：auto trips 同构（12.6）
  - detect_trips → _auto_trips → trips_v2 进报告
  - 前端 auto trip 给「查车次」按钮，点了走第 2 步同款流程
  ✅ 验证点：日历有出差事件时，出行板块自动列出（打底），点查才填车次

第 7 步｜收尾：替换/取消、去重、降级
  - 替换=重选(回第 5 步)；取消=clearEventTrip；手动与auto同城去重(12.3)
  - 边界：天气拿不到→中性分(§11.3)；某天12306失败→跳过(§11.5)；未绑事件的手动trip不落库
  ✅ 验证点：整条链路在 RAIL_COOKIE 在/不在、天气在/不在、绑/不绑事件下都不崩
```

> **依赖顺序的逻辑**：1（反查）是 2（手动查）的前提；2 产出 trip 是 3（汇流）的输入；3 让 trip 上屏后，4-5（选定）才有可点的对象；6（auto）复用 2 的流程；7 收尾。**先打通手动这条线（1→5），auto 只是第 6 步复用**——因为你截图里卡住的正是手动这条线。

---

## 12.9 边界与降级（并入 §7.4 / §11.10）

| 场景 | 期望 |
|------|------|
| 手动起止站反查不到城 | `from_city` 退回站名本身；天气中性 60（§11.3），筛选照常按行程分 |
| 手动 trip 未绑定事件 | 只活在前端 trips[]，不落库；要落库需先绑一个事件（anchor_event_id） |
| 手动与 auto 同目的城 | 按 (from,to,date_range) 去重，保留手动的精确起止站 |
| auto trip 未点「查车次」 | `candidates=[]`，只显示"目的地+查按钮"，不预先打 12306（不拖慢报告） |
| 选定的车不在筛选 top3 | 允许（用户从完整候选选）；仍写 selected_train，给"非推荐"提示 |
| 区间 >4 天 | 前端 disable 第 5 天，后端截断（§11.5） |
| 选定后改主意 | 「替换」回到 top3 重选；「取消」clearEventTrip + 清 selected_train |

---

> **本章总览**：用 `Trip` 统一对象把**自动探测**（打底，from=home_city）和**手动添加**（from=出发站反查城）两条来源汇进**同一个出行列表** → 订票计划出行板块渲染整个列表【问题②】；车次卡片「选定」写回 `selected_train` 并 `enumerate_routes` 生成路线、(绑事件则)落库【问题①】；实现顺序按"反查→手动查→汇流→选定→auto复用→收尾"七步推进【问题③】。全程车次只来自 `train_query`、出发地天气参与筛选、只规划不代订，与 Day5 全文边界一致。
