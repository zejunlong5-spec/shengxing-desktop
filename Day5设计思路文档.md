# Day5 设计思路文档（完整版）

> 📌 **历史设计留档**：本文记录早期行程规划与选车方案，接口和实现可能已变化；当前出行链路以 `calendar_backend/agenda/`、`routes/agenda.py` 与 [README.md](README.md) 为准。

**天气初步规划 + 多路线中转推荐 + 智能筛选 + 持久化，建立在真实 12306 车次之上**

> **范围**：在 Day1（完整后端 CRUD）、Day2（完整前端）、Day3（提醒 + 防冲突）、Day4（AI 行程分析 + **真实 12306 车次查询**）跑通的基础上，做两件增量：
> 1. **天气初步规划层**：行程报告的**第一步**——只按**出发地（home_city）**与出行日期爬 Open-Meteo 天气（**目的地不查**），翻成出发地视角的可执行建议（带伞、预留赶车时间 / 保暖 / 防暑），作为整份报告的"初步规划"前置；并参与 §十一 的选车/选天排序。
> 2. **多路线推荐 + 中转标注**：在 Day4 已能查到的**真实车次/余票**之上，从行程起止站（起点 = home_city、终点 = 目的城市）枚举**直达 + 经枢纽中转**两类候选路线，按**真实余票多少**排序（票多靠前），并**标注每条路线的中转站**。
>
> **关键前提（Day4 已落地）**：Day4 的火车查询**不走 MCP**，而是 `agenda/train_query.py` **直连 12306 公开余票查询接口**（`https://kyfw.12306.cn/otn/leftTicket/query`，带 `RAIL_COOKIE` 代理请求、pipe 解析、无 Cookie 自动降级 fallback），并已实现**日历冲突过滤**与**按天 top-3 排序**。Day5 的车次/余票数据**全部复用 `train_query` 的真实解析结果**——本文**不引入 MCP**，旧设计里的 `MCPTrainSource` 已废弃。
>
> **前置条件（对齐真实仓库结构）**
> - 后端在 `calendar_backend/`，Day4 逻辑收在 `calendar_backend/agenda/` 子包：`analytics.py`（纯统计）、`travel.py`（出行探测 + 12306 订票计划 + `_station_of`/`leftticket_url`）、`briefing.py`（LLM 简报 + 模板兜底）、`orchestrator.py`（编排器 `build_agenda_report`）、**`train_query.py`（Day4 增强：直连 12306 + 冲突过滤 + 按天 top-3）**。
> - `routes/agenda.py` 已有 `POST /api/agenda/analyze` 与 `POST /api/agenda/query-trains`（Day4 增强新增）。
> - 前端在 `frontend/src/`：`components/AgendaPanel.vue`（三段展示 + 简报 TTS + 订票跳转/复制 + Day4 增强的车次结果区）、`api/index.js` 的 `analyzeAgenda`/`queryTrains`、Pinia `useCalendarStore`。
>
> **产出**
> - 后端：`agenda/weather.py`（新增，Open-Meteo 爬取 + 建议生成）；`agenda/travel.py` 增量（新增 `enumerate_routes` 多路线/中转，**车次源复用 `train_query`**）；`agenda/orchestrator.py` 增量（编排里插天气段 + 给 `build_booking_plan` 注入"基于 `train_query` 的车次源"）；`schemas.py` 增量（`AgendaReport` 加 `weather` 段、`BookingTrip` 加 `routes`）。
> - 前端：`components/AgendaPanel.vue` 加天气卡片 + 路线推荐渲染；`stores/calendar.js` 无新增网络动作（沿用 `analyzeAgenda`）。
> - 逻辑测试 `tests/test_day5.py`：天气建议纯函数、`_seat_score`/`enumerate_routes`（喂假车次源）、车次注入计划，全部不连网。
>
> ---
>
> **与 Day4 的关系**
>
> Day4 把"日程"升级到"可被理解和规划"，并且**已经能查到真实车次/余票**（`train_query` 直连 12306）。但 Day4 留了两个口子：天气完全没碰；查到的车次只在 `query-trains` 端点单独返回，没有进一步组织成"多条路线 + 中转选项"。
> Day5 **不动** Day4 已跑通的三段框架、`train_query` 的抓取/解析/冲突过滤，以及"只查询不代订"的购票边界，只做两点增量：
> - 在编排器最前面**叠一层天气**（确定性建议，失败不致命）；
> - 在 `train_query` 的真实车次之上**叠一层路线编排**（直达 + 中转枚举，按真实余票排序、标中转站）。
>
> **不变的边界**：只查询、只展示、只跳转，**绝不代订**。实名 / 验证码 / 支付 / 选车次仍在 12306 官方由用户本人完成。`train_query` 只打**公开余票查询接口**，不触碰下单。

---

## 〇、Day5 做什么（一张图看懂）

```
                              【行程模块】Day4 AI 日程分析
                       POST /api/agenda/analyze
                                    │
                  agenda.orchestrator.build_agenda_report
                                    │
        ┌───────────────────────────┼───────────────────────────┐
        ▼                           ▼                           ▼
  ① 天气初步规划                ② 数据分析 / 简报            ③ 12306 订票计划 + 路线
  agenda/weather.py（新增）     analytics / briefing        agenda/travel.py（增量）
  只按出发地爬 Open-Meteo        （Day4 不动）                detect_trips（Day4 不动）
  → 带伞 / 保暖 / 防暑建议                                   + enumerate_routes（新增）
        │                           │                       └─ 车次源 = train_query（Day4 真实数据）
        │                           │                          → candidate_trains 真车次
        │                           │                          → routes 直达+中转，按真实余票排序
        └───────────────────────────┼───────────────────────────┘
                                    ▼
                       AgendaReport（加 weather 段 + trip.routes）
                                    ▼
                          前端 AgendaPanel
              ┌──────────────┬───────────────┬────────────────┐
              ▼              ▼               ▼                ▼
         天气卡片        统计/简报       车次 + 路线推荐     去 12306 + 复制
       （新增渲染）     （Day4 不动）    （新增渲染）       （Day4 不动）
```

| 增量 | 由谁产出 | 性质 | 失败/缺数据时 |
|------|----------|------|----------------|
| **天气初步规划** | `weather.fetch_weather` + `planning_hints` | best-effort 爬取 + 确定性建议 | 城市未知 / 接口超时 → 该城天气 `null`，其余段照常 |
| **真实车次源** | `train_query.query_trains`（Day4 已实现，直连 12306） | 直连 12306 + pipe 解析 + 冲突过滤 + fallback | 无 `RAIL_COOKIE` / 接口失败 → `train_query` 自身降级（fallback），车次为模拟/空，跳转兜底在 |
| **多路线 + 中转** | `travel.enumerate_routes`（新增，调用上面的车次源） | 确定性枚举 + 真实余票排序 | 某段查不到 → 该路线 `seat_score` 短板为 0，仍列出选项 + 标中转站 |

> **一句话定位**：Day5 = "给行程模块装上**眼睛**（天气），并把 Day4 已经查到的**真实车次**组织成**多条带中转标注、按真实余票排序的路线**，所有兜底沿用 Day4，任何一环挂了都不影响整体可用"。

---

## 一、新增 / 改动文件总览（基于实际 Day4 + Day4 增强）

### 1.1 新增文件

| 文件 | 作用 | 依赖 |
|------|------|------|
| `agenda/weather.py` | 天气爬取（Open-Meteo，免 key 无反爬）+ 把天气翻成可执行建议 | 标准库（`urllib`/`json`/`datetime`） |
| `tests/test_day5.py` | 天气建议纯函数 + `_seat_score`/`enumerate_routes`（喂假车次源）+ 车次注入计划 | 标准库 |

### 1.2 改动文件（在 Day4 / Day4 增强文件上**增量**）

| 文件 | 改动 |
|------|------|
| `agenda/travel.py` | 新增 `TrainSource` 抽象 + `Train QuerySource`（**包装 Day4 的 `train_query`** 作为车次源）+ `NullTrainSource`（默认，行为同纯跳转）；新增 `enumerate_routes`（直达 + 经枢纽中转枚举，按真实余票排序、标中转站）；`build_booking_plan` 接受 `source` 参数，填 `candidate_trains` 并挂 `trip.routes` |
| `agenda/orchestrator.py` | 编排里：(a) 调 `weather.collect_weather` **只给 home_city（出发地）** 取选择区间内每天天气，挂进 `report["weather"]`；(b) 构造 `TrainQuerySource()`（基于 `train_query`）注入 `build_booking_plan` |
| `schemas.py` | `AgendaReport` 新增 `weather` 段；`BookingLeg.candidate_trains` 细化为 `List[TrainOption]`；`BookingTrip` 新增 `routes: List[RouteOption]`（direct/transfer + transfers 中转站 + seat_score） |
| `frontend/src/components/AgendaPanel.vue` | (a) 顶部加天气卡片段（读 `report.weather`）；(b) 订票卡片里渲染 `candidate_trains` 真车次；(c) 渲染 `routes` 推荐路线，中转路线醒目标注中转站、票多优先 |

### 1.3 **不需要**做的（避免误改）

| 误以为要改 | 实际 |
|------------|------|
| 引入 MCP / 重写 `MCPTrainSource` | **废弃**。Day4 已用 `train_query` 直连 12306；Day5 车次源直接复用它，不接 MCP，不写 `config` 里的 MCP 开关 |
| 改 `train_query.py` 的抓取/解析/冲突过滤 | **不动**。`query_trains`/`_fetch_day`/`_check_calendar_conflict`/pipe 解析全部保持 Day4 增强原样；Day5 只**调用**它 |
| 重写 Day4 的三段框架 | **不动**。`analyze_range`/`generate_briefing`/`detect_trips` 保持原样；Day5 只在外面叠天气、在 `build_booking_plan` 内多填字段 |
| 让任何环节去做实名/支付/下单 | **绝不**。`train_query` 只查公开余票；购票边界与 Day4 附录 A 完全一致 |
| 给事件表加"天气"字段 | **不需要**。天气只按"**出发地 + 选择区间日期**"实时查（目的地不查）；出行城市仍靠 Day4 `detect_trips` 探测 |
| 天气自己爬中国天气网 / 和风（要 key、解析 HTML、有反爬） | **不必**。选 **Open-Meteo**：免 key、直接 JSON、含中国城市；与 `travel.py`/`train_query.py` 的"纯函数/容错 + 兜底"一脉相承 |

---

## 二、模块依赖（Day5 增量，挂到 Day4 结构上）

```
后端（calendar_backend/）
routes/agenda.py（Day4，不动；已有 /analyze 与 /query-trains）
  └── agenda.build_agenda_report(...)
        ├── crud.get_events_by_range(start, end)              ← Day4
        ├── agenda.weather.collect_weather(city_dates)         ← Day5 新增（best-effort）
        ├── agenda.analytics.analyze_range(events, ...)         ← Day4 不动
        ├── agenda.briefing.generate_briefing(by_day)           ← Day4 不动
        └── agenda.travel.build_booking_plan(events, home_city,
                                      source=TrainQuerySource())← Day5：注入"基于 train_query 的车次源"
              ├── agenda.travel.detect_trips(...)              ← Day4 不动
              ├── agenda.travel.enumerate_routes(...)          ← Day5 新增（直达+中转，真实余票排序）
              │     └── source.query(from_code, to_code, date) ← 内部转调 train_query（Day4 真实数据）
              └── agenda.travel.leftticket_url(...)            ← Day4 不动（跳转兜底始终在）

车次源（Day5 的薄包装，零新抓取逻辑）
  TrainQuerySource.query(from_code, to_code, date)
     └── agenda.train_query.query_trains(...)                  ← Day4 增强：直连 12306 + 解析 + 冲突过滤 + fallback
           └── _fetch_day → 12306 leftTicket/query（带 RAIL_COOKIE，失败降级）

前端（frontend/src/）
  AgendaPanel.vue（Day4 面板 + Day5 渲染）
     ├── 🌤️ 天气卡片（读 report.weather）           ← Day5 新增
     ├── 统计 / 简报                                  ← Day4 不动
     ├── 🚆 订票计划 + candidate_trains 真车次         ← Day4 + Day5 渲染
     └── 🔀 路线推荐（直达 + 中转，票多优先、标中转站） ← Day5 新增
```

> **依赖单向、可单测**：`weather` 把网络请求收在 try 里（失败返回 `None`）；`TrainQuerySource` 只是把 `train_query.query_trains` 的结果**归一成路线编排需要的车次结构**，并保证"异常必返回 `[]`"；`enumerate_routes` 是纯枚举，喂任意"假 source"即可单测。因此 `tests/test_day5.py` 不连网、不需 `RAIL_COOKIE` 也能全绿——与 Day4 `analyze_range`/`_fallback`/`_check_calendar_conflict` 同一套"纯函数可测"思路。

