# Day4 设计思路文档（AI 行程分析：数据分析 + 每日简报 + 12306 订票计划）

> 📌 **历史设计留档**：本文对应 Day4 阶段的行程分析方案；当前 Agent、航班/火车查询与行程面板已有调整。实际可用功能、快捷键和配置以 [README.md](README.md) 为准。

> **范围**：在 Day1（完整后端）、Day2（完整前端）、Day3（提醒 + 防冲突 + 打磨）跑通的基础上，
> 新增**「行程安排」一键 AI 日程分析**：用户在前端点一个按钮，后端把所选时间范围的事件
> 汇总成一份**结构化报告**返回，包含三段——**数据分析**（确定性统计）、**每日简报**（LLM 生成、规则兜底）、
> **12306 订票计划**（从日程探测出行需求 → 算出"几点前到 / 几点后走"约束 → 给出官方跳转 + 手检兜底）。
>
> **重要：本文所有路径 / import 均对齐真实仓库结构**——后端在 `calendar_backend/`，新增逻辑收进 `calendar_backend/agenda/` 子包，
> 复用既有 `utils/`（`time_utils`/`text_utils`/`match_utils`/`speech_utils`）、`intent.py`/`nlp_parser.py`、`crud.py`、`schemas.py`、`response`/`config`，
> 前端在 `frontend/src/`（既有组件 `VoiceButton`/`RecognitionConfirm`/`BatchConfirmDialog`/`EventForm`/`CalendarGrid`/`EventList`/`SearchBox`，状态在 `stores/`，组合式在 `composables/`，本地库在 `db/`）。

---

## 真实项目结构（规范化基线）

```
richenganpai/
├── calendar_backend/                 # Python FastAPI 后端
│   ├── routes/
│   │   ├── events.py                 # 日历事件接口
│   │   ├── sse.py                    # 服务端推送（Day3 提醒走 SSE，非 WebSocket）
│   │   ├── voice.py                  # 语音接口（识别/合成编排）
│   │   └── agenda.py                 # ← Day4 新增：POST /api/agenda/analyze
│   ├── agenda/                       # ← Day4 新增子包（行程分析全部逻辑收这里）
│   │   ├── __init__.py
│   │   ├── analytics.py              #   纯函数统计
│   │   ├── travel.py                 #   出行探测 + 12306 订票计划
│   │   ├── briefing.py               #   LLM 简报 + 模板兜底
│   │   └── orchestrator.py           #   编排器 build_agenda_report
│   ├── tests/
│   │   └── test_day4.py              # ← Day4 新增：纯函数测试
│   ├── utils/
│   │   ├── match_utils.py
│   │   ├── speech_utils.py
│   │   ├── text_utils.py
│   │   └── time_utils.py
│   ├── cloud_asr.py                  # 阿里云语音识别
│   ├── config.py
│   ├── crud.py                       # ← Day4 增量：get_events_by_range
│   ├── db.py
│   ├── enrichment.py
│   ├── intent.py                     # 意图识别（四意图）
│   ├── match_resolver.py
│   ├── nlp_parser.py                 # 千问 NLP 解析（DashScope OpenAI 兼容）
│   ├── reminder.py
│   ├── schemas.py                    # ← Day4 增量：AgendaRequest + 文档型响应模型
│   ├── tts.py
│   ├── voice.py
│   └── main.py                       # ← Day4 增量：include_router(agenda_router)
│
└── frontend/
    └── src/
        ├── api/                      # ← Day4 增量：analyzeAgenda
        ├── components/
        │   ├── AgendaPanel.vue       # ← Day4 新增：抽屉式报告面板
        │   ├── BatchConfirmDialog.vue
        │   ├── CalendarGrid.vue
        │   ├── EventForm.vue
        │   ├── EventList.vue
        │   ├── RecognitionConfirm.vue
        │   ├── SearchBox.vue
        │   └── VoiceButton.vue
        ├── composables/              # useSpeech / useReminder（Day3）
        ├── db/                       # IndexedDB + 同步（Day4 不触碰）
        ├── stores/                   # ← Day4 增量：calendar store 加 agenda 字段/动作
        ├── App.vue                   # ← Day4 增量：工具栏按钮 + 挂载 AgendaPanel
        └── main.js
```

> **前置条件（对齐真实文件）**
> - Day1 后端可用：`response.ok/fail`、`schemas`、`crud`（含 `get_events_by_date/by_month/all`）、`nlp_parser` 的千问（DashScope OpenAI 兼容）客户端范式、`intent.py` 四意图、`main.py` 的 `lifespan` + 路由注册。
> - Day2 前端可用：`src/api/`（`{status,message,data}` 拦截器）、Pinia `useCalendarStore`、Element Plus + dayjs。
> - Day3 可用：`composables/useSpeech`（TTS）、`composables/useReminder`（**SSE** 长连接，对接 `routes/sse.py`）、`isBusy` 禁用约定、409 冲突收口在 `EventForm`。
>
> **产出**
> - 后端：`POST /api/agenda/analyze`（`routes/agenda.py`）返回 `AgendaReport`；新增子包 `agenda/`（`analytics.py` 纯函数统计、`travel.py` 出行+12306 计划、`briefing.py` LLM 简报+兜底、`orchestrator.py` 编排）。
> - 前端：工具栏新增「行程安排」按钮；新增 `components/AgendaPanel.vue`（抽屉，三段展示 + 简报播报 + 订票跳转/复制）。
> - 逻辑测试 `tests/test_day4.py`：纯函数覆盖（不依赖 ASR/LLM/dateparser），可直接 `python3` 运行。

---

## 〇、Day4 做什么（一个按钮 → 一份三段报告）

```
前端「行程安排」按钮 ──点击──▶ POST /api/agenda/analyze { start_date, end_date, home_city }
                                          │
                          ┌───────────────┴────────────────┐
                          ▼                                 ▼
          agenda.orchestrator.build_agenda_report   （范围内事件 = crud.get_events_by_range）
                          │
        ┌─────────────────┼──────────────────────────┐
        ▼                 ▼                           ▼
   数据分析            每日简报                   12306 订票计划
 agenda/analytics.py agenda/briefing.py          agenda/travel.py
 （确定性统计）   （LLM 主 + 模板兜底）     （探测出行 → 约束 → 跳转+手检兜底）
        └─────────────────┼──────────────────────────┘
                          ▼
                    AgendaReport（一个 JSON）
                          ▼
                 前端 AgendaPanel 抽屉
        ┌─────────────────┼──────────────────────────┐
        ▼                 ▼                           ▼
   统计卡片+柱状        简报卡片+🔊播报           行程卡片+「去 12306 预订」+复制+免责声明
```

| 段 | 由谁产出 | 性质 | 失败/缺数据时 |
|----|----------|------|----------------|
| **数据分析** | `agenda.analytics.analyze_range` | 纯确定性（计数/分类/最忙日/紧凑对） | 无事件 → 全 0，不报错 |
| **每日简报** | `agenda.briefing.generate_briefing` | LLM 主路径，规则模板兜底 | 无 `DASHSCOPE_API_KEY` 或调用失败 → 自动模板 |
| **12306 订票计划** | `agenda.travel.build_booking_plan` | 确定性探测 + 约束计算，**只规划不代订** | 无出行事件 → 空计划 + "本时段无需出行" |

> **一句话定位**：Day4 是"把日程喂给一个分析器，吐出一份**可读 + 可执行**的报告"。其中 12306 部分**收集并返回"订票计划数据"**（出发/到达站、几点前到、几点后走、官方跳转链接），把"实名登录 + 验证码 + 支付 + 选车次"这件**只能在 12306 官方完成**的事，原样交还给用户——见 §3.5 与附录 A 的合规说明。

---

## 一、新增 / 改动文件总览（基于**实际** Day1/2/3）

### 1.1 新增文件

| 文件 | 作用 | 依赖 |
|------|------|------|
| `agenda/__init__.py` | 子包入口；对外暴露 `build_agenda_report` | —— |
| `agenda/analytics.py` | **纯函数**日程统计：总数、按天/按分类分布、最忙日、相邻紧凑对 | 标准库（`datetime`/`collections`） |
| `agenda/travel.py` | 出行探测（城市词典扫描）+ 车站电报码映射 + **12306 订票计划** + 余票查询 best-effort 跳转 | 标准库（`datetime`/`urllib`） |
| `agenda/briefing.py` | 每日简报：千问（DashScope）生成，**无 key/失败自动降级**为规则模板 | 可选 `openai` + `loguru`（缺失可单测） |
| `agenda/orchestrator.py` | **编排器**：取数 → 三段并装配 → `AgendaReport` | `crud` + 上述三模块 |
| `routes/agenda.py` | 端点 `POST /api/agenda/analyze`（与 `events.py`/`voice.py`/`sse.py` 同级） | `schemas` + `response` + `agenda` |
| `tests/test_day4.py` | 纯函数测试（analytics / travel / briefing 兜底） | 标准库 |
| `frontend/src/components/AgendaPanel.vue` | 抽屉式报告面板：三段展示 + 简报 TTS 播报 + 订票跳转/复制 | Day2 store、Day3 `useSpeech`、dayjs |

