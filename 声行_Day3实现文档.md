# Day3 实现文档（提醒推送 + 防冲突 + 打磨）

> 📌 **历史实现留档**：本文记录 Day3 的提醒、冲突检测与打磨过程；当前提醒同时包含本地扫描、SSE 与安心模式重复提醒，语音链路也已升级。现状以 [README.md](README.md) 和源码为准。

> **范围**：在 Day1（完整后端）、Day2（完整前端）跑通的基础上，补齐
> **定时提醒端到端（SSE 接入前端）+ 防冲突 + 浏览器播报/移动端/离线打磨**，
> 并修复 Day1/Day2 遗留的两处后台隐患（SSE 线程安全、提醒漏报/重复/炸历史）。
>
> **前置条件**
> - Day1 后端全部 API 可用（`/api/voice/recognize`、`/api/voice/parse`、`/api/events`、`/sse/reminders` curl 验证通过）
> - Day2 前端手动 CRUD + 语音四意图（add/query/delete/update）已端到端跑通
>
> **产出**
> - 上午：提醒链路打通（后台 `select_due` → 线程安全 SSE → 前端 `EventSource` → 系统通知 + 应用内通知 + 浏览器播报）；防冲突（创建/修改命中 409，确认后 `force` 放行）
> - 下午：浏览器 TTS、移动端适配、离线缓存（可选）；逻辑测试 40 条全绿
>
> ---
>
> **重要：本文已按「实际的 Day1 / Day2」重新对齐**
>
> 早期 Day3 草稿基于一版较旧的计划（认为 Day1=数据+时间、Day2=录音+Whisper，语音走新的 `/api/voice/command`、rule-based 编排）。但实际：
> - **Whisper 识别 + LLM 解析都在 Day1**，语音解析端点是 `/api/voice/parse`，返回嵌套 `ParseResult`（`{intent, add, query, delete, update, confidence, ambiguity, method}`）。
> - **四种语音意图的前端编排已在 Day2 的 `useVoicePipeline` 完成**（add 预填表单、query 跳转播报、delete 搜索+确认、update 搜索+编辑表单），且都遵循「先确认再写库」。
>
> 因此本文：
> 1. **沿用** `/api/voice/parse` + `useVoicePipeline` 作为活动语音链路（不再引入并行的 `/api/voice/command`）；
> 2. **保留** 草稿里真正增量的工程：`conflict.py`、`select_due` 版 `reminder.py`、线程安全的 SSE、相对时间解析、模糊匹配、40 条逻辑测试；
> 3. 把这些增量**接到 Day1/Day2 的真实文件名与契约上**（`fetchDayEvents`/`fetchMonthEvents`、`RecognitionResult`、`response.ok/fail`、既有 `main.py`/`routes/*`）。
>
> 逐条对齐说明见**附录 A**。

---

## 〇、Day3 做什么（与 Day1/Day2 路线图对齐）

Day2 的「附录 B：Day3 衔接清单」已经划定了 Day3 的范围：

- **上午（提醒功能）**：`/sse/reminders` 用 `EventSource` 接入；浏览器 `Notification` + 应用内 toast；Pinia 新增 `reminders` 数组。
- **下午（打磨）**：TTS 播报、离线缓存（IndexedDB）、移动端适配。

在此基础上，本文额外补两件 Day1/Day2 都**没做但演示必需**的事，并修两个**后台隐患**：

| 类别 | 内容 | 为什么现在补 |
|------|------|-------------|
| 新能力 | **防冲突**：同日 ±30 分钟视为冲突，创建/修改命中返回 409，`?force=true` 放行 | 方案的排期表提过「防冲突」，但 Day1/Day2 正文从未实现 |
| 修隐患① | **SSE 线程安全**：提醒在后台**线程**触发，SSE 订阅者是 asyncio**协程**，必须用 `call_soon_threadsafe` 跨线程投递 | Day1 `routes/sse.py` 的 `broadcast` 直接 `queue.put_nowait`，从工作线程调用并不线程安全 |
| 修隐患② | **提醒不漏/不重/不炸历史**：用纯函数 `select_due` 取代 Day1 的「90 秒窗口 BETWEEN」 | 进程休眠超过窗口会**永远漏报**；重启后历史里 `reminded=0` 的旧事件会**一次性全炸** |

> 反过来说，**四种语音意图不需要在 Day3 重做**——Day2 的 `useVoicePipeline` 已经实现并验证。Day3 只在其上补三点：**409 冲突处理**、**浏览器播报（`speaking` 态）**、**相对时间的 fallback 兜底**。

---

## 一、新增 / 改动文件总览（基于**实际** Day1/Day2）

### 1.1 新增文件

| 文件 | 作用 | 依赖 |
|------|------|------|
| `conflict.py` | 防冲突检测（同日 ±窗口分钟）+ 冲突文案 | 标准库 + `db`（可注入） |
| `tests/test_day3.py` | 40 条逻辑测试（不依赖 Whisper/dateparser/LLM，可直接 `python3` 运行） | 标准库 |
| `voice_command.py` | **规则编排器**：文本→查/删/改/增 的结构化「动作 + 提案 + 播报文案」。定位为**离线 fallback** 与 `useVoicePipeline` 逻辑的**可单测规范**（非活动端点） | `intent` + `time_parser`（可注入） |
| `src/composables/useReminder.js` | 接收 `/sse/reminders` 的具名 `reminder` 事件 → 系统通知 + 应用内通知 + 浏览器播报 → 刷新列表 | `useCalendarStore`、`useSpeech` |
| `src/composables/useSpeech.js` | 浏览器 TTS（`SpeechSynthesis`）——服务端 `pyttsx3` 用户在浏览器里听不到，web 端必须前端播报 | 无 |
| `src/composables/useOfflineCache.js` | （可选）IndexedDB 缓存最近事件，断网时回退展示 | 无 |

### 1.2 改动文件（在 Day1/Day2 既有文件上**增量**修改）

| 文件 | 改动 |
|------|------|
| `crud.py` | 新增 `get_remindable_events()`（取代窄窗口的 `get_pending_reminders`）；`mark_reminded` 保留 |
| `reminder.py` | **改写**为 `select_due` 版（纯函数可单测）；保留 Day1 的 `set_broadcast` 注入与可选服务端 TTS；新增 `stop_reminder_loop()` |
| `routes/sse.py` | **升级**为线程安全（`call_soon_threadsafe`）+ 心跳（`ping`）+ 首帧（`open`）；保留 `broadcast` 这个名字（`main.py` 注入处零改动）；新增 `bind_loop()` |
| `routes/events.py` | `create_event` / `modify_event` 增加 `force` 查询参数与 409 冲突响应 |
| `intent.py` | **增强**（向后兼容超集）：保留 `detect_intent`/`extract_title`，新增 `split_update`/`parse_relative_delta`/`match_events`；意图优先级调整为 `update > delete > query > add` |
| `main.py` | `lifespan` 内新增 `bind_loop(loop)` 与关闭时 `stop_reminder_loop()`（`init_db`/`set_broadcast`/`start_reminder_loop` Day1 已有） |
| `src/stores/calendar.js` | 新增 `reminders` 数组与 `pushReminder` action |
| `src/api/index.js` | `createEvent`/`updateEvent` 增加 `force` 形参；响应拦截器**放行 409**交调用方处理 |
| `src/components/EventForm.vue` | `handleSubmit` 捕获 409 → 二次确认 → 带 `force` 重试（手动与语音创建/修改都经此处，冲突处理一处收口） |
| `src/composables/useVoicePipeline.js` | query 成功后用浏览器 TTS 播报 + `speaking` 态；add/update 经 `EventForm` 已自动获得 409 处理；其余沿用 Day2 |
| `src/App.vue` | `setup` 内调用 `useReminder()` 建立 SSE 长连接；首次进入请求 `Notification` 权限；移动端 CSS 补充 |

### 1.3 草稿里「以为要补」但**实际 Day1/Day2 已满足**，故无需的补丁

> 这些是早期 Day3 草稿基于旧代码做的假设，对当前真实代码**不成立**，列出以免误改（详见附录 A）：

| 草稿假设 | 实际情况 |
|----------|----------|
| `requirements.txt` 缺 `sse-starlette` | Day1 `requirements.txt` **已含** `sse-starlette` |
| `vite.config.js` 缺 `/sse` 代理 | Day2 `vite.config.js` **已配** `/sse` 代理 |
| `db.py` 顶部漏 `from datetime import datetime` 会 NameError | Day1 在 **`crud.py`** 里 `from datetime import datetime`，`update_event` 正常 |
| `update_event` 的 `allowed` 缺 `"reminded"`，改时间无法重置提醒 | Day1 `update_event` 改日期/时间时**已自动** `updates["reminded"]=0` |
| 缺 `get_all_events()` | Day1 `crud.py` **已有** `get_all_events()` |

---

## 二、模块依赖（Day3 增量，挂到 Day1 既有结构上）

```
main.py（lifespan 增量）
  ├── db.init_db()                     ← Day1
  ├── routes.sse.bind_loop(loop)       ← Day3：绑定主事件循环，供后台线程跨线程推 SSE
  ├── reminder.set_broadcast(           ← Day1 注入点（零改动）
  │       routes.sse.broadcast)
  ├── reminder.start_reminder_loop(30) ← Day3：select_due 版
  └── 关闭：reminder.stop_reminder_loop()← Day3：优雅停止

reminder.py（改写）
  ├── select_due(rows, now)            ← 纯函数：挑出「该播报 / 该静默」
  ├── crud.get_remindable_events()     ← 取全部 reminder=1 且 reminded=0
  ├── crud.mark_reminded(id)           ← 先标记防重复
  └── _broadcast_fn(...)（= routes.sse.broadcast，跨线程安全）

routes/sse.py（升级）
  ├── bind_loop(loop) / broadcast(data)（call_soon_threadsafe）
  └── /sse/reminders → open 帧 + reminder 事件 + ping 心跳

routes/events.py（增量）
  └── conflict.check_conflict() → 409 + conflicts（?force=true 放行）

voice_command.py（离线 fallback / 规范）
  └── intent.{detect_intent, extract_title, split_update,
              parse_relative_delta, match_events} + time_parser.parse_time

前端
  App.vue ── useReminder() ── EventSource('/sse/reminders')
                              ├── ElNotification（应用内）
                              ├── Notification（系统，需权限）
                              ├── useSpeech.speak()（浏览器 TTS）
                              └── store.pushReminder / fetchDayEvents / fetchMonthEvents
  EventForm.vue ── createEvent/updateEvent(force) ── 409 → 确认 → force 重试
```

