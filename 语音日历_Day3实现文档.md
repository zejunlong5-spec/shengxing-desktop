# 语音日历工具 — Day3 实现文档

> 配套文档：《语音日历工具 — 改进实现方案》。本文记录 Day3 两个交付的**实际落地代码、集成步骤与测试结果**。

---

## 一、概述

按开发计划，Day3 的两个交付为：

| 阶段 | 时间 | 内容 | 交付 |
|------|------|------|------|
| Day3 上午 | 3h | 语音查/删/改 + 意图识别 | 语音全流程完成 |
| Day3 下午 | 3h | 定时提醒 + SSE + 防冲突 + 测试 | 完整功能可演示 |

全部完成，共 **10 个文件**，**40 条逻辑测试全部通过**（不依赖 Whisper/dateparser，可直接运行）。落地过程中发现方案正文存在 **3 处空缺**，已一并补齐。

### 文件清单

| 文件 | 作用 | 对应任务 |
|------|------|----------|
| `backend/intent.py` | 意图识别 + 标题抽取 + 修改拆分 + 相对时间 + 模糊匹配 | 上午·意图识别 |
| `backend/voice_command.py` | 指令编排：文本 → 查/删/改/增 结构化提案 | 上午·语音查/删/改 |
| `backend/conflict.py` | 防冲突检测（同日 ±窗口分钟） | 下午·防冲突 |
| `backend/sse_manager.py` | SSE 推送管理器（线程↔协程 桥接） | 下午·SSE |
| `backend/reminder.py` | 定时提醒（改进版，纯函数 `select_due`） | 下午·定时提醒 |
| `backend/main_day3.py` | 上述模块的 FastAPI 接入 | 串联 |
| `frontend/src/composables/useVoiceCommand.js` | 录音→识别→指令→确认 全流程 | 上午·语音全流程 |
| `frontend/src/composables/useReminder.js` | 接收 SSE 提醒并弹通知 | 下午·SSE |
| `tests/test_day3.py` | 40 条逻辑测试 | 下午·测试 |
| `README_DAY3.md` | 接入说明 | — |

---

## 二、方案原文的 3 处空缺（已补齐）

1. **`sse_manager` 从未实现** —— 方案全文多处调用 `sse_manager.send / subscribe`，却没有这个模块。难点在于：提醒检查跑在后台**线程**，而 SSE 订阅是 asyncio **协程**，线程不能直接往协程队列塞数据，必须经事件循环 `call_soon_threadsafe` 转交。已在 `sse_manager.py` 解决。
2. **`intent.extract_title` 是 `...`** —— 标题抽取没有实现。已补：剥离意图词 + 时间词 + 结构碎词后取剩余文本作为事件标题。
3. **「防冲突」只在排期表出现，正文无任何设计** —— 已补 `conflict.py`，并在创建/修改接口接入 409 + `force` 流程。

---

## 三、整体架构与数据流

### 模块协作

```
                 ┌──────────────┐
   音频 ───────▶ │  voice.py    │ (Whisper) ──▶ 文本
                 └──────────────┘
                        │
                        ▼
                 ┌──────────────────┐    ┌────────────┐
   文本 ───────▶ │ voice_command.py │──▶ │ intent.py  │ 意图/标题/相对时间/匹配
                 │   (指令编排)      │    └────────────┘
                 └──────────────────┘
                    │ 返回 {action, ...} 提案
                    ▼
                 前端确认弹窗 ──▶ /api/events (CRUD) ──▶ conflict.py 防冲突
                                                          speaker.py 播报

   后台线程 reminder.py ──select_due──▶ speaker 播报 + sse_manager.send
                                                  │
                                                  ▼ (call_soon_threadsafe)
                                          SSE ──▶ 前端 useReminder.js 弹通知
```

### 语音指令流程（先确认再写库）

```
按住语音键 → MediaRecorder 录音 → 松开
  → POST /api/voice/recognize（音频→文本）
  → POST /api/voice/command（文本→意图→结构化提案）
      · query  : 后端直接播报 + 返回事件，前端切到该日期（只读）
      · add    : 返回预填字段，前端弹创建表单
      · delete : 返回候选，前端弹确认 / 多candidate消歧
      · update : 返回候选 + 新时间，前端弹确认 / 消歧
  → 用户确认 → 调 /api/events 完成增删改 → 后端播报「已添加/已取消/已更新」
```

### 提醒流程（不漏、不重、不炸历史）

```
后台线程每 30s：
  SELECT reminder=1 AND reminded=0
  → select_due(rows, now)：
      · 到点(含提前余量)且迟到 ≤5min → 播报 + SSE 推送
      · 迟到 >5min（陈旧）→ 静默标记，不打扰
  → 命中事件 UPDATE reminded=1（防重复）
```

---

## 四、后端实现

### 4.1 意图识别 `intent.py`

只依赖标准库（`re` / `difflib`），不碰 dateparser/whisper，因此可脱离重型依赖单独测试。提供：意图识别、标题抽取、修改指令拆分、相对时间解析、标题模糊匹配。