### 1.2 改动文件（在既有文件上**增量**）

| 文件 | 改动 |
|------|------|
| `crud.py` | 新增 `get_events_by_range(start, end)`（区间取数；Day1 只有按天/按月/全量） |
| `schemas.py` | 新增请求模型 `AgendaRequest`；新增**文档型**响应模型（`DataAnalysis`/`DailyBriefing`/`BookingPlan`/`AgendaReport`，与 Day1 `RecognizeResponse` 同风格，仅作契约说明） |
| `main.py` | `from routes.agenda import router as agenda_router` + `app.include_router(agenda_router)`（其余 `lifespan`/CORS 不动） |
| `frontend/src/api/`（index.js） | 新增 `analyzeAgenda(payload)`（超时放宽到 60s，简报走 LLM 可能慢） |
| `frontend/src/stores/`（calendar.js） | 新增 `homeCity`/`agendaVisible`/`agendaLoading`/`agendaReport` 与 `openAgenda`/`closeAgenda`/`runAgenda`/`setHomeCity` |
| `frontend/src/App.vue` | 工具栏加「行程安排」按钮（`isBusy`/`agendaLoading` 禁用），挂载 `<AgendaPanel />` |

### 1.3 **不需要**做的（避免误改）

| 误以为要改 | 实际 |
|------------|------|
| 给事件表加"目的城市/时长"字段 | **不需要**。出行靠标题/描述/分类里的城市词探测；时长沿用 Day3 结论（无时长字段，分析以**事件数量/起点间隔**为主，不臆造时长） |
| 新建一套 LLM 客户端 | **复用** `nlp_parser` 的千问范式（同 `base_url`/`qwen-plus`/去 fence 解析）；`agenda/briefing.py` 只是把它**惰性化 + 可降级** |
| 改 `intent.py`/`match_resolver.py`/四意图链路 | **不碰**。Day4 是独立新增的"分析/规划"路由，不进意图识别与增删改查链路 |
| 改 `db/` 同步层或 `routes/sse.py` | **不碰**。Day4 报告是一次性 HTTP 请求，不走本地 IndexedDB 同步、不走 SSE 推送 |
| 加图表库（ECharts 等） | MVP **不加依赖**，`AgendaPanel` 用 Element Plus + 纯 CSS 柱条即可；需要更强可视化时再引（见附录 B） |
| 后端去抓取/代订 12306 | **绝不**。只生成计划 + 跳转，详见 §3.5 / 附录 A |

---

## 二、模块依赖（Day4 增量，挂到既有结构上）

```
main.py
  └── include_router(routes.agenda.router)            ← Day4 唯一注册改动

routes/agenda.py
  └── from agenda import build_agenda_report          ← 子包对外唯一入口
        ├── crud.get_events_by_range(start, end)       ← Day4 新增取数
        ├── agenda.analytics.analyze_range(...)         ← 纯函数
        ├── agenda.briefing.generate_briefing(...)      ← LLM 主 + 模板兜底
        │     └── (可选) 千问范式 OpenAI 客户端（惰性、可降级）
        └── agenda.travel.build_booking_plan(...)
              ├── agenda.travel.detect_trips(...)       ← 城市词典扫描
              └── agenda.travel.leftticket_url(...)     ← best-effort 跳转

前端
  App.vue ──「行程安排」按钮── store.openAgenda() / store.runAgenda(scope)
     └── <AgendaPanel/>（el-drawer）
            ├── 数据分析：统计卡片 + CSS 柱条
            ├── 每日简报：卡片 + useSpeech.speak()（Day3 composables）
            └── 12306 订票计划：行程卡片 + window.open(deeplink) + 复制 + 免责声明
  api.analyzeAgenda → /api/agenda/analyze（拦截器沿用 Day2/Day3）
```

> **依赖单向、可单测**：`agenda.analytics`/`agenda.travel` 只依赖标准库；`agenda.briefing` 把 LLM 收在惰性构造里，缺 key 直接走模板。因此 `tests/test_day4.py` 不装 ASR/LLM/dateparser 也能全绿。

---

## 三、Day4 核心链路

### 3.1 一键分析全链路（端到端）

```
① 用户点「行程安排」
       ↓
② AgendaPanel 打开（store.agendaVisible=true）
   面板头部选范围：今天 / 未来3天 / 未来7天 / 本月（默认未来7天）
   home_city 取 store.homeCity（可在面板里改，localStorage 持久化）
       ↓
③ store.runAgenda({start_date, end_date})
   → api.analyzeAgenda({start_date, end_date, home_city})
   → POST /api/agenda/analyze
       ↓
④ 后端 agenda.build_agenda_report：
   events = crud.get_events_by_range(start, end)
   data_analysis = analytics.analyze_range(events, start, end)        （确定性）
   daily_briefing = briefing.generate_briefing(group_by_day(events))   （LLM/模板）
   booking_plan  = travel.build_booking_plan(events, home_city)        （只规划不代订）
   → ok(AgendaReport)
       ↓
⑤ 前端拿到 report 渲染三段；简报可🔊播报；订票卡片「去 12306 预订」开新页 + 「复制计划」
   （若需要：导出 .md / .ics —— 见附录 B，MVP 用复制即可）
```

### 3.2 数据分析（确定性）

```
analytics.analyze_range(events, start_date, end_date, tight_minutes=30) →
  total_events       范围内事件总数
  days_with_events   有事件的天数
  busiest_day        {date, count}（最忙的一天）
  by_category        {分类: 数量}
  by_day             [{date, count, first, last}]（每天首/末事件时间）
  tight_pairs        [{date, a, a_time, b, b_time, gap_minutes}]（同日相邻起点 < tight_minutes）
  reminders_on       开了提醒的事件数
```

> **为什么放后端算而不是前端？** 一是前端 `monthEvents` 只覆盖"当前视图月"，而分析范围可能跨月（未来7天可能横跨月底）；后端 `get_events_by_range` 一次取齐更准。二是"最忙日/紧凑对"这类逻辑放后端便于被 `test_day4.py` 单测、也便于未来给简报/订票复用同一份口径。
>
> **为什么紧凑对复用 ±窗口思路？** 和 Day3 的冲突判定同源：事件无时长，"挨太近"只能用**起点间隔**衡量。这里把"同日相邻两件起点相差 < 30 分钟"标为紧凑对，供简报提醒"留出路程时间"。

### 3.3 每日简报（LLM 主路径 + 模板兜底）

```
briefing.generate_briefing(by_day) →
  by_day = [{date, weekday, items:[{time,title,category}]}]（含"空天"，便于写"今天没安排"）
       ↓
  有 DASHSCOPE_API_KEY 且调用成功：
     千问把每天事件写成 2–4 句中文简报 + 一条建议 → method="llm"
  无 key / 解析失败 / 超时：
     规则模板（"共 N 个安排：…；相邻较近→留路程时间"）→ method="fallback"
       ↓
  返回 { briefs:[{date, weekday, summary, tips:[...]}], method }
```

> **沿用 Day1 的"LLM 主、规则兜底"哲学**：和 `nlp_parser`/`time_utils` 一样，简报也是"能用大模型就用，用不了不致命"。区别在于 `nlp_parser` 在模块顶部 `os.environ["DASHSCOPE_API_KEY"]` **硬取**（没配会启动即崩）；`agenda/briefing._client()` 改为**惰性 `os.environ.get` + try**，**没配也能跑**（直接模板），这样 Day4 的分析功能在纯离线机器上仍可演示。

### 3.4 12306 订票计划（探测 → 约束 → 跳转/手检兜底）