---

## 三、Day5 核心链路

### 3.1 天气初步规划（行程报告第一步）

```
weather.collect_weather(city_dates) →
  city_dates = [(home_city, 区间内第1天), (home_city, 区间内第2天), ...]   # 只出发地，逐天
  对每个 (城市, 日期)：
    fetch_weather(city, date)        ← 爬 Open-Meteo（best-effort）
      命中 → {city, date, high, low, precip_prob, condition}
      未知城市 / 超时 → None（不抛错）
       ↓
  planning_hints(w) 把每条天气翻成建议：
    precip_prob ≥ 50 → "降水概率高，记得带伞"
    low ≤ 5         → "气温较低，注意保暖"
    high ≥ 32       → "高温，注意防暑补水"
       ↓
  report["weather"] = { by_city:{...}, hints:[...], source:"open-meteo", method:"live"|"unavailable" }
```

约束语义（举例）：
```
出行事件：06-03 上海发布会，home=北京
天气查询：上海 06-03 → {high:28, low:21, precip_prob:70, condition:"中雨"}
初步规划建议：「上海 2026-06-03 降水概率 70%，记得带伞」
            （这条建议挂在上海这趟行程卡片顶部，先于车次/路线显示）
```

> **为什么天气放后端、且与 Day4 同款兜底？** 一是出行城市要先经 `detect_trips` 探测才知道查哪几个城市，这一步本就在后端；二是"接口超时 / 城市不在表里"不该让整份报告失败——和 `briefing` 没 key 走模板、`train_query` 无 Cookie 走 fallback 是同一种"局部失败、整体可用"。

### 3.2 真实车次源（复用 Day4 的 `train_query`，无 MCP）

```
TrainQuerySource.query(from_code, to_code, date) →   # Day5 薄包装，零新抓取
  调 train_query.query_trains(from_code/to_code/单日 date)   ← Day4 增强：直连 12306
     有 RAIL_COOKIE 且成功 → 真实车次（pipe 解析的席别余量）
     无 Cookie / 失败      → train_query 自身降级（fallback：模拟/空），跳转兜底仍在
  把 query_trains 的"按天结构"取当天那一天，归一成路线编排要的 TrainOption 列表
  任何异常 → 返回 []（绝不抛错，退回 Day4 纯跳转）
```

车次条目结构（`TrainOption`，字段对齐 Day4 `train_query` 的解析输出）：
```
{ "train_no": "G2",
  "depart": "06:27", "arrive": "12:38", "duration": "06:11",
  "from_station": "北京南", "to_station": "上海虹桥",
  "seats": { "商务座":"有", "一等座":"12", "二等座":"有" } }   # 来自 12306 pipe 解析
```

> **为什么不再用 MCP？** Day4 增强已经选定"后端直连 12306 余票查询接口（`RAIL_COOKIE` + pipe 解析 + fallback）"这条路并把它实现成 `train_query`。Day5 没有理由再叠一层 MCP——那会多一个不确定的外部依赖、还要维护两套数据源。Day5 的车次源就是 `train_query` 的**薄包装**：把它的"按天 + 冲突过滤"结果，转成路线编排需要的形状。
>
> **边界声明（与 Day4 附录 A 一致）**：`train_query` 只查**车次时刻 / 余票**（12306 公开可查）；**绝不**做实名认证、验证码、支付、下单。任何 `candidate_trains`/`routes` 都**只展示、只供参考**，旁边永远配 Day4 的「去 12306 预订」跳转 + `manual_hint`；车次只来自 `train_query` 这一确定性数据源，**不让 LLM 产出车次**（避免幻觉）。

### 3.3 多路线推荐 + 中转标注（建立在 §3.2 真实车次之上）

```
对每个目的城市，确认起止站后（起点=home_city 站、终点=目的城市站）：

① 确认起止站（复用 Day4 _station_of）
     起点 = _station_of(home_city)，终点 = _station_of(目的城市)
     （未知城市 → 占位 + 提示在 12306 选站，不影响枚举）

② 枚举候选路线（enumerate_routes）
     直达：A → B（一条）
     中转：A → 枢纽 → B（每个 TRANSIT_HUBS 里、且 ≠A ≠B 的枢纽各一条）
           枢纽表 = {北京/郑州/武汉/西安/南京/长沙/南昌/徐州/石家庄}（铁路大交叉口）

③ 每条路线查余票（用 §3.2 的 source = TrainQuerySource，真实 12306 数据）
     直达：trains = source.query(A_code, B_code, date)
     中转：leg1 = source.query(A_code, hub_code, date)
            leg2 = source.query(hub_code, B_code, date)   # 同日，best-effort
     余票分 seat_score = 路线上各段"有票席别数"的最小值（短板决定整条路线票紧不紧）

④ 排序 + 标注
     按 seat_score 降序（票多的路线靠前）；分相同优先直达（少一次换乘）
     每条路线带 transfers:[中转站名] —— 直达为 []，中转为 [枢纽站]
     输出 routes:[{type, legs, transfers, seat_score}]，挂进该城 trip；截断前 4 条
```

约束 / 降级语义：
```
RAIL_COOKIE 配好、12306 在线：routes 按真实余票排序，seat_score 是真实票数短板；transfers 标中转站。
train_query 降级（无 Cookie / 接口失败）：source.query 返回空 → seat_score=0 → 仍列出"直达 + 各枢纽中转"
           的路线选项，transfers 照常标注，但不声称票多票少（前端显示"票况请在 12306 核对"）。
无论哪种：每条路线仍各带 Day4 的 deeplink + manual_hint，跳转兜底始终在。
```

> **为什么中转用"枢纽表"而不是自建换乘图？** 真正的"哪个中转站换乘最优 + 接续时间够不够"正是 12306「中转换乘」本身在做的事；从零自建全国换乘图既不准也脆弱。这里用一张**铁路大枢纽表**生成 `A→枢纽→B` 候选，把"每段到底有没有车 / 有没有票"交给 §3.2 的 `train_query` 去确认——确定性枚举 + 真实数据校验，和 Day4「城市词典探测 + 不幻觉购票参数」同一套思路。
>
> **`routes` 与 `candidate_trains` 的关系**：`candidate_trains` 是"去程这一程的直达车次"，给"我就想直达"的用户；`routes` 是"为了票多，给你直达 + 几条中转选项并标中转站"。两者都来自同一个 `source`（即 `train_query`），前端各渲染一块。`train_query` 降级时两者都退化（车次空 / 路线只剩选项与中转标注），但 Day4 跳转兜底都在。

### 3.4 四步在编排器里如何串起来

```
build_agenda_report：
  events       = get_events_by_range(start, end)                   # Day4
  trips_cities = detect_trips(events, home_city).keys()            # Day4
  weather      = collect_weather([(home_city, d) for d in 选择区间每天])  # Day5：只查出发地，逐天
  data_analysis  = analyze_range(events, ...)                      # Day4 不动
  daily_briefing = generate_briefing(group_by_day(events))         # Day4 不动
  booking_plan   = build_booking_plan(events, home_city,
                                      source=TrainQuerySource(events))  # Day5：真实车次源 + 多路线/中转
  report = { scope, home_city, generated_at,
             weather, data_analysis, daily_briefing, booking_plan }
```

> 多路线/中转的输出**收在 `booking_plan` 内部**（每个 trip 多一个 `routes` 字段），不新增顶层段，编排器签名不变。`TrainQuerySource` 把 `events` 一并带入，是为了让车次源在底层调 `train_query` 时也能享受 Day4 的**日历冲突过滤**（查到的车次顺带标 `has_conflict`），见 §4.2 注释。

---

## 四、后端代码（新增 / 增量）

> **导入约定**：后端以 `calendar_backend/` 为根（`uvicorn main:app` 在此启动）。`agenda/` 子包内互引用 `from agenda.xxx import ...`；引用根级模块直接 `from crud import ...`。

### 4.1 `agenda/weather.py`（新增，天气爬取 + 建议）

```python
"""
天气初步规划（Day5）。

边界 / 设计：
- 数据源选 Open-Meteo：免 API key、无反爬、直接返回 JSON、含中国城市经纬度，
  与 travel.py / train_query.py 的"容错 + best-effort + 兜底"哲学一致
  （不爬中国天气网 / 和风，避免 key 管理与 HTML 解析）。
- 任何网络异常 / 城市不在表 → 返回 None，绝不抛错（局部失败、整体可用）。
- planning_hints / collect_weather 的建议生成是纯函数，可脱离网络单测。
"""

import json
import urllib.request
from typing import Optional, Dict, Any, List

# 城市 → 经纬度。可与 travel.STATION_MAP 的城市集合对齐；这里按需内置常用城市。
CITY_GEO: Dict[str, tuple] = {
    "北京": (39.90, 116.40), "上海": (31.23, 121.47), "广州": (23.13, 113.26),
    "深圳": (22.54, 114.06), "杭州": (30.27, 120.16), "南京": (32.06, 118.80),
    "苏州": (31.30, 120.62), "成都": (30.57, 104.07), "重庆": (29.56, 106.55),
    "武汉": (30.59, 114.31), "长沙": (28.23, 112.94), "西安": (34.34, 108.94),
    "天津": (39.13, 117.20), "郑州": (34.75, 113.62), "济南": (36.65, 117.12),
    "青岛": (36.07, 120.38), "合肥": (31.82, 117.23), "厦门": (24.48, 118.09),
    "福州": (26.07, 119.30), "南昌": (28.68, 115.86),
}

# WMO weather code → 中文（节选；查不到的码归为"未知"）
_WMO = {0: "晴", 1: "晴间多云", 2: "多云", 3: "阴", 45: "雾", 48: "雾凇",
        51: "小毛雨", 61: "小雨", 63: "中雨", 65: "大雨", 71: "小雪",
        73: "中雪", 75: "大雪", 80: "阵雨", 95: "雷阵雨"}


def fetch_weather(city: str, date: str, *, timeout: int = 8) -> Optional[Dict[str, Any]]:
    """取某城某天天气。失败 / 未知城市 → None（不抛错）。date: 'YYYY-MM-DD'。"""
    if city not in CITY_GEO:
        return None
    lat, lon = CITY_GEO[city]
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lon}"
        "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
        f"&timezone=Asia%2FShanghai&start_date={date}&end_date={date}"
    )
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            d = json.load(r).get("daily", {})
        if not d.get("time"):
            return None
        code = (d.get("weather_code") or [None])[0]
        return {
            "city": city,
            "date": date,
            "high": (d.get("temperature_2m_max") or [None])[0],
            "low": (d.get("temperature_2m_min") or [None])[0],
            "precip_prob": (d.get("precipitation_probability_max") or [None])[0],
            "condition": _WMO.get(code, "未知"),
        }
    except Exception:
        return None   # 兜底：天气拿不到不影响其余段


def planning_hints(w: Optional[Dict[str, Any]]) -> List[str]:
    """
    把单条【出发地】天气翻成出发视角的可执行建议（纯函数，可单测）。
    语义是"从这儿出发那天的通勤/赶车条件"，不是目的地体验。
    """
    if not w:
        return []
    tips: List[str] = []
    pp, low, high = w.get("precip_prob"), w.get("low"), w.get("high")
    if isinstance(pp, (int, float)) and pp >= 50:
        tips.append(f'出发地 {w["city"]} {w["date"]} 降水概率 {int(pp)}%，带伞并预留赶车时间（雨天易堵、易误车）')
    if isinstance(low, (int, float)) and low <= 5:
        tips.append(f'出发地 {w["city"]} {w["date"]} 气温较低（最低 {round(low)}℃），注意保暖、早点出门')
    if isinstance(high, (int, float)) and high >= 32:
        tips.append(f'出发地 {w["city"]} {w["date"]} 高温（最高 {round(high)}℃），注意防暑补水')
    return tips


def collect_weather(city_dates: List[tuple]) -> Dict[str, Any]:
    """
    city_dates: [(city, 'YYYY-MM-DD'), ...]，Day5 只传出发地 home_city × 选择区间每天。
    返回 { by_city: {city: weather|None}, hints: [...], source, method }
    """
    by_city: Dict[str, Optional[Dict[str, Any]]] = {}
    hints: List[str] = []
    any_live = False
    for city, date in city_dates:
        w = fetch_weather(city, date)
        by_city[city] = w
        if w:
            any_live = True
            hints.extend(planning_hints(w))
    return {
        "by_city": by_city,
        "hints": hints,
        "source": "open-meteo",
        "method": "live" if any_live else "unavailable",
    }


# ── 以下两个纯函数供 §十一 智能筛选使用（天气分 + 极端判定），同样作用于【出发地】天气 ──

# 天气状况分档（晴 > 多云 > 阴 > 雨 > 雪）。键对齐 _WMO 的中文输出。
_CONDITION_SCORE = {
    "晴": 100, "晴间多云": 90, "多云": 80, "阴": 65, "雾": 55, "雾凇": 50,
    "小毛雨": 45, "小雨": 40, "阵雨": 38, "中雨": 30, "大雨": 20, "雷阵雨": 18,
    "小雪": 35, "中雪": 25, "大雪": 12, "未知": 60,
}
_EXTREME_CONDITIONS = {"大雨", "雷阵雨", "大雪"}
_EXTREME_PRECIP = 80   # 降水概率 ≥ 此值也视为极端


def weather_score(w: Optional[Dict[str, Any]]) -> int:
    """出发地单日天气 → 0–100（越高越宜出发）。拿不到→中性 60。降水概率做小幅微调。"""
    if not w:
        return 60
    base = _CONDITION_SCORE.get(w.get("condition", "未知"), 60)
    pp = w.get("precip_prob")
    if isinstance(pp, (int, float)):
        base -= min(20, pp * 0.2)
    return max(0, round(base))


def is_extreme(w: Optional[Dict[str, Any]]) -> bool:
    """出发地是否极端天气（暴雨/暴雪/降水≥80%）。拿不到→False。"""
    if not w:
        return False
    if w.get("condition") in _EXTREME_CONDITIONS:
        return True
    pp = w.get("precip_prob")
    return isinstance(pp, (int, float)) and pp >= _EXTREME_PRECIP
```

