# Day5 §十二：出行计划贯通链路（双源汇流 + 选定生成路线 + 进订票计划）

> 📌 **历史设计留档**：本文记录当时出行贯通链路的问题分析与方案，后续 Agent 与行程面板已有调整；当前实现以 `calendar_backend/agenda/`、`routes/agenda.py`、`frontend/src/components/AgendaPanel.vue` 与 [README.md](README.md) 为准。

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



> **为什么必须有这个对象？** 现在"自动计划"和"手动车次"是**异构**的两坨数据，存在不同地方、长得不一样，所以无法合并显示。`Trip` 是**唯一契约**：两条来源都填它、计划区只认它、选定只改它。有了它，"自动探测打底 + 手动补充"才能落在同一个出行板块，而不是各画各的。
>
> **持久化分工（承接 §十）**：`selected_train` 一旦确定 → 写进**关联事件**的 `trip_*` 字段（`set_event_trip`）。`candidates`/`routes`/`weather` 是**实时算出来的**，不入库（余票易变、天气现查）。手动 `Trip` 若**未绑定事件**，则只活在本次会话/前端状态里；绑定事件后才落库——这保持了"只存稳定决策"的原则。

---

## 12.2 站 → 城 反查（手动 trip 必需的新函数）

> **截图暴露的矛盾**：你在南京（home_city），却手动查"**上海虹桥→深圳北**"。这趟的出发城是**上海**（你已拍板：手动 trip 的出发地天气用**它自己的出发站所在城**，不是 home_city）。
> 但现有 `_station_of` 是**城→站**单向（`_station_of("上海") → ("上海虹桥","AOH")`），缺**站→城**反查。补一个。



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