```python
"""
意图识别 + 文本要素抽取（Day3 上午）

只依赖标准库（re / difflib），不碰 dateparser / whisper，
因此整个模块可以脱离重型依赖单独测试。

对外主要函数：
    detect_intent(text)        -> "add" | "query" | "delete" | "update"
    extract_title(text, intent)-> str        # 去掉时间词/意图词后的事件标题
    split_update(text)         -> (before, after, keyword)  # 拆"原"与"新"
    parse_relative_delta(text) -> int | None # 推迟/提前的相对分钟数
    match_events(events, title)-> list[(event, score)]      # 模糊匹配候选
"""

import re
import difflib
from typing import Optional, Tuple, List, Dict, Any

# ----------------------------------------------------------------------
# 1. 意图关键词
# ----------------------------------------------------------------------
# 注意：顺序即优先级。一句话可能同时命中多个意图
# （例如"取消明天的会，改到后天" 同时含 取消/改到），
# 我们让 update > delete > query > add，"改"类动作优先级最高。
INTENT_PATTERNS: List[Tuple[str, str]] = [
    ("update", r"(改到|改成|改为|换到|换成|挪到|挪到|推迟|提前|延期|顺延|调整到|调到)"),
    ("delete", r"(取消|删除|删掉|去掉|不要了|不用了|移除|清除)"),
    ("query",  r"(有什么|有啥|什么事|啥事|查一下|查查|看看|有没有|几个事|几件事|安排了什么|日程|什么安排)"),
    ("add",    r"(提醒我|添加|新增|新建|加一个|加个|安排|设个|设一个|记一下|记个|帮我记|订个)"),
]

# 所有意图关键词的并集，抽取标题时统一剥离
_ALL_INTENT_WORDS = re.compile(
    "|".join(p for _, p in INTENT_PATTERNS).replace("(", "(?:")
)


def detect_intent(text: str) -> str:
    """按优先级匹配意图，全不命中时默认按"添加"处理。"""
    for intent, pattern in INTENT_PATTERNS:
        if re.search(pattern, text):
            return intent
    return "add"


# ----------------------------------------------------------------------
# 2. 时间词剥离（用于抽取标题）
# ----------------------------------------------------------------------
# 覆盖中文常见的相对/绝对时间表达。抽标题时把这些 span 删掉。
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

# 句子里无意义的结构性碎词（剥离意图/时间后会残留这些）
_FILLER = re.compile(r"(把|帮我|帮忙|给我|请|麻烦|一下|那个|这个|那场|这场|那次|这次|的事|的安排|^的|的$)")
# 收尾清理：标点、空白、孤立的"的/了/把/在"
_PUNCT = re.compile(r"[，。、,.!！?？;；:：\s]+")
_TRIM_PARTICLE = re.compile(r"^(的|了|把|在|去|要|来|吧|呢)+|(的|了|吧|呢)+$")


def extract_title(text: str, intent: str = "add") -> str:
    """
    去掉意图词 + 时间词 + 结构碎词，剩下的就是事件标题。
    例：'提醒我明天下午三点开会' -> '开会'
        '取消后天的羽毛球'       -> '羽毛球'
    抽不出内容时返回空串（交给上层走"消歧/手动输入"）。
    """
    s = text
    s = _ALL_INTENT_WORDS.sub("", s)
    s = _TIME_WORDS.sub("", s)
    s = _FILLER.sub("", s)
    s = _PUNCT.sub("", s)
    # 反复修剪首尾虚词
    prev = None
    while prev != s:
        prev = s
        s = _TRIM_PARTICLE.sub("", s)
    return s.strip()


# ----------------------------------------------------------------------
# 3. 修改指令：拆分"原事件侧"与"新时间侧"
# ----------------------------------------------------------------------
_UPDATE_KW = re.compile(r"(改到|改成|改为|换到|换成|挪到|推迟|提前|延期|顺延|调整到|调到)")


def split_update(text: str) -> Tuple[str, str, Optional[str]]:
    """
    以修改关键词为界拆成两半：
        '把明天的开会改到后天下午三点'
        -> before='把明天的开会', after='后天下午三点', kw='改到'
    before 用于定位原事件（含原时间 + 标题），
    after 用于解析新时间（推迟/提前类则交给 parse_relative_delta）。
    无修改关键词时 after 为空、kw 为 None。
    """
    m = _UPDATE_KW.search(text)
    if not m:
        return text, "", None
    return text[:m.start()], text[m.end():], m.group(1)


# ----------------------------------------------------------------------
# 4. 相对时间差（推迟/提前 一小时 / 半小时 / 30分钟 / 一天）
# ----------------------------------------------------------------------
_CN_NUM = {
    "零": 0, "一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "半": 0,  # 半单独处理
}


def _cn_to_int(token: str) -> Optional[int]:
    """把'一''两''十''十五'之类中文数字转 int（够用即可，不求大数）。"""
    if token.isdigit():
        return int(token)
    if not token:
        return None
    if token == "十":
        return 10
    # 形如 十X / X十 / X十Y
    if "十" in token:
        left, _, right = token.partition("十")
        tens = _CN_NUM.get(left, 1) if left else 1
        ones = _CN_NUM.get(right, 0) if right else 0
        return tens * 10 + ones
    return _CN_NUM.get(token)


def parse_relative_delta(text: str) -> Optional[int]:
    """
    从'推迟一个半小时'/'提前30分钟'/'顺延一天'里解析出分钟数（恒为正）。
    解析不出来返回 None。方向（推迟/提前）由调用方根据意图判断符号。
    小时与分钟可叠加（如'一小时三十分'=90）。
    """
    minutes = 0
    matched = False

    # 小时部分（支持"一个半小时""两小时"）
    m = re.search(r"([一二两三四五六七八九十\d]+)\s*个?\s*半?\s*(?:小时|钟头)", text)
    if m:
        minutes += (_cn_to_int(m.group(1)) or 0) * 60
        if "半" in m.group(0):
            minutes += 30
        matched = True
    elif "半个小时" in text or "半小时" in text:
        minutes += 30
        matched = True

    # 分钟部分（可与小时叠加）
    m = re.search(r"([一二两三四五六七八九十\d]+)\s*分钟?", text)
    if m:
        val = _cn_to_int(m.group(1))
        if val:
            minutes += val
            matched = True

    # 天（仅在前面都没命中时考虑）
    if not matched:
        m = re.search(r"([一二两三四五六七八九十\d]+)?\s*天", text)
        if m:
            val = _cn_to_int(m.group(1) or "一") or 1
            return val * 24 * 60

    return minutes if matched else None


# ----------------------------------------------------------------------
# 5. 标题模糊匹配（删除/修改时定位目标事件）
# ----------------------------------------------------------------------
def _score(query: str, title: str) -> float:
    """0~1 的相似度。子串包含给高分，否则用编辑距离比。"""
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
    - 否则：过滤掉低于 threshold 的，按分数降序。
    返回 [(event, score), ...]
    """
    if not title:
        return [(e, 0.0) for e in events]
    scored = [(e, _score(title, e.get("title", ""))) for e in events]
    scored = [pair for pair in scored if pair[1] >= threshold]
    scored.sort(key=lambda p: p[1], reverse=True)
    return scored
```