```
travel.build_booking_plan(events, home_city, transit_buffer=60) →
  ① detect_trips：扫描每个事件的 标题+描述+分类，命中"非 home_city 的已知城市" → 按城市聚合
  ② 对每个目的城市：
       evs 按时间排序，取 first（最早）与 last（最晚）
       去程：必须在 first 事件前 transit_buffer 分钟抵达目的站
              arrive_by = first_dt − 60min；suggest_depart_date = arrive_by 当天
       返程：last 事件后 transit_buffer 分钟再出发（无时长，保守以 last 起点 + buffer 估"最早返程"）
              depart_after = last_dt + 60min
       两程各生成：from/to 站名 + 电报码 + 约束时刻 + 余票查询 deeplink + 手检说明 manual_hint
  ③ 附 disclaimer：只规划不代订、不抓取、不存账号；车站码/链接以现行页面为准、手检兜底
       ↓
  返回 { home_city, transit_buffer_min, trips:[...], disclaimer }
       ↓
  无出行事件 → trips=[] → 前端显示「本时段无需出行」
```

约束语义（举例）：
```
事件：06-03 14:00「上海发布会」，home=北京，buffer=60
去程 → "请在 13:00 前抵达 上海虹桥；建议预订 06-03 当天、13:00 前到达的车次"
       deeplink: 12306 余票查询 北京南→上海虹桥 06-03（best-effort）
       manual_hint: 在 12306 搜 北京南→上海虹桥，乘车日 06-03，选 13:00 前到达车次

事件：06-04 09:30「上海客户拜访」（同城最晚一件）
返程 → "10:30 之后从 上海虹桥 出发返京"
       deeplink: 12306 余票查询 上海虹桥→北京南 06-04
```

### 3.5 关键决策：为什么"只规划不代订"

这是 Day4 最重要的取舍，单列一节说明（详见附录 A）：

- **12306 没有面向第三方的公开下单 API**；购票强制**实名认证 + 登录 + 滑块/点选验证码 + 在线支付**。这些只能在官方渠道由本人完成。
- 第三方**自动抢/代订**属于平台条款与风控明确打击的灰色行为，技术上脆弱、合规上有风险，**不应内置**到产品里。
- 因此 Day4 的职责边界是清晰的：**收集并返回"订票计划数据"**（从哪到哪、几点前到、几点后走、走哪个站、官方跳转），把"挑车次 + 实名 + 验证码 + 支付"原样交还 12306。
- 工程上预留 `TrainSource` 抽象（见 4.3 注释）：若团队将来接入**官方/有授权的合规时刻数据源**，可在不动上层的前提下把"候选车次"填进计划——但**默认实现不抓取、不代订**。

> 一句话：Day4 让用户"知道该订哪趟的范围、一键跳到正确的查询页"，而不是替用户偷偷下单。

---

## 四、后端代码（新增 / 增量）

> **导入约定**：后端以 `calendar_backend/` 为根（`uvicorn main:app` 在此目录启动）。子包内模块互相引用用 `from agenda.xxx import ...`；引用根级模块（`crud`/`schemas`/`response`/`nlp_parser`）直接 `from crud import ...`。

### 4.0 `agenda/__init__.py`（子包入口）

```python
# agenda/__init__.py —— 对外只暴露编排器入口，路由层只 import 这一个
from agenda.orchestrator import build_agenda_report

__all__ = ["build_agenda_report"]
```

---

### 4.1 `crud.py` 增量（区间取数）

```python
# crud.py —— 在 Day1 既有文件上新增（按天/按月/全量已有，补一个按区间）

def get_events_by_range(start_date: str, end_date: str) -> List[Dict]:
    """
    取 [start_date, end_date] 闭区间内的全部事件（含跨月）。

    为什么需要它？
    - Day1 有 get_events_by_date / get_events_by_month / get_all_events，
      但"未来7天"可能横跨月底，按月取会漏；按天取要循环多次。
    - event_date 是 'YYYY-MM-DD' 文本，字典序与时间序一致，BETWEEN 可直接用。
    """
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events WHERE event_date BETWEEN ? AND ? "
            "ORDER BY event_date, event_time",
            (start_date, end_date),
        ).fetchall()
        return [dict(r) for r in rows]
```

---

### 4.2 `agenda/analytics.py`（新增，纯函数）

```python
"""
日程统计（Day4，纯函数，可脱离 DB/LLM 单测）。

输入是 crud 取出的事件 dict 列表；输出是 schemas.DataAnalysis 对应的结构。
事件无时长字段（沿用 Day3 结论），所以统计以"数量 / 起点间隔"为主，不臆造时长。
"""

from datetime import datetime
from collections import Counter, defaultdict
from typing import List, Dict, Any

_DT = "%Y-%m-%d %H:%M"


def _to_dt(e: Dict[str, Any]) -> datetime:
    return datetime.strptime(f"{e['event_date']} {e['event_time']}", _DT)


def analyze_range(
    events: List[Dict[str, Any]],
    start_date: str,
    end_date: str,
    tight_minutes: int = 30,
) -> Dict[str, Any]:
    total = len(events)

    by_cat = Counter((e.get("category") or "default") for e in events)

    by_day_map: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for e in events:
        by_day_map[e["event_date"]].append(e)

    by_day = [
        {
            "date": d,
            "count": len(v),
            "first": min(x["event_time"] for x in v),
            "last": max(x["event_time"] for x in v),
        }
        for d, v in sorted(by_day_map.items())
    ]

    busiest = max(by_day, key=lambda x: x["count"], default=None)

    # 紧凑对：同日相邻两件，起点间隔 0 ≤ gap < tight_minutes
    tight: List[Dict[str, Any]] = []
    for d, v in by_day_map.items():
        s = sorted(v, key=lambda x: x["event_time"])
        for a, b in zip(s, s[1:]):
            try:
                gap = (_to_dt(b) - _to_dt(a)).total_seconds() / 60
            except (ValueError, KeyError):
                continue
            if 0 <= gap < tight_minutes:
                tight.append({
                    "date": d,
                    "a": a["title"], "a_time": a["event_time"],
                    "b": b["title"], "b_time": b["event_time"],
                    "gap_minutes": int(gap),
                })

    reminders_on = sum(1 for e in events if e.get("reminder", 1))

    return {
        "range": {"start_date": start_date, "end_date": end_date},
        "total_events": total,
        "days_with_events": len(by_day_map),
        "busiest_day": ({"date": busiest["date"], "count": busiest["count"]} if busiest else None),
        "by_category": dict(by_cat),
        "by_day": by_day,
        "tight_pairs": tight,
        "reminders_on": reminders_on,
    }
```

---

### 4.3 `agenda/travel.py`（新增，出行探测 + 12306 计划）