---

### 4.2 `agenda/travel.py` 增量（车次源复用 `train_query` + 多路线中转）

```python
# agenda/travel.py —— Day4 既有内容（STATION_MAP / detect_trips / leftticket_url /
# _station_of / build_booking_plan 主体）保持不变。
# Day5 做三件事：
#   (1) 定义 TrainSource 抽象 + TrainQuerySource（包装 Day4 的 train_query 作为真实车次源）+ NullTrainSource；
#   (2) build_booking_plan 接受 source 参数，把车次填进 candidate_trains（默认 NullTrainSource → 行为同 Day4）；
#   (3) 新增 enumerate_routes：直达 + 经枢纽中转枚举，用 source（真实余票）排序、标中转站。
#
# 注意：本文【不引入 MCP】。Day4 已用 train_query 直连 12306，这里直接复用它。

from typing import List, Dict, Any, Optional, Protocol

# Day4 增强模块：直连 12306 + pipe 解析 + 冲突过滤 + 按天 top-3 + fallback
from agenda.train_query import query_trains


# ── 车次源抽象（Day5）。query 失败必须返回 []（绝不抛错），以便上层退回纯跳转 ──
class TrainSource(Protocol):
    def query(self, from_code: str, to_code: str, date: str) -> List[Dict[str, Any]]:
        ...


class NullTrainSource:
    """默认实现：不取任何车次（行为 == Day4 纯跳转）。"""
    def query(self, from_code: str, to_code: str, date: str) -> List[Dict[str, Any]]:
        return []


class TrainQuerySource:
    """
    真实车次源（Day5）：薄包装 Day4 的 train_query.query_trains —— 直连 12306，零新抓取逻辑。
    - 单日查询（date 当作 start=end），从 query_trains 的"按天结构"取当天那天的车次。
    - 复用 Day4 的【日历冲突过滤】：传入 events 后，query_trains 会给车次标 has_conflict / available。
    - 任何异常（无 RAIL_COOKIE 走 fallback / 接口失败 / 结构异常）都返回 []，自动退回 Day4 跳转+手检。
    """
    def __init__(self, events: Optional[List[Dict[str, Any]]] = None):
        self._events = events or []

    def query(self, from_code: str, to_code: str, date: str) -> List[Dict[str, Any]]:
        if not (from_code and to_code and date):
            return []
        try:
            # query_trains 按 [start,end] 逐天返回；这里只查当天。
            # 站名可留空（train_query 内部以 code 为准）；events 让其顺带做冲突过滤。
            res = query_trains(
                from_station="", to_station="",
                from_code=from_code, to_code=to_code,
                start_date=date, end_date=date,
                events=self._events,
            )
            days = (res or {}).get("days", [])
            if not days:
                return []
            # 取当天那一天（单日查询通常只有一项）
            day = next((d for d in days if d.get("date") == date), days[0])
            return _normalize_trains(day.get("trains", []))
        except Exception:
            return []   # 兜底：拿不到车次 → 退回纯跳转


def _normalize_trains(raw: Any) -> List[Dict[str, Any]]:
    """
    把 train_query 的 CandidateTrain 结构归一成路线编排要的 TrainOption。
    字段对齐 Day4 train_query 的解析输出（depart_time/arrive_time/seats…），缺失给空，不抛错。
    """
    out: List[Dict[str, Any]] = []
    for t in (raw or []):
        out.append({
            "train_no": t.get("train_no") or t.get("station_train_code") or "",
            "depart": t.get("depart") or t.get("depart_time") or t.get("start_time") or "",
            "arrive": t.get("arrive") or t.get("arrive_time") or "",
            "duration": t.get("duration") or t.get("lishi") or "",
            "from_station": t.get("from_station") or "",
            "to_station": t.get("to_station") or "",
            "seats": t.get("seats") or {},        # {"二等座":"有"/"12"/"无", ...}
            "has_conflict": bool(t.get("has_conflict", False)),  # Day4 冲突过滤结果
        })
    return out


# ── 多路线推荐 + 中转标注（Day5）────────────────────────────────────────
# 铁路大枢纽（换乘候选）。不穷举全国，只取大交叉口——具体某段有没有车/有没有票，
# 交给 source.query（即 train_query 真实查询）确认。
TRANSIT_HUBS: List[str] = ["北京", "郑州", "武汉", "西安", "南京", "长沙", "南昌", "徐州", "石家庄"]


def _seat_score(trains: List[Dict[str, Any]]) -> int:
    """一段车次里"有票席别数"的最大值，作为该段票况打分（拿不到车次→0）。"""
    best = 0
    for t in (trains or []):
        n = sum(1 for left in (t.get("seats") or {}).values()
                if left not in ("", "无", "*", "--", "候补"))
        best = max(best, n)
    return best


def enumerate_routes(home_city: str, dest_city: str, date: str,
                     source: TrainSource) -> List[Dict[str, Any]]:
    """
    生成候选路线并按真实余票排序。
    返回 [{type:'direct'|'transfer', transfers:[...], legs:[{from,to,trains}], seat_score}]
    - direct:  A → B
    - transfer: A → 枢纽 → B（每个可用枢纽一条）
    train_query 降级时 source.query 返回 [] → seat_score 全 0，仍列出路线选项（带中转标注）。
    """
    a_name, a_code = _station_of(home_city)
    b_name, b_code = _station_of(dest_city)

    routes: List[Dict[str, Any]] = []

    # 直达
    direct = source.query(a_code, b_code, date)
    routes.append({
        "type": "direct",
        "transfers": [],
        "legs": [{"from_station": a_name, "to_station": b_name,
                  "from_code": a_code, "to_code": b_code, "trains": direct}],
        "seat_score": _seat_score(direct),
    })

    # 经枢纽中转
    for hub in TRANSIT_HUBS:
        if hub in (home_city, dest_city):
            continue
        h_name, h_code = _station_of(hub)
        leg1 = source.query(a_code, h_code, date)
        leg2 = source.query(h_code, b_code, date)
        score = min(_seat_score(leg1), _seat_score(leg2))   # 短板决定整条路线
        routes.append({
            "type": "transfer",
            "transfers": [h_name],                          # 标注中转站
            "legs": [
                {"from_station": a_name, "to_station": h_name,
                 "from_code": a_code, "to_code": h_code, "trains": leg1},
                {"from_station": h_name, "to_station": b_name,
                 "from_code": h_code, "to_code": b_code, "trains": leg2},
            ],
            "seat_score": score,
        })

    # 余票分降序；分相同则直达优先（少换乘）；截断前 4 条避免刷屏。
    routes.sort(key=lambda r: (r["seat_score"], r["type"] == "direct"), reverse=True)
    return routes[:4]


# ── build_booking_plan：在 Day4 主体上，新增 source 参数 + 填 candidate_trains + 挂 routes ──
# 仅展示与 Day4 的差异处（取 first/last、算约束、deeplink、disclaimer 全部不变）：
#
# def build_booking_plan(events, home_city, *, transit_buffer=TRANSIT_BUFFER_MIN,
#                        source: TrainSource = NullTrainSource()):
#     ...（Day4 不变：detect_trips、对每个城市取 first/last、算 arrive_by/depart_after）...
#     outbound["candidate_trains"] = source.query(
#         home_station[1], dest_station[1], out_date)        # 去程直达车次（失败→[]）
#     ret["candidate_trains"] = source.query(
#         dest_station[1], home_station[1], ret_date)         # 返程直达车次（失败→[]）
#     trip["routes"] = enumerate_routes(home_city, city, out_date, source)  # 多路线+中转
#     ...（trip 其余字段、disclaimer 不变）...
```

> **为什么默认 `NullTrainSource`？** 让 Day5 对 Day4 **向后兼容**：不传 `source` 时，`build_booking_plan` 行为与 Day4 一模一样（`candidate_trains=[]`、`routes` 全 0 分但仍列选项）。只有编排器注入 `TrainQuerySource(events)` 时才真正去 `train_query` 取车次。单测里用 `NullTrainSource` 或一个返回固定列表的假 source，无需连网、无需 `RAIL_COOKIE`。
>
> **为什么车次源把 `events` 带进去？** 这是复用 Day4 增强的**日历冲突过滤**：`train_query.query_trains` 接收 `events` 后会给每趟车标 `has_conflict`/`available`，Day5 原样透传到 `TrainOption.has_conflict`，前端可把"与你当天日程冲突"的车次标灰——不必在 Day5 重写一遍冲突逻辑。

---

### 4.3 `agenda/orchestrator.py` 增量（编排里插天气 + 注入真实车次源）

```python
# agenda/orchestrator.py —— 在 Day4 编排器上增量。Day4 的取数/分组/三段调用保持不变，
# 仅：(a) 收集天气；(b) 构造基于 train_query 的车次源注入 build_booking_plan。
# 【不引入 MCP，无 config 开关】。

from datetime import datetime
from typing import Optional, List, Dict, Any

from agenda.weather import collect_weather                       # Day5
from agenda.travel import build_booking_plan, TrainQuerySource  # Day5（detect_trips 仍由 booking 内部使用）
# ……Day4 既有 import（crud / analytics / briefing / _group_by_day / _default_range 等）不动……


def _depart_city_dates(home_city: str, start_date: str, end_date: str) -> List[tuple]:
    """
    给天气查询准备 [(home_city, date)]：只查【出发地】，覆盖选择区间内每一天。
    目的地不查（用户只关心从出发地走那天的天气）。
    """
    from datetime import datetime, timedelta
    s = datetime.strptime(start_date, "%Y-%m-%d").date()
    e = datetime.strptime(end_date, "%Y-%m-%d").date()
    pairs: List[tuple] = []
    cur = s
    while cur <= e:
        pairs.append((home_city, cur.strftime("%Y-%m-%d")))
        cur += timedelta(days=1)
    return pairs


def build_agenda_report(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    home_city: Optional[str] = None,
    sections: Optional[List[str]] = None,
) -> Dict[str, Any]:
    # ……Day4 既有：缺省范围/城市、events = get_events_by_range(...)、want = ... 不变……

    report: Dict[str, Any] = {
        "scope": {"start_date": start_date, "end_date": end_date},
        "home_city": home_city,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    # [Day5] 天气初步规划（best-effort；失败该城为 null，不影响其余段）
    if "weather" in want or "weather" not in (sections or []) and not sections:
        report["weather"] = collect_weather(_depart_city_dates(home_city, start_date, end_date))

    # Day4 三段（保持不变）
    if "analysis" in want:
        report["data_analysis"] = analyze_range(events, start_date, end_date)
    if "briefing" in want:
        report["daily_briefing"] = generate_briefing(_group_by_day(events, start_date, end_date))
    if "booking" in want:
        # [Day5] 注入真实车次源（基于 train_query，带 events 做冲突过滤）→ 填 candidate_trains + routes
        report["booking_plan"] = build_booking_plan(
            events, home_city, source=TrainQuerySource(events)
        )
    return report
```