---

## 三、Day3 核心链路

### 3.1 提醒全链路（端到端）

```
服务启动
  → routes.sse.bind_loop(asyncio.get_running_loop())   绑定主循环
  → reminder.set_broadcast(routes.sse.broadcast)        注入广播（Day1 既有）
  → reminder.start_reminder_loop(interval=30)           守护线程每 30s 一次

后台线程每轮（reminder.py）：
  now = datetime.now()
  rows = crud.get_remindable_events()        # reminder=1 AND reminded=0（全量）
  to_notify, to_silence = select_due(rows, now)
  ┌ to_notify（到点且迟到 ≤5 分钟）：
  │   crud.mark_reminded(id)                 # 先标记，防重复
  │   broadcast({type:"reminder", event})    # 跨线程：call_soon_threadsafe
  │   （服务端 TTS 可选）
  └ to_silence（迟到 >5 分钟的陈旧事件）：
      crud.mark_reminded(id)                 # 仅静默标记，不打扰

routes/sse.py（协程侧）：
  broadcast 把 data 经 call_soon_threadsafe 投到每个订阅者的 asyncio.Queue
  生成器产出 event: reminder（空闲时每 15s 产出 event: ping 心跳）

前端（useReminder.js）：
  EventSource('/sse/reminders')   （经 Vite /sse 代理，Day2 已配）
  addEventListener('open')   → 连接就绪
  addEventListener('reminder') →
      ① new Notification(...)（系统通知，已授权时）
      ② ElNotification(... duration:0)（应用内常驻）
      ③ useSpeech.speak("提醒您：…")（浏览器播报）
      ④ store.pushReminder(ev)；刷新当天/当月（铃铛与圆点同步）
  addEventListener('ping')   → 忽略（仅保活）
  onerror + CLOSED          → 3s 后兜底重连（EventSource 本身也会自动重连）
```

### 3.2 防冲突链路

```
① 创建：POST /api/events            （或修改：PUT /api/events/{id}）
   routes/events.py：force 缺省 false
   → conflict.check_conflict(date, time, exclude_id=自身?)
     · 修改场景排除自身、缺一边时用现有值补全后再判
   → 无冲突：正常写库（修改改了时间时 Day1 自动 reminded=0，会重新提醒）
   → 有冲突：raise 409，detail = { message, data:{conflicts:[...]} }

② 前端拦截器：放行 409（不弹错误 toast），把错误抛给调用方

③ EventForm.handleSubmit / 语音 add·update（都经 EventForm）：
   catch 409 → ElMessageBox.confirm("该时段已有安排：…。仍要保存吗？")
   → 用户确认 → 带 ?force=true 重试 → 成功
   → 用户取消 → 维持原状
```

### 3.3 语音四意图（Day2 已实现，Day3 仅做增量）

```
录音 → POST /api/voice/recognize（Day1：Whisper 三层降级 + 置信度 + action）
  action=proceed/confirm_required/manual_input  （Day2 VoiceButton 分发）
→ POST /api/voice/parse（Day1：LLM 主路径，离线 fallback）→ 嵌套 ParseResult
→ useVoicePipeline.handleVoiceText 按 intent 分发（Day2 既有）：
    add    → 打开预填 EventForm → 用户确认 → 创建        【Day3 增量：创建命中 409 → 确认 → force】
    query  → 跳转日历 + 加载 + toast                      【Day3 增量：toast 文案用浏览器 TTS 播报，进入 speaking 态】
    delete → searchEvents → 1 条弹确认 / 多条列出选择 → 删除（删除不会冲突）
    update → searchEvents → 打开编辑表单预填新值 → 用户确认 → 修改  【Day3 增量：修改命中 409 → 确认 → force；相对时间见 3.4】
```

> 关键：Day3 **不新增** `/api/voice/command`，也**不替换** `useVoicePipeline`。冲突处理统一收口在 `EventForm`（手动与语音创建/修改都经过它），因此 add/update 自动获得 409 兜底，语音链路无需重复写一遍。

### 3.4 修改的两类语义（绝对 / 相对）

```
绝对："把明天的开会改到后天下午两点"
  · LLM 主路径：/parse 直接返回 update.new_date/new_time = 解析好的绝对值
  · 离线 fallback：intent.split_update 切出「原侧 / 新侧」，对新侧 parse_time 得绝对值；
                   只说日期没说时间 → 沿用原事件时间

相对："把明天的看医生推迟一小时" / "提前 30 分钟"
  · LLM 主路径：返回叠加后的绝对 new_time（推荐，LLM 擅长）
  · 离线 fallback：intent.parse_relative_delta 解析分钟数（一小时=60 / 一个半小时=90 /
                   半小时=30 / 顺延一天=1440），方向由意图词（提前=-，推迟=+）决定，
                   叠加到匹配事件的原时间上（见 voice_command._compute_new_time）
  · 无论哪条路径，最终都进 EventForm 让用户确认后再 PUT（覆盖型操作，宁可多看一眼）
```

---

## 四、后端代码（新增 / 改写）

### 4.1 `conflict.py`（新增）

事件表只有开始时间、没有时长，所以把「冲突」定义为：**同一天内**，另一事件的时间与目标时间相差**小于 `window_minutes` 分钟**。创建/修改时调用，无冲突正常写，有冲突由接口返回 409，前端确认后带 `force=true` 放行。

```python
"""
防冲突检测（Day3）。

设计决策：
- 事件无时长字段，"冲突"= 同日内另一事件与目标时间相差 < window_minutes。
- fetch 可注入：默认用 crud.get_events_by_date，单测时塞假数据，不依赖真库。
- 修改场景用 exclude_id 排除事件自身（否则永远和自己冲突）。
"""

from datetime import datetime
from typing import List, Dict, Any, Optional, Callable

_FMT = "%Y-%m-%d %H:%M"


def _to_dt(date_str: str, time_str: str) -> datetime:
    return datetime.strptime(f"{date_str} {time_str}", _FMT)


def check_conflict(
    date_str: str,
    time_str: str,
    *,
    exclude_id: Optional[int] = None,
    window_minutes: int = 30,
    fetch: Optional[Callable[[str], List[Dict[str, Any]]]] = None,
) -> List[Dict[str, Any]]:
    """
    返回与 (date_str, time_str) 在 ±window_minutes 内冲突的事件列表（可能为空）。

    参数：
        exclude_id     : 修改场景下排除事件自身
        window_minutes : 冲突判定窗口，默认前后 30 分钟
        fetch          : 取某日事件的函数；默认用 crud.get_events_by_date，
                         测试时可注入假数据，无需真库。
    """
    if fetch is None:
        from crud import get_events_by_date as fetch   # 延迟导入，避免测试强依赖

    try:
        target = _to_dt(date_str, time_str)
    except (ValueError, TypeError):
        return []   # 时间非法不判冲突，交给上游 Pydantic 校验

    conflicts: List[Dict[str, Any]] = []
    for ev in fetch(date_str):
        if exclude_id is not None and ev.get("id") == exclude_id:
            continue
        try:
            other = _to_dt(ev["event_date"], ev["event_time"])
        except (ValueError, KeyError, TypeError):
            continue
        if abs((target - other).total_seconds()) < window_minutes * 60:
            conflicts.append(ev)
    return conflicts


def describe_conflicts(conflicts: List[Dict[str, Any]]) -> str:
    """生成一句可展示/可播报的冲突说明。"""
    if not conflicts:
        return ""
    parts = [f"{c['event_time']} {c['title']}" for c in conflicts]
    return "该时段已有安排：" + "，".join(parts)
```

---

### 4.2 `crud.py` 增量

提醒线程不再用「90 秒窗口」捞数据，而是捞**全部**待提醒事件，交给 `select_due` 决定播报/静默。

```python
# crud.py —— 新增（替代 Day1 的 get_pending_reminders）

def get_remindable_events() -> List[Dict]:
    """
    所有待提醒事件（reminder=1 且 reminded=0），不限时间窗口。

    为什么取全量、不再用 [now, now+90s] 窗口？
    - 窗口式只在事件恰好落入这 90 秒时才捞得到；进程休眠（如笔记本合盖）
      超过窗口，事件就【永远漏报】。
    - 改为取全量候选，由 reminder.select_due 用「到点 + 迟到容忍」判断：
      到点正常播报；迟到太久判为陈旧、静默标记。陈旧事件标记 reminded=1 后
      下一轮不再出现，候选集会自我收敛，不会无限增长。
    """
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events WHERE reminder=1 AND reminded=0 "
            "ORDER BY event_date, event_time"
        ).fetchall()
        return [dict(r) for r in rows]


# mark_reminded 保持 Day1 原样：
# def mark_reminded(event_id: int):
#     with get_db() as conn:
#         conn.execute("UPDATE events SET reminded=1 WHERE id=?", (event_id,))
#
# 说明：Day1 的 get_pending_reminders 可直接删除；update_event 改日期/时间时
#       已自动把 reminded 重置为 0（Day1 既有逻辑），修改后会重新触发提醒。
```

---

### 4.3 `reminder.py`（改写）

把「该不该提醒」抽成**纯函数 `select_due`**（可脱离线程/DB 单测），循环只负责取数、标记、播报、推送。保留 Day1 的 `set_broadcast` 注入风格与可选的服务端 TTS。