### 4.2 指令编排 `voice_command.py`

把"识别后的文本"路由成结构化动作。遵循方案「先确认再写库」原则：查询只读、直接播报；增/删/改只返回提案，由前端确认后再调 CRUD。依赖 `parse_time` / `fetch` / `speak` 均可注入，便于单测。

```python
"""
语音指令编排（Day3 上午核心）

把"识别后的文本"路由成结构化动作。识别(audio->text)在 voice.py，
本模块只处理 text->意图->要素->提案。遵循方案"先确认再写库"原则：
    - query  : 只读，直接播报并回数据
    - add    : 回填创建表单，等用户确认
    - delete : 回候选，等用户确认/消歧
    - update : 回候选 + 新时间，等用户确认/消歧
真正的增删改由前端确认后调用 /api/events 完成。

依赖（parse_time / fetch / speak）均可注入，便于脱离 dateparser/Whisper 单测。
"""

from datetime import datetime, timedelta
from typing import Optional, Callable, Dict, Any, List

from intent import (
    detect_intent,
    extract_title,
    split_update,
    parse_relative_delta,
    match_events,
)

_FMT = "%Y-%m-%d %H:%M"


# ----------------------------------------------------------------------
# 文本美化（播报用）
# ----------------------------------------------------------------------
def humanize_time(time_str: Optional[str]) -> str:
    if not time_str:
        return ""
    try:
        h, m = map(int, time_str.split(":"))
    except ValueError:
        return time_str
    if h < 6:
        period = "凌晨"
    elif h < 12:
        period = "上午"
    elif h == 12:
        period = "中午"
    elif h < 18:
        period = "下午"
    else:
        period = "晚上"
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


def _compute_new_time(
    target: Dict[str, Any],
    new_date: Optional[str],
    new_time: Optional[str],
    keyword: Optional[str],
    delta_minutes: Optional[int],
) -> Dict[str, Optional[str]]:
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


# ----------------------------------------------------------------------
# 主入口
# ----------------------------------------------------------------------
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
        from time_parser import parse_time as parse_time  # 延迟导入
    if fetch is None:
        from db import get_events_by_date as fetch
    if speak is None:
        try:
            from speaker import speaker
            speak = speaker.speak
        except Exception:
            speak = lambda _t: None  # 无 TTS 环境下静默

    text = (text or "").strip()
    if not text:
        return {"intent": None, "action": "not_found", "speech": "没有听到您说什么，请再试一次"}

    intent = detect_intent(text)

    # ---------------- 查询 ----------------
    if intent == "query":
        date_str, _t, _m = parse_time(text)
        if not date_str:
            return {"intent": intent, "action": "need_time", "speech": "请说明要查询哪一天"}
        events = fetch(date_str)
        speech = _build_query_speech(date_str, events, today)
        speak(speech)  # 查询是只读的，直接播报
        return {"intent": intent, "action": "show_date", "date": date_str,
                "events": events, "speech": speech}

    # ---------------- 添加 ----------------
    if intent == "add":
        date_str, time_str, method = parse_time(text)
        title = extract_title(text, "add")
        if not date_str:
            return {"intent": intent, "action": "need_time", "title": title,
                    "speech": "没识别到时间，请手动选择日期"}
        return {
            "intent": intent, "action": "prefill_create",
            "title": title, "date": date_str, "time": time_str, "method": method,
            "speech": f"识别为{humanize_date(date_str, today)}{humanize_time(time_str)}{title}，请确认",
        }

    # ---------------- 删除 ----------------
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
            return {"intent": intent, "action": "confirm_delete", "date": date_str,
                    "event": ev,
                    "speech": f"要删除{humanize_date(date_str, today)}{humanize_time(ev['event_time'])}的{ev['title']}吗？"}
        return {"intent": intent, "action": "disambiguate_delete", "date": date_str,
                "candidates": [e for e, _s in matches],
                "speech": f"找到 {len(matches)} 个匹配，请选择要删除哪一个"}

    # ---------------- 修改 ----------------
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

        # 解析"新时间"：绝对(改到后天三点) 或 相对(推迟一小时)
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
            return {
                "intent": intent, "action": "confirm_update", "event": ev,
                "new_date": p["new_date"], "new_time": p["new_time"],
                "speech": (f"要把{ev['title']}从{humanize_date(ev['event_date'], today)}"
                           f"{humanize_time(ev['event_time'])}改到"
                           f"{humanize_date(p['new_date'], today)}{humanize_time(p['new_time'])}吗？"),
            }
        return {
            "intent": intent, "action": "disambiguate_update", "date": o_date,
            "candidates": [proposal_for(e) for e, _s in matches],
            "speech": f"找到 {len(matches)} 个匹配，请选择要修改哪一个",
        }

    # 理论上不会到这里（detect_intent 兜底 add）
    return {"intent": intent, "action": "not_found", "speech": "暂不支持该指令"}


# 别名
route = handle_command
```