> 编排器签名不变；`sections` 仍可选传子集（新增 `"weather"` 一类）。天气段失败时 `collect_weather` 返回 `method:"unavailable"` + 各城 `null`，前端不渲染天气块、其余照常——和 Day4 三段任一降级同款。

---

### 4.4 `schemas.py` 增量（天气段 + 车次结构化 + 路线段）

```python
# schemas.py —— Day5 新增/细化（追加到既有 schemas，不动 Day4 已有模型主体）

from typing import Optional, List, Dict
from pydantic import BaseModel, Field


# ── 天气段 ──────────────────────────────────────────────────────────
class CityWeather(BaseModel):
    city:        str
    date:        str
    high:        Optional[float] = None
    low:         Optional[float] = None
    precip_prob: Optional[float] = None
    condition:   str = "未知"

class WeatherSection(BaseModel):
    by_city: Dict[str, Optional[CityWeather]]
    hints:   List[str] = []
    source:  str = "open-meteo"
    method:  str = "live"          # "live" | "unavailable"


# ── 车次（细化 Day4 的 candidate_trains）─────────────────────────────
class TrainOption(BaseModel):
    train_no:     str
    depart:       str
    arrive:       str
    duration:     str = ""
    from_station: str = ""
    to_station:   str = ""
    seats:        Dict[str, str] = {}    # {席别: 余量("有"/"无"/数字)}
    has_conflict: bool = False           # 与当天日历事件冲突（Day4 冲突过滤透传）


# ── 路线段（Day5 新增）──────────────────────────────────────────────
class RouteLeg(BaseModel):
    from_station: str
    to_station:   str
    from_code:    str = ""
    to_code:      str = ""
    trains:       List[TrainOption] = []

class RouteOption(BaseModel):
    type:       str                      # "direct" | "transfer"
    transfers:  List[str] = []           # 中转站名；直达为 []
    legs:       List[RouteLeg] = []
    seat_score: int = 0                  # 真实余票短板（train_query 降级时为 0）


# ── 在 Day4 既有模型上挂新字段 ────────────────────────────────────────
# class BookingLeg(BaseModel):
#     ...（Day4 既有字段不变）...
#     candidate_trains: List[TrainOption] = []     # 由空 dict 列表细化为 TrainOption
#
# class BookingTrip(BaseModel):
#     ...（Day4 既有字段不变）...
#     routes: List[RouteOption] = []               # Day5 新增：直达 + 中转候选
#
# class AgendaReport(BaseModel):
#     ...（Day4 既有字段不变）...
#     weather: Optional[WeatherSection] = None     # Day5 新增
```

---

### 4.5 `routes/agenda.py`（无需改动）

> Day4 的 `POST /api/agenda/analyze` 端点签名不变——它只是把请求透传给 `build_agenda_report`，新增的 `weather`/`routes` 都在返回 `data` 里多几个字段。Day4 增强的 `POST /api/agenda/query-trains`（直查车次）也保持原样。**Day5 不新增端点**。

---

## 五、前端代码（增量，沿用 Day4 AgendaPanel）

> 前端以 `frontend/src/` 为根，别名 `@ → src`。Day5 只在 `components/AgendaPanel.vue` 多渲染两块（天气卡片 + 路线推荐）；`stores/calendar.js`/`api/index.js` **无新增网络动作**（天气和路线都在 `analyzeAgenda` 返回里）。

### 5.1 `AgendaPanel.vue` 增量（天气卡片 + 路线推荐）

```vue
<!-- src/components/AgendaPanel.vue —— Day4 三段渲染保持不变，Day5 增两块。
     仅展示新增片段；其余（数据分析/简报/订票卡片）沿用 Day4。 -->
<template>
  <!-- …… el-drawer / 头部范围切换（Day4 不变）…… -->
  <div v-loading="store.agendaLoading" class="agenda-body">
    <template v-if="report">

      <!-- [Day5] 🌤️ 天气与初步规划：置顶，先于三段 -->
      <section v-if="weather && weather.method === 'live'" class="agenda-section">
        <h3>🌤️ 天气与初步规划</h3>
        <div class="weather-row">
          <div v-for="(w, city) in weather.by_city" :key="city" class="w-card" v-if="w">
            <div class="w-city">{{ city }} · {{ mmdd(w.date) }}</div>
            <div class="w-temp">{{ Math.round(w.low) }}–{{ Math.round(w.high) }}℃</div>
            <div class="w-cond">{{ w.condition }} · 降水 {{ Math.round(w.precip_prob || 0) }}%</div>
          </div>
        </div>
        <p v-for="(h, i) in weather.hints" :key="i" class="w-hint">💡 {{ h }}</p>
      </section>

      <!-- …… ① 数据分析 / ② 每日简报（Day4 完全不变）…… -->

      <!-- ③ 12306 订票计划（Day4 卡片不变，新增 candidate_trains + routes 渲染）-->
      <section class="agenda-section">
        <h3>🚆 12306 订票计划</h3>
        <el-empty v-if="!plan.trips.length" description="本时段无需出行" :image-size="60" />
        <template v-else>
          <div v-for="(t, i) in plan.trips" :key="i" class="trip-card">
            <div class="trip-title">前往 {{ t.destination }}</div>

            <!-- …… Day4 去程/返程约束 + deeplink/复制（不变）…… -->

            <!-- [Day5] 去程直达真车次（来自 train_query）-->
            <div v-if="t.outbound.candidate_trains && t.outbound.candidate_trains.length" class="trains">
              <div class="trains-label">去程直达车次（实时余票）</div>
              <div v-for="tr in t.outbound.candidate_trains" :key="tr.train_no"
                   class="train-row" :class="{ conflict: tr.has_conflict }">
                <b>{{ tr.train_no }}</b> {{ tr.depart }}→{{ tr.arrive }} · {{ tr.duration }}
                <span v-for="(v, k) in tr.seats" :key="k" class="seat"
                      :class="{ sold: v === '无' || v === '候补' }">{{ k }}:{{ v }}</span>
                <el-tag v-if="tr.has_conflict" size="small" type="warning">与日程冲突</el-tag>
              </div>
            </div>

            <!-- [Day5] 🔀 推荐路线（票多优先，标中转站）-->
            <div v-if="t.routes && t.routes.length" class="routes">
              <div class="routes-label">推荐路线（票多优先）</div>
              <div v-for="(r, j) in t.routes" :key="j" class="route-card"
                   :class="r.type">
                <div class="route-head">
                  <el-tag size="small" :type="r.type === 'direct' ? 'success' : 'info'">
                    {{ r.type === 'direct' ? '直达' : '🔄 中转：' + r.transfers.join('、') }}
                  </el-tag>
                  <span class="route-score">
                    {{ r.seat_score > 0 ? `余票较多 (${r.seat_score})` : '票况请在 12306 核对' }}
                  </span>
                </div>
                <div v-for="(leg, k) in r.legs" :key="k" class="route-leg">
                  {{ leg.from_station }} → {{ leg.to_station }}
                  <span v-if="leg.trains && leg.trains.length">（{{ leg.trains.length }} 趟可选）</span>
                </div>
              </div>
            </div>

            <div class="trip-note">{{ t.notes }}</div>
          </div>
          <el-alert type="info" :closable="false" :title="plan.disclaimer" style="margin-top: 10px" />
        </template>
      </section>
    </template>
  </div>
</template>

<script setup>
// …… Day4 既有 imports / store / report / a / brief / plan / mmdd / hhmm / run / go / copyLeg 全部保留 ……
import { computed } from 'vue'
const weather = computed(() => report.value?.weather || null)   // [Day5]
</script>

<style scoped>
/* …… Day4 既有样式保留 …… */
/* [Day5] */
.weather-row { display: flex; gap: 10px; flex-wrap: wrap; }
.w-card { background: var(--el-fill-color-light); border-radius: 8px; padding: 8px 12px; min-width: 120px; }
.w-city { font-size: 12px; color: #909399; }
.w-temp { font-size: 18px; font-weight: 700; color: var(--el-color-primary); }
.w-cond { font-size: 12px; color: #606266; }
.w-hint { font-size: 13px; color: #e6a23c; margin: 6px 0 0; }

.trains { margin-top: 8px; }
.trains-label, .routes-label { font-size: 12px; color: #909399; margin: 6px 0 4px; }
.train-row { font-size: 13px; padding: 4px 0; }
.train-row.conflict { opacity: .6; }
.seat { margin-left: 8px; color: #67c23a; }
.seat.sold { color: #f56c6c; }

.route-card { border: 1px solid var(--el-border-color-light); border-radius: 8px; padding: 8px 10px; margin: 6px 0; }
.route-card.transfer { border-style: dashed; }
.route-head { display: flex; align-items: center; gap: 8px; justify-content: space-between; }
.route-score { font-size: 12px; color: #909399; }
.route-leg { font-size: 13px; color: #303133; margin-top: 4px; }
</style>
```

> 天气段只在 `method === 'live'` 时渲染（超时/未知城市自动隐藏）；车次行复用 Day4 `train_query` 标好的 `has_conflict` 显示"与日程冲突"并置灰；路线卡片中转用虚线边框 + `🔄 中转：郑州东` 醒目标注，`seat_score>0`（真实余票）才说"余票较多"，否则提示去 12306 核对。订票卡片的 Day4 跳转/复制/免责声明全部保留。

---

## 六、逻辑测试 `tests/test_day5.py`（纯函数，不连网 / 不需 RAIL_COOKIE）

```python
# tests/test_day5.py —— calendar_backend/tests/ 下；不连网、不需 RAIL_COOKIE、不依赖 LLM。
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_p = _f = 0
def check(name, cond):
    global _p, _f
    if cond: _p += 1; print(f"  ✓ {name}")
    else:    _f += 1; print(f"  ✗ {name}")

from agenda.weather import planning_hints, collect_weather
from agenda.travel import (
    enumerate_routes, _seat_score, _normalize_trains,
    build_booking_plan, NullTrainSource, TRANSIT_HUBS,
)

print("[weather] 建议纯函数")
check("降水≥50→带伞", any("带伞" in h for h in planning_hints(
    {"city": "上海", "date": "2026-06-03", "precip_prob": 70, "low": 20, "high": 28})))
check("低温≤5→保暖", any("保暖" in h for h in planning_hints(
    {"city": "哈尔滨", "date": "2026-01-03", "precip_prob": 0, "low": -10, "high": 2})))
check("高温≥32→防暑", any("防暑" in h for h in planning_hints(
    {"city": "重庆", "date": "2026-07-03", "precip_prob": 10, "low": 28, "high": 38})))
check("无天气→空建议", planning_hints(None) == [])
check("温和天气→无建议", planning_hints(
    {"city": "昆明", "date": "2026-05-03", "precip_prob": 10, "low": 15, "high": 24}) == [])

print("\n[weather] 汇总兜底")
cw = collect_weather([("火星", "2026-06-03")])   # 不在 CITY_GEO → None，不连网
check("未知城市→by_city 为 None", cw["by_city"]["火星"] is None)
check("无命中→method=unavailable", cw["method"] == "unavailable")

print("\n[travel] 车次归一化")
norm = _normalize_trains([{"train_no": "G2", "depart_time": "06:27",
                           "arrive_time": "12:38", "seats": {"二等座": "有"}, "has_conflict": True}])
check("字段归一", norm[0]["train_no"] == "G2" and norm[0]["depart"] == "06:27")
check("冲突标记透传", norm[0]["has_conflict"] is True)
check("归一空输入", _normalize_trains(None) == [])

print("\n[travel] seat_score 票况打分")
check("有票席别计数", _seat_score([{"seats": {"二等座": "有", "一等座": "无", "商务座": "5"}}]) == 2)
check("候补不计入", _seat_score([{"seats": {"二等座": "候补", "一等座": "--"}}]) == 0)
check("空车次→0", _seat_score([]) == 0)

print("\n[travel] 多路线 + 中转标注")
class HubSource:
    # 直达 1 个有票席别；经枢纽两段各 2 个 → 中转短板=2 > 直达=1（中转应排前）
    def query(self, f, t, d):
        return [{"train_no": "X", "seats": {"二等座": "有", "一等座": "12"}}]
routes = enumerate_routes("上海", "西安", "2026-06-03", HubSource())
check("含直达路线", any(r["type"] == "direct" for r in routes))
check("含中转路线", any(r["type"] == "transfer" for r in routes))
check("中转路线带中转站", all(r["transfers"] for r in routes if r["type"] == "transfer"))
check("直达不带中转站", all(r["transfers"] == [] for r in routes if r["type"] == "direct"))
check("枢纽不含起终点", all("上海" not in r["transfers"] and "西安" not in r["transfers"] for r in routes))
check("按 seat_score 降序", routes == sorted(
    routes, key=lambda r: (r["seat_score"], r["type"] == "direct"), reverse=True))

print("\n[travel] train_query 降级（Null 源）")
null_routes = enumerate_routes("上海", "西安", "2026-06-03", NullTrainSource())
check("离线仍有路线选项", len(null_routes) >= 1)
check("离线 seat_score 全 0", all(r["seat_score"] == 0 for r in null_routes))
check("离线仍标中转站", all(r["transfers"] for r in null_routes if r["type"] == "transfer"))

print("\n[travel] 车次注入计划")
EV = [{"title": "去上海参加发布会", "event_date": "2026-06-03", "event_time": "14:00",
       "category": "出差", "description": "上海"}]
class FakeSource:
    def query(self, f, t, d):
        return [{"train_no": "G2", "depart": "06:27", "arrive": "12:38",
                 "duration": "06:11", "seats": {"二等座": "有"}}]
plan = build_booking_plan(EV, "北京", source=FakeSource())
check("去程含车次", plan["trips"][0]["outbound"]["candidate_trains"][0]["train_no"] == "G2")
check("trip 带 routes", len(plan["trips"][0]["routes"]) >= 1)
check("默认源车次为空", build_booking_plan(EV, "北京")["trips"][0]["outbound"]["candidate_trains"] == [])
check("免责声明仍在", "不代订" in build_booking_plan(EV, "北京")["disclaimer"])

print("\n" + "=" * 40)
print(f"结果: {_p} 通过, {_f} 失败")
sys.exit(1 if _f else 0)
```