```python
"""
定时提醒（Day3 改进版）。

Day1 原版用「分钟粒度 BETWEEN [now, now+90s]」判定，存在两个隐患：
  1. 进程休眠超过窗口 → 事件【永远漏报】；
  2. 重启后库里早过期但 reminded=0 的事件 → 【一次性全炸】。

改进（select_due 为纯函数，单测覆盖）：
  - "到点" = now >= 事件时间 - LEAD_SECONDS（允许略微提前，避免 30s 轮询总迟到）
  - 到点且未提醒 →
      · 迟到 ≤ STALE_SECONDS：正常播报 + SSE 推送（涵盖短暂休眠）
      · 迟到 > STALE_SECONDS：判为陈旧，静默标记 reminded=1，不打扰
  既"不漏报"也"不重复"也"不炸历史"。

与 Day1 的衔接：
  - 仍用 set_broadcast(fn) 注入广播函数（main.py 注入 routes.sse.broadcast）。
  - 服务端 pyttsx3 作为"本机演示"的可选播报；web 端真正让用户听到的是
    前端 useSpeech（浏览器 SpeechSynthesis），见第五节。
"""

import threading
from datetime import datetime
from typing import Callable, Optional, List, Dict, Any, Tuple

try:
    from loguru import logger
except ImportError:          # 测试环境可能没装 loguru
    import logging
    logger = logging.getLogger("reminder")

# 注意：crud（→ db）在 _tick 内惰性导入，使 `import reminder` 仅依赖标准库，
# select_due 可脱离真库单测（见第六节）。

_FMT = "%Y-%m-%d %H:%M"

CHECK_INTERVAL = 30          # 轮询间隔（秒）
LEAD_SECONDS   = 30          # 允许提前触发的余量
STALE_SECONDS  = 5 * 60      # 迟到超过此值视为陈旧，静默处理

_broadcast_fn: Optional[Callable] = None
_tts_engine = None
_stop = threading.Event()


def set_broadcast(fn: Callable):
    """由 main.py 注入 routes.sse.broadcast，解除循环依赖（沿用 Day1）。"""
    global _broadcast_fn
    _broadcast_fn = fn


# ── 纯函数：从候选里挑出该处理的事件 ────────────────────────────────
def select_due(
    rows: List[Dict[str, Any]],
    now: datetime,
    lead_seconds: int = LEAD_SECONDS,
    stale_seconds: int = STALE_SECONDS,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    入参 rows 应已是 reminder=1 AND reminded=0 的事件（这里再防御性过滤一次）。
    返回 (to_notify, to_silence)：两者都要置 reminded=1，
         to_notify 额外播报 + 推送；to_silence 仅静默标记。
    """
    to_notify: List[Dict[str, Any]] = []
    to_silence: List[Dict[str, Any]] = []
    for ev in rows:
        if not ev.get("reminder", 1) or ev.get("reminded", 0):
            continue
        try:
            event_dt = datetime.strptime(f"{ev['event_date']} {ev['event_time']}", _FMT)
        except (ValueError, KeyError, TypeError):
            continue
        delta = (now - event_dt).total_seconds()   # >0 表示已过点
        if delta < -lead_seconds:
            continue                                # 还没到（含提前余量）
        if delta <= stale_seconds:
            to_notify.append(ev)
        else:
            to_silence.append(ev)
    return to_notify, to_silence


# ── 可选的服务端 TTS（本机演示用；web 端以浏览器播报为准）────────────
def _get_tts():
    global _tts_engine
    if _tts_engine is None:
        try:
            import pyttsx3
            _tts_engine = pyttsx3.init()
            _tts_engine.setProperty("rate", 150)
        except Exception as e:
            logger.warning(f"服务端 TTS 不可用（web 端用浏览器播报）: {e}")
    return _tts_engine


def _notify_tts(title: str):
    engine = _get_tts()
    if not engine:
        return
    try:
        engine.say(f"提醒您：{title}")
        engine.runAndWait()
    except Exception as e:
        logger.warning(f"服务端 TTS 播报失败: {e}")


# ── 单轮扫描 ───────────────────────────────────────────────────────
def _tick(now_fn: Callable[[], datetime] = datetime.now):
    from crud import get_remindable_events, mark_reminded   # 惰性导入，单测不触发 db/真库
    now = now_fn()
    rows = get_remindable_events()
    to_notify, to_silence = select_due(rows, now)

    for ev in to_notify:
        eid = ev["id"]
        try:
            mark_reminded(eid)                       # 先标记，防重复
            if _broadcast_fn:
                _broadcast_fn({"type": "reminder", "event": ev})
            _notify_tts(ev["title"])                 # 可选；失败不影响主流程
            logger.info(f"提醒已触发 [{eid}] {ev['title']} @ {ev['event_date']} {ev['event_time']}")
        except Exception as e:
            logger.error(f"处理提醒 [{eid}] 失败: {e}")

    for ev in to_silence:
        try:
            mark_reminded(ev["id"])                   # 陈旧事件：仅静默标记
            logger.debug(f"陈旧事件静默标记 [{ev['id']}] {ev['title']}")
        except Exception as e:
            logger.error(f"静默标记 [{ev['id']}] 失败: {e}")


# ── 启停 ───────────────────────────────────────────────────────────
def start_reminder_loop(interval: int = CHECK_INTERVAL,
                        now_fn: Callable[[], datetime] = datetime.now):
    _stop.clear()

    def loop():
        logger.info(f"提醒线程启动，扫描间隔 {interval}s")
        while not _stop.is_set():
            try:
                _tick(now_fn)
            except Exception as e:
                logger.error(f"提醒扫描异常: {e}")
            _stop.wait(interval)                      # 可被 stop 立即唤醒
        logger.info("提醒线程已退出")

    threading.Thread(target=loop, daemon=True, name="reminder").start()


def stop_reminder_loop():
    """供 FastAPI shutdown 调用，优雅退出后台线程。"""
    _stop.set()
```

---

### 4.4 `routes/sse.py`（升级）

**升级而非重写**：保留 Day1 的端点 `/sse/reminders` 与 `broadcast` 函数名（这样 `main.py` 的注入处零改动），内部修三件事——**线程安全**（`call_soon_threadsafe`）、**心跳**（`ping`）、**首帧**（`open`，让前端 `EventSource` 立刻进入 `open`）。

```python
"""
SSE 推送（Day3 升级，drop-in 替换 Day1 的 routes/sse.py）。

关键难点：提醒检查跑在后台【线程】里（reminder.py），而 SSE 订阅者是
asyncio【协程】。线程不能直接往协程的 asyncio.Queue 塞数据，必须通过
事件循环的 call_soon_threadsafe 转交——这正是 Day1 broadcast 直接
put_nowait 的隐患所在。

保留接口：
  broadcast(data)   ← reminder 线程调用（名字不变，main.py 注入处零改动）
新增：
  bind_loop(loop)   ← main.py 启动时记录主事件循环，供跨线程投递
"""

import asyncio
import json
from typing import Set, Optional, AsyncGenerator, Dict
from fastapi import APIRouter
from sse_starlette.sse import EventSourceResponse
from loguru import logger

router = APIRouter(tags=["推送"])

# 空闲时每隔这么多秒发一次心跳，防止反向代理/浏览器掐断空闲连接
HEARTBEAT_SECONDS = 15

_subscribers: Set[asyncio.Queue] = set()
_loop: Optional[asyncio.AbstractEventLoop] = None


def bind_loop(loop: asyncio.AbstractEventLoop) -> None:
    """在 FastAPI lifespan 里调用，记录主事件循环供跨线程投递。"""
    global _loop
    _loop = loop
    logger.info("SSE 已绑定事件循环")


async def _event_generator() -> AsyncGenerator[Dict[str, str], None]:
    queue: asyncio.Queue = asyncio.Queue()
    _subscribers.add(queue)
    logger.info(f"SSE 新连接，当前 {len(_subscribers)} 个")
    # 立即回一帧，让前端 EventSource 立刻进入 open 状态
    yield {"event": "open", "data": "connected"}
    try:
        while True:
            try:
                data = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
                yield {"event": "reminder", "data": json.dumps(data, ensure_ascii=False)}
            except asyncio.TimeoutError:
                yield {"event": "ping", "data": "keepalive"}   # 空闲心跳
    finally:
        _subscribers.discard(queue)
        logger.info(f"SSE 断开，剩余 {len(_subscribers)} 个")


def broadcast(data: dict) -> None:
    """
    由后台 reminder 线程调用：跨线程安全地投递给所有订阅者。
    通过 call_soon_threadsafe 把数据交给事件循环，再由生成器分发。
    """
    if not _subscribers:
        return
    if _loop is None:
        logger.warning("SSE 事件循环未绑定，消息被丢弃")
        return
    for q in list(_subscribers):
        try:
            _loop.call_soon_threadsafe(q.put_nowait, data)
        except RuntimeError:
            pass   # 循环已关闭（进程退出阶段），忽略


@router.get("/sse/reminders")
async def sse_reminders():
    """
    前端建立长连接后持续接收提醒推送。
    帧类型：open（首帧）/ reminder（提醒）/ ping（心跳）。
    EventSource 内置断线重连。
    """
    return EventSourceResponse(_event_generator())
```

---

### 4.5 `intent.py`（增强，向后兼容超集）

保留 Day1 的 `detect_intent` / `extract_title`（fallback 路径在用），新增三个**只依赖标准库**（`re` / `difflib`）的纯函数，供「离线 fallback / 消歧 / 相对时间」复用，因此整个模块可脱离 dateparser/Whisper/LLM 单测。

> 与 Day1 的差异：意图优先级从 Day1 的 `delete > update > query > add` 调整为 **`update > delete > query > add`**——"取消的会改到后天"本质是改期，应判 `update`（测试用例 `intent.detect_intent("取消的会改到后天") == "update"` 即此意）。