```python
"""
出行探测 + 12306 订票计划（Day4）。

边界（重要，见文档 §3.5 / 附录 A）：
- 本模块只【生成计划 + 构造官方跳转】，绝不抓取、不代订、不存账号信息。
- 购票的实名登录 / 验证码 / 支付 / 选车次，全部在 12306 官方渠道由用户本人完成。
- 车站电报码与余票查询 URL 以 12306 现行页面为准；任何 deeplink 都配 manual_hint 兜底。

可扩展点（TrainSource）：
- 若将来接入【官方/有授权的合规时刻数据源】，可在 build_booking_plan 里把"候选车次"
  填进 outbound/return（保持上层不变）。默认实现不接任何抓取源。
"""

from datetime import datetime, timedelta
from urllib.parse import quote
from typing import List, Dict, Any

# 城市 → (主要车站名, 12306 电报码)。示例集，按需扩展。
# 权威清单来自 12306 的 station_name.js，可定期抓取并缓存到本地表，
# 这里内置常用城市仅为开箱即用；命中不到的城市，from/to 站留空并提示用户在 12306 选择。
STATION_MAP: Dict[str, tuple] = {
    "北京": ("北京南", "VNP"),
    "上海": ("上海虹桥", "AOH"),
    "广州": ("广州南", "IZQ"),
    "深圳": ("深圳北", "IOQ"),
    "杭州": ("杭州东", "HGH"),
    "南京": ("南京南", "NKH"),
    "苏州": ("苏州北", "OHH"),
    "成都": ("成都东", "ICW"),
    "重庆": ("重庆北", "CUW"),
    "武汉": ("武汉", "WHN"),
    "长沙": ("长沙南", "CWQ"),
    "西安": ("西安北", "EAY"),
    "天津": ("天津", "TJP"),
    "郑州": ("郑州东", "ZAF"),
    "济南": ("济南西", "JGK"),
    "青岛": ("青岛", "QDK"),
    "合肥": ("合肥南", "ENH"),
    "厦门": ("厦门北", "XKS"),
    "福州": ("福州", "FZS"),
    "南昌": ("南昌西", "NXG"),
}
CITY_NAMES = list(STATION_MAP.keys())

TRANSIT_BUFFER_MIN = 60   # 到站 → 会场缓冲（默认 1 小时）
_DT = "%Y-%m-%d %H:%M"


def _dt(d: str, t: str) -> datetime:
    return datetime.strptime(f"{d} {t}", _DT)


def detect_trips(events: List[Dict[str, Any]], home_city: str) -> Dict[str, List[Dict[str, Any]]]:
    """
    扫描事件的 标题 + 描述 + 分类，命中"非 home_city 的已知城市"即归入该城市行程。
    一个事件只归一个城市（命中即 break），避免重复。
    """
    trips: Dict[str, List[Dict[str, Any]]] = {}
    for e in events:
        text = f"{e.get('title', '')} {e.get('description', '')} {e.get('category', '')}"
        for city in CITY_NAMES:
            if city == home_city:
                continue
            if city in text:
                trips.setdefault(city, []).append(e)
                break
    return trips


def leftticket_url(from_name: str, from_code: str,
                   to_name: str, to_code: str, date: str) -> str:
    """
    构造 12306 余票查询页的 best-effort 跳转链接。
    注意：12306 页面参数格式可能变化，必须以现行页面为准；调用方务必保留 manual_hint 兜底。
    缺电报码时退回 12306 首页（让用户自行检索）。
    """
    if not (from_code and to_code):
        return "https://www.12306.cn/"
    fs = quote(f"{from_name},{from_code}")
    ts = quote(f"{to_name},{to_code}")
    return ("https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc"
            f"&fs={fs}&ts={ts}&date={date}&flag=N,N,Y")


def _station_of(city: str) -> tuple:
    """返回 (站名, 电报码)；未知城市返回带提示的占位。"""
    if city in STATION_MAP:
        return STATION_MAP[city]
    return (f"{city}（请在 12306 选择车站）", "")


def build_booking_plan(events: List[Dict[str, Any]], home_city: str,
                       *, transit_buffer: int = TRANSIT_BUFFER_MIN) -> Dict[str, Any]:
    home_station = _station_of(home_city)
    trips = detect_trips(events, home_city)

    plan: List[Dict[str, Any]] = []
    for city, evs in trips.items():
        evs_sorted = sorted(evs, key=lambda e: (e["event_date"], e["event_time"]))
        first, last = evs_sorted[0], evs_sorted[-1]
        dest_station = _station_of(city)

        # 去程：必须在 first 事件前 buffer 分钟抵达目的站
        arrive_by = _dt(first["event_date"], first["event_time"]) - timedelta(minutes=transit_buffer)
        out_date = arrive_by.strftime("%Y-%m-%d")
        outbound = {
            "from_city": home_city, "from_station": home_station[0], "from_code": home_station[1],
            "to_city": city, "to_station": dest_station[0], "to_code": dest_station[1],
            "arrive_by": arrive_by.strftime(_DT),
            "suggest_depart_date": out_date,
            "anchor_event": {"title": first["title"],
                             "datetime": f'{first["event_date"]} {first["event_time"]}'},
            "deeplink": leftticket_url(home_station[0], home_station[1],
                                       dest_station[0], dest_station[1], out_date),
            "manual_hint": (f'在 12306 搜索 {home_station[0]} → {dest_station[0]}，'
                            f'乘车日期 {out_date}，选 {arrive_by.strftime("%H:%M")} 前到达的车次'),
            "candidate_trains": [],   # 默认不填；接入合规时刻源后可补
        }

        # 返程：last 事件后 buffer 分钟再出发（无时长字段，保守以起点 + buffer 估"最早返程"）
        depart_after = _dt(last["event_date"], last["event_time"]) + timedelta(minutes=transit_buffer)
        ret_date = depart_after.strftime("%Y-%m-%d")
        ret = {
            "from_city": city, "from_station": dest_station[0], "from_code": dest_station[1],
            "to_city": home_city, "to_station": home_station[0], "to_code": home_station[1],
            "depart_after": depart_after.strftime(_DT),
            "suggest_depart_date": ret_date,
            "anchor_event": {"title": last["title"],
                             "datetime": f'{last["event_date"]} {last["event_time"]}'},
            "deeplink": leftticket_url(dest_station[0], dest_station[1],
                                       home_station[0], home_station[1], ret_date),
            "manual_hint": (f'在 12306 搜索 {dest_station[0]} → {home_station[0]}，'
                            f'乘车日期 {ret_date}，选 {depart_after.strftime("%H:%M")} 之后出发的车次'),
            "candidate_trains": [],
        }

        plan.append({
            "destination": city,
            "related_events": [{"title": e["title"], "date": e["event_date"], "time": e["event_time"]}
                               for e in evs_sorted],
            "outbound": outbound,
            "return": ret,
            "notes": "时刻为约束建议（事件无时长字段）；实际车次请在 12306 按约束自行挑选。",
        })

    return {
        "home_city": home_city,
        "transit_buffer_min": transit_buffer,
        "trips": plan,
        "disclaimer": (
            "本计划仅做出行规划与官方跳转，不代订票、不抓取余票、不保存任何账号信息。"
            "实际购票需在 12306 官方渠道完成实名登录、验证码与支付。"
            "车站电报码与跳转链接以 12306 现行页面为准，链接旁附手动检索说明作兜底。"
        ),
    }
```

---

### 4.4 `agenda/briefing.py`（新增，LLM 简报 + 模板兜底）

```python
"""
每日简报（Day4）。

LLM 主路径复用 nlp_parser 的千问范式（DashScope OpenAI 兼容、qwen-plus、去 fence 解析），
但做两点稳健化：
  1. 客户端【惰性构造】：os.environ.get（而非 nlp_parser 的硬取），没配 key 不崩，直接走模板；
  2. 任何异常（无 openai 包 / 超时 / JSON 解析失败）都降级为规则模板（method="fallback"）。
"""

import json
import os
from datetime import datetime
from typing import List, Dict, Any, Optional

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger("briefing")

_SYS = """你是日程简报助手。基于给定的按天分组事件，为每一天写一段 2-4 句的中文简报：
概述当天安排、点出时间紧凑或冲突、给一句可执行的小建议。语气简洁友好，不要编造不存在的事件。
严格输出 JSON 数组（不要 markdown、不要注释）：
[{"date":"YYYY-MM-DD","summary":"...","tips":["..."]}]"""


def _client() -> Optional[Any]:
    key = os.environ.get("DASHSCOPE_API_KEY")
    if not key:
        return None
    try:
        from openai import OpenAI
        return OpenAI(api_key=key,
                      base_url="https://dashscope.aliyuncs.com/compatible-mode/v1")
    except Exception as e:
        logger.warning(f"简报 LLM 客户端不可用，改用模板: {e}")
        return None


def _has_tight(items: List[Dict[str, Any]], minutes: int = 30) -> bool:
    s = sorted(items, key=lambda x: x["time"])
    for a, b in zip(s, s[1:]):
        try:
            ga = datetime.strptime(a["time"], "%H:%M")
            gb = datetime.strptime(b["time"], "%H:%M")
        except ValueError:
            continue
        if 0 <= (gb - ga).total_seconds() / 60 < minutes:
            return True
    return False


def _fallback(by_day: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for d in by_day:
        items = d.get("items", [])
        if not items:
            out.append({"date": d["date"], "weekday": d.get("weekday", ""),
                        "summary": "今天没有安排，可以好好休息或处理积压事项。", "tips": []})
            continue
        head = "、".join(f'{i["time"]}{i["title"]}' for i in items[:3])
        more = f" 等 {len(items)} 项" if len(items) > 3 else ""
        out.append({
            "date": d["date"], "weekday": d.get("weekday", ""),
            "summary": f"共 {len(items)} 个安排：{head}{more}。",
            "tips": (["相邻日程时间较近，记得预留路程时间。"] if _has_tight(items) else []),
        })
    return out


def generate_briefing(by_day: List[Dict[str, Any]],
                      today: Optional[str] = None) -> Dict[str, Any]:
    """
    by_day: [{date, weekday, items:[{time,title,category}]}]（含空天）
    return: { briefs:[{date, weekday, summary, tips:[...]}], method:"llm"|"fallback" }
    """
    today = today or datetime.now().strftime("%Y-%m-%d")
    client = _client()
    if client is None:
        return {"briefs": _fallback(by_day), "method": "fallback"}

    try:
        resp = client.chat.completions.create(
            model="qwen-plus",
            max_tokens=900,
            messages=[
                {"role": "system", "content": _SYS},
                {"role": "user", "content": json.dumps({"today": today, "days": by_day},
                                                        ensure_ascii=False)},
            ],
        )
        raw = resp.choices[0].message.content.strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        arr = json.loads(raw.strip())

        # 用 by_day 的 weekday 回填，确保前端能显示星期
        wmap = {d["date"]: d.get("weekday", "") for d in by_day}
        for b in arr:
            b.setdefault("tips", [])
            b["weekday"] = wmap.get(b.get("date"), "")
        logger.info(f"简报 LLM 生成 {len(arr)} 天")
        return {"briefs": arr, "method": "llm"}
    except Exception as e:
        logger.warning(f"简报 LLM 失败，降级模板: {e}")
        return {"briefs": _fallback(by_day), "method": "fallback"}
```