运行：
```bash
cd calendar_backend
python3 tests/test_day5.py
# 不依赖网络 / RAIL_COOKIE / LLM，纯函数即可全绿
```

> 测试用 `FakeSource`/`NullTrainSource`/`HubSource` 注入，**不触发 `train_query` 的真实抓取**——验证的是 Day5 的天气建议、路线枚举、排序、车次注入逻辑。`train_query` 自身的抓取/解析/冲突过滤由 Day4 增强的 `test_day4.py` 覆盖。

---

## 七、启动与验证

### 7.1 启动

```bash
# 后端（Day5 不新增第三方依赖；天气走标准库 urllib）
cd calendar_backend
pip install -r requirements.txt
export DASHSCOPE_API_KEY=sk-...        # 简报走 LLM（不配走模板，同 Day4）
export RAIL_COOKIE='...'               # Day4 增强：配了 → train_query 查真车次；不配 → fallback
uvicorn main:app --reload --port 8000

# 前端
cd frontend && npm install && npm run dev
```

> **无 MCP 相关环境变量**。车次能力来自 `RAIL_COOKIE`（Day4 增强）。Swagger 接口与 Day4 一致（`/analyze` 返回多几个字段、`/query-trains` 不变）。

### 7.2 接口验证

```bash
BASE=http://127.0.0.1:8000/api
curl -s -X POST "$BASE/agenda/analyze" -H "Content-Type: application/json" \
  -d '{"start_date":"2026-06-01","end_date":"2026-06-07","home_city":"北京"}' | jq .

# 期望 data 比 Day4 多两处：
#   weather.by_city.上海 = {high,low,precip_prob,condition}（或 null，若超时/未知）
#   weather.hints 含"上海 … 降水概率 …%，记得带伞"（若当天有雨）
#   booking_plan.trips[0].outbound.candidate_trains 含真车次（RAIL_COOKIE 配好时）
#     或 train_query fallback 的占位（未配时），且永远有 deeplink/manual_hint
#   booking_plan.trips[0].routes 含直达 + 经枢纽中转候选；
#     transfer 路线带 transfers:[中转站]；RAIL_COOKIE 在线时按真实 seat_score 降序（票多靠前）
```

### 7.3 前端验证（端到端）

```
1. 进入行程模块 → Day4 三段报告
2. 报告顶部多出「🌤️ 天气与初步规划」：各城天气卡 + 带伞/保暖/防暑建议（超时/未知城市自动隐藏）
3. 订票卡片里：RAIL_COOKIE 配好 → 去程显示真车次（车次号/时刻/历时/各席别余票），
   与当天日程冲突的车次置灰 + 标「与日程冲突」（Day4 冲突过滤）
4. 「推荐路线（票多优先）」：列出直达 + 中转候选，中转路线虚线框 + 「🔄 中转：郑州东」醒目标注；
   真实余票在线时显示"余票较多 (N)"、票多排前面；train_query 降级时显示"票况请在 12306 核对"
5. 每条路线/每程仍有 Day4 的「去 12306 预订」「复制」、底部常驻免责声明
```

### 7.4 健壮性自测

| 场景 | 期望 |
|------|------|
| 未配 `RAIL_COOKIE` | `train_query` 走 fallback → `candidate_trains` 为占位/空、`routes` 的 `seat_score=0` 仍列选项+中转标注，跳转兜底在，不报错 |
| 12306 接口失败 / 返回异常 | `TrainQuerySource.query` 捕获异常返回 `[]`；车次/路线打分同上兜底 |
| 天气接口超时 / 出发地不在表 | `by_city[home_city]=null`，`method=unavailable`，天气段不渲染，其余照常 |
| 起点或终点不在车站表 | `_station_of` 占位提示（Day4），路线仍枚举、中转仍标注，deeplink 退首页 |
| 范围内无出行 | 天气照常查出发地区间；`booking_plan.trips=[]` 显示"本时段无需出行"（Day4） |
| 车次与日程冲突 | Day4 `_check_calendar_conflict` 标 `has_conflict`，Day5 透传到前端置灰，逻辑不重写 |

---

## 八、接口速查（Day5 增量）

| 方法 | 路径 | 变化 |
|------|------|------|
| POST | `/api/agenda/analyze` | `data` 在 Day4 基础上**新增 `weather` 段**；`booking_plan.trips[]` 新增 **`routes` 段**（直达 + 中转候选 + 中转站标注 + 真实余票排序）；`candidate_trains` 由 `train_query` 真实填充（降级时为占位/空，行为同 Day4） |

`weather` 段示例：
```json
{
  "by_city": {
    "北京": {"city":"北京","date":"2026-06-01","high":29,"low":18,"precip_prob":10,"condition":"晴"},
    "上海": {"city":"上海","date":"2026-06-03","high":28,"low":21,"precip_prob":70,"condition":"中雨"}
  },
  "hints": ["上海 2026-06-03 降水概率 70%，记得带伞"],
  "source": "open-meteo",
  "method": "live"
}
```

`candidate_trains` 片段示例（`RAIL_COOKIE` 在线时，来自 `train_query` 真实解析）：
```json
"candidate_trains": [
  {"train_no":"G2","depart":"06:27","arrive":"12:38","duration":"06:11",
   "from_station":"北京南","to_station":"上海虹桥",
   "seats":{"商务座":"有","一等座":"12","二等座":"有"},"has_conflict":false}
]
```

`routes` 片段示例（多路线 + 中转标注，真实余票排序）：
```json
"routes": [
  {"type":"direct","transfers":[],"seat_score":3,
   "legs":[{"from_station":"上海虹桥","to_station":"西安北","trains":[ ... ]}]},
  {"type":"transfer","transfers":["郑州东"],"seat_score":2,
   "legs":[
     {"from_station":"上海虹桥","to_station":"郑州东","trains":[ ... ]},
     {"from_station":"郑州东","to_station":"西安北","trains":[ ... ]}
   ]}
]
```

---

## 九、Day5 完成标志

- `curl /api/agenda/analyze` 返回里多出 `weather` 段（含 by_city + hints，超时/未知城市优雅降级为 null）。
- 行程卡片里 `candidate_trains` 由 **`train_query` 直连 12306** 真实填充（`RAIL_COOKIE` 在线时），与日程冲突的车次带 `has_conflict`；降级时为占位/空且仍有 deeplink + manual_hint（行为回退 Day4）。
- `booking_plan.trips[].routes` 给出**直达 + 经枢纽中转**候选，**标注中转站**，`RAIL_COOKIE` 在线时按**真实余票 seat_score**排序（票多靠前），降级时退化为路线选项 + 中转标注（seat_score=0）。
- `python3 tests/test_day5.py` → 全绿（不连网、不需 RAIL_COOKIE、不依赖 LLM）。
- Day1–4 既有能力全部回归：CRUD、语音四意图、提醒、防冲突、Day4 三段分析、Day4 增强的 `query-trains`，均不受影响。
- **购票边界守住**：全程只查询（`train_query` 仅打公开余票接口）、只展示、只跳转，**不代订**；实名/验证码/支付/选车次仍在 12306 官方由用户本人完成。
- **无 MCP 依赖**：旧设计的 `MCPTrainSource`/`config` MCP 开关已废弃，车次源统一为 `train_query`。

---

## 十、查询历史 + 选定车次的持久化

> 在不破坏"余票以 12306 实时为准"边界的前提下，持久化两类**稳定**信息——
> ① 你查过哪些车（**查询历史**，流水、一对多）；② 你为某个事件**选定的车次**（决策、一对一）。
> **余票一律不存**（秒级变化，存即脏数据）；要看票永远走 §四的 `train_query` 现查。
>
> **存储分工（三类信息、三种机制）**
>
> | 信息 | 性质 | 机制 | 落点 |
> |------|------|------|------|
> | 拿到的余票 | 实时快照（易变） | 不持久化（需要时现查 / 可选短 TTL 内存缓存） | —— |
> | 查询历史 | 动作流水（一对多） | 持久化 | 新表 `train_query_history` |
> | 选定车次 | 用户决策（一对一） | 持久化 | `events` 表加可空字段 |
>
> **单用户本地**：无需 user_id、无需多设备同步；查询历史按时间倒序即可。

## 10.1 数据库增量（`db.py`）

### A. 查询历史表（新建）

```sql
-- db.py 建表语句里新增。单用户本地，无需 user_id。
CREATE TABLE IF NOT EXISTS train_query_history (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    from_station TEXT NOT NULL,        -- 出发站名（如 "北京南"）
    to_station   TEXT NOT NULL,        -- 到达站名（如 "上海虹桥"）
    from_code    TEXT,                 -- 电报码（可空，便于一键重查）
    to_code      TEXT,
    query_date   TEXT NOT NULL,        -- 乘车查询日 "YYYY-MM-DD"
    result_count INTEGER DEFAULT 0,    -- 当次查到多少趟（仅计数，不存车次明细）
    method       TEXT DEFAULT 'live',  -- 'live' | 'fallback'（train_query 当次状态）
    created_at   TEXT NOT NULL         -- 查询发生时间 "YYYY-MM-DD HH:MM:SS"
);
CREATE INDEX IF NOT EXISTS idx_tqh_created ON train_query_history(created_at DESC);
```

> **为什么只存计数不存车次明细？** 历史的价值是"我查过 北京→上海 06-03"这条线索，点一下能重查即可；车次明细当时就在变，存下来既占地又会过期。`result_count`/`method` 只是给历史条目一点上下文（"那次查到 12 趟 / 那次没配 Cookie 走了兜底"）。

### B. 事件表加选定车次字段（增量，不建新表）

```sql
-- 已有库：逐条 ALTER（SQLite 安全、不锁旧数据、新列默认 NULL）
ALTER TABLE events ADD COLUMN trip_train_no TEXT;   -- 车次号 "G2"
ALTER TABLE events ADD COLUMN trip_date     TEXT;   -- 乘车日 "YYYY-MM-DD"
ALTER TABLE events ADD COLUMN trip_from     TEXT;   -- 出发站 "北京南"
ALTER TABLE events ADD COLUMN trip_to       TEXT;   -- 到达站 "上海虹桥"
ALTER TABLE events ADD COLUMN trip_depart   TEXT;   -- 出发时刻 "06:27"
ALTER TABLE events ADD COLUMN trip_arrive   TEXT;   -- 到达时刻 "12:38"
-- 新库：CREATE TABLE events(...) 里同步带上这 6 列
```

> 6 列全 `NULL` = 普通非出行事件，对 Day1–3 的 CRUD/语音/提醒/防冲突**零影响**。字段语义是"**计划乘坐**"，不是"已订票"——购票仍在 12306（守住"只规划不代订"）。**不存余票列**：选定后想看当前票况，用 `train_query` 现查那一趟即可。

---

## 10.2 `crud.py` 增量