```python
"""
意图识别 + 文本要素抽取（Day3 增强，向后兼容 Day1）。

只依赖标准库（re / difflib）。对外函数：
    detect_intent(text)         -> "add" | "query" | "delete" | "update"
    extract_title(text, intent) -> str        # 去掉时间词/意图词后的事件标题
    split_update(text)          -> (before, after, keyword)  # 拆"原"与"新"
    parse_relative_delta(text)  -> int | None  # 推迟/提前的相对分钟数
    match_events(events, title) -> list[(event, score)]      # 模糊匹配候选
"""

import re
import difflib
from typing import Optional, Tuple, List, Dict, Any

# ── 1. 意图关键词（顺序即优先级：update > delete > query > add）─────────
INTENT_PATTERNS: List[Tuple[str, str]] = [
    ("update", r"(改到|改成|改为|换到|换成|挪到|推迟|提前|延期|顺延|调整到|调到)"),
    ("delete", r"(取消|删除|删掉|去掉|不要了|不用了|移除|清除)"),
    ("query",  r"(有什么|有啥|什么事|啥事|查一下|查查|看看|有没有|几个事|几件事|安排了什么|日程|什么安排)"),
    ("add",    r"(提醒我|添加|新增|新建|加一个|加个|安排|设个|设一个|记一下|记个|帮我记|订个)"),
]

# 所有意图关键词的并集，抽取标题时统一剥离
_ALL_INTENT_WORDS = re.compile(
    "|".join(p for _, p in INTENT_PATTERNS).replace("(", "(?:")
)


def detect_intent(text: str) -> str:
    """按优先级匹配意图，全不命中默认按"添加"处理。"""
    for intent, pattern in INTENT_PATTERNS:
        if re.search(pattern, text):
            return intent
    return "add"


# ── 2. 时间词剥离（用于抽取标题）────────────────────────────────────
_TIME_WORDS = re.compile(
    r"("
    r"前天|大前天|大后天|后天|明天|今天|昨天|今晚|明晚|今早|明早|"
    r"凌晨|清晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里|半夜|"
    r"这周|本周|下下周|下周|上周|这个月|下个月|上个月|月底|月初|周末|"
    r"周[一二三四五六日天]|星期[一二三四五六日天]|礼拜[一二三四五六日天]|"
    r"\d{1,4}\s*年|\d{1,2}\s*月份?|\d{1,2}\s*[号日]|"
    r"\d{1,2}\s*[:：]\s*\d{2}|"
    r"\d{1,2}\s*点(?:钟)?(?:半|[一两三四五六七八九十\d]{0,3}分?)?|"
    r"[一两三四五六七八九十]+\s*点(?:半|[一两三四五六七八九十\d]{0,3}分?)?|"
    r"半小时|一小时|\d+\s*分钟|\d+\s*小时|"
    r"过\s*\d+\s*天|\d+\s*天后|\d+\s*周后|\d+\s*个月后"
    r")"
)

_FILLER = re.compile(r"(把|帮我|帮忙|给我|请|麻烦|一下|那个|这个|那场|这场|那次|这次|的事|的安排|^的|的$)")
_PUNCT = re.compile(r"[，。、,.!！?？;；:：\s]+")
_TRIM_PARTICLE = re.compile(r"^(的|了|把|在|去|要|来|吧|呢)+|(的|了|吧|呢)+$")


def extract_title(text: str, intent: str = "add") -> str:
    """
    去掉意图词 + 时间词 + 结构碎词，剩下的就是事件标题。
    例：'提醒我明天下午三点开会' -> '开会'；'取消后天的羽毛球' -> '羽毛球'。
    抽不出内容时返回空串（交上层走"消歧/手动输入"）。
    """
    s = text
    s = _ALL_INTENT_WORDS.sub("", s)
    s = _TIME_WORDS.sub("", s)
    s = _FILLER.sub("", s)
    s = _PUNCT.sub("", s)
    prev = None
    while prev != s:                  # 反复修剪首尾虚词
        prev = s
        s = _TRIM_PARTICLE.sub("", s)
    return s.strip()


# ── 3. 修改指令：拆"原事件侧"与"新时间侧" ──────────────────────────
_UPDATE_KW = re.compile(r"(改到|改成|改为|换到|换成|挪到|推迟|提前|延期|顺延|调整到|调到)")


def split_update(text: str) -> Tuple[str, str, Optional[str]]:
    """
    以修改关键词为界拆成两半：
        '把明天的开会改到后天下午三点'
        -> before='把明天的开会', after='后天下午三点', kw='改到'
    无修改关键词时 after 为空、kw 为 None。
    """
    m = _UPDATE_KW.search(text)
    if not m:
        return text, "", None
    return text[:m.start()], text[m.end():], m.group(1)


# ── 4. 相对时间差（推迟/提前 一小时 / 半小时 / 30分钟 / 一天）────────
_CN_NUM = {"零": 0, "一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "半": 0}


def _cn_to_int(token: str) -> Optional[int]:
    """把'一''两''十''十五'之类中文数字转 int（够用即可）。"""
    if token.isdigit():
        return int(token)
    if not token:
        return None
    if token == "十":
        return 10
    if "十" in token:                 # 形如 十X / X十 / X十Y
        left, _, right = token.partition("十")
        tens = _CN_NUM.get(left, 1) if left else 1
        ones = _CN_NUM.get(right, 0) if right else 0
        return tens * 10 + ones
    return _CN_NUM.get(token)


def parse_relative_delta(text: str) -> Optional[int]:
    """
    从'推迟一个半小时'/'提前30分钟'/'顺延一天'解析出分钟数（恒为正）。
    解析不出返回 None；方向（推迟/提前）由调用方据意图判符号。
    小时与分钟可叠加（'一小时三十分'=90）。
    """
    minutes = 0
    matched = False

    m = re.search(r"([一二两三四五六七八九十\d]+)\s*个?\s*半?\s*(?:小时|钟头)", text)
    if m:
        minutes += (_cn_to_int(m.group(1)) or 0) * 60
        if "半" in m.group(0):
            minutes += 30
        matched = True
    elif "半个小时" in text or "半小时" in text:
        minutes += 30
        matched = True

    m = re.search(r"([一二两三四五六七八九十\d]+)\s*分钟?", text)
    if m:
        val = _cn_to_int(m.group(1))
        if val:
            minutes += val
            matched = True

    if not matched:                   # 天（仅在前面都没命中时考虑）
        m = re.search(r"([一二两三四五六七八九十\d]+)?\s*天", text)
        if m:
            val = _cn_to_int(m.group(1) or "一") or 1
            return val * 24 * 60

    return minutes if matched else None


# ── 5. 标题模糊匹配（删除/修改时定位目标事件）──────────────────────
def _score(query: str, title: str) -> float:
    """0~1 相似度。子串包含给满分，否则用编辑距离比。"""
    if not query:
        return 0.0
    if query in title or title in query:
        return 1.0
    return difflib.SequenceMatcher(None, query, title).ratio()


def match_events(
    events: List[Dict[str, Any]],
    title: str,
    threshold: float = 0.4,
) -> List[Tuple[Dict[str, Any], float]]:
    """
    在候选事件里按标题相似度排序。
    - title 为空：返回全部（视为"该日全部安排"，交上层消歧）。
    - 否则：过滤低于 threshold 的，按分数降序。返回 [(event, score), ...]
    """
    if not title:
        return [(e, 0.0) for e in events]
    scored = [(e, _score(title, e.get("title", ""))) for e in events]
    scored = [pair for pair in scored if pair[1] >= threshold]
    scored.sort(key=lambda p: p[1], reverse=True)
    return scored
```

---

### 4.6 `voice_command.py`（规则编排器：离线 fallback + 可单测规范）

**定位先讲清楚**：活动语音链路是 Day1 的 `/api/voice/parse`（LLM 主）+ Day2 的 `useVoicePipeline`。本模块**不是**新的活动端点，而是：

1. **离线/降级编排器**——当 LLM 不可用时，可把 `/api/voice/parse` 的 fallback 分支换成它，得到统一、确定、可单测的规则编排（本文保留 Day1 现有 fallback，不强制替换，二者动作语义一致）。
2. **可执行规范**——它用纯规则复刻了 `useVoicePipeline` 的动作语义（`prefill_create`/`show_date`/`confirm_delete`/`disambiguate_delete`/`confirm_update`/`disambiguate_update`/`need_time`/`not_found`），并被 `tests/test_day3.py` 完整覆盖，作为「四意图编排该怎么走」的事实标准。

依赖（`parse_time`/`fetch`/`speak`）全部可注入，因此脱离 dateparser/Whisper/真库即可单测。