### 4.3 防冲突 `conflict.py`

事件表只有开始时间没有时长，故把"冲突"定义为：同一天内另一事件与目标时间相差小于 `window_minutes`（默认 30 分钟）。`fetch` 可注入，测试时无需真库。

```python
"""
防冲突检测（Day3 下午）

方案里"防冲突"只出现在排期表，正文从未设计 —— 这里补上。

事件表只有开始时间没有时长，所以把"冲突"定义为：
    同一天内，另一事件的时间与目标时间相差小于 window_minutes 分钟。

create / update 时调用 check_conflict：
    - 无冲突 -> 正常写入
    - 有冲突 -> 接口返回 409 + 冲突列表，前端弹确认；带 force=true 再次提交则放行。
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
        fetch          : 取某日事件的函数；默认用 db.get_events_by_date，
                         测试时可注入假数据，无需真库。
    """
    if fetch is None:
        from db import get_events_by_date as fetch  # 延迟导入，避免测试时强依赖

    try:
        target = _to_dt(date_str, time_str)
    except (ValueError, TypeError):
        return []  # 时间非法就不判冲突，交给上游 Pydantic 校验

    conflicts: List[Dict[str, Any]] = []
    for ev in fetch(date_str):
        if exclude_id is not None and ev.get("id") == exclude_id:
            continue
        try:
            other = _to_dt(ev["event_date"], ev["event_time"])
        except (ValueError, KeyError, TypeError):
            continue
        gap = abs((target - other).total_seconds())
        if gap < window_minutes * 60:
            conflicts.append(ev)
    return conflicts


def describe_conflicts(conflicts: List[Dict[str, Any]]) -> str:
    """生成一句可播报/可展示的冲突说明。"""
    if not conflicts:
        return ""
    parts = [f"{c['event_time']} {c['title']}" for c in conflicts]
    return "该时段已有安排：" + "，".join(parts)
```

### 4.4 SSE 推送 `sse_manager.py`

解决「后台线程 → 协程订阅者」的跨线程投递：`send()` 由提醒线程调用，经 `loop.call_soon_threadsafe` 把数据交给事件循环分发给所有订阅者；空闲时每 15s 发心跳保活连接。

```python
"""
SSE 推送管理器（Day3 下午）

方案多处引用 sse_manager 却从未实现 —— 这里补上，且解决一个关键难点：

    提醒检查跑在后台【线程】里（reminder.py），
    而 SSE 订阅者是 asyncio【协程】。
    线程不能直接往协程的 asyncio.Queue 塞数据，
    必须通过事件循环的 call_soon_threadsafe 转交。

用法：
    # main.py 启动时绑定主事件循环
    sse_manager.bind_loop(asyncio.get_running_loop())

    # 后台线程（reminder.py）推送
    sse_manager.send({"type": "reminder", "event": {...}})

    # FastAPI 端点
    @app.get("/sse/reminders")
    async def sse_reminders():
        return EventSourceResponse(sse_manager.subscribe())
"""

import asyncio
import json
from typing import Any, Dict, Optional, Set, AsyncGenerator

try:
    from loguru import logger
except ImportError:  # 测试环境可能没装 loguru
    import logging
    logger = logging.getLogger("sse")

# 没有事件时，每隔这么多秒发一次心跳，防止反向代理/浏览器掐断空闲连接
HEARTBEAT_SECONDS = 15


class SSEManager:
    def __init__(self) -> None:
        self._subscribers: Set[asyncio.Queue] = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """在 FastAPI startup 里调用，记录主事件循环供跨线程投递。"""
        self._loop = loop
        logger.info("SSE 已绑定事件循环")

    @property
    def connection_count(self) -> int:
        return len(self._subscribers)

    async def subscribe(self) -> AsyncGenerator[Dict[str, str], None]:
        """每个浏览器连接一个独立队列；EventSourceResponse 消费本生成器。"""
        queue: asyncio.Queue = asyncio.Queue()
        self._subscribers.add(queue)
        logger.info(f"SSE 新连接，当前 {self.connection_count} 个")
        # 立即回一帧，让前端 EventSource 立刻进入 open 状态
        yield {"event": "open", "data": "connected"}
        try:
            while True:
                try:
                    data = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
                    yield {
                        "event": "reminder",
                        "data": json.dumps(data, ensure_ascii=False),
                    }
                except asyncio.TimeoutError:
                    # 空闲心跳
                    yield {"event": "ping", "data": "keepalive"}
        except asyncio.CancelledError:
            # 客户端断开，正常路径
            raise
        finally:
            self._subscribers.discard(queue)
            logger.info(f"SSE 断开，剩余 {self.connection_count} 个")

    def send(self, data: Dict[str, Any]) -> None:
        """
        线程安全推送。后台提醒线程调用本方法，
        通过 call_soon_threadsafe 把数据交给事件循环分发给所有订阅者。
        """
        if not self._subscribers:
            return
        if self._loop is None:
            logger.warning("SSE 事件循环未绑定，消息被丢弃")
            return
        for queue in list(self._subscribers):
            try:
                self._loop.call_soon_threadsafe(queue.put_nowait, data)
            except RuntimeError:
                # 循环已关闭（进程退出阶段），忽略
                pass


# 模块级单例，全项目共用
sse_manager = SSEManager()
```

