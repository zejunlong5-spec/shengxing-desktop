"""agent/dialogue_state.py —— 多轮对话上下文状态（槽位继承 / 缺槽补全 / 序号指代）。

设计目标（对应 spec Task 1，FR-1 多轮上下文）：
  1. 出行修正继承：「查明天去北京的火车」→「改成高铁」→「后天的」→「有没有晚上出发的」
     每轮都继承已确认槽位（目的地/日期），只更新变动槽位，生成完整查询交给下游。
  2. 日程补全：「帮我加个会」缺日期时间 → 只追问缺失槽位；用户回答后合并，齐槽则生成完整请求。
  3. 序号指代：查询结果返回后，「把第二个改到后天」定位最近结果第 2 项，注入明确目标。
  4. 上下文边界：新会话 / 显式取消 / 切换到无关意图 → 清空旧上下文，不串台。

实现原则（与 tasks.md Notes 对齐）：
  - 不重写 Agent 主循环，仅在入口做「文本改写 / 缺槽追问」和工具结果处做「结果记录」两处最小接入。
  - 保守优先：任何无法明确归类的输入一律原样透传，绝不破坏现有对话行为（AC-4 回归基线）。
  - 纯函数可离线单测：核心逻辑 apply_context 不依赖 LLM / 网络 / 数据库。
  - 线程安全：session 间并发读写用锁保护（与 session_store 同模式）。
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

# ── 任务类型 ──────────────────────────────────────────────────────
TASK_TRIP_QUERY = "trip_query"        # 查票/订票上下文
TASK_SCHEDULE_QUERY = "schedule_query"
TASK_SCHEDULE_CREATE = "schedule_create"
TASK_SCHEDULE_MODIFY = "schedule_modify"

# 上下文存活 TTL（秒）：超过则视为过期，避免跨天串台
_CONTEXT_TTL = 30 * 60

# 常用城市（与 intent_parser 对齐，用于 from/to 校验；未命中时也接受 2-4 字中文）
_CITIES = {
    "北京", "上海", "广州", "深圳", "杭州", "武汉", "成都", "重庆", "西安", "南京",
    "天津", "苏州", "长沙", "郑州", "青岛", "大连", "厦门", "福州", "合肥", "济南",
    "沈阳", "哈尔滨", "长春", "石家庄", "太原", "南昌", "贵阳", "昆明", "兰州",
    "海口", "三亚", "拉萨", "乌鲁木齐", "呼和浩特", "银川", "西宁", "南宁",
}
# 交通方式关键词 → 槽位值
_MODE_MAP = {
    "高铁": "高铁", "动车": "动车", "火车": "火车", "普快": "普速", "普速": "普速",
    "卧铺": "卧铺", "机票": "机票", "航班": "机票", "飞机": "机票", "机票": "机票",
}
_DAY_OFFSET = {"今天": 0, "明天": 1, "后天": 2, "大后天": 3, "昨天": -1}
_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6,
           "七": 7, "八": 8, "九": 9, "十": 10}


@dataclass
class _State:
    task: Optional[str] = None
    slots: Dict[str, str] = field(default_factory=dict)
    last_results: List[Dict] = field(default_factory=list)   # 序号指代用，存精简结果
    pending_missing: List[str] = field(default_factory=list)  # schedule_create 待补槽位
    pending_task: Optional[str] = None
    updated_at: float = field(default_factory=time.time)


@dataclass
class ContextAction:
    """apply_context 的返回：下游应使用的文本 + 是否直接回复。"""
    text: str
    reply: Optional[str] = None     # 非空 → run_agent 直接返回此追问，不调工具/LLM
    rewritten: bool = False          # text 是否已被上下文改写（便于测试断言）


# ── 存储（线程安全）──────────────────────────────────────────────
_STATES: Dict[str, _State] = {}
_LOCK = threading.Lock()


def _get(sid: str) -> Optional[_State]:
    if not sid:
        return None
    with _LOCK:
        st = _STATES.get(sid)
        if st and (time.time() - st.updated_at) > _CONTEXT_TTL:
            _STATES.pop(sid, None)
            return None
        return st


def _touch(sid: str, st: _State) -> None:
    st.updated_at = time.time()
    with _LOCK:
        _STATES[sid] = st


def clear(session_id: str) -> None:
    """清空会话上下文（reset_session / 显式取消时调用）。"""
    if not session_id:
        return
    with _LOCK:
        _STATES.pop(session_id, None)


def get_state(session_id: str) -> Optional[Dict]:
    """调试/测试用：返回会话状态快照（不可变视图）。"""
    st = _get(session_id)
    if not st:
        return None
    return {"task": st.task, "slots": dict(st.slots),
            "pending_missing": list(st.pending_missing),
            "pending_task": st.pending_task,
            "last_results": list(st.last_results)}


def record_results(session_id: str, tool: str, results: List[Dict]) -> None:
    """工具执行后记录精简结果，供序号指代。仅存 query 类工具。"""
    if tool not in ("query_events", "query_trains", "query_flights"):
        return
    if not session_id or not isinstance(results, list):
        return
    slim: List[Dict] = []
    for i, r in enumerate(results):
        if not isinstance(r, dict):
            continue
        item = {"idx": i + 1}
        for k in ("event_id", "id", "title", "event_time", "train_no",
                  "flightno", "depart_time", "arrive_time"):
            if r.get(k) not in (None, ""):
                item[k] = r.get(k)
        slim.append(item)
    with _LOCK:
        st = _STATES.get(session_id)
        if st is None:
            st = _State()
        st.last_results = slim
        st.updated_at = time.time()
        _STATES[session_id] = st


# ════════════════════════════════════════════════════════════════
#  纯识别函数（不读/写 session，便于单测）
# ════════════════════════════════════════════════════════════════

def _day_to_date(day_word: str) -> str:
    from datetime import date, timedelta
    off = _DAY_OFFSET.get((day_word or "").strip())
    if off is None:
        return ""
    return (date.today() + timedelta(days=off)).isoformat()


def _classify_task(text: str) -> Optional[str]:
    """判断输入是否明确开启一个新任务；不明确返回 None（交给 LLM）。"""
    t = text.strip()
    # 出行查询/订票（"查明天去北京的火车"中「查」与「火车」间可隔多个字）
    if re.search(r"(查|订|买|看).{0,14}(高铁|动车|火车票|火车|机票|航班|飞机|票)", t) or \
       re.search(r"从.{1,10}(到|去|飞).{1,10}", t) or \
       re.search(r"去.{1,6}(的)?(高铁|动车|火车|机票|航班|飞机)", t):
        return TASK_TRIP_QUERY
    # 日程创建
    if re.search(r"(加|建|创建|新增).{0,4}(日程|会|提醒|待办)", t) or \
       re.search(r"提醒我", t):
        return TASK_SCHEDULE_CREATE
    # 日程查询
    if re.search(r"(查|看|有什么).{0,4}(日程|安排|事|会议)", t):
        return TASK_SCHEDULE_QUERY
    # 日程修改/删除（带明确对象时）
    if re.search(r"(改|删|取消).{0,4}(日程|提醒|会)", t):
        return TASK_SCHEDULE_MODIFY
    return None


def _extract_trip_slots(text: str) -> Dict[str, str]:
    """从文本提取出行槽位；提取不到的不出现。"""
    slots: Dict[str, str] = {}
    # from → to
    m = re.search(r"从\s*(.{1,10}?)\s*(?:到|去|飞|-|—|至)\s*(.{1,10}?)(?:的|$|[，。, \s])", text)
    if m:
        f, to = m.group(1).strip(), m.group(2).strip()
        if 1 < len(f) <= 6 and 1 < len(to) <= 6:
            slots["from_city"] = f
            slots["to_city"] = to
    elif re.search(r"(去|到|飞)\s*(.{1,6}?)(?:的|$|[，。,])", text):
        m2 = re.search(r"(去|到|飞)\s*(.{1,6}?)(?:的|$|[，。, \s])", text)
        if m2 and 1 < len(m2.group(2).strip()) <= 6:
            slots["to_city"] = m2.group(2).strip()
    # 出发地单独：「从上海出发」
    m3 = re.search(r"从\s*(.{1,6}?)\s*出发", text)
    if m3 and 1 < len(m3.group(1).strip()) <= 6:
        slots["from_city"] = m3.group(1).strip()
    # 日期：相对日
    for w in ("大后天", "后天", "明天", "今天", "昨天"):
        if w in text:
            slots["date"] = w
            break
    else:
        m4 = re.search(r"(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}月\d{1,2}[日号])", text)
        if m4:
            slots["date"] = m4.group(1)
    # 交通方式
    for kw, val in _MODE_MAP.items():
        if kw in text:
            slots["mode"] = val
            break
    # 时段
    for kw in ("凌晨", "早上", "上午", "中午", "下午", "傍晚", "晚上", "夜间"):
        if kw in text:
            slots["time_period"] = kw
            break
    return slots


def _detect_modification(text: str) -> Optional[Tuple[str, str]]:
    """检测省略式修改，返回 (槽位名, 新值)；非修改返回 None。"""
    t = text.strip()
    # 交通方式：改成高铁 / 换高铁 / 要高铁 / 高铁就行
    m = re.search(r"(?:改成|换|换成|要|只要|选)\s*(高铁|动车|飞机|机票|火车|卧铺|普速)", t)
    if m:
        return ("mode", _MODE_MAP.get(m.group(1), m.group(1)))
    if re.search(r"^(高铁|动车|飞机|机票|火车|卧铺|普速)(就?行|吧|好了)?$", t):
        return ("mode", _MODE_MAP.get(t.rstrip("就好吧了"), t))
    # 日期：后天的 / 改成后天 / 换明天 / 就明天
    for w in ("大后天", "后天", "明天", "今天"):
        if re.search(rf"(?:改成|换|换成|就)?\s*{w}(的|吧)?$", t) or \
           re.search(rf"^{w}的?$", t):
            return ("date", w)
    m2 = re.search(r"(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}月\d{1,2}[日号])", t)
    if m2 and not re.search(r"查|订|从|到|去|飞", t):
        return ("date", m2.group(1))
    # 时段：有没有晚上出发的 / 要下午的 / 晚上的
    for kw in ("凌晨", "早上", "上午", "中午", "下午", "傍晚", "晚上", "夜间"):
        if kw in t and re.search(r"(出发|的|要|有没有|时段|时间)", t):
            return ("time_period", kw)
    # 出发地：改成从上海出发 / 出发地改上海
    m3 = re.search(r"(?:改成|换成)?从\s*(.{1,6}?)\s*出发", t)
    if m3 and 1 < len(m3.group(1).strip()) <= 6:
        return ("from_city", m3.group(1).strip())
    m4 = re.search(r"(?:目的地|到|去)\s*(?:改成|换成|改|换)?\s*(.{1,6}?)$", t)
    if m4 and 1 < len(m4.group(1).strip()) <= 6 and not re.search(r"查|订", t):
        return ("to_city", m4.group(1).strip())
    return None


def _detect_index_reference(text: str) -> Optional[Tuple[int, str]]:
    """检测序号指代：返回 (1-based index, action)。action ∈ modify/delete/book。"""
    m = re.search(r"第\s*([一二两三四五六七八九十\d]+)\s*[个条趟次项]", text)
    if not m:
        return None
    raw = m.group(1)
    if raw.isdigit():
        idx = int(raw)
    else:
        idx = _CN_NUM.get(raw)
        if idx is None:
            return None
    action = "modify"
    if re.search(r"删|取消|去掉|不要", text):
        action = "delete"
    elif re.search(r"订|要|选|买|就", text):
        action = "book"
    return (idx, action)


def _is_cancel(text: str) -> bool:
    t = text.strip()
    return bool(re.search(r"^(算了|不要了|不查了|不订了|取消吧|重来|重新来|换个话题|没事了)", t))


def _rewrite_trip_query(slots: Dict[str, str]) -> str:
    """把继承/更新后的槽位拼成完整出行查询文本。"""
    parts = ["查"]
    date = slots.get("date")
    if date:
        parts.append(date)
    frm = slots.get("from_city")
    to = slots.get("to_city")
    if frm and to:
        parts.append(f"从{frm}到{to}的")
    elif to:
        parts.append(f"去{to}的")
    elif frm:
        parts.append(f"从{frm}出发的")
    mode = slots.get("mode")
    if mode:
        parts.append(mode)
    else:
        parts.append("票")
    period = slots.get("time_period")
    if period:
        parts.append(f"，要{period}出发的")
    return "".join(parts) + "。"


# ════════════════════════════════════════════════════════════════
#  入口：apply_context
# ════════════════════════════════════════════════════════════════

def apply_context(user_text: str, session_id: str) -> ContextAction:
    """用会话上下文改写用户输入；保守地只在明确场景干预，否则原样透传。"""
    original = (user_text or "").strip()
    if not original:
        return ContextAction(text=original)

    st = _get(session_id)
    # 有任务 或 有最近查询结果（序号指代）都算有上下文
    has_ctx = st is not None and (st.task is not None or bool(st.last_results))

    # 1) 显式取消 → 清空上下文，原文透传
    if _is_cancel(original):
        clear(session_id)
        return ContextAction(text=original)

    # 2) 开启明确新任务 → 重置上下文为该任务，提取已知槽位，原文透传
    new_task = _classify_task(original)
    if new_task is not None:
        st = _State(task=new_task)
        if new_task == TASK_TRIP_QUERY:
            st.slots = _extract_trip_slots(original)
        elif new_task == TASK_SCHEDULE_CREATE:
            st.slots = _extract_schedule_create_slots(original)
            st.pending_task = TASK_SCHEDULE_CREATE
            missing = _schedule_create_missing(st.slots)
            if missing:
                st.pending_missing = missing
                _touch(session_id, st)
                return ContextAction(text=original, reply=_ask_missing(missing), rewritten=False)
        elif new_task in (TASK_SCHEDULE_QUERY, TASK_SCHEDULE_MODIFY):
            st.slots = _extract_schedule_create_slots(original)
        _touch(session_id, st)
        return ContextAction(text=original)

    # 3) 无上下文 → 不干预，原文透传
    if not has_ctx:
        return ContextAction(text=original)

    assert st is not None

    # 3.5) 通用序号指代：只要有最近结果且用户用「第N个」指代，就注入明确目标
    #      （日程改/删、订票选第N个都走这里，不依赖 task 类型）
    if st.last_results:
        ref = _detect_index_reference(original)
        if ref:
            idx, action = ref
            target = st.last_results[idx - 1] if 1 <= idx <= len(st.last_results) else None
            if target is not None:
                full = _rewrite_index_ref(target, action, original)
                _touch(session_id, st)
                return ContextAction(text=full, rewritten=True)

    # 4) 缺槽补全回答（schedule_create 待补）
    if st.pending_missing and st.pending_task == TASK_SCHEDULE_CREATE:
        got = _extract_schedule_create_slots(original)
        if got:
            # 轮次只补充钟点时，继承上一轮的下午/上午等时段；若本轮明确说了
            # 新时段，_extract 返回的 period 已覆盖旧值。
            if "time" in got and "period" not in got and st.slots.get("period"):
                period = st.slots["period"]
                hour, minute = got["time"].split(":", 1)
                hh = int(hour)
                if period in ("下午", "傍晚", "晚上") and hh < 12:
                    hh += 12
                elif period == "中午" and hh < 11:
                    hh += 12
                elif period in ("凌晨", "早上", "早晨", "上午") and hh == 12:
                    hh = 0
                got["time"] = f"{hh:02d}:{minute}"
            # 若先补了钟点、下一轮才补时段，也要把已存的小时换算成 24h。
            if "time" not in got and "period" in got and st.slots.get("time"):
                hour, minute = st.slots["time"].split(":", 1)
                hh = int(hour)
                period = got["period"]
                if period in ("下午", "傍晚", "晚上") and hh < 12:
                    hh += 12
                elif period == "中午" and hh < 11:
                    hh += 12
                elif period in ("凌晨", "早上", "早晨", "上午") and hh == 12:
                    hh = 0
                st.slots["time"] = f"{hh:02d}:{minute}"
            st.slots.update(got)
            missing = _schedule_create_missing(st.slots)
            if missing:
                st.pending_missing = missing
                _touch(session_id, st)
                return ContextAction(text=original, reply=_ask_missing(missing))
            # 齐槽 → 生成完整请求交给下游，清空 pending
            st.pending_missing = []
            st.pending_task = None
            full = _rewrite_schedule_create(st.slots)
            _touch(session_id, st)
            return ContextAction(text=full, rewritten=True)
        # 用户答非所问 → 透传（让 LLM 处理），不清 pending
        return ContextAction(text=original)

    # 5) 出行上下文：省略式槽位修改（序号指代已在 3.5 通用处理）
    if st.task == TASK_TRIP_QUERY:
        mod = _detect_modification(original)
        if mod:
            key, val = mod
            st.slots[key] = val
            _touch(session_id, st)
            return ContextAction(text=_rewrite_trip_query(st.slots), rewritten=True)

    # 6) 其它：透传，不干预（不清空上下文，让 LLM 自然处理）
    return ContextAction(text=original)


# ── schedule_create 辅助 ──────────────────────────────────────────
def _extract_schedule_create_slots(text: str) -> Dict[str, str]:
    slots: Dict[str, str] = {}
    # 标题：「加个{title}」「提醒我{title}」
    m = re.search(r"(?:加|建|创建|新增)\s*(?:个|一项)?\s*(.{1,20}?)(?:，|。|,|$)", text)
    if m and m.group(1).strip():
        slots["title"] = m.group(1).strip()
    m2 = re.search(r"提醒我\s*(.{1,20}?)(?:，|。|,|$)", text)
    if m2 and m2.group(1).strip():
        slots["title"] = m2.group(1).strip()
    # 日期
    for w in ("大后天", "后天", "明天", "今天"):
        if w in text:
            slots["date"] = w
            break
    else:
        m3 = re.search(r"(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}月\d{1,2}[日号])", text)
        if m3:
            slots["date"] = m3.group(1)
    # 时段只表示大致区间，不能替代具体钟点（否则「明天下午」会被误判为时间已齐）。
    period = ""
    for kw in ("凌晨", "早上", "早晨", "上午", "中午", "下午", "傍晚", "晚上"):
        if kw in text:
            period = kw
            slots["period"] = kw
            break

    # 中文钟点：「三点」「九点半」「下午三点十五分」。
    cn_digits = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
                 "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}

    def cn_num(value: str):
        if value.isdigit():
            return int(value)
        if value == "十":
            return 10
        if "十" in value:
            left, _, right = value.partition("十")
            tens = cn_digits.get(left, 1) if left else 1
            ones = cn_digits.get(right, 0) if right else 0
            return tens * 10 + ones
        return cn_digits.get(value)

    clock = re.search(
        r"([0-9一二两三四五六七八九十]{1,3})\s*(?:点|时)"
        r"\s*(半|[0-9一二两三四五六七八九十]{1,3}\s*分?)?",
        text,
    )
    m4 = re.search(r"(\d{1,2})\s*[:：]\s*(\d{1,2})", text)
    if m4:
        hh, mm = int(m4.group(1)), int(m4.group(2))
    elif clock:
        hh = cn_num(clock.group(1))
        minute_text = (clock.group(2) or "").strip()
        if minute_text == "半":
            mm = 30
        else:
            mm = cn_num(minute_text.replace("分", "").strip()) if minute_text else 0
        if hh is None or mm is None:
            hh = mm = None
    else:
        hh = mm = None

    if hh is not None and mm is not None and 0 <= hh <= 23 and 0 <= mm <= 59:
        if period in ("下午", "傍晚", "晚上") and hh < 12:
            hh += 12
        elif period == "中午" and hh < 11:
            hh += 12
        elif period in ("凌晨", "早上", "早晨", "上午") and hh == 12:
            hh = 0
        slots["time"] = f"{hh:02d}:{mm:02d}"
    return slots


def _schedule_create_missing(slots: Dict[str, str]) -> List[str]:
    missing = []
    if not slots.get("date"):
        missing.append("date")
    if not slots.get("time"):
        missing.append("time")
    return missing


def _ask_missing(missing: List[str]) -> str:
    label = {"date": "日期（几月几号或明天/后天）", "time": "时间（几点）"}
    parts = [label[m] for m in missing if m in label]
    if not parts:
        parts = ["缺少的信息"]
    return "好的，还需要你告诉我" + "、".join(parts) + "，我再帮你创建。"


def _rewrite_schedule_create(slots: Dict[str, str]) -> str:
    # 使用「明天15:00加个会」的自然语序；不要在标题后追加“日程/时间是”，
    # 否则确定性槽位解析会把这些连接词误并入 title。
    when = (slots.get("date") or "") + (slots.get("time") or "")
    title = (slots.get("title") or "日程").strip()
    return f"{when}加个{title}。"


def _rewrite_index_ref(target: Dict, action: str, original: str) -> str:
    """把序号指代改写成带明确目标的请求。"""
    label = target.get("title") or target.get("flightno") or target.get("train_no") or f"第{target.get('idx')}项"
    t = target.get("event_time") or target.get("depart_time") or ""
    base = f"第{target.get('idx')}项"
    extra = ""
    if action == "modify":
        extra = "（修改：" + original + "）"
    elif action == "delete":
        return f"删除日程{base}（{label}，{t}）。"
    elif action == "book":
        return f"预订{base}（{label}）。"
    return f"{base}（{label}，{t}）{extra}"