```python
"""
语音指令编排（Day3 核心逻辑，离线 fallback / 可单测规范）。

把"识别后的文本"路由成结构化动作。遵循"先确认再写库"：
    query  : 只读，直接播报并回数据
    add    : 回填创建表单，等用户确认
    delete : 回候选，等用户确认/消歧
    update : 回候选 + 新时间，等用户确认/消歧
真正的增删改由前端确认后调用 /api/events 完成。

依赖（parse_time / fetch / speak）均可注入，便于脱离重型依赖单测。
"""

from datetime import datetime, timedelta
from typing import Optional, Callable, Dict, Any, List

from intent import (
    detect_intent, extract_title, split_update,
    parse_relative_delta, match_events,
)

_FMT = "%Y-%m-%d %H:%M"


# ── 文本美化（播报用）─────────────────────────────────────────────
def humanize_time(time_str: Optional[str]) -> str:
    if not time_str:
        return ""
    try:
        h, m = map(int, time_str.split(":"))
    except ValueError:
        return time_str
    period = ("凌晨" if h < 6 else "上午" if h < 12 else "中午" if h == 12
              else "下午" if h < 18 else "晚上")
    disp = h if h <= 12 else h - 12
    if disp == 0:
        disp = 12
    return f"{period}{disp}点" + (f"{m}分" if m else "")


def humanize_date(date_str: str, today: Optional[datetime] = None) -> str:
    today = (today or datetime.now()).date()
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return date_str
    diff = (d - today).days
    return {0: "今天", 1: "明天", 2: "后天", -1: "昨天"}.get(diff, f"{d.month}月{d.day}日")


def _build_query_speech(date_str: str, events: List[Dict[str, Any]], today=None) -> str:
    day = humanize_date(date_str, today)
    if not events:
        return f"{day}没有安排"
    head = f"{day}有 {len(events)} 个事件："
    items = "，".join(f"{humanize_time(e['event_time'])} {e['title']}" for e in events)
    return head + items


def _compute_new_time(target, new_date, new_time, keyword, delta_minutes) -> Dict[str, Optional[str]]:
    """根据"绝对新时间"或"推迟/提前 相对量"算出目标事件的新日期时间。"""
    relative = keyword in ("推迟", "延期", "顺延", "提前")
    if relative and delta_minutes:
        sign = -1 if keyword == "提前" else 1
        try:
            base = datetime.strptime(f"{target['event_date']} {target['event_time']}", _FMT)
        except (ValueError, KeyError):
            return {"event_date": new_date, "event_time": new_time}
        nt = base + timedelta(minutes=sign * delta_minutes)
        return {"event_date": nt.strftime("%Y-%m-%d"), "event_time": nt.strftime("%H:%M")}
    # 绝对：只说了日期没说时间，则沿用原时间
    return {
        "event_date": new_date or target.get("event_date"),
        "event_time": new_time or target.get("event_time"),
    }


# ── 主入口 ─────────────────────────────────────────────────────────
def handle_command(
    text: str,
    *,
    parse_time: Optional[Callable] = None,
    fetch: Optional[Callable] = None,
    speak: Optional[Callable] = None,
    today: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    返回统一结构：
        {
          "intent": add|query|delete|update,
          "action": prefill_create|show_date|confirm_delete|disambiguate_delete|
                    confirm_update|disambiguate_update|need_time|not_found,
          "speech": "<可播报文案>",
          ... 各 action 附带字段 ...
        }
    """
    if parse_time is None:
        from time_parser import parse_time as parse_time        # 延迟导入
    if fetch is None:
        from crud import get_events_by_date as fetch
    if speak is None:
        speak = lambda _t: None                                  # 无 TTS 环境静默

    text = (text or "").strip()
    if not text:
        return {"intent": None, "action": "not_found", "speech": "没有听到您说什么，请再试一次"}

    intent = detect_intent(text)

    # ── 查询（只读，直接播报）──────────────────────────────────────
    if intent == "query":
        date_str, _t, _m = parse_time(text)
        if not date_str:
            return {"intent": intent, "action": "need_time", "speech": "请说明要查询哪一天"}
        events = fetch(date_str)
        speech = _build_query_speech(date_str, events, today)
        speak(speech)
        return {"intent": intent, "action": "show_date", "date": date_str,
                "events": events, "speech": speech}

    # ── 添加（回填表单，等确认）────────────────────────────────────
    if intent == "add":
        date_str, time_str, method = parse_time(text)
        title = extract_title(text, "add")
        if not date_str:
            return {"intent": intent, "action": "need_time", "title": title,
                    "speech": "没识别到时间，请手动选择日期"}
        return {"intent": intent, "action": "prefill_create",
                "title": title, "date": date_str, "time": time_str, "method": method,
                "speech": f"识别为{humanize_date(date_str, today)}{humanize_time(time_str)}{title}，请确认"}

    # ── 删除（回候选，等确认/消歧）─────────────────────────────────
    if intent == "delete":
        date_str, _t, _m = parse_time(text)
        title = extract_title(text, "delete")
        if not date_str:
            return {"intent": intent, "action": "need_time", "title": title,
                    "speech": "请说明要取消哪一天的安排"}
        events = fetch(date_str)
        matches = match_events(events, title)
        if not matches:
            return {"intent": intent, "action": "not_found", "date": date_str,
                    "speech": f"{humanize_date(date_str, today)}没有找到“{title or '相关'}”的安排"}
        if len(matches) == 1:
            ev = matches[0][0]
            return {"intent": intent, "action": "confirm_delete", "date": date_str, "event": ev,
                    "speech": f"要删除{humanize_date(date_str, today)}{humanize_time(ev['event_time'])}的{ev['title']}吗？"}
        return {"intent": intent, "action": "disambiguate_delete", "date": date_str,
                "candidates": [e for e, _s in matches],
                "speech": f"找到 {len(matches)} 个匹配，请选择要删除哪一个"}

    # ── 修改（回候选 + 新时间，等确认/消歧）────────────────────────
    if intent == "update":
        before, after, kw = split_update(text)
        o_date, _o_time, _ = parse_time(before)
        title = extract_title(before, "update")
        if not o_date:
            return {"intent": intent, "action": "need_time", "title": title,
                    "speech": "请说明要修改哪一天的哪件事"}
        events = fetch(o_date)
        matches = match_events(events, title)
        if not matches:
            return {"intent": intent, "action": "not_found", "date": o_date,
                    "speech": f"{humanize_date(o_date, today)}没有找到“{title or '相关'}”的安排"}

        new_date = new_time = None
        if after:
            new_date, new_time, _ = parse_time(after)
        delta = parse_relative_delta(after or text)

        def proposal_for(ev):
            nt = _compute_new_time(ev, new_date, new_time, kw, delta)
            return {**ev, "new_date": nt["event_date"], "new_time": nt["event_time"]}

        if len(matches) == 1:
            ev = matches[0][0]
            p = proposal_for(ev)
            return {"intent": intent, "action": "confirm_update", "event": ev,
                    "new_date": p["new_date"], "new_time": p["new_time"],
                    "speech": (f"要把{ev['title']}从{humanize_date(ev['event_date'], today)}"
                               f"{humanize_time(ev['event_time'])}改到"
                               f"{humanize_date(p['new_date'], today)}{humanize_time(p['new_time'])}吗？")}
        return {"intent": intent, "action": "disambiguate_update", "date": o_date,
                "candidates": [proposal_for(e) for e, _s in matches],
                "speech": f"找到 {len(matches)} 个匹配，请选择要修改哪一个"}

    return {"intent": intent, "action": "not_found", "speech": "暂不支持该指令"}


# 别名
route = handle_command
```

> **可选：把 fallback 接到它上面。** 若想统一离线行为，可改 Day1 `routes/voice.py` 的 fallback 分支，调用 `voice_command.handle_command(text, parse_time=parse_time, fetch=get_events_by_date)`，再把其 `action`/字段映射回 `ParseResult`（`prefill_create→add`、`show_date→query`、`confirm/disambiguate_delete→delete`、`confirm/disambiguate_update→update`）。本文不强制改造，Day1 既有 fallback 与之逻辑一致。

---

### 4.7 `routes/events.py` 增量（防冲突 + force）

在 Day1 既有的 `create_event` / `modify_event` 上加 `force` 查询参数与 409 响应；其余路由不动。

```python
# routes/events.py —— 在 Day1 既有文件顶部补 import
from fastapi import APIRouter, HTTPException     # 新增 HTTPException
from conflict import check_conflict, describe_conflicts   # Day3 新增


def _conflict_409(conflicts):
    """统一 409 响应体（沿用 Day1 的 {status,message,data} 信封）。"""
    return HTTPException(status_code=409, detail={
        "status": "error",
        "message": describe_conflicts(conflicts),
        "data": {"conflicts": conflicts},
    })


@router.post("")
def create_event(body: EventCreate, force: bool = False):
    """创建事件。默认做防冲突检查；force=true 时无视冲突强制写入。"""
    if not force:
        conflicts = check_conflict(body.event_date, body.event_time)
        if conflicts:
            raise _conflict_409(conflicts)
    eid = add_event(body.title, body.event_date, body.event_time,
                    body.description, body.category, body.reminder)
    return ok(get_event_by_id(eid), "事件已创建")


@router.put("/{event_id}")
def modify_event(event_id: int, body: EventUpdate, force: bool = False):
    """修改事件。改了时间会重新做冲突检查（排除自身）；Day1 已自动重置 reminded。"""
    cur = get_event_by_id(event_id)
    if not cur:
        fail("事件不存在", 404)
    fields = body.model_dump(exclude_none=True)
    if not fields:
        fail("没有可更新的字段")

    if ("event_date" in fields or "event_time" in fields) and not force:
        # 缺一边时用现有值补全后再判冲突
        new_date = fields.get("event_date", cur["event_date"])
        new_time = fields.get("event_time", cur["event_time"])
        conflicts = check_conflict(new_date, new_time, exclude_id=event_id)
        if conflicts:
            raise _conflict_409(conflicts)

    update_event(event_id, **fields)   # 改日期/时间时 Day1 已自动 reminded=0
    return ok(get_event_by_id(event_id), "事件已更新")
```

---

### 4.8 `main.py` 增量（lifespan）

Day1 的 `lifespan` 已经做了 `init_db` + `set_broadcast(broadcast)` + `start_reminder_loop`。Day3 只加两行：**绑定事件循环**（`bind_loop`）与**优雅停止**（`stop_reminder_loop`）。

```python
# main.py —— 顶部 import 增量
import asyncio
from routes.sse import broadcast, bind_loop                 # 新增 bind_loop
from reminder import start_reminder_loop, set_broadcast, stop_reminder_loop  # 新增 stop_*


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── 启动 ────────────────────────────────────────────────────
    init_db()
    bind_loop(asyncio.get_running_loop())   # Day3：让后台线程能跨线程推 SSE
    set_broadcast(broadcast)                # Day1：注入广播，解除循环依赖
    start_reminder_loop(interval=30)        # Day3：select_due 版提醒轮询
    logger.info("声行服务启动")
    yield
    # ── 关闭 ────────────────────────────────────────────────────
    stop_reminder_loop()                    # Day3：优雅停止后台线程
    logger.info("服务关闭")
```

> 路由注册、CORS 等保持 Day1 原样。`include_router(sse_router)` 已在 Day1，端点 `/sse/reminders` 升级后地址不变。

---

### 4.9 `requirements.txt`

**无改动**：Day1 已含 `sse-starlette`。服务端 TTS 用的 `pyttsx3` 也已在 Day1 列出（Day3 把"用户实际听到的播报"移到浏览器，服务端 TTS 降为本机演示可选项）。

---

## 五、前端代码（新增 / 改动，沿用 Day2 约定）

> 全部接到 Day2 真实的 store 方法名（`fetchDayEvents` / `fetchMonthEvents` / `setVoiceState` / `voiceState` / `openVoiceForm` 等）与既有组件上。**不引入** `useVoiceCommand.js`（Day2 的 `useVoicePipeline` 已覆盖四意图编排）。

### 5.1 Pinia 增量 `stores/calendar.js`

Day2 的 `voiceState` 已含 `speaking`；这里只补一个最近提醒列表，供需要时展示「提醒历史」面板（Day2 附录 B 所列）。

```javascript
// stores/calendar.js —— 在 Day2 既有 store 上增量

export const useCalendarStore = defineStore('calendar', {
  state: () => ({
    // ……Day2 既有字段保持不变……
    reminders: [],          // [Day3] 最近触发的提醒（最多 20 条，新→旧）
  }),

  // getters：isBusy / eventCountMap 保持 Day2 不变

  actions: {
    // ……Day2 既有 actions 保持不变……

    /** [Day3] 收到 SSE 提醒时记入历史（去重靠 id+时间，简单封顶 20 条） */
    pushReminder(ev) {
      this.reminders.unshift({ ...ev, shownAt: Date.now() })
      if (this.reminders.length > 20) this.reminders.length = 20
    },
  },
})
```

---

### 5.2 `composables/useReminder.js`（新增）