```python
# crud.py —— Day5 追加。沿用 Day1 既有 get_db() 上下文与 dict(row) 风格。
from datetime import datetime
from typing import List, Dict, Optional, Any


# ── 查询历史 ───────────────────────────────────────────────────────
def add_query_history(from_station: str, to_station: str,
                      query_date: str, result_count: int = 0,
                      method: str = "live",
                      from_code: str = "", to_code: str = "") -> int:
    """记一条查询流水，返回新 id。在 query_trains 成功返回后调用（见 10.3）。"""
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO train_query_history "
            "(from_station,to_station,from_code,to_code,query_date,result_count,method,created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (from_station, to_station, from_code, to_code, query_date,
             result_count, method, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        return cur.lastrowid


def list_query_history(limit: int = 20) -> List[Dict]:
    """最近查询，时间倒序。前端"最近查询"列表 + 一键重查用。"""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM train_query_history ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def clear_query_history() -> int:
    """清空历史（可选，给前端一个"清除"按钮）。返回删除条数。"""
    with get_db() as conn:
        cur = conn.execute("DELETE FROM train_query_history")
        return cur.rowcount


# ── 选定车次（绑定事件）─────────────────────────────────────────────
_TRIP_FIELDS = ("trip_train_no", "trip_date", "trip_from",
                "trip_to", "trip_depart", "trip_arrive")


def set_event_trip(event_id: int, trip: Dict[str, Any]) -> bool:
    """
    给某事件写入"计划乘坐的车次"。trip 取以下键（缺的存 NULL）：
      train_no / date / from / to / depart / arrive
    余票不在此列（不存）。返回是否更新到行。
    """
    vals = (
        trip.get("train_no"), trip.get("date"), trip.get("from"),
        trip.get("to"), trip.get("depart"), trip.get("arrive"),
    )
    with get_db() as conn:
        cur = conn.execute(
            f"UPDATE events SET {', '.join(f'{f}=?' for f in _TRIP_FIELDS)} WHERE id=?",
            (*vals, event_id),
        )
        return cur.rowcount > 0


def clear_event_trip(event_id: int) -> bool:
    """取消事件的选定车次（6 列置 NULL）。"""
    with get_db() as conn:
        cur = conn.execute(
            f"UPDATE events SET {', '.join(f'{f}=NULL' for f in _TRIP_FIELDS)} WHERE id=?",
            (event_id,),
        )
        return cur.rowcount > 0
```

> `get_events_by_range`（Day4）是 `SELECT *`，新加的 6 个 `trip_*` 列**自动随事件带出**，前端拿到事件就能判断"这趟有没有定车"，无需改取数函数。

---

## 10.3 在查询链路里记历史（`train_query` 调用处，不改抓取逻辑）

> **原则**：`train_query.query_trains` 自身的抓取/解析/冲突过滤**一字不改**。记历史发生在**调用它的地方**（端点或编排），把"查到几趟、live 还是 fallback"落一条流水。

```python
# routes/agenda.py —— Day4 增强的 query-trains 端点上加一行记历史（其余不变）
from crud import add_query_history

@router.post("/query-trains")
def query_trains_endpoint(body: TrainQueryRequest):
    result = query_trains(
        from_station=body.from_station, to_station=body.to_station,
        start_date=body.start_date, end_date=body.end_date,
    )
    # [Day5] 记一条查询历史（只计数 + 状态，不存车次明细/余票）
    total = sum(len(d.get("trains", [])) for d in result.get("days", []))
    add_query_history(
        from_station=body.from_station, to_station=body.to_station,
        query_date=body.start_date or "", result_count=total,
        method=result.get("method", "live"),
    )
    return ok(result)
```

> 多日查询按"总趟数"计一条；若你想按天各记一条，把循环里每天 `add_query_history` 一次即可。`enumerate_routes`（Day5 多路线）内部那几次 `source.query` **不记历史**——那是为排序做的内部探测，不是用户主动查询，记了会污染历史。

---

## 10.4 选定车次端点（`routes/events.py` 增量）

```python
# routes/events.py —— 复用 Day1 事件路由，加两个子操作。也可并进既有 update 端点。
from crud import set_event_trip, clear_event_trip
from response import ok, fail

@router.patch("/events/{event_id}/trip")
def set_trip(event_id: int, trip: dict):
    """
    给事件绑定"计划乘坐的车次"。body 示例：
      {"train_no":"G2","date":"2026-06-03","from":"北京南","to":"上海虹桥",
       "depart":"06:27","arrive":"12:38"}
    （前端从 train_query 的某趟车点"选定"时，把该趟车字段透传过来；余票字段不传）
    """
    return ok({"updated": set_event_trip(event_id, trip)})

@router.delete("/events/{event_id}/trip")
def unset_trip(event_id: int):
    return ok({"updated": clear_event_trip(event_id)})
```

接口速查：

| 方法 | 路径 | 用途 |
|------|------|------|
| GET | `/api/agenda/query-history?limit=20` | 最近查询历史（倒序，可一键重查） |
| PATCH | `/api/events/{id}/trip` | 给事件绑定计划车次（不含余票） |
| DELETE | `/api/events/{id}/trip` | 取消事件的计划车次 |

> `query-history` 的 GET 端点很短，挂在 `routes/agenda.py` 里调 `list_query_history` 即可，这里省略。

---

## 10.5 前端（`AgendaPanel.vue` 增量）

```vue
<!-- 在 Day5 已有的"去程直达真车次"列表里，每趟车加一个「选定」按钮；
     已选定的事件，车次行换成"已计划"摘要 + 「取消」。 -->

<!-- 车次行（来自 train_query 的 candidate_trains）-->
<div v-for="tr in t.outbound.candidate_trains" :key="tr.train_no" class="train-row">
  <b>{{ tr.train_no }}</b> {{ tr.depart }}→{{ tr.arrive }} · {{ tr.duration }}
  <span v-for="(v,k) in tr.seats" :key="k" class="seat" :class="{sold:v==='无'||v==='候补'}">{{ k }}:{{ v }}</span>
  <el-button size="small" type="primary" plain
             @click="selectTrain(t.anchor_event_id, tr)">选定</el-button>
</div>

<!-- 若该出行事件已绑定车次（事件带 trip_train_no），优先显示"已计划" -->
<div v-if="anchorEvent.trip_train_no" class="planned">
  ✅ 计划乘坐 <b>{{ anchorEvent.trip_train_no }}</b>
  {{ anchorEvent.trip_from }}→{{ anchorEvent.trip_to }}
  {{ anchorEvent.trip_depart }}–{{ anchorEvent.trip_arrive }}（{{ anchorEvent.trip_date }}）
  <el-button size="small" link @click="cancelTrain(anchorEvent.id)">取消</el-button>
  <span class="planned-note">（计划，非已订；购票请去 12306）</span>
</div>
```

```javascript
// src/api/index.js 增量
export const setEventTrip   = (id, trip) => http.patch(`/events/${id}/trip`, trip)
export const clearEventTrip = (id)       => http.delete(`/events/${id}/trip`)
export const getQueryHistory = (limit=20)=> http.get('/agenda/query-history', { params:{limit} })

// AgendaPanel.vue methods
async function selectTrain(eventId, tr) {
  await setEventTrip(eventId, {
    train_no: tr.train_no, date: tr.depart ? plan.dateOf(tr) : undefined,
    from: tr.from_station, to: tr.to_station,
    depart: tr.depart, arrive: tr.arrive,   // 注意：不传 seats（余票不存）
  })
  await store.runAgenda()   // 重拉，事件带回 trip_* → UI 切到"已计划"
}
async function cancelTrain(eventId) {
  await clearEventTrip(eventId); await store.runAgenda()
}
```

> **"计划，非已订"** 这句文案别省——它把"在你的日历里记下打算坐哪趟"和"在 12306 真买到票"清楚分开，避免用着用着误以为系统替你订了。`selectTrain` 透传车次字段时**刻意不带 `seats`**，从源头保证余票不进库。

---

## 10.6 测试增量（`tests/test_day5.py` 追加，用临时库不连网）

```python
print("\n[crud] 选定车次 + 查询历史（临时库）")
import sqlite3, crud
# 用内存库替换连接（按你 db.py 的 get_db 实现注入；这里示意）
# conn = sqlite3.connect(":memory:") ... 建表 events / train_query_history ...

# 选定车次
ok1 = crud.set_event_trip(1, {"train_no":"G2","date":"2026-06-03",
      "from":"北京南","to":"上海虹桥","depart":"06:27","arrive":"12:38"})
check("写入选定车次", ok1 is True)
ev = crud.get_events_by_range("2026-06-03","2026-06-03")[0]
check("事件带回车次", ev["trip_train_no"] == "G2")
check("不含余票列", "seats" not in ev and "trip_seats" not in ev)
check("取消车次置空", crud.clear_event_trip(1) and
      crud.get_events_by_range("2026-06-03","2026-06-03")[0]["trip_train_no"] is None)

# 查询历史
hid = crud.add_query_history("北京南","上海虹桥","2026-06-03", result_count=12, method="live")
check("历史插入返回 id", isinstance(hid, int) and hid > 0)
h = crud.list_query_history(5)
check("历史倒序可读", h[0]["from_station"] == "北京南" and h[0]["result_count"] == 12)
check("历史不存车次明细", "trains" not in h[0] and "seats" not in h[0])
```

---

## 10.7 健壮性 / 边界（并入 Day5 §7.4）

| 场景 | 期望 |
|------|------|
| 选定车次后余票变化 | 库里只存车次号/时刻/站；打开面板对该趟**现查**当前余票显示，不读旧票 |
| 删除事件 | `trip_*` 随事件行一起消失（同生共死），无需额外清理；查询历史不受影响 |
| `train_query` 走 fallback 时查询 | 历史照记一条 `method='fallback'`，`result_count` 可能为 0/占位 |
| 旧库升级 | `ALTER TABLE ADD COLUMN` 安全加列；启动时若列已存在则跳过（捕获 `duplicate column`） |
| 多路线内部探测 | `enumerate_routes` 里的 `source.query` 不记历史（非用户主动查询） |

---

> **一句话**：余票**现查不存**（缓存可选）；查询历史进 `train_query_history`（只记线索与计数）；选定车次进 `events` 的 `trip_*` 字段（计划非已订）。三者各司其职，既留住了你想要的"查过什么 + 定了哪趟"，又没让易变的余票污染数据库，守住 Day4/Day5 一以贯之的"只查询、只规划、不代订、以官方实时为准"。

---

## 十一、天气优先的去程智能筛选 + 加入订票计划

> **一句话**：用户在日期条上选"单日"还是"区间"，这个动作本身就声明了需求的刚性——
> **单日 = 不跨天让路**（只在当天选趟车），**区间 = 天气可让路**（在区间里挑天气最好的那天那趟）。
> 系统据此**确定性地**筛出去程最优 top3，你确认/替换后写入计划；最后由 LLM **只解释、不决策**地给一段人话总结。
>
> **本章只做去程**（返程留待后续）。**权重已定**：天气 > 行程时间。但"天气优先"有严格的作用边界，见 §11.1。
>
> **三个不可逾越的边界（承接全文）**
> 1. **车次只来自 `train_query`**（真实 12306），不让 LLM 产出车次。
> 2. **不代订**：选定 = "计划乘坐"，购票仍在 12306。
> 3. **LLM 不碰"选哪趟"决策**：筛选是确定性算法，LLM 只在算法选完后解释+软建议（失败降级模板，同 `briefing`）。

## 11.1 核心模型：需求"刚性度"决定天气能否让路

你的总权重是"天气 > 行程时间"，但天气**不能无条件凌驾**——否则会推出"天气好但赶不上事件"的荒谬结果。正确的作用边界由**用户在日期条的选择方式**决定：

| 用户在日期条的操作 | 刚性度 | 筛选模式 | 天气角色 |
|--------------------|--------|----------|----------|
| 指定某趟车（如点了 G1） | 最硬 | 不筛选，直接锁定 | 仅提醒（**不让路**） |
| 选**单日**（如只点"6/3 周三"） | 较硬 | 选时：锁定该日，当天内选趟车 | 影响"当天选哪趟"，**不跨天让路** |
| 选**区间**（如 6/3–6/6） | 软 | 选天 + 选时：区间内挑天气最好的天 | **天气为主**（跨天让路生效） |
| 区间 + 时段（上午/下午/不限） | —— | 在选定天里再按时段缩范围 | 同上 |

> **为什么用"选单日 vs 选区间"当开关？** 因为它**无需用户额外回答"这事能不能改期"**——点选动作本身就是答案。用户点一个固定日，说明他要的就是那天（天气差也得去，只提醒）；用户框一段，说明他在表达"这几天哪天都行"，那天气就有权在区间里挑最优。这把"天气优先"从模糊原则变成了**有明确触发条件的规则**。
>
> **硬上限（你已定）**：区间**最多 4 天**。超过 4 天前端不允许提交（避免 §11.5 的 12306 请求爆炸）。

---

## 11.2 去程筛选完整链路