---

### 4.5 `agenda/orchestrator.py`（新增，编排器）

```python
"""
行程分析编排器（Day4）。

把"取数 → 三段（数据分析 / 每日简报 / 12306 订票计划） → 装配"收在一处，
端点只管把请求参数透传进来。范围/家乡城市/分段都可缺省。

导入说明：本模块在 agenda 子包内，引用同包模块用 from agenda.xxx；引用根级 crud 直接 import。
"""

from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any

from crud import get_events_by_range
from agenda.analytics import analyze_range
from agenda.briefing import generate_briefing
from agenda.travel import build_booking_plan

_WEEKDAY = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]

DEFAULT_DAYS = 7
DEFAULT_HOME_CITY = "北京"          # 无设置时的兜底；前端会带上 store.homeCity
ALL_SECTIONS = ("analysis", "briefing", "booking")


def _default_range():
    today = datetime.now().date()
    return (today.strftime("%Y-%m-%d"),
            (today + timedelta(days=DEFAULT_DAYS - 1)).strftime("%Y-%m-%d"))


def _group_by_day(events: List[Dict[str, Any]], start: str, end: str) -> List[Dict[str, Any]]:
    """生成连续日期桶（含空天），便于简报写"今天没安排"。"""
    s = datetime.strptime(start, "%Y-%m-%d").date()
    e = datetime.strptime(end, "%Y-%m-%d").date()
    buckets: Dict[str, Dict[str, Any]] = {}
    cur = s
    while cur <= e:
        ds = cur.strftime("%Y-%m-%d")
        buckets[ds] = {"date": ds, "weekday": _WEEKDAY[cur.weekday()], "items": []}
        cur += timedelta(days=1)
    for ev in sorted(events, key=lambda x: (x["event_date"], x["event_time"])):
        if ev["event_date"] in buckets:
            buckets[ev["event_date"]]["items"].append({
                "time": ev["event_time"], "title": ev["title"],
                "category": ev.get("category", "default"),
            })
    return [buckets[k] for k in sorted(buckets)]


def build_agenda_report(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    home_city: Optional[str] = None,
    sections: Optional[List[str]] = None,
) -> Dict[str, Any]:
    d_start, d_end = _default_range()
    start_date = start_date or d_start
    end_date = end_date or d_end
    home_city = (home_city or DEFAULT_HOME_CITY).strip()
    want = set(sections) if sections else set(ALL_SECTIONS)

    events = get_events_by_range(start_date, end_date)

    report: Dict[str, Any] = {
        "scope": {"start_date": start_date, "end_date": end_date},
        "home_city": home_city,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    if "analysis" in want:
        report["data_analysis"] = analyze_range(events, start_date, end_date)
    if "briefing" in want:
        report["daily_briefing"] = generate_briefing(_group_by_day(events, start_date, end_date))
    if "booking" in want:
        report["booking_plan"] = build_booking_plan(events, home_city)
    return report
```

---

### 4.6 `schemas.py` 增量（请求模型 + 文档型响应模型）

```python
# schemas.py —— Day4 新增（追加到既有 schemas，不动 Day1 既有模型）

from typing import Optional, List, Dict
from pydantic import BaseModel, Field


# ── 请求 ────────────────────────────────────────────────────────────
class AgendaRequest(BaseModel):
    """POST /api/agenda/analyze 请求体；全部可缺省（后端有兜底范围/城市）。"""
    start_date: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date:   Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    home_city:  Optional[str] = Field(None, max_length=20)
    sections:   Optional[List[str]] = None    # 子集：["analysis","briefing","booking"]


# ── 响应（文档型，仅说明 data 结构；路由实际返回 dict，风格同 Day1 RecognizeResponse）──
class DataAnalysis(BaseModel):
    range:            Dict[str, Optional[str]]
    total_events:     int
    days_with_events: int
    busiest_day:      Optional[Dict]            # {date, count} | None
    by_category:      Dict[str, int]
    by_day:           List[Dict]                # [{date, count, first, last}]
    tight_pairs:      List[Dict]                # [{date, a, a_time, b, b_time, gap_minutes}]
    reminders_on:     int

class DayBrief(BaseModel):
    date:    str
    weekday: str
    summary: str
    tips:    List[str] = []

class DailyBriefing(BaseModel):
    briefs: List[DayBrief]
    method: str                                 # "llm" | "fallback"

class BookingLeg(BaseModel):
    from_city: str; from_station: str; from_code: str
    to_city:   str; to_station:   str; to_code:   str
    arrive_by:    Optional[str] = None          # 去程：几点前到
    depart_after: Optional[str] = None          # 返程：几点后走
    suggest_depart_date: str
    anchor_event: Dict
    deeplink:     str
    manual_hint:  str
    candidate_trains: List[Dict] = []

class BookingTrip(BaseModel):
    destination:    str
    related_events: List[Dict]
    outbound:       BookingLeg
    return_:        Optional[BookingLeg] = Field(None, alias="return")
    notes:          str

class BookingPlan(BaseModel):
    home_city:          str
    transit_buffer_min: int
    trips:              List[BookingTrip]
    disclaimer:         str

class AgendaReport(BaseModel):
    """/api/agenda/analyze 的 data 字段。"""
    scope:         Dict[str, str]
    home_city:     str
    generated_at:  str
    data_analysis: Optional[DataAnalysis] = None
    daily_briefing: Optional[DailyBriefing] = None
    booking_plan:  Optional[BookingPlan] = None
```

---

### 4.7 `routes/agenda.py`（新增端点）

```python
# routes/agenda.py —— 与 routes/events.py / routes/voice.py / routes/sse.py 同级

from fastapi import APIRouter
from schemas import AgendaRequest
from response import ok
from agenda import build_agenda_report      # 子包对外唯一入口（agenda/__init__.py 暴露）

router = APIRouter(prefix="/api/agenda", tags=["行程分析"])


@router.post("/analyze")
def analyze(body: AgendaRequest):
    """
    一键 AI 日程分析。返回 data = AgendaReport：
      data_analysis   确定性统计
      daily_briefing  每日简报（method=llm/fallback）
      booking_plan    12306 订票计划（只规划不代订）

    sections 可选传子集只算其中几段（如只要简报）。
    """
    report = build_agenda_report(
        start_date=body.start_date,
        end_date=body.end_date,
        home_city=body.home_city,
        sections=body.sections,
    )
    return ok(report)
```

> **`response` 模块约定**：沿用 Day1 既有 `response.ok/fail`（返回 `{status,message,data}` 信封）。若你的项目里 `ok` 定义在别的模块名（如 `utils/response.py`），把 `from response import ok` 换成对应路径即可——其余不变。

---

### 4.8 `main.py` 增量（注册路由）

```python
# main.py —— 在 Day1/Day3 既有基础上，仅加一行注册

from routes.agenda import router as agenda_router    # Day4 新增
# ……Day1/Day3 既有 import（routes.events / routes.voice / routes.sse 等）不动……

# ……app = FastAPI(...) / add_middleware(CORS) / 既有 include_router 不动……
app.include_router(agenda_router)                     # Day4 新增
```

> `lifespan`（`db.init_db` + Day3 的 reminder/SSE 启停）、CORS、其余路由全部保持不变。

---

## 五、前端代码（新增 / 增量，沿用 Day2/Day3 约定）

> **导入约定**：前端以 `frontend/src/` 为根，沿用项目既有别名 `@ → src`。API 在 `@/api`，store 在 `@/stores/calendar`，组合式在 `@/composables/*`，组件在 `@/components/*`。

### 5.1 `src/api/index.js` 增量

```javascript
// src/api/index.js —— 在 Day2/Day3 既有基础上新增（http 为既有 axios 实例）

/**
 * 一键行程分析。
 * payload: { start_date?, end_date?, home_city?, sections? }
 * 响应 data = AgendaReport（见后端 schemas）。
 * 超时放宽到 60s：简报走 LLM，跨多天可能较慢；纯离线（无 key）会走模板，很快。
 */
export const analyzeAgenda = (payload = {}) =>
  http.post('/agenda/analyze', payload, { timeout: 60000 })
```