SSE 提醒接收的核心。**注意后端推的是具名事件 `event: "reminder"`**——只用 `source.onmessage` 收的是匿名 `message` 事件，**收不到提醒**，必须 `addEventListener('reminder', …)`（这正是早期草稿踩过的坑）。

```javascript
// composables/useReminder.js
// 接收 /sse/reminders 的提醒推送 → 系统通知 + 应用内通知 + 浏览器播报 → 刷新列表。
import { onMounted, onUnmounted } from 'vue'
import { ElNotification } from 'element-plus'
import dayjs from 'dayjs'
import { useCalendarStore } from '@/stores/calendar'
import { useSpeech } from '@/composables/useSpeech'

export function useReminder() {
  const store = useCalendarStore()
  const { speak } = useSpeech()

  let source = null
  let closedByUs = false

  function notify(ev) {
    const title = '⏰ 事件提醒'
    const body = `${ev.event_time} ${ev.title}`

    // ① 系统通知（已授权时），失败降级到应用内通知
    if ('Notification' in window && Notification.permission === 'granted') {
      try { new Notification(title, { body }) } catch { /* 忽略 */ }
    }
    // ② 应用内通知：duration:0 常驻，避免用户错过
    ElNotification({ title, message: body, type: 'warning', duration: 0 })
    // ③ 浏览器播报（服务端 pyttsx3 用户听不到，见 useSpeech）
    speak(`提醒您：${ev.title}`)
    // ④ 记入历史 + 刷新（事件已被后端置 reminded=1，铃铛/圆点状态要同步）
    store.pushReminder(ev)
    if (ev.event_date === store.selectedDate) {
      store.fetchDayEvents(store.selectedDate)
    }
    const d = dayjs(ev.event_date)
    if (d.year() === store.viewYear && d.month() + 1 === store.viewMonth) {
      store.fetchMonthEvents()
    }
  }

  function connect() {
    // 经 Vite /sse 代理转发到后端（Day2 的 vite.config.js 已配）
    source = new EventSource('/sse/reminders')

    source.addEventListener('open', () => console.debug('[SSE] connected'))
    source.addEventListener('reminder', (e) => {
      try { notify(JSON.parse(e.data).event) } catch (err) { console.error(err) }
    })
    source.addEventListener('ping', () => { /* 心跳，忽略即可 */ })

    source.onerror = () => {
      // EventSource 默认会自动重连；仅在彻底 CLOSED 时手动兜底
      if (!closedByUs && source.readyState === EventSource.CLOSED) {
        setTimeout(connect, 3000)
      }
    }
  }

  onMounted(connect)
  onUnmounted(() => {
    closedByUs = true
    if (source) source.close()
  })
}
```

---

### 5.3 `composables/useSpeech.js`（新增，浏览器 TTS）

Day1 的 `pyttsx3` 在**服务器**上发声，部署后用户在浏览器里**根本听不到**。web 端要让用户听到提醒/确认播报，必须用浏览器的 `SpeechSynthesis`。

```javascript
// composables/useSpeech.js
// 浏览器语音合成。中文音色异步加载，需监听 voiceschanged 兜底。
export function useSpeech() {
  const supported = typeof window !== 'undefined' && 'speechSynthesis' in window
  let zhVoice = null

  function pickVoice() {
    if (!supported) return
    const voices = window.speechSynthesis.getVoices()
    zhVoice = voices.find(v => /zh|cmn|Chinese/i.test(v.lang)) || null
  }

  if (supported) {
    pickVoice()
    // 首次 getVoices() 可能为空，列表就绪后再挑一次
    window.speechSynthesis.onvoiceschanged = pickVoice
  }

  function speak(text) {
    if (!supported || !text) return
    try {
      const u = new SpeechSynthesisUtterance(text)
      u.lang = 'zh-CN'
      if (zhVoice) u.voice = zhVoice
      u.rate = 1
      window.speechSynthesis.cancel()   // 打断上一条，避免排队堆积
      window.speechSynthesis.speak(u)
    } catch { /* 不支持则静默 */ }
  }

  return { supported, speak }
}
```

---

### 5.4 `api/index.js` 增量（force + 拦截器放行 409）

```javascript
// api/index.js —— 在 Day2 既有文件上增量

// 1) 响应拦截器：对 409 放行，交调用方做"冲突确认"（其余 4xx/5xx 仍自动 toast）
http.interceptors.response.use(
  (res) => {
    if (res.data.status === 'error') {
      ElMessage.error(res.data.message || '操作失败')
      return Promise.reject(res.data)
    }
    return res.data
  },
  (err) => {
    // [Day3] 时段冲突：不弹错误 toast，交给 EventForm 弹确认
    if (err.response?.status === 409) return Promise.reject(err)

    const msg = err.response?.data?.detail?.message
             || err.response?.data?.message
             || '网络异常，请稍后重试'
    ElMessage.error(msg)
    return Promise.reject(err)
  }
)

// 2) 创建/修改增加 force 形参（true 时带 ?force=true 强制写入）
export const createEvent = (data, force = false) =>
  http.post('/events', data, { params: force ? { force: true } : {} })

export const updateEvent = (id, data, force = false) =>
  http.put(`/events/${id}`, data, { params: force ? { force: true } : {} })
```

---

### 5.5 `EventForm.vue` 增量（409 → 确认 → force 重试）

冲突处理**一处收口**：手动新建/编辑、语音添加、语音修改都经过 `EventForm`，因此在它的 `handleSubmit` 里处理 409，语音链路自动覆盖。

```javascript
// EventForm.vue <script setup> —— 在 Day2 既有逻辑上增量
import { ElMessage, ElMessageBox } from 'element-plus'
import { createEvent, updateEvent } from '@/api'

/**
 * 包一层冲突处理：先正常提交，命中 409 则弹确认，确认后带 force 重试。
 * fn 形如 (force) => createEvent(payload, force)
 * 返回 true=已写入；false=用户取消或非冲突错误（错误已由拦截器/此处处理）。
 */
async function submitWithConflict(fn) {
  try {
    await fn(false)
    return true
  } catch (e) {
    if (e?.response?.status === 409) {
      try {
        await ElMessageBox.confirm(
          `${e.response.data.detail.message}。仍要保存吗？`,
          '时段冲突',
          { confirmButtonText: '仍然保存', cancelButtonText: '取消', type: 'warning' }
        )
        await fn(true)          // 用户确认 → 强制写入
        return true
      } catch {
        return false            // 用户取消
      }
    }
    return false                // 非冲突错误（拦截器已 toast）
  }
}

async function handleSubmit() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    const done = isEdit.value
      ? await submitWithConflict((force) => updateEvent(store.editingEvent.id, form.value, force))
      : await submitWithConflict((force) => createEvent(form.value, force))
    if (!done) return

    ElMessage.success(isEdit.value ? '已更新' : '已添加')
    store.closeForm()
    store.fetchDayEvents(form.value.event_date)
    store.fetchMonthEvents()
  } finally {
    submitting.value = false
  }
}
```

> 模板、`watch(formVisible)` 预填逻辑、校验规则等保持 Day2 不变。

---

### 5.6 `useVoicePipeline.js` 增量（播报 + speaking 态）

Day2 的四意图分发逻辑保持不变。Day3 只在 **query** 成功后用浏览器播报反馈、并进入 `speaking` 态；**add/update** 因为都走 `EventForm`，已自动获得 409 处理，无需在此重复。

```javascript
// useVoicePipeline.js —— 在 Day2 既有 handleQuery 上增量
import { useSpeech } from '@/composables/useSpeech'

export function useVoicePipeline() {
  const store = useCalendarStore()
  const { speak } = useSpeech()

  // handleVoiceText / handleAdd / handleDelete / handleUpdate 保持 Day2 实现不变
  // （add 打开预填表单、update 打开编辑表单，二者经 EventForm 已含 409 处理）

  // ---- 查询：加上播报 + speaking 态 ----
  async function handleQuery(query) {
    if (!query) { ElMessage.warning('查询参数解析失败'); return }

    const targetDate = query.start_date
    if (!targetDate) {
      // ……Day2 关键词查询分支保持不变……
      return
    }

    await store.fetchDayEvents(targetDate)
    const [y, m] = targetDate.split('-')
    store.viewYear = parseInt(y)
    store.viewMonth = parseInt(m)
    await store.fetchMonthEvents()

    const count = store.dayEvents.length
    const text = count === 0
      ? '这天没有事件'
      : `共 ${count} 个事件：` +
        store.dayEvents.map(e => `${e.event_time} ${e.title}`).join('、')

    count === 0 ? ElMessage.info(text) : ElMessage.success(text)

    // [Day3] 浏览器播报反馈，期间切到 speaking 态
    store.setVoiceState('speaking')
    speak(text)
    setTimeout(() => store.setVoiceState('idle'), 300)  // 让按钮短暂显示声波动画
  }

  return { handleVoiceText }
}
```

---

### 5.7 `App.vue` 增量（建立 SSE + 申请通知权限 + 移动端）

```javascript
// App.vue <script setup> —— 在 Day2 既有逻辑上增量
import { onMounted } from 'vue'
import { useCalendarStore } from '@/stores/calendar'
import { useReminder } from '@/composables/useReminder'

const store = useCalendarStore()

onMounted(() => {
  store.fetchDayEvents(store.selectedDate)
  store.fetchMonthEvents()
  // [Day3] 首次进入申请系统通知权限（被拒也没关系，降级为应用内通知）
  if ('Notification' in window && Notification.permission === 'default') {
    Notification.requestPermission().catch(() => {})
  }
})

// [Day3] 建立 SSE 长连接（内部 onMounted 自动 connect，onUnmounted 自动断开）
useReminder()
```

---

### 5.8 移动端适配

Day2 已用 `pointer` 事件（鼠标/触屏统一）、`@media (max-width:700px)` 单列堆叠。Day3 再补**安全区**与**触摸目标尺寸**（iOS 底部手势条、命中区 ≥44px）。

```css
/* App.vue <style> 末尾增量 */
@media (max-width: 700px) {
  .app-container {
    padding: 12px;
    /* 避开 iOS 底部 Home 指示条 */
    padding-bottom: calc(12px + env(safe-area-inset-bottom));
  }
  .voice-btn {           /* 触屏放大语音按钮，更易长按 */
    width: 52px;
    height: 52px;
  }
  .date-cell {           /* 日历格子命中区不小于 44px */
    min-height: 44px;
  }
}
```