### 4.5 定时提醒 `reminder.py`

核心是纯函数 `select_due`（已被单测覆盖），修正方案原版「分钟粒度 BETWEEN 窗口」导致的**休眠漏报**与**重启炸历史**两个隐患。

```python
"""
定时提醒（Day3 下午，改进版）

方案原版用"分钟粒度 BETWEEN [now, now+90s]"判定提醒，存在两个隐患：
  1. 进程休眠（如笔记本合盖）超过窗口，事件就【永远漏报】；
  2. 重启后，库里早就过期但 reminded=0 的事件会【全部炸出来】。

改进思路（select_due 为纯函数，单测覆盖）：
  - "到点"= now >= 事件时间 - LEAD_SECONDS（允许略微提前，避免 30s 轮询总是迟到）
  - 到点且未提醒 -> 标记 reminded=1
      · 迟到在 STALE_SECONDS 内：正常播报 + SSE 推送（涵盖短暂休眠）
      · 迟到超过 STALE_SECONDS：判为陈旧，静默标记，不打扰用户
这样既"不漏报"也"不重复"也"不炸历史"。
"""

import threading
from datetime import datetime, timedelta
from typing import List, Dict, Any, Tuple, Callable

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger("reminder")

_FMT = "%Y-%m-%d %H:%M"

CHECK_INTERVAL = 30          # 轮询间隔（秒）
LEAD_SECONDS = 30            # 允许提前触发的余量
STALE_SECONDS = 5 * 60       # 迟到超过此值视为陈旧，静默处理

_stop = threading.Event()    # 供优雅停止


def select_due(
    rows: List[Dict[str, Any]],
    now: datetime,
    lead_seconds: int = LEAD_SECONDS,
    stale_seconds: int = STALE_SECONDS,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    纯函数：从候选事件里挑出"该处理"的。
    入参 rows 应已是 reminder=1 AND reminded=0 的事件（这里再防御性过滤一次）。
    返回 (to_notify, to_silence)：两者都要置 reminded=1，
         to_notify 额外播报+推送，to_silence 仅静默标记。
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
        delta = (now - event_dt).total_seconds()  # >0 表示已过点
        if delta < -lead_seconds:
            continue                               # 还没到（含提前余量）
        if delta <= stale_seconds:
            to_notify.append(ev)
        else:
            to_silence.append(ev)
    return to_notify, to_silence


def stop_reminder_loop() -> None:
    """供 FastAPI shutdown 调用，优雅退出后台线程。"""
    _stop.set()


def start_reminder_loop(speaker, sse_manager, now_fn: Callable[[], datetime] = datetime.now):
    """
    启动后台提醒线程。
    speaker      : 线程安全播报器（speaker.py 的单例），需有 .speak(text)
    sse_manager  : SSE 管理器，需有 .send(dict)
    now_fn       : 取当前时间的函数，测试时可注入
    """
    from db import get_db  # 延迟导入

    _stop.clear()

    def _mark_reminded(conn, event_id: int) -> None:
        conn.execute("UPDATE events SET reminded=1 WHERE id=?", (event_id,))

    def loop() -> None:
        logger.info("提醒线程已启动")
        while not _stop.is_set():
            try:
                now = now_fn()
                with get_db() as conn:
                    rows = [dict(r) for r in conn.execute(
                        "SELECT * FROM events WHERE reminder=1 AND reminded=0"
                    ).fetchall()]
                    to_notify, to_silence = select_due(rows, now)

                    for ev in to_notify:
                        logger.info(f"触发提醒: {ev['title']} @ {ev['event_date']} {ev['event_time']}")
                        # 播报与推送各自兜底，避免单点异常拖垮整轮
                        try:
                            speaker.speak(f"提醒您：{ev['title']}")
                        except Exception as e:
                            logger.error(f"播报失败: {e}")
                        try:
                            sse_manager.send({"type": "reminder", "event": ev})
                        except Exception as e:
                            logger.error(f"SSE 推送失败: {e}")
                        _mark_reminded(conn, ev["id"])

                    for ev in to_silence:
                        logger.debug(f"陈旧事件静默标记: {ev['title']}")
                        _mark_reminded(conn, ev["id"])
            except Exception as e:
                logger.error(f"提醒轮询异常: {e}")
            _stop.wait(CHECK_INTERVAL)
        logger.info("提醒线程已退出")

    t = threading.Thread(target=loop, name="reminder-loop", daemon=True)
    t.start()
    return t
```

### 4.6 FastAPI 接入 `main_day3.py`

把上述模块接入 FastAPI：`lifespan` 绑定事件循环并启动提醒线程；新增 `/api/voice/command`；创建/修改接口接入防冲突（409 + `force`）；新增 `/sse/reminders`。**并入你 Day1/2 已有的 `main.py`**。