> 拦截器沿用 Day2/Day3：`{status:'error'}` 自动 toast、409 放行交 `EventForm`。Agenda 不涉及 409。

### 5.2 `src/stores/calendar.js` 增量

```javascript
// src/stores/calendar.js —— 在 Day2/Day3 既有 store 上增量
import { analyzeAgenda } from '@/api'

export const useCalendarStore = defineStore('calendar', {
  state: () => ({
    // ……Day2/Day3 既有字段不变（含 voiceState、reminders 等）……

    // ---- [Day4] 行程分析 ----
    homeCity: (typeof localStorage !== 'undefined' && localStorage.getItem('homeCity')) || '北京',
    agendaVisible: false,
    agendaLoading: false,
    agendaReport: null,
  }),

  // getters：isBusy / eventCountMap 保持不变

  actions: {
    // ……Day2/Day3 既有 actions 不变……

    // ---- [Day4] ----
    setHomeCity(city) {
      this.homeCity = (city || '').trim() || '北京'
      try { localStorage.setItem('homeCity', this.homeCity) } catch { /* 隐私模式忽略 */ }
    },

    openAgenda() { this.agendaVisible = true },
    closeAgenda() { this.agendaVisible = false },

    /** 拉取一份报告；范围由调用方（面板）算好传入，缺省时后端按未来7天兜底 */
    async runAgenda({ start_date, end_date } = {}) {
      this.agendaLoading = true
      try {
        const res = await analyzeAgenda({ start_date, end_date, home_city: this.homeCity })
        this.agendaReport = res.data
      } catch {
        // 拦截器已 toast；保留上一次报告，避免面板闪空
      } finally {
        this.agendaLoading = false
      }
    },
  },
})
```

> **为什么 `homeCity` 用 localStorage？** 这是真实 Vue 应用（非 Claude 内的 Artifact），localStorage 可用，能在刷新后记住家乡城市，省去每次重填。若部署到隐私模式被禁用，`try/catch` 兜底，功能不受影响。注意这与 `frontend/src/db/`（IndexedDB 离线同步）是两套独立存储，Day4 只用 localStorage 存一个城市字符串，不进 IndexedDB 同步链路。

### 5.3 `src/components/AgendaPanel.vue`（新增）

```vue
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
    size="460px"
    @close="store.closeAgenda"
  >
    <!-- 头部：范围 + 家乡城市 -->
    <div class="agenda-toolbar">
      <el-radio-group v-model="scope" size="small" @change="run">
        <el-radio-button label="today">今天</el-radio-button>
        <el-radio-button label="3d">未来3天</el-radio-button>
        <el-radio-button label="7d">未来7天</el-radio-button>
        <el-radio-button label="month">本月</el-radio-button>
      </el-radio-group>

      <div class="home-city">
        出发城市
        <el-input
          v-model="homeCityInput"
          size="small"
          style="width: 110px"
          placeholder="如 北京"
          @change="onHomeCityChange"
        />
      </div>
    </div>

    <div v-loading="store.agendaLoading" class="agenda-body">
      <template v-if="report">
        <!-- ① 数据分析 -->
        <section class="agenda-section">
          <h3>📊 数据分析</h3>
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
        <section class="agenda-section">
          <div class="sec-head">
            <h3>📝 每日简报</h3>
            <el-tag size="small" :type="brief.method === 'llm' ? 'success' : 'info'">
              {{ brief.method === 'llm' ? 'AI 生成' : '本地生成' }}
            </el-tag>
          </div>
          <div v-for="b in brief.briefs" :key="b.date" class="brief-card">
            <div class="brief-date">
              {{ mmdd(b.date) }} {{ b.weekday }}
              <el-button text :icon="Microphone" size="small"
                         @click="speakBrief(b)" title="播报">播报</el-button>
            </div>
            <p class="brief-summary">{{ b.summary }}</p>
            <p v-for="(tip, i) in b.tips" :key="i" class="brief-tip">💡 {{ tip }}</p>
          </div>
        </section>

        <!-- ③ 12306 订票计划 -->
        <section class="agenda-section">
          <h3>🚆 12306 订票计划</h3>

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
                  <el-button size="small" :icon="CopyDocument" @click="copyLeg(t, t.outbound, '去程')">复制</el-button>
                </div>
              </div>

              <div class="leg" v-if="t.return">
                <div class="leg-head">返程 · {{ t.return.suggest_depart_date }}</div>
                <div class="leg-route">{{ t.return.from_station }} → {{ t.return.to_station }}</div>
                <div class="leg-cons"><b>{{ hhmm(t.return.depart_after) }}</b> 之后出发（「{{ t.return.anchor_event.title }}」结束后）</div>
                <div class="leg-actions">
                  <el-button type="primary" size="small" @click="go(t.return.deeplink)">去 12306 预订</el-button>
                  <el-button size="small" :icon="CopyDocument" @click="copyLeg(t, t.return, '返程')">复制</el-button>
                </div>
              </div>

              <div class="trip-note">{{ t.notes }}</div>
            </div>

            <el-alert type="info" :closable="false" :title="plan.disclaimer" style="margin-top: 10px" />
          </template>
        </section>
      </template>

      <el-empty v-else-if="!store.agendaLoading" description="选择范围后开始分析" />
    </div>
  </el-drawer>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import dayjs from 'dayjs'
import { ElMessage } from 'element-plus'
import { Microphone, CopyDocument } from '@element-plus/icons-vue'
import { useCalendarStore } from '@/stores/calendar'
import { useSpeech } from '@/composables/useSpeech'   // Day3

const store = useCalendarStore()
const { speak } = useSpeech()

const scope = ref('7d')
const homeCityInput = ref(store.homeCity)

const report = computed(() => store.agendaReport)
const a     = computed(() => report.value?.data_analysis  || {})
const brief = computed(() => report.value?.daily_briefing || { briefs: [], method: 'fallback' })
const plan  = computed(() => report.value?.booking_plan   || { trips: [], disclaimer: '' })

const catEntries = computed(() => Object.entries(a.value.by_category || {}))
const maxCat = computed(() => Math.max(1, ...catEntries.value.map(([, n]) => n)))
const pct = (n) => `${Math.round((n / maxCat.value) * 100)}%`

const mmdd = (d) => (d ? dayjs(d).format('M月D日') : '')
const hhmm = (dt) => (dt ? dt.slice(11, 16) : '')   // "YYYY-MM-DD HH:MM" → "HH:MM"

function rangeOf(s) {
  const t = dayjs()
  if (s === 'today') return [t.format('YYYY-MM-DD'), t.format('YYYY-MM-DD')]
  if (s === '3d')    return [t.format('YYYY-MM-DD'), t.add(2, 'day').format('YYYY-MM-DD')]
  if (s === 'month') return [t.startOf('month').format('YYYY-MM-DD'), t.endOf('month').format('YYYY-MM-DD')]
  return [t.format('YYYY-MM-DD'), t.add(6, 'day').format('YYYY-MM-DD')]   // 7d
}

function run() {
  const [start_date, end_date] = rangeOf(scope.value)
  store.runAgenda({ start_date, end_date })
}

function onHomeCityChange() {
  store.setHomeCity(homeCityInput.value)
  run()   // 改出发城市后重算订票计划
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

// 抽屉首次打开自动跑一次（默认未来7天）
watch(() => store.agendaVisible, (v) => {
  if (v && !store.agendaReport) run()
})
</script>

<style scoped>
.agenda-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 14px; flex-wrap: wrap; }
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
</style>
```

### 5.4 `src/App.vue` 增量（按钮 + 挂载）

```vue
<!-- src/App.vue —— 在 Day2/Day3 既有布局上增量 -->
<template>
  <!-- ……既有头部 / 工具栏…… -->
  <div class="toolbar">
    <!-- 既有 VoiceButton 等 -->
    <VoiceButton />

    <!-- [Day4] 行程安排按钮：忙碌或分析中禁用 -->
    <el-button
      type="primary" plain :icon="Guide"
      :disabled="store.isBusy || store.agendaLoading"
      :loading="store.agendaLoading"
      @click="store.openAgenda"
    >
      行程安排
    </el-button>
  </div>

  <!-- ……既有 CalendarGrid / EventList / EventForm / RecognitionConfirm / BatchConfirmDialog / SearchBox…… -->

  <!-- [Day4] 行程分析抽屉 -->
  <AgendaPanel />
</template>

<script setup>
import { onMounted } from 'vue'
import { Guide } from '@element-plus/icons-vue'
import { useCalendarStore } from '@/stores/calendar'
import { useReminder } from '@/composables/useReminder'      // Day3（SSE）
import AgendaPanel from '@/components/AgendaPanel.vue'        // Day4

const store = useCalendarStore()

onMounted(() => {
  store.fetchDayEvents(store.selectedDate)
  store.fetchMonthEvents()
  if ('Notification' in window && Notification.permission === 'default') {
    Notification.requestPermission().catch(() => {})
  }
})

useReminder()   // Day3：SSE 长连接（对接 routes/sse.py）
</script>
```