---

### 5.9 离线缓存（可选）`composables/useOfflineCache.js`

Day2 附录 B 的「下午打磨」项。断网时用 IndexedDB 缓存回退展示最近看过的「按日/按月」事件。**可选**，不接入也不影响主流程。

```javascript
// composables/useOfflineCache.js —— 极简 IndexedDB 键值缓存
const DB = 'voice-cal', STORE = 'events', VER = 1

function open() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, VER)
    req.onupgradeneeded = () => req.result.createObjectStore(STORE)
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}

export async function cacheSet(key, val) {
  const db = await open()
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, 'readwrite')
    tx.objectStore(STORE).put(val, key)
    tx.oncomplete = () => resolve()
    tx.onerror = () => reject(tx.error)
  })
}

export async function cacheGet(key) {
  const db = await open()
  return new Promise((resolve) => {
    const tx = db.transaction(STORE, 'readonly')
    const rq = tx.objectStore(STORE).get(key)
    rq.onsuccess = () => resolve(rq.result ?? null)
    rq.onerror = () => resolve(null)
  })
}
```

接入点（在 Day2 的 store action 里包一层，成功写缓存、失败读缓存）：

```javascript
// stores/calendar.js fetchDayEvents 可选增强
import { cacheSet, cacheGet } from '@/composables/useOfflineCache'

async fetchDayEvents(date) {
  this.selectedDate = date
  this.loading = true
  try {
    const res = await getEventsByDate(date)
    this.dayEvents = res.data || []
    cacheSet(`day:${date}`, this.dayEvents)            // 成功 → 写缓存
  } catch {
    this.dayEvents = (await cacheGet(`day:${date}`)) || []  // 失败 → 读缓存兜底
  } finally {
    this.loading = false
  }
}
```

---

## 六、测试 `tests/test_day3.py`

Day3「逻辑」的回归网。**只测纯逻辑**：意图、标题抽取、修改拆分、相对时间、模糊匹配、冲突、提醒筛选、指令编排。重型依赖（时间解析 / 取库 / 播报）全部用假实现注入——**不触发 whisper / dateparser / LLM / 网络 / pytest**；被测模块仅用标准库即可导入（`reminder` 在缺 `loguru` 时自动降级到标准库 `logging`，`crud/db` 仅在真正触发提醒时才惰性导入）。

> 目录约定：放在 `<backend>/tests/test_day3.py`，`sys.path` 指向上一级（后端根目录），使 `import intent` 等裸导入生效。

```python
"""
Day3 逻辑测试 —— 不依赖 pytest / dateparser / whisper / LLM，可直接 `python3 test_day3.py` 运行。
重型依赖（时间解析 / 取库 / 播报）全部用假实现注入，专测意图、匹配、冲突、提醒、编排逻辑。
"""
import sys, os
from datetime import datetime

# 指向后端根目录（本文件位于 <backend>/tests/）
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import intent
import conflict
import reminder
import voice_command as vc

# ---- 迷你断言框架 ----
_p = _f = 0
def check(name, cond):
    global _p, _f
    if cond:
        _p += 1; print(f"  ✓ {name}")
    else:
        _f += 1; print(f"  ✗ {name}")

# ---- 固定的假依赖 ----
TODAY = datetime(2026, 5, 29)
FAKE_DB = {
    "2026-05-30": [
        {"id": 42, "title": "开会",   "event_date": "2026-05-30", "event_time": "09:00", "reminder": 1, "reminded": 0},
        {"id": 43, "title": "看医生", "event_date": "2026-05-30", "event_time": "15:00", "reminder": 1, "reminded": 0},
    ],
    "2026-05-31": [
        {"id": 50, "title": "羽毛球", "event_date": "2026-05-31", "event_time": "19:00", "reminder": 1, "reminded": 0},
    ],
}
def fake_fetch(date):
    return list(FAKE_DB.get(date, []))

def fake_parse(text):
    d = t = None
    if "大后天" in text: d = "2026-06-01"
    elif "后天" in text: d = "2026-05-31"
    elif "明天" in text: d = "2026-05-30"
    elif "今天" in text: d = "2026-05-29"
    if "三点" in text or "下午" in text: t = "15:00"
    elif "九点" in text or "上午" in text or "早上" in text: t = "09:00"
    elif "晚上" in text: t = "19:00"
    return (d, t, "fake")

_spoken = []
def fake_speak(text):
    _spoken.append(text)


print("\n[intent] 意图识别")
check("提醒我...→add", intent.detect_intent("提醒我明天开会") == "add")
check("明天有什么事→query", intent.detect_intent("明天有什么事") == "query")
check("取消...→delete", intent.detect_intent("取消明天的会") == "delete")
check("改到...→update", intent.detect_intent("把明天开会改到后天") == "update")
check("update 优先于 delete", intent.detect_intent("取消的会改到后天") == "update")

print("\n[intent] 标题抽取")
check("提醒我明天下午三点开会→开会", intent.extract_title("提醒我明天下午三点开会", "add") == "开会")
check("取消明天的看医生→看医生", intent.extract_title("取消明天的看医生", "delete") == "看医生")
check("把明天的开会(改到前)→开会", intent.extract_title("把明天的开会", "update") == "开会")

print("\n[intent] 修改拆分 / 相对量")
b, a, kw = intent.split_update("把明天的开会改到后天下午三点")
check("split before", b == "把明天的开会")
check("split after", a == "后天下午三点")
check("split keyword", kw == "改到")
check("无修改词→after空", intent.split_update("明天的会")[2] is None)
check("推迟一小时=60", intent.parse_relative_delta("推迟一小时") == 60)
check("提前30分钟=30", intent.parse_relative_delta("提前30分钟") == 30)
check("一个半小时=90", intent.parse_relative_delta("一个半小时") == 90)
check("顺延一天=1440", intent.parse_relative_delta("顺延一天") == 1440)

print("\n[intent] 模糊匹配")
evs = FAKE_DB["2026-05-30"]
check("精确子串命中1个", len(intent.match_events(evs, "看医生")) == 1)
check("空标题→返回全部", len(intent.match_events(evs, "")) == 2)
check("不相关→0个", len(intent.match_events(evs, "买菜做饭")) == 0)

print("\n[conflict] 防冲突")
c1 = conflict.check_conflict("2026-05-30", "09:15", fetch=fake_fetch, window_minutes=30)
check("09:15 与 09:00 冲突", len(c1) == 1 and c1[0]["id"] == 42)
c2 = conflict.check_conflict("2026-05-30", "09:15", exclude_id=42, fetch=fake_fetch, window_minutes=30)
check("排除自身后无冲突", len(c2) == 0)
c3 = conflict.check_conflict("2026-05-30", "12:00", fetch=fake_fetch, window_minutes=30)
check("12:00 不与任何冲突", len(c3) == 0)

print("\n[reminder] 到点筛选 select_due")
now = datetime(2026, 5, 30, 9, 0, 10)
rows = [
    {"id": 1, "title": "现在",   "event_date": "2026-05-30", "event_time": "09:00", "reminder": 1, "reminded": 0},  # 迟10s→播报
    {"id": 2, "title": "未来",   "event_date": "2026-05-30", "event_time": "15:00", "reminder": 1, "reminded": 0},  # 未到→跳过
    {"id": 3, "title": "陈旧",   "event_date": "2026-05-29", "event_time": "09:00", "reminder": 1, "reminded": 0},  # 迟一天→静默
    {"id": 4, "title": "已提醒", "event_date": "2026-05-30", "event_time": "09:00", "reminder": 1, "reminded": 1},  # 跳过
    {"id": 5, "title": "关提醒", "event_date": "2026-05-30", "event_time": "09:00", "reminder": 0, "reminded": 0},  # 跳过
]
notify, silence = reminder.select_due(rows, now)
check("仅1个需播报", len(notify) == 1 and notify[0]["id"] == 1)
check("仅1个需静默", len(silence) == 1 and silence[0]["id"] == 3)

print("\n[voice_command] add 添加")
r = vc.handle_command("提醒我后天下午三点开会", parse_time=fake_parse, fetch=fake_fetch, speak=fake_speak, today=TODAY)
check("action=prefill_create", r["action"] == "prefill_create")
check("date=2026-05-31", r["date"] == "2026-05-31")
check("time=15:00", r["time"] == "15:00")
check("title=开会", r["title"] == "开会")

print("\n[voice_command] query 查询")
_spoken.clear()
r = vc.handle_command("明天有什么事", parse_time=fake_parse, fetch=fake_fetch, speak=fake_speak, today=TODAY)
check("action=show_date", r["action"] == "show_date")
check("返回2个事件", len(r["events"]) == 2)
check("已播报", len(_spoken) == 1 and "明天有 2 个事件" in _spoken[0])

print("\n[voice_command] delete 删除")
r = vc.handle_command("取消明天的看医生", parse_time=fake_parse, fetch=fake_fetch, speak=fake_speak, today=TODAY)
check("单条→confirm_delete", r["action"] == "confirm_delete")
check("命中 id=43", r["event"]["id"] == 43)
r = vc.handle_command("取消明天的安排", parse_time=fake_parse, fetch=fake_fetch, speak=fake_speak, today=TODAY)
check("模糊→disambiguate_delete", r["action"] == "disambiguate_delete" and len(r["candidates"]) == 2)
r = vc.handle_command("取消明天的健身", parse_time=fake_parse, fetch=fake_fetch, speak=fake_speak, today=TODAY)
check("查无→not_found", r["action"] == "not_found")

print("\n[voice_command] update 修改")
r = vc.handle_command("把明天的开会改到后天", parse_time=fake_parse, fetch=fake_fetch, speak=fake_speak, today=TODAY)
check("绝对改期→confirm_update", r["action"] == "confirm_update")
check("新日期=2026-05-31", r["new_date"] == "2026-05-31")
check("缺时间→沿用原09:00", r["new_time"] == "09:00")
r = vc.handle_command("把明天的看医生推迟一小时", parse_time=fake_parse, fetch=fake_fetch, speak=fake_speak, today=TODAY)
check("相对推迟→confirm_update", r["action"] == "confirm_update")
check("15:00 推迟一小时=16:00", r["new_time"] == "16:00" and r["new_date"] == "2026-05-30")

print("\n" + "=" * 40)
print(f"结果: {_p} 通过, {_f} 失败")
sys.exit(1 if _f else 0)
```