```python
"""
Day3 —— main.py 增量接入（把本文件内容并入你 Day1/2 已有的 main.py）

依赖新增模块：voice_command.py / conflict.py / sse_manager.py / reminder.py
需要 pip 安装：sse-starlette

────────────────────────────────────────────────────────────
① db.py 需要的两处修正（方案原 db.py 有遗漏）：
   1) 顶部补 `from datetime import datetime`
      —— 原 update_event 用了 datetime.now() 却没 import，会 NameError。
   2) update_event 的 allowed 集合加入 "reminded"：
      allowed = {"title","description","event_date","event_time",
                 "category","reminder","reminded"}
      —— 这样修改时间后可把 reminded 重置为 0，让事件重新触发提醒。
   （另确保有 get_all_events()，list_events 会用到。）
────────────────────────────────────────────────────────────
"""

import asyncio
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from db import add_event, update_event, delete_event, get_events_by_date, get_all_events
from voice import recognize
from voice_command import handle_command, humanize_date, humanize_time
from conflict import check_conflict, describe_conflicts
from sse_manager import sse_manager
from reminder import start_reminder_loop, stop_reminder_loop
from speaker import speaker


# ====================================================================
# 生命周期：绑定事件循环 + 启动提醒线程（替代已废弃的 on_event）
# ====================================================================
@asynccontextmanager
async def lifespan(app: FastAPI):
    sse_manager.bind_loop(asyncio.get_running_loop())   # 让后台线程能跨线程推 SSE
    start_reminder_loop(speaker, sse_manager)           # 启动 30s 提醒轮询
    yield
    stop_reminder_loop()                                # 优雅停止


app = FastAPI(title="语音日历 API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---- 响应辅助 ----
def ok(data=None, msg="success"):
    return {"status": "success", "message": msg, "data": data}


# ====================================================================
# 请求模型
# ====================================================================
class EventCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=100)
    event_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    event_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    description: str = ""
    category: str = "default"
    reminder: bool = True


class EventUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=100)
    event_date: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    event_time: Optional[str] = Field(None, pattern=r"^\d{2}:\d{2}$")
    description: Optional[str] = None
    category: Optional[str] = None
    reminder: Optional[bool] = None


class VoiceText(BaseModel):
    text: str


# ====================================================================
# CRUD（增加防冲突 + 语音确认播报）
# ====================================================================
@app.get("/api/events")
def list_events(date: Optional[str] = None):
    return ok(get_events_by_date(date) if date else get_all_events())


@app.post("/api/events")
def create_event(body: EventCreate, force: bool = False):
    """创建事件。默认做防冲突检查；force=true 时无视冲突强制写入。"""
    if not force:
        conflicts = check_conflict(body.event_date, body.event_time)
        if conflicts:
            raise HTTPException(status_code=409, detail={
                "message": describe_conflicts(conflicts),
                "conflicts": conflicts,
            })
    eid = add_event(
        title=body.title, date=body.event_date, time=body.event_time,
        description=body.description, category=body.category, reminder=body.reminder,
    )
    speaker.speak(f"已添加{humanize_date(body.event_date)}{humanize_time(body.event_time)}的{body.title}")
    return ok({"id": eid}, "事件已创建")


@app.put("/api/events/{event_id}")
def modify_event(event_id: int, body: EventUpdate, force: bool = False):
    """修改事件。改了时间会重新做冲突检查，并重置 reminded 以便重新提醒。"""
    fields = body.dict(exclude_none=True)
    if not fields:
        raise HTTPException(status_code=400, detail="无有效更新字段")

    # 改了时间 → 防冲突（排除自身）+ 重置提醒标记
    if "event_date" in fields or "event_time" in fields:
        # 缺一边时用现有值补全后再判冲突
        existing = next((e for e in get_events_by_date(
            fields.get("event_date") or _date_of(event_id)) if e["id"] == event_id), None)
        new_date = fields.get("event_date") or (existing and existing["event_date"])
        new_time = fields.get("event_time") or (existing and existing["event_time"])
        if new_date and new_time and not force:
            conflicts = check_conflict(new_date, new_time, exclude_id=event_id)
            if conflicts:
                raise HTTPException(status_code=409, detail={
                    "message": describe_conflicts(conflicts), "conflicts": conflicts})
        fields["reminded"] = 0  # 需 db.py allowed 集合已含 'reminded'

    if not update_event(event_id, **fields):
        raise HTTPException(status_code=404, detail="事件不存在或无有效更新字段")
    speaker.speak("已更新日程")
    return ok(msg="事件已更新")


@app.delete("/api/events/{event_id}")
def remove_event(event_id: int):
    delete_event(event_id)
    speaker.speak("已取消")
    return ok(msg="事件已删除")


def _date_of(event_id: int) -> str:
    """辅助：取某事件当前日期（修改仅传时间、需补日期判冲突时用）。"""
    for e in get_all_events():
        if e["id"] == event_id:
            return e["event_date"]
    return ""


# ====================================================================
# 语音：识别 → 指令编排
# ====================================================================
@app.post("/api/voice/recognize")
async def voice_recognize(file: UploadFile):
    """音频 → 文本（Whisper）。"""
    text = await recognize(file)
    if not text:
        return ok({"text": ""}, "未识别到语音")
    return ok({"text": text})


@app.post("/api/voice/command")
def voice_command(body: VoiceText):
    """
    文本 → 结构化动作（查/删/改/增）。
    返回 data 里含 action 字段，前端据此决定：回填表单 / 弹确认 / 切日期 / 消歧。
    查询为只读，后端已直接播报。
    """
    result = handle_command(body.text)
    return ok(result)


# ====================================================================
# SSE：提醒推送
# ====================================================================
@app.get("/sse/reminders")
async def sse_reminders():
    return EventSourceResponse(sse_manager.subscribe())
```

---

## 五、前端实现

### 5.1 语音指令编排 `useVoiceCommand.js`

按住录音 → 识别 → 指令 → 按 `action` 分发（预填表单 / 切日期 / 确认删除 / 确认修改 / 消歧）。修改遇 409 冲突会询问是否强制。