```
① 用户在日期条选范围 + （可选）时段
     单日   → mode="day"      （锁定日，天气不跨天让路）
     区间   → mode="range"    （天气可在区间内挑天，≤4 天）
     时段   → period ∈ {am, pm, any}
        │
        ▼
② 对范围内每个候选日，查【出发地】天气        ← weather.collect_weather（只出发地）
        │
        ▼
③ enumerate_routes 出候选车次（真实余票）      ← travel.enumerate_routes（已有，建在 train_query 上）
     range 跨 N 天 → 查 N 天（受 §11.5 并发 + 总预算约束）
        │
        ▼
④ 硬筛（一票否决，天气无权干涉）：
     a. 时段匹配：车次出发时刻落在 period 内？（am=出发<12:00；pm=出发≥12:00；any 不限）
     b. 有票：seats 至少一席 ∉ {"无","--","候补","*"}
     不满足 → 淘汰（天气再好也淘汰）
        │
        ▼
⑤ 软排（你定权重：天气 > 行程）：
     comprehensive_score = 天气分 × W_WEATHER + 行程分 × W_TRIP
       天气分 = weather_score(候选日天气)          ← §11.3 简单分档
       行程分 = 余票档 + 直达加分 + 历时短加分
     W_WEATHER ≫ W_TRIP（天气主导）；day 模式因只有一天，天气分对所有车相同 → 退化为行程分排序
        │
        ▼
⑥ 极端天气分支（独立，不淘汰车次）：
     候选日命中暴雨/暴雪/(可选)红色预警 → 标 extreme=True + 一条"建议避开这天"
       range：该天天气分被打到很低 → ⑤ 自动把它的车降权到后面（选天让路生效）
       day  ：不能让路 → 仅显示"注意列车晚点风险"，车次照常排
        │
        ▼
⑦ 输出 top3，默认高亮第 1 → 用户确认 / 替换某趟 → set_event_trip 写入（§11.6）
     替换后重跑硬筛校验：换的这趟若时段/有票不满足 → 提示，但尊重用户最终选择
        │
        ▼
⑧ LLM 收尾（只解释 + 软建议，不改车次）：
     输入：已选定车次 + 那天天气 + 关联事件
     输出：一段人话（"为什么是这趟这天"）+ 软提示（带伞/早点出门）
     失败 → 降级模板（同 briefing）
```

---

## 11.3 天气分（`weather.py` 增量，简单分档）

> 你已定"晴 > 多云 > 阴 > 雨 > 雪 简单分档"。`weather_score` / `is_extreme` 已在 **§4.1 `weather.py`** 内定义（单一来源），此处仅说明其语义——**作用于出发地天气**。下面复述定义便于查阅，实际代码以 §4.1 为准，不要重复定义。

```python
# weather.py 追加 —— 纯函数，可单测，不联网。

# 天气状况分档（晴 > 多云 > 阴 > 雨 > 雪）。键对齐 _WMO 的中文输出。
_CONDITION_SCORE = {
    "晴": 100, "晴间多云": 90, "多云": 80, "阴": 65, "雾": 55, "雾凇": 50,
    "小毛雨": 45, "小雨": 40, "阵雨": 38, "中雨": 30, "大雨": 20, "雷阵雨": 18,
    "小雪": 35, "中雪": 25, "大雪": 12, "未知": 60,
}

# 极端天气（参与"建议改期/避开"，range 模式下自然让路）
_EXTREME_CONDITIONS = {"大雨", "雷阵雨", "大雪"}
_EXTREME_PRECIP = 80   # 降水概率 ≥ 此值也视为极端


def weather_score(w):
    """
    单日天气 → 0–100 分（越高越宜出行）。天气拿不到（None）→ 中性 60，不偏不倚。
    简单分档为主，降水概率做小幅微调（不喧宾夺主）。
    """
    if not w:
        return 60
    base = _CONDITION_SCORE.get(w.get("condition", "未知"), 60)
    pp = w.get("precip_prob")
    if isinstance(pp, (int, float)):
        base -= min(20, pp * 0.2)   # 降水概率每 10% 扣 2 分，最多扣 20
    return max(0, round(base))


def is_extreme(w):
    """是否极端天气（触发"建议避开/改期"分支）。拿不到天气 → False（不臆断）。"""
    if not w:
        return False
    if w.get("condition") in _EXTREME_CONDITIONS:
        return True
    pp = w.get("precip_prob")
    return isinstance(pp, (int, float)) and pp >= _EXTREME_PRECIP
```

---

## 11.4 筛选算法（`agenda/trip_select.py`，新增，确定性）

> 新建一个模块专放筛选逻辑，**输入全是现成数据**（路线来自 `enumerate_routes`、天气来自 `collect_weather`），不引新网络往返。纯函数，喂假数据即可单测。

```python
"""
去程智能筛选（Day5）。

确定性算法：硬筛（时段+有票，一票否决）→ 软排（天气为主 > 行程）→ top3。
极端天气走独立分支（range 模式自然让路，day 模式仅提醒）。
不联网、不调 LLM、不产出车次（车次只来自传入的路线数据）。
"""
from typing import List, Dict, Any, Optional
from agenda.weather import weather_score, is_extreme

# 软排权重：天气 ≫ 行程（你定的"天气 > 时间"）
W_WEATHER = 10.0
W_TRIP = 1.0

_SOLD = {"无", "--", "候补", "*", ""}


def _has_ticket(train: Dict[str, Any]) -> bool:
    return any(v not in _SOLD for v in (train.get("seats") or {}).values())


def _in_period(depart: str, period: str) -> bool:
    """时段匹配。depart 'HH:MM'；period: am(<12:00) / pm(≥12:00) / any。"""
    if period == "any" or not depart:
        return True
    try:
        hour = int(depart.split(":")[0])
    except (ValueError, IndexError):
        return True
    return hour < 12 if period == "am" else hour >= 12


def _ticket_tier(train: Dict[str, Any]) -> int:
    """有票席别数（行程分的一部分）。"""
    return sum(1 for v in (train.get("seats") or {}).values() if v not in _SOLD)


def _trip_score(train: Dict[str, Any], route_type: str) -> float:
    """行程分：有票档 + 直达加分 + 历时短加分（次于天气）。"""
    s = _ticket_tier(train) * 2
    if route_type == "direct":
        s += 5
    dur = train.get("duration", "")
    try:                                   # "HH:MM" 历时，越短越高（封顶）
        h, m = map(int, dur.split(":"))
        s += max(0, 8 - (h * 60 + m) / 60)
    except (ValueError, AttributeError):
        pass
    return s


def select_outbound(
    candidates_by_day: Dict[str, List[Dict[str, Any]]],
    weather_by_day: Dict[str, Optional[Dict[str, Any]]],
    *,
    mode: str = "day",          # "day" | "range"
    period: str = "any",        # "am" | "pm" | "any"
    top_n: int = 3,
) -> Dict[str, Any]:
    """
    candidates_by_day: {date: [train,...]}  train 含 train_no/depart/arrive/duration/seats/route_type
    weather_by_day:    {date: 出发地weather|None}   # Day5：出发地天气，非目的地
    返回 { trains:[...top_n 已排序，含 score/weather_score/extreme...], extreme_days:[...], mode, period }
    """
    scored: List[Dict[str, Any]] = []
    extreme_days: List[Dict[str, Any]] = []

    for date, trains in candidates_by_day.items():
        w = weather_by_day.get(date)
        w_score = weather_score(w)
        extreme = is_extreme(w)
        if extreme:
            extreme_days.append({"date": date, "advice": f"{date} 天气恶劣（{(w or {}).get('condition','')}），建议避开"})

        for tr in trains:
            # —— 硬筛：时段 + 有票（天气无权干涉）——
            if not _in_period(tr.get("depart", ""), period):
                continue
            if not _has_ticket(tr):
                continue

            # —— 软排：天气为主 > 行程 ——
            comp = w_score * W_WEATHER + _trip_score(tr, tr.get("route_type", "direct")) * W_TRIP
            scored.append({
                **tr,
                "date": date,
                "weather_score": w_score,
                "extreme": extreme,
                "score": round(comp, 1),
            })

    # day 模式只有一天 → weather_score 对所有车相同 → 实际按行程分排序（符合"当天选趟车"）
    # range 模式 → 天气好的那天整体靠前（选天让路）
    scored.sort(key=lambda x: x["score"], reverse=True)

    return {
        "mode": mode,
        "period": period,
        "trains": scored[:top_n],
        "extreme_days": extreme_days,
        "method": "ranked",
    }
```

> **day 模式为什么会"退化为行程排序"？** 因为只有一天，所有候选车的 `weather_score` 相同，`W_WEATHER × 同一个数` 是常数，比较时被抵消，实际由行程分决出高下——这正好对应"锁定这天、在当天里挑最好的趟"。range 模式下不同天的 `weather_score` 不同，天气好的那天的车整体被 `W_WEATHER`（×10）顶上去，**选天让路**就此生效。一套公式同时覆盖两种模式，不用写分支。

---

## 11.5 区间多天查询：并发 + 总预算（解决 12306 耗时放大）

> 你已定"区间最多 3–4 天 + 总超时预算"。区间筛选会让 `enumerate_routes` 对**多天 × (直达+中转)** 发很多次 12306 请求，串行必炸（你之前卡 10 秒的放大版）。在编排筛选的地方加并发 + 死线。

```python
# 在调用 enumerate_routes 之前的编排处（routes 或 orchestrator）：

MAX_RANGE_DAYS = 4          # 区间硬上限（前端也要拦）
TOTAL_BUDGET_SEC = 20       # 多天查询总时间预算

def gather_candidates(home_city, dest_city, dates, source):
    """
    并发查多天候选（每天一个 enumerate_routes），受总预算约束；
    超预算的天 → 跳过并标记（降级），保证最坏情况有上限。
    """
    import concurrent.futures, time
    dates = dates[:MAX_RANGE_DAYS]               # 硬截断
    out, skipped = {}, []
    deadline = time.time() + TOTAL_BUDGET_SEC

    def one(d):
        routes = enumerate_routes(home_city, dest_city, d, source)
        # 把每条路线的车次摊平成"当天候选车次"，带上 route_type
        trains = []
        for r in routes:
            for leg in r.get("legs", []):
                for t in leg.get("trains", []):
                    trains.append({**t, "route_type": r["type"], "transfers": r.get("transfers", [])})
        return d, trains

    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_RANGE_DAYS) as ex:
        futures = {ex.submit(one, d): d for d in dates}
        for fut in concurrent.futures.as_completed(futures):
            if time.time() > deadline:            # 超总预算 → 剩余天放弃
                skipped.append(futures[fut]); continue
            try:
                d, trains = fut.result(timeout=max(1, deadline - time.time()))
                out[d] = trains
            except Exception:
                skipped.append(futures[fut])      # 该天失败 → 降级跳过
    return out, skipped
```

> 关键三点：**① 硬截断 4 天**（前端 disable 第 5 个，后端再兜一层）；**② 线程池并发**（`train_query` 是阻塞 IO，线程池足够，不必改成 async）；**③ 总预算死线**（超了剩余天直接 skip，前端提示"部分日期未查完，可缩小范围"）。这样区间查询**最坏耗时有上限**，不会重演 10 秒+ 卡死。

---

## 11.6 加入订票计划 + 替换（复用 §十存储）

```
选定（top1 默认 / 用户点某趟） → setEventTrip(eventId, {train_no,date,from,to,depart,arrive})
                                  （承接 §十：写 events 的 trip_* 字段，不写余票）
替换 → 用户从 top3 或完整候选里点另一趟 → 同一个 setEventTrip 覆盖
       覆盖后前端重跑硬筛提示：若新车不在时段/无票 → 黄字提示，但以用户选择为准
取消 → clearEventTrip(eventId)
```

> 写入的是"计划乘坐"，**非已订**（文案沿用 §十）。替换时**尊重用户最终选择**但**给出校验提示**——这是"系统建议 vs 用户决定"的平衡：算法可以说"这趟赶不上/没票"，但不强行阻止你选。

---

## 11.7 LLM 收尾（只解释，不决策）