运行：

```bash
cd <backend>
python3 tests/test_day3.py
# 结果: 40 通过, 0 失败
```

---

## 七、启动与验证

### 7.1 启动

```bash
# 后端（沿用 Day1）
pip install -r requirements.txt        # 已含 sse-starlette
export DASHSCOPE_API_KEY=sk-...         # LLM 主路径用；离线只跑 fallback 可不设
uvicorn main:app --reload --port 8000

# 前端（沿用 Day2）
cd frontend && npm install && npm run dev
```

启动日志相比 Day1 应**多两行 Day3 标志**：

```
INFO  数据库初始化完成: .../calendar.db
INFO  SSE 已绑定事件循环          ← Day3：bind_loop
INFO  提醒线程启动，扫描间隔 30s   ← Day3：select_due 版
INFO  声行服务启动
INFO  Uvicorn running on http://127.0.0.1:8000
```

### 7.2 提醒链路验证

```bash
# 终端 1：监听推送（应立刻收到 open，随后每 ~15s 一个 ping 心跳）
curl -N http://127.0.0.1:8000/sse/reminders

# 终端 2：加一个 1 分钟后的事件
python -c "
from datetime import datetime, timedelta
from crud import add_event
t = (datetime.now() + timedelta(minutes=1)).strftime('%H:%M')
d = datetime.now().strftime('%Y-%m-%d')
add_event('测试提醒', d, t)
print('已添加，约 1 分钟后应收到 reminder')
"
# 期望：约 1 分钟后，终端 1 收到 event: reminder
#       前端页面：右上角常驻通知 + 浏览器语音播报 + 该事件铃铛/圆点刷新
```

健壮性自测（对应 select_due 的设计目标）：

| 场景 | 期望 |
|------|------|
| 服务睡 2 分钟后唤醒，期间有事件到点 | 唤醒后下一轮**仍播报**（迟到 ≤5 分钟），不漏报 |
| 重启时库里有大量过期 `reminded=0` 旧事件 | **静默标记**，不炸出一堆通知 |
| 同一事件两轮之间 | 只提醒一次（先 `mark_reminded` 再推送） |

### 7.3 防冲突验证

```bash
BASE=http://127.0.0.1:8000/api

# 先建一个 10:00 的事件
curl -s -X POST "$BASE/events" -H "Content-Type: application/json" \
  -d '{"title":"周会","event_date":"2026-06-01","event_time":"10:00"}' | jq .

# 再建一个 10:15（< 30 分钟）→ 期望 409 + conflicts
curl -s -X POST "$BASE/events" -H "Content-Type: application/json" \
  -d '{"title":"客户电话","event_date":"2026-06-01","event_time":"10:15"}' | jq .

# 带 force=true 放行
curl -s -X POST "$BASE/events?force=true" -H "Content-Type: application/json" \
  -d '{"title":"客户电话","event_date":"2026-06-01","event_time":"10:15"}' | jq .

# 把某事件改到冲突时段（排除自身后仍冲突）→ 409；?force=true 放行
curl -s -X PUT "$BASE/events/1" -H "Content-Type: application/json" \
  -d '{"event_time":"10:10"}' | jq .
```

前端：手动或语音添加/修改命中冲突时，弹「时段冲突：该时段已有安排…。仍要保存吗？」，确认即带 `force` 重试。

### 7.4 语音四意图回归（沿用 Day2 §13）

Day2 的 add / query / delete / update 四条端到端流程应**全部照旧通过**。Day3 额外确认：

- 语音添加命中冲突 → 预填表单提交时弹冲突确认；
- 语音查询 → 结果 toast 同时**浏览器播报**，按钮短暂进入声波（speaking）动画。

### 7.5 逻辑测试

```bash
cd <backend> && python3 tests/test_day3.py     # 结果: 40 通过, 0 失败
```

---

## 八、接口速查（Day3 增量）

| 方法 | 路径 | Day3 变化 |
|------|------|----------|
| GET | `/sse/reminders` | 帧类型明确为 **`open`**（首帧）/ **`reminder`**（提醒）/ **`ping`**（每 ~15s 心跳）；线程安全推送 |
| POST | `/api/events` | 新增 `?force=true`；冲突时返回 **409**，`detail = { message, data:{ conflicts:[…] } }` |
| PUT | `/api/events/{id}` | 同上；改时间会排除自身判冲突，并自动 `reminded=0` 重新提醒 |
| POST | `/api/voice/recognize` | 不变（Day1） |
| POST | `/api/voice/parse` | 不变（Day1，LLM 主 + 规则 fallback；可选接 `voice_command`） |
| GET/DELETE | `/api/events…` | 不变（Day1） |

SSE 帧示例：

```
event: open
data: connected

event: ping
data: keepalive

event: reminder
data: {"type":"reminder","event":{"id":7,"title":"测试提醒","event_date":"2026-06-01","event_time":"10:00","reminder":1,"reminded":1,...}}
```

---

## 九、Day3 完成标志

**上午（提醒 + 防冲突）**
- 启动日志含「SSE 已绑定事件循环」「提醒线程启动」两行
- `curl -N /sse/reminders` 立即收到 `open`，随后周期性 `ping`
- 加「1 分钟后」事件 → 到点收到 `reminder`，前端弹常驻通知 + 浏览器播报 + 列表刷新
- 服务休眠/重启的漏报与炸历史问题不复现（select_due 行为符合 7.2 表）
- 创建/修改近时段事件命中 409，确认后 `force` 放行
- `python3 tests/test_day3.py` → **40 通过, 0 失败**

**下午（打磨）**
- 浏览器 TTS：语音查询结果、提醒到点都能听到中文播报
- 移动端：单列布局、语音按钮放大、避开底部安全区、命中区 ≥44px
- （可选）断网时日/月视图回退到 IndexedDB 缓存
- Day2 的四意图端到端流程全部回归通过

至此，声行的「增删改查 + 语音四意图 + 到点提醒 + 防冲突 + 打磨」闭环可完整演示。

---

## 附录 A：与早期 Day3 草稿的对齐说明

> 草稿基于一版较旧的计划（Day1=数据+时间、Day2=录音+Whisper、语音走 `/api/voice/command`、rule-based 编排）。下表逐条说明它与**实际 Day1/Day2** 的差异及本文的处理。

| # | 草稿做法 | 实际 Day1/Day2 | 本文处理 |
|---|----------|----------------|----------|
| 1 | 新增 `/api/voice/command`（rule-based 编排） | Day1 已有 `/api/voice/parse`（LLM 主，嵌套 ParseResult），Day2 已有 `useVoicePipeline` 消费它 | **沿用 `/parse` + `useVoicePipeline`**；不引入 `/command` |
| 2 | 新增 `useVoiceCommand.js` 跑录音→识别→指令 | Day2 已有 `useRecorder` + `VoiceButton`（action 三分支）+ `useVoicePipeline`（四意图） | **不引入** `useVoiceCommand.js`；冲突等增量并入既有链路 |
| 3 | `voice_command.py` 作为活动端点的编排核心 | 与 `useVoicePipeline` 动作语义重复 | **保留但重定位**为「离线 fallback + 可单测规范」（4.6），40 条测试照常覆盖 |
| 4 | 前端调 `store.fetchEvents(date)` | Day2 是 `fetchDayEvents(date)` + `fetchMonthEvents()` | 全部改用 Day2 的真实方法名 |
| 5 | `recognize(file)` 返回**字符串** | Day1 `recognize` 返回 `RecognitionResult`（含 confidence/action…） | 沿用 Day1 契约，不改 recognize |
| 6 | `main_day3.py` 从零重写 `main.py`（自带 `ok()`、`EventCreate`、CORS 仅 5173…） | Day1 已有 `response.ok/fail`、`schemas`、CORS 多源、完整 `lifespan` | 改为**在 Day1 既有文件上增量**（4.7 / 4.8），不重写 |
| 7 | `db_day3_patch.py`：补 `from datetime import datetime`、`allowed` 加 `reminded`、补 `get_all_events` | Day1 `crud.py` 已 import datetime、改时间已自动 `reminded=0`、已有 `get_all_events` | **无需该补丁**（1.3 表） |
| 8 | 担心 `requirements.txt` 缺 `sse-starlette` | Day1 已含 | 无需改动 |
| 9 | 新增 `vite.config.js` 的 `/sse` 代理 | Day2 已配 `/sse` 代理 | 无需改动 |
| 10 | `sse_manager.py` 作为独立模块（线程安全 + 心跳） | Day1 `routes/sse.py` 的 `broadcast` 直接 `put_nowait`（线程不安全）、无心跳 | 把改进**就地并入** `routes/sse.py`（4.4），保留 `broadcast` 名使 `main.py` 注入零改动 |
| 11 | 提醒用 90s 窗口 BETWEEN | 同 Day1（有漏报/炸历史隐患） | 改写为 `select_due` 纯函数（4.3）+ `get_remindable_events`（4.2） |
| 12 | 提醒/确认靠服务端 `pyttsx3` | Day1 服务端 `pyttsx3`（web 用户听不到） | 新增前端 `useSpeech`（浏览器 TTS，5.3）；服务端 TTS 降为本机演示可选 |
| 13 | 意图优先级未统一 | Day1 fallback 为 delete>update>… | 统一为 **update>delete>query>add**（4.5），匹配测试用例 |

---

## 附录 B：后续（Day4+）展望

- **更细的语音进度反馈**：识别慢时通过 SSE 推「正在尝试 base 模型…」，前端把 `processing` 细化为多阶段（Day2 §12.3 已留口子）。
- **自定义消歧弹窗**：当前 delete/update 多匹配走 toast 列举 + 跳转（Day2）或序号 prompt（草稿）。可做一个列表选择弹窗组件，点选即定位，体验更顺。
- **冲突更智能**：引入「时长」字段后，把 ±30 分钟的粗判升级为真正的区间重叠判定；并支持「就近顺延」建议。
- **多端推送**：当前 SSE 只推到在线浏览器。可加 Web Push / 服务端集成系统通知，离线也能收到提醒。
- **重复事件**：每天/每周循环（RRULE），与 `reminded` 重置、`select_due` 协同。