> 其余 Day2/Day3 布局、`VoiceButton`、`EventForm`、提醒链路保持不动。`行程安排` 按钮只在 `isBusy`（录音/识别/确认中）或 `agendaLoading` 时禁用，避免与语音交互打架。

---

## 六、逻辑测试 `tests/test_day4.py`（纯函数，可直接 `python3` 运行）

```python
# tests/test_day4.py —— 在 calendar_backend/tests/ 下；从 agenda 子包导入被测纯函数。
import sys, os
# 把 calendar_backend/（tests 的上一级）加进 sys.path，便于 import agenda.* 与 crud
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_p = _f = 0
def check(name, cond):
    global _p, _f
    if cond: _p += 1; print(f"  ✓ {name}")
    else:    _f += 1; print(f"  ✗ {name}")

from agenda.analytics import analyze_range
from agenda.travel import detect_trips, build_booking_plan, leftticket_url
from agenda.briefing import _fallback, _has_tight

EV = [
    {"id": 1, "title": "周会",          "event_date": "2026-06-01", "event_time": "10:00", "category": "工作", "reminder": 1, "description": ""},
    {"id": 2, "title": "客户电话",      "event_date": "2026-06-01", "event_time": "10:20", "category": "工作", "reminder": 1, "description": ""},
    {"id": 3, "title": "去上海参加发布会", "event_date": "2026-06-03", "event_time": "14:00", "category": "出差", "reminder": 1, "description": "上海"},
    {"id": 4, "title": "上海客户拜访",   "event_date": "2026-06-04", "event_time": "09:30", "category": "出差", "reminder": 0, "description": ""},
]

print("[analytics] 数据分析")
a = analyze_range(EV, "2026-06-01", "2026-06-07")
check("总数=4", a["total_events"] == 4)
check("有事件的天=3", a["days_with_events"] == 3)
check("最忙=06-01(2)", a["busiest_day"]["date"] == "2026-06-01" and a["busiest_day"]["count"] == 2)
check("紧凑对=1 且间隔20", len(a["tight_pairs"]) == 1 and a["tight_pairs"][0]["gap_minutes"] == 20)
check("分类统计 工作2/出差2", a["by_category"].get("工作") == 2 and a["by_category"].get("出差") == 2)
check("开提醒=3", a["reminders_on"] == 3)
check("06-01 首/末时间", a["by_day"][0]["first"] == "10:00" and a["by_day"][0]["last"] == "10:20")
empty = analyze_range([], "2026-06-01", "2026-06-07")
check("空数据不报错且全0", empty["total_events"] == 0 and empty["busiest_day"] is None)

print("\n[travel] 出行探测")
trips = detect_trips(EV, "北京")
check("识别到上海行程", "上海" in trips and len(trips["上海"]) == 2)
check("home=上海时不识别上海", "上海" not in detect_trips(EV, "上海"))
check("纯本地事件无行程", detect_trips(EV[:2], "北京") == {})

print("\n[travel] 订票计划")
plan = build_booking_plan(EV, "北京")
check("仅一条行程", len(plan["trips"]) == 1)
t = plan["trips"][0]
check("目的=上海", t["destination"] == "上海")
check("去程：13:00 前到（14:00-60min）", t["outbound"]["arrive_by"].endswith("13:00"))
check("去程日期=06-03", t["outbound"]["suggest_depart_date"] == "2026-06-03")
check("去程站 北京南→上海虹桥", t["outbound"]["from_station"] == "北京南" and t["outbound"]["to_station"] == "上海虹桥")
check("返程：10:30 后走（09:30+60min）", t["return"]["depart_after"].endswith("10:30"))
check("返程日期=06-04", t["return"]["suggest_depart_date"] == "2026-06-04")
check("deeplink 携带日期", "date=2026-06-03" in t["outbound"]["deeplink"])
check("含免责声明", "不代订票" in plan["disclaimer"])
check("默认不填候选车次", t["outbound"]["candidate_trains"] == [])
check("未知城市退回首页", leftticket_url("某地", "", "另地", "", "2026-06-03") == "https://www.12306.cn/")
no_trip = build_booking_plan(EV[:2], "北京")
check("无出行→空计划", no_trip["trips"] == [])

print("\n[briefing] 简报兜底")
bd = [
    {"date": "2026-06-01", "weekday": "星期一", "items": [
        {"time": "10:00", "title": "周会", "category": "工作"},
        {"time": "10:20", "title": "客户电话", "category": "工作"}]},
    {"date": "2026-06-02", "weekday": "星期二", "items": []},
]
fb = _fallback(bd)
check("两天简报", len(fb) == 2)
check("空天文案含'没有安排'", "没有安排" in fb[1]["summary"])
check("有事天含数量", "共 2 个安排" in fb[0]["summary"])
check("紧凑→tips 非空", len(fb[0]["tips"]) == 1)
check("_has_tight=True", _has_tight(bd[0]["items"]) is True)
check("_has_tight 单件=False", _has_tight([{"time": "10:00", "title": "x"}]) is False)

print("\n" + "=" * 40)
print(f"结果: {_p} 通过, {_f} 失败")
sys.exit(1 if _f else 0)
```

运行：

```bash
cd calendar_backend
python3 tests/test_day4.py
# 结果: 29 通过, 0 失败   （不依赖 ASR/LLM/dateparser，纯函数即可全绿）
```

> **关于 import 路径**：测试通过 `sys.path.insert(..., calendar_backend/)` 让 `from agenda.xxx import ...` 与 `from crud import ...` 都能解析（和后端运行时同一套根）。若你的 `tests/` 里已有 `conftest.py` 统一加根，可删掉这行。

---

## 七、启动与验证

### 7.1 启动（沿用 Day1–3，无新依赖）

```bash
# 后端
cd calendar_backend
pip install -r requirements.txt          # Day4 不新增依赖
export DASHSCOPE_API_KEY=sk-...           # 配了 → 简报走 LLM；不配 → 简报走模板，其余照常
uvicorn main:app --reload --port 8000

# 前端
cd frontend && npm install && npm run dev
```

> Swagger（`/docs`）相比 Day3 应多出一个 `POST /api/agenda/analyze`（tag：行程分析）。

### 7.2 接口验证

```bash
BASE=http://127.0.0.1:8000/api

# 造点数据：本地两件 + 异地出差两件
curl -s -X POST "$BASE/events" -H "Content-Type: application/json" \
  -d '{"title":"周会","event_date":"2026-06-01","event_time":"10:00","category":"工作"}' | jq .
curl -s -X POST "$BASE/events?force=true" -H "Content-Type: application/json" \
  -d '{"title":"客户电话","event_date":"2026-06-01","event_time":"10:20","category":"工作"}' | jq .
curl -s -X POST "$BASE/events" -H "Content-Type: application/json" \
  -d '{"title":"去上海参加发布会","event_date":"2026-06-03","event_time":"14:00","category":"出差","description":"上海"}' | jq .
curl -s -X POST "$BASE/events" -H "Content-Type: application/json" \
  -d '{"title":"上海客户拜访","event_date":"2026-06-04","event_time":"09:30","category":"出差"}' | jq .

# 一键分析（默认未来7天；这里显式给范围与出发城市）
curl -s -X POST "$BASE/agenda/analyze" -H "Content-Type: application/json" \
  -d '{"start_date":"2026-06-01","end_date":"2026-06-07","home_city":"北京"}' | jq .

# 期望 data 含三段：
#   data_analysis.total_events=4，busiest_day=06-01，tight_pairs 含 10:00/10:20
#   daily_briefing.method = "llm"（配了 key）或 "fallback"（没配）
#   booking_plan.trips[0].destination="上海"，去程"13:00 前到"，返程"10:30 后走"

# 只要简报（sections 子集）
curl -s -X POST "$BASE/agenda/analyze" -H "Content-Type: application/json" \
  -d '{"sections":["briefing"]}' | jq '.data | keys'
# 期望：["daily_briefing", "generated_at", "home_city", "scope"]
```