```python
# agenda/trip_select.py 追加 —— LLM 只在算法选定后解释，失败降级模板。
import os, json

def explain_selection(selected_train, weather, event):
    """
    把【已确定的】车次 + 天气 + 关联事件，翻成一段人话 + 软建议。
    不改车次、不选车次（决策已由 select_outbound 完成）。
    """
    fallback = _explain_fallback(selected_train, weather, event)
    key = os.environ.get("DASHSCOPE_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not key:
        return {"text": fallback, "method": "fallback"}
    try:
        from openai import OpenAI
        client = OpenAI(api_key=key,
                        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1")
        sys = ("你是出行助手。基于【已选定】的车次、当天天气、关联日程，"
               "写 2-3 句中文说明为什么这趟合适，并给一条软建议（带伞/早点出门等）。"
               "不要建议换车次，不要编造余票或车次。")
        payload = {"train": selected_train, "weather": weather, "event": event}
        resp = client.chat.completions.create(
            model="qwen-plus", max_tokens=200,
            messages=[{"role": "system", "content": sys},
                      {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}])
        return {"text": resp.choices[0].message.content.strip(), "method": "llm"}
    except Exception:
        return {"text": fallback, "method": "fallback"}


def _explain_fallback(tr, w, event):
    parts = [f'建议乘坐 {tr.get("train_no","")}（{tr.get("depart","")}→{tr.get("arrive","")}）']
    if tr.get("route_type") == "transfer" and tr.get("transfers"):
        parts.append(f'经 {"、".join(tr["transfers"])} 中转')
    if w and w.get("condition"):
        parts.append(f'当天{w["city"]}{w["condition"]}')
        pp = w.get("precip_prob")
        if isinstance(pp, (int, float)) and pp >= 50:
            parts.append("记得带伞")
    return "，".join(parts) + "。"
```

> LLM 用的是 OpenAI 兼容接口（DashScope 的 `qwen-plus`，与 `briefing` 同源；也兼容 `OPENAI_API_KEY`）。**系统提示明令"不要建议换车次、不要编造车次/余票"**——把它锁死在"解释"角色。无 key / 失败 → `_explain_fallback` 模板，功能不断。

---

## 11.8 接口 / 前端增量

**端点**（`routes/agenda.py` 增量）：
```python
# POST /api/agenda/select-trains
# body: { from_city, to_city, dates:[...], mode:"day"|"range", period:"am"|"pm"|"any", event_id? }
# 1) gather_candidates 并发查多天（§11.5） 2) collect_weather 取各天天气
# 3) select_outbound 筛 top3（§11.4） 4) 对 top1 explain_selection（§11.7）
# 返回 { trains:[top3], extreme_days, weather_by_day, explanation, skipped_dates }
```

**前端**（`AgendaPanel.vue` 增量，承接你那张日期条 UI）：
- 日期条（图中那排）：**点单日 → mode=day；框/多选 → mode=range**（前端拦第 5 天）；加 上午/下午/不限 时段选择
- 结果区：top3 卡片，**第 1 张默认高亮**（带"推荐"标 + score 说明"天气好/票多"）；每张含车次、出发→到达、席别余票、中转标注
- `extreme_days` → 醒目黄条"6/3 天气恶劣，建议避开"（range 模式下这天的车本就排在后面）
- 每张卡「选定」→ `setEventTrip`；已选定显示"✅ 计划乘坐 …（计划，非已订）"+「替换」「取消」
- `explanation.text` → 选定后展示那段 LLM/模板人话
- `skipped_dates` → 灰字提示"部分日期未查完，可缩小范围"

---

## 11.9 测试增量（`tests/test_day5.py` 追加，纯函数不联网）

```python
print("\n[trip_select] 天气分档")
from agenda.weather import weather_score, is_extreme
check("晴>雨", weather_score({"condition":"晴","precip_prob":0}) >
              weather_score({"condition":"中雨","precip_prob":60}))
check("雨>雪(同档位级)", weather_score({"condition":"中雨","precip_prob":50}) >
                      weather_score({"condition":"大雪","precip_prob":50}))
check("无天气=中性60", weather_score(None) == 60)
check("大雨=极端", is_extreme({"condition":"大雨"}) is True)
check("降水≥80=极端", is_extreme({"condition":"多云","precip_prob":85}) is True)
check("晴不极端", is_extreme({"condition":"晴","precip_prob":0}) is False)

print("\n[trip_select] 硬筛软排")
from agenda.trip_select import select_outbound, _in_period, _has_ticket
check("am 匹配上午车", _in_period("09:00","am") is True)
check("am 拒下午车", _in_period("14:00","am") is False)
check("any 不限", _in_period("23:00","any") is True)
check("有票判定", _has_ticket({"seats":{"二等座":"有"}}) is True)
check("全售罄判定", _has_ticket({"seats":{"二等座":"无","一等座":"候补"}}) is False)

# range 模式：6/3 雨 / 6/4 晴，两天都有同样的车 → 6/4(晴)的车应排在前(天气让路)
cand = {
    "2026-06-03": [{"train_no":"G1","depart":"09:00","arrive":"11:30","duration":"02:30",
                    "seats":{"二等座":"有"},"route_type":"direct"}],
    "2026-06-04": [{"train_no":"G3","depart":"09:00","arrive":"11:30","duration":"02:30",
                    "seats":{"二等座":"有"},"route_type":"direct"}],
}
wx = {"2026-06-03": {"city":"上海","condition":"中雨","precip_prob":70},
      "2026-06-04": {"city":"上海","condition":"晴","precip_prob":0}}
res = select_outbound(cand, wx, mode="range", period="any")
check("range 天气好的天排第一", res["trains"][0]["date"] == "2026-06-04")
check("雨天进极端? 中雨70未达极端", res["extreme_days"] == [])

# 极端天气：6/3 大雨 → 进 extreme_days；range 下该天车降权
cand2 = {"2026-06-03":[{"train_no":"G1","depart":"09:00","arrive":"11:30","duration":"02:30",
                        "seats":{"二等座":"有"},"route_type":"direct"}],
         "2026-06-05":[{"train_no":"G5","depart":"09:00","arrive":"11:30","duration":"02:30",
                        "seats":{"二等座":"有"},"route_type":"direct"}]}
wx2 = {"2026-06-03":{"city":"上海","condition":"大雨","precip_prob":90},
       "2026-06-05":{"city":"上海","condition":"多云","precip_prob":20}}
res2 = select_outbound(cand2, wx2, mode="range", period="any")
check("大雨天进 extreme_days", any(e["date"]=="2026-06-03" for e in res2["extreme_days"]))
check("极端天被降权(多云天排前)", res2["trains"][0]["date"] == "2026-06-05")

# 硬筛优先于天气：晴天但全售罄 → 不能入选；雨天有票 → 入选
cand3 = {"2026-06-03":[{"train_no":"G1","depart":"09:00","arrive":"11:30","duration":"02:30",
                        "seats":{"二等座":"有"},"route_type":"direct"}],   # 雨天有票
         "2026-06-04":[{"train_no":"G3","depart":"09:00","arrive":"11:30","duration":"02:30",
                        "seats":{"二等座":"无","商务座":"候补"},"route_type":"direct"}]}  # 晴天售罄
wx3 = {"2026-06-03":{"city":"上海","condition":"小雨","precip_prob":40},
       "2026-06-04":{"city":"上海","condition":"晴","precip_prob":0}}
res3 = select_outbound(cand3, wx3, mode="range", period="any")
check("售罄车被硬筛淘汰", all(t["train_no"]!="G3" for t in res3["trains"]))
check("有票的雨天车入选", res3["trains"][0]["train_no"] == "G1")

print("\n[trip_select] day 模式退化为行程排序")
cand4 = {"2026-06-03":[
    {"train_no":"G1","depart":"09:00","arrive":"13:00","duration":"04:00","seats":{"二等座":"有"},"route_type":"transfer","transfers":["郑州东"]},
    {"train_no":"G7","depart":"10:00","arrive":"12:30","duration":"02:30","seats":{"二等座":"有","商务座":"5"},"route_type":"direct"}]}
wx4 = {"2026-06-03":{"city":"上海","condition":"多云","precip_prob":20}}
res4 = select_outbound(cand4, wx4, mode="day", period="any")
check("单日按行程分:直达短程票多的G7在前", res4["trains"][0]["train_no"] == "G7")

print("\n[trip_select] LLM 解释降级")
from agenda.trip_select import _explain_fallback
txt = _explain_fallback({"train_no":"G1","depart":"09:00","arrive":"11:30","route_type":"direct"},
                        {"city":"上海","condition":"中雨","precip_prob":70}, {"title":"发布会"})
check("模板含车次", "G1" in txt)
check("雨天模板提醒带伞", "带伞" in txt)
```

---

## 11.10 边界与降级（并入 Day5 §7.4）

| 场景 | 期望 |
|------|------|
| 区间选 >4 天 | 前端 disable 第 5 天；后端 `gather_candidates` 硬截断到 4 天 |
| 多天查询超总预算 | 剩余天 skip 进 `skipped_dates`，前端提示"缩小范围"；已查到的天照常筛选 |
| 某天 12306 失败 | 该天候选为空 → 不进排序；其余天正常；不报错 |
| 天气拿不到 | `weather_score=60`（中性），`is_extreme=False`；不偏不倚，照常按行程分排 |
| 全部候选被硬筛淘汰（时段太窄/全售罄） | top3 为空 → 前端"该时段无合适车次，放宽时段或换日期" |
| 单日 + 极端天气 | 不让路（用户指定了这天）→ 仅"注意晚点风险"提醒，车次照排 |
| 用户替换成"赶不上/没票"的车 | 黄字提示，但写入用户选择（尊重决定） |
| 无 LLM key | `explanation.method=fallback`，模板解释，功能不断 |

---

> **本章逻辑总览**：日期条选择（单日/区间）→ **声明刚性度** → 硬筛（时段+有票，天气无权干涉）→ 软排（天气为主 > 行程，公式同时覆盖 day/range）→ 极端天气独立分支（range 自然让路、day 仅提醒）→ top3 默认高亮 → 用户确认/替换写入计划 → LLM **只解释不决策**。全程车次只来自 `train_query`、只规划不代订、确定性筛选 + LLM 软收尾，与 Day4/Day5 全文边界一致。

---

## 附录 A：合规与降级（沿用 Day4）

**A.1 数据源就是 Day4 的 `train_query`，只做查询**

- `train_query` 直连 12306 公开余票查询接口（`leftTicket/query`），只取**车次时刻 / 余票**——12306 公开可查信息。**绝不**做实名认证、验证码、支付、下单。
- Day5 的 `TrainQuerySource` 只是它的薄包装；`enumerate_routes` 只是在它结果上做枚举与排序。没有任何环节绕过官方下单流程。

**A.2 best-effort + 必备兜底**

- `TrainQuerySource.query` 契约："**失败必返回 `[]`，绝不抛错**"。无论 `RAIL_COOKIE` 未配（`train_query` 走 fallback）、接口失败、返回结构变化，行程模块都自动退回 Day4 的"跳转 + manual_hint"，用户照样能在官方页查到下单。
- `_normalize_trains` 对字段做容错（兼容 `train_query` 的 `depart_time`/`arrive_time` 等命名、缺失给空），避免结构差异导致崩溃。

**A.3 为什么车次不让 LLM 产出**

- LLM 可能幻觉出不存在的车次/站。车次只来自 `train_query` 这一确定性数据源；LLM 仍只负责把"每日简报"写得像人话，不碰可执行的购票参数。

**A.4 为什么废弃 MCP**

- Day4 已选定"后端直连 12306（`RAIL_COOKIE` + pipe 解析 + fallback）"并实现成 `train_query`。再叠 MCP 会多一个不确定外部依赖、维护两套数据源、且能力（查余票）完全重叠。Day5 统一复用 `train_query`，更简单、更可控。

**A.5 天气源选型**

- 选 Open-Meteo 而非中国天气网/和风：免 key、无反爬、直接 JSON、含中国城市经纬度，省去 HTML 解析与密钥管理，契合"容错 + 兜底"工程风格。若团队已有和风等付费 key，可在 `weather.fetch_weather` 内替换数据源，上层 `collect_weather`/`planning_hints` 与前端渲染均不变。

---

## 附录 B：后续展望

- **返程智能筛选**：§十一 已实现去程的天气优先筛选；可按同一套"硬筛（时段+有票）→ 软排（天气>行程）→ top3"扩展到返程（末件结束 + 缓冲后出发），形成完整往返闭环。
- **真实中转接续校验**：当前中转路线只查"两段各自有没有票"，可进一步用 `train_query` 校验 leg1 到达时刻 + 换乘缓冲 ≤ leg2 出发时刻，过滤"接不上"的枢纽。
- **逐小时天气**：匹配具体事件时刻而非整天；极端天气预警提示改期；把天气融进 LLM 简报文案。
- **事件加时长/地点字段**（接 Day4 附录 B）：返程锚改为"末件结束后出发"，天气与车次约束都更精确。
- **机票/酒店扩展**：同样"探测 → 天气 → 约束 → 官方跳转 + 查询"范式可推广，边界一致：只查询、只跳转、不代订。