```javascript
// composables/useVoiceCommand.js
// 语音指令全流程编排（Day3 上午）：
//   按住录音 → /api/voice/recognize 得文本 → /api/voice/command 得动作 → 按 action 分发。
// 查询为只读（后端已播报）；增/删/改均走"确认后再写"，符合方案防误识别原则。
import { ref } from 'vue'
import axios from 'axios'
import { ElMessageBox, ElNotification } from 'element-plus'
import { useRecorder } from './useRecorder'
import { useCalendarStore } from '../stores/calendar'

export function useVoiceCommand({ onPrefillCreate } = {}) {
  const { startRecording, stopRecording } = useRecorder()
  const store = useCalendarStore()
  const busy = ref(false)

  async function start() {
    store.setVoiceState('recording')
    await startRecording()
  }

  async function stop() {
    const blob = await stopRecording()
    store.setVoiceState('processing')
    busy.value = true
    try {
      // 1) 音频 → 文本
      const fd = new FormData()
      fd.append('file', blob, 'voice.webm')
      const rec = await axios.post('/api/voice/recognize', fd)
      const text = rec.data.data.text
      if (!text) {
        ElNotification({ title: '没听清', message: '没有听到您说什么，请再试一次', type: 'info' })
        return
      }
      // 2) 文本 → 动作
      const res = await axios.post('/api/voice/command', { text })
      await dispatch(res.data.data)
    } catch (e) {
      ElNotification({ title: '出错了', message: errMsg(e), type: 'error' })
    } finally {
      busy.value = false
      store.setVoiceState('idle')
    }
  }

  async function dispatch(action) {
    switch (action.action) {
      case 'prefill_create':
        // 交给页面打开预填的创建表单（用户确认后由表单 POST /api/events）
        onPrefillCreate?.({ title: action.title, event_date: action.date, event_time: action.time })
        break
      case 'show_date':
        store.selectedDate = action.date
        await store.fetchEvents(action.date)   // 播报后端已完成
        break
      case 'confirm_delete':
        await confirmDelete(action.event)
        break
      case 'disambiguate_delete':
        await pickThen(action.candidates, '选择要删除的事件', confirmDelete)
        break
      case 'confirm_update':
        await confirmUpdate(action.event, action.new_date, action.new_time)
        break
      case 'disambiguate_update':
        await pickThen(action.candidates, '选择要修改的事件',
          (c) => confirmUpdate(c, c.new_date, c.new_time))
        break
      default: // need_time / not_found
        ElNotification({ title: '语音助手', message: action.speech, type: 'info' })
    }
  }

  async function confirmDelete(ev) {
    try {
      await ElMessageBox.confirm(
        `删除「${ev.title}」(${ev.event_date} ${ev.event_time})？`, '确认删除', { type: 'warning' })
      await axios.delete(`/api/events/${ev.id}`)
      await store.fetchEvents(store.selectedDate)
    } catch (e) {
      if (e !== 'cancel' && e !== 'close') ElNotification({ title: '删除失败', message: errMsg(e), type: 'error' })
    }
  }

  async function confirmUpdate(ev, newDate, newTime) {
    try {
      await ElMessageBox.confirm(
        `把「${ev.title}」改到 ${newDate} ${newTime}？`, '确认修改', { type: 'warning' })
    } catch {
      return // 用户取消
    }
    try {
      await axios.put(`/api/events/${ev.id}`, { event_date: newDate, event_time: newTime })
    } catch (e) {
      // 新时段冲突 → 询问是否强制
      if (e?.response?.status === 409) {
        try {
          await ElMessageBox.confirm(
            `${e.response.data.detail.message}。仍要修改吗？`, '时段冲突', { type: 'warning' })
          await axios.put(`/api/events/${ev.id}?force=true`, { event_date: newDate, event_time: newTime })
        } catch (e2) {
          if (e2 !== 'cancel' && e2 !== 'close') ElNotification({ title: '修改失败', message: errMsg(e2), type: 'error' })
          return
        }
      } else {
        ElNotification({ title: '修改失败', message: errMsg(e), type: 'error' })
        return
      }
    }
    store.selectedDate = newDate
    await store.fetchEvents(newDate)
  }

  // 多候选选择：最小实现用 prompt 选序号；生产可替换为自定义列表弹窗组件
  async function pickThen(candidates, title, fn) {
    const list = candidates.map((c, i) => `${i + 1}. ${c.event_time} ${c.title}`).join('\n')
    try {
      const { value } = await ElMessageBox.prompt(`${list}\n\n请输入序号：`, title, {
        inputPattern: /^\d+$/, inputErrorMessage: '请输入有效序号',
      })
      const target = candidates[parseInt(value, 10) - 1]
      if (target) await fn(target)
    } catch { /* 取消 */ }
  }

  function errMsg(e) {
    const d = e?.response?.data?.detail
    if (typeof d === 'string') return d
    if (d?.message) return d.message
    return e?.message || '未知错误'
  }

  return { busy, start, stop }
}
```

### 5.2 SSE 提醒接收 `useReminder.js`

> 注意：后端推送的是**具名事件** `event: "reminder"`，方案原版用 `source.onmessage` 只能收到匿名(message)事件、收不到提醒。这里改用 `addEventListener('reminder', …)`，并忽略心跳、在彻底断开时兜底重连。