### 7.3 前端验证（端到端）

```
1. 页面右上工具栏出现「行程安排」按钮（语音录音/识别中时变灰）
2. 点击 → 右侧抽屉滑出，默认按"未来7天"自动分析，显示加载态
3. 三段渲染：
   📊 数据分析：4 事件 / 3 天有安排 / 最忙 6月1日(2) / 紧凑提示 10:00周会→10:20客户电话
   📝 每日简报：每天一张卡片，可点「播报」听到中文 TTS（Day3 useSpeech）
   🚆 12306 订票计划：上海卡片
        去程 06-03 北京南→上海虹桥（13:00 前到）
        返程 06-04 上海虹桥→北京南（10:30 后走）
        「去 12306 预订」开官方页；「复制」把计划文本拷到剪贴板；底部常驻免责声明
4. 切「今天/未来3天/本月」→ 重新分析
5. 改"出发城市"为"上海"→ 上海事件不再算作出行，订票区显示「本时段无需出行」
```

### 7.4 健壮性自测

| 场景 | 期望 |
|------|------|
| 未配 `DASHSCOPE_API_KEY` | 简报 `method="fallback"`，三段照常返回，不报错 |
| 范围内无任何事件 | 数据分析全 0、简报全是"没有安排"、订票区空 |
| 范围跨月（如月底 +7 天） | `get_events_by_range` 用 BETWEEN，跨月不漏 |
| 出发城市不在内置表 | from 站显示"XX（请在 12306 选择车站）"，deeplink 退回 12306 首页，manual_hint 仍给检索说明 |
| 同城多件出差 | 去程锚最早一件、返程锚最晚一件，只生成一条往返计划 |
| 剪贴板被禁用 | 复制失败 toast 提示手动选择，不抛错 |

---

## 八、接口速查（Day4 增量）

| 方法 | 路径 | 用途 | data 结构 |
|------|------|------|-----------|
| POST | `/api/agenda/analyze` | 一键 AI 日程分析 | `AgendaReport`：`{scope, home_city, generated_at, data_analysis?, daily_briefing?, booking_plan?}` |

请求体 `AgendaRequest`：

```json
{
  "start_date": "2026-06-01",   // 可省，默认今天
  "end_date":   "2026-06-07",   // 可省，默认今天+6
  "home_city":  "北京",          // 可省，默认按前端 store.homeCity
  "sections":   ["analysis", "briefing", "booking"]   // 可省，默认三段全算
}
```

`booking_plan` 片段示例：

```json
{
  "home_city": "北京",
  "transit_buffer_min": 60,
  "trips": [{
    "destination": "上海",
    "outbound": {
      "from_station": "北京南", "to_station": "上海虹桥",
      "arrive_by": "2026-06-03 13:00", "suggest_depart_date": "2026-06-03",
      "deeplink": "https://kyfw.12306.cn/otn/leftTicket/init?...&date=2026-06-03&...",
      "manual_hint": "在 12306 搜索 北京南 → 上海虹桥，乘车日期 2026-06-03，选 13:00 前到达的车次"
    },
    "return": { "from_station": "上海虹桥", "to_station": "北京南",
                "depart_after": "2026-06-04 10:30", "suggest_depart_date": "2026-06-04", "...": "..." },
    "notes": "时刻为约束建议（事件无时长字段）；实际车次请在 12306 按约束自行挑选。"
  }],
  "disclaimer": "本计划仅做出行规划与官方跳转，不代订票、不抓取余票、不保存任何账号信息……"
}
```

---

## 九、Day4 完成标志

- `/docs` 多出 `POST /api/agenda/analyze`（tag：行程分析）。
- `curl /api/agenda/analyze` 返回三段：`data_analysis` 计数/最忙日/紧凑对正确；`daily_briefing` 配 key 走 `llm`、没配走 `fallback`；`booking_plan` 对异地事件给出"几点前到 / 几点后走 + 站名 + 跳转 + 手检说明"。
- 前端「行程安排」按钮 → 抽屉三段渲染；简报可 TTS 播报；订票卡片「去 12306 预订」跳官方页、「复制」可复制；底部常驻免责声明；改出发城市/范围会重算。
- `python3 tests/test_day4.py` → **全绿**（纯函数，不依赖 ASR/LLM/dateparser）。
- Day1–3 既有能力**全部回归通过**：手动 CRUD、语音四意图、到点提醒（SSE）、防冲突，均不受影响（Day4 只新增一个路由 + 一个子包 + 一个抽屉，未触碰既有链路、未碰 `intent.py`/`db/`/`routes/sse.py`）。

至此，声行从「增删改查 + 语音四意图 + 到点提醒 + 防冲突」再进一步，拥有**「一键把日程喂给 AI，拿回数据分析 + 每日简报 + 12306 订票计划」**的行程规划闭环。

---

## 附录 A：设计决策与合规说明（12306）

**A.1 为什么"只规划不代订"——这是产品边界，不是偷懒**

- **没有公开下单 API**：12306 是中国铁路唯一官方售票平台，不向第三方开放下单接口。
- **购票强约束**：实名认证、登录、滑块/点选验证码、在线支付——这些**只能由本人在官方渠道完成**，第三方无法（也不应）代为持有凭证。
- **自动抢/代订是灰色行为**：平台条款与风控明确打击，技术上脆弱、合规上有风险。把它内置进产品，会让用户与产品都暴露在风险里。
- **因此 Day4 的职责是"收集并返回订票计划数据 + 一键跳官方"**：算清楚"从哪到哪、几点前到、几点后走、走哪个站"，把跳转链接和手检说明交给用户，购票动作留在 12306。这既有用（省去用户自己推算赶车时间），又守住了边界。

**A.2 deeplink 的态度：best-effort + 必备兜底**

- 余票查询 URL 的参数格式可能随 12306 页面调整，**以现行页面为准**；因此每个跳转都**强制配 `manual_hint`**（"在 12306 搜 A→B，乘车日 D，选某时刻前/后的车次"），即使链接失效，用户照说明也能查到。

**A.3 车站电报码表的来源**

- `agenda/travel.STATION_MAP` 内置常用城市仅为开箱即用；**权威清单**应从 12306 公布的车站名→电报码数据（`station_name.js`）抓取并**缓存到本地表**，定期更新；命中不到的城市，from/to 站留空 + 提示用户在 12306 选择，不影响其它段。

**A.4 时长缺失下的约束语义**

- 沿用 Day3 结论：事件**无时长字段**。所以去程锚"最早一件事件前 60 分钟到"、返程锚"最晚一件事件起点后 60 分钟走"——这是**保守、可解释**的近似。引入"时长"字段后（见附录 B），返程可改为"末件**结束**后再出发"，更精确。

**A.5 简报为何确定性兜底**

- 与 `nlp_parser` 同源：LLM 提升体验但不应是单点。`agenda/briefing` 把客户端**惰性化 + 全异常降级**，保证"没网/没 key/超时"也能给出一份模板简报，分析功能始终可用。
- 订票计划的输入（目的城市、锚点事件）**全部确定性**（城市词典 + 事件时间），**不让 LLM 直接产出可执行的购票参数**，避免"幻觉出一个不存在的车次/站"。LLM 只负责把简报写得像人话。

---

## 附录 B：后续（Day5+）展望

- **第五意图：12306 火车信息查询**：把"查火车"接进 `intent.py`/`nlp_parser` 的意图识别（四意图→五意图），命中后走单独的查询模块抓真实车次/余票/经停/换乘——仍**只查询、只跳转、不代订**（这是 Day4 `candidate_trains` 占位真正落地的第一步）。
- **事件加"时长/地点"字段**：返程锚改为"末件结束后出发"；冲突判定（Day3）从 ±30 分钟粗判升级为真正区间重叠；订票约束更精确。
- **出行探测增强**：在确定性城市词典之上，加一层**可选 LLM 抽取**（"下周三去上海开会"→目的=上海、截止=事件时间），但抽取结果仍须落在车站表里、且**经用户确认**才进计划，守住"不幻觉购票参数"。
- **候选车次（需合规数据源）**：若接入官方/有授权的时刻数据，通过 `agenda.travel.TrainSource` 抽象把 `candidate_trains` 填进去（保持上层不变），仍只展示+跳转、不代订。
- **报告导出**：把 `AgendaReport` 导出为 `.md`（简报）或 `.ics`（把出行约束作为待办/行程写进日历）。
- **可视化升级**：数据分析段在需要时引入 ECharts（按天热力、分类饼图），替换当前纯 CSS 柱条。