```javascript
// composables/useReminder.js
// SSE 提醒接收（Day3）。
// 注意：后端推送的是【具名事件】 event: "reminder"，
// 原方案用 source.onmessage 只能收到匿名(message)事件，收不到提醒 —— 这里改用 addEventListener。
import { onMounted, onUnmounted } from 'vue'
import { ElNotification } from 'element-plus'

export function useReminder(onReminder) {
  let source = null
  let closedByUs = false

  function connect() {
    // 经 Vite 代理转发到后端（见 vite.config.js 的 /sse 代理）
    source = new EventSource('/sse/reminders')

    source.addEventListener('open', () => {
      console.debug('[SSE] connected')
    })

    source.addEventListener('reminder', (e) => {
      const data = JSON.parse(e.data)
      const ev = data.event
      ElNotification({
        title: '⏰ 事件提醒',
        message: `${ev.event_time} ${ev.title}`,
        duration: 0,            // 不自动关闭
        type: 'warning',
      })
      // 被提醒的事件后端已置 reminded=1，回调让列表刷新状态
      if (typeof onReminder === 'function') onReminder(ev)
    })

    // 心跳，忽略即可（仅用于保活连接）
    source.addEventListener('ping', () => {})

    source.onerror = () => {
      // EventSource 默认会自动重连；仅在彻底 CLOSED 时手动兜底重连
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

## 六、必要的改动（在已有代码上）

### `db.py`（方案原版有 2 个 bug）

```python
from datetime import datetime          # ① 原 update_event 用了却没 import，会 NameError

# update_event 内 allowed 集合加入 'reminded'：
allowed = {"title", "description", "event_date", "event_time",
           "category", "reminder", "reminded"}   # ② 改时间后可重置 reminded 以重新提醒
```

并确保存在 `get_all_events()`（`list_events` 会用到）。

### `requirements.txt` 新增

```
sse-starlette
```

### `frontend/vite.config.js` 增加代理

前端用相对路径调后端，需在 dev server 配代理：

```js
server: {
  proxy: {
    '/api': 'http://localhost:8000',
    '/sse': { target: 'http://localhost:8000', changeOrigin: true },
  }
}
```

---

## 七、关键设计点

**先确认再写库。** `/api/voice/command` 对增/删/改只返回「提案 + action」，前端弹确认后才调 `/api/events`，避免语音误识别直接写入错误事件。查询是只读操作，后端直接播报。

**提醒不漏不重不炸历史。** `select_due` 按「到点（含提前余量）且未提醒」触发：迟到 5 分钟内正常播报（覆盖笔记本短暂休眠等场景），超过则静默标记 `reminded=1`，避免进程重启时炸出一堆过期提醒；配合 `reminded` 字段防重复。

**防冲突。** 事件无时长，按「同日 ±30 分钟」判冲突；命中返回 409 + 冲突列表，`?force=true` 放行。修改时间时排除事件自身、并重置 `reminded` 以便重新提醒。

**修改支持两类语义。** 绝对（"改到后天三点"）走时间解析；相对（"推迟一小时""提前 30 分钟"）由 `parse_relative_delta` 解析分钟数，再按 推迟(+)/提前(-) 叠加到原事件时间。

---

## 八、测试

不依赖 pytest / dateparser / whisper，重型依赖（时间解析/取库/播报）全部用假实现注入，专测意图、匹配、冲突、提醒、编排逻辑。

```bash
cd tests
python3 test_day3.py
```

运行结果：

```
[intent] 意图识别 / 标题抽取 / 修改拆分·相对量 / 模糊匹配 ... 全通过
[conflict] 防冲突 ... 全通过
[reminder] 到点筛选 select_due ... 全通过
[voice_command] add / query / delete / update ... 全通过
========================================
结果: 40 通过, 0 失败
```

测试源码：

```python
"""
Day3 逻辑测试 —— 不依赖 pytest / dateparser / whisper，可直接 `python3 test_day3.py` 运行。
重型依赖（时间解析/取库/播报）全部用假实现注入，专测意图、匹配、冲突、提醒、编排逻辑。
"""
import sys, os
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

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
        {"id": 42, "title": "开会", "event_date": "2026-05-30", "event_time": "09:00", "reminder": 1, "reminded": 0},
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
    {"id": 1, "title": "现在", "event_date": "2026-05-30", "event_time": "09:00", "reminder": 1, "reminded": 0},  # 迟10s→播报
    {"id": 2, "title": "未来", "event_date": "2026-05-30", "event_time": "15:00", "reminder": 1, "reminded": 0},  # 未到→跳过
    {"id": 3, "title": "陈旧", "event_date": "2026-05-29", "event_time": "09:00", "reminder": 1, "reminded": 0},  # 迟一天→静默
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

---

## 九、可演示流程清单

对应交付「完整功能可演示」：

1. 「提醒我后天下午三点开会」→ 弹预填表单 → 确认 → 播报「已添加…」
2. 「明天有什么事」→ 切到明天视图 + 播报「明天有 N 个事件…」
3. 「取消明天的看医生」→ 确认弹窗 → 删除 → 播报「已取消」
4. 「把明天的开会改到后天」/「推迟一小时」→ 确认 → 修改 → 列表刷新
5. 添加一个与现有事件相近时间的事件 → 触发冲突提示 → 选择强制或取消
6. 添加一个「1 分钟后」的事件 → 到点自动语音播报 + 右上角弹窗（SSE）

---

## 附：项目结构（Day3 涉及部分）

```
voice-calendar/
├── backend/
│   ├── main.py          # 并入 main_day3.py 的接入代码
│   ├── db.py            # 按第六节修正 2 处
│   ├── time_parser.py   # Day1（四级时间解析）
│   ├── voice.py         # Day2（Whisper 识别）
│   ├── speaker.py       # Day2（线程安全播报）
│   ├── intent.py        # ★ Day3
│   ├── voice_command.py # ★ Day3
│   ├── conflict.py      # ★ Day3
│   ├── sse_manager.py   # ★ Day3
│   └── reminder.py      # ★ Day3
├── frontend/src/composables/
│   ├── useRecorder.js   # Day2
│   ├── useVoiceCommand.js # ★ Day3
│   └── useReminder.js     # ★ Day3
└── tests/
    └── test_day3.py     # ★ Day3
```
