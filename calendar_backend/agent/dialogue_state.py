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
    reset_pending: bool = False      # 新任务/取消/退出：使旧的待确认写操作失效
    allowed_write_tools: Optional[frozenset] = None  # 序号意图允许的日程写工具；空集表示禁止写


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


def record_results(session_id: str, tool: str, results: Any) -> None:
    """工具执行后记录精简结果，供序号指代。仅存 query 类工具。

    兼容 data 直接为 list（query_events）以及 dict 内嵌 events/trains/
    flights/list（query_trains 等），不能因为外层是 dict 就丢弃日程列表。
    """
    if tool not in ("query_events", "query_trains", "query_flights"):
        return
    if not session_id:
        return
    if isinstance(results, dict):
        # query_trains 的标准信封为 data.days[].trains；先按天展开，
        # 否则外层 dict 没有直接 trains 字段时，后续序号指代仍为空。
        days = results.get("days")
        if isinstance(days, list):
            flattened = []
            for day in days:
                if not isinstance(day, dict) or not isinstance(day.get("trains"), list):
                    continue
                for train in day["trains"]:
                    if not isinstance(train, dict):
                        continue
                    item = dict(train)
                    if not item.get("date") and day.get("date"):
                        item["date"] = day["date"]
                    flattened.append(item)
            results = flattened
        else:
            nested = None
            for key in ("events", "trains", "flights", "list", "items"):
                value = results.get(key)
                if isinstance(value, list):
                    nested = value
                    break
            if nested is None and all(
                k in results for k in ("train_no", "depart_time")
            ):
                nested = [results]
            results = nested or []
    if not isinstance(results, list):
        return
    slim: List[Dict] = []
    for i, r in enumerate(results):
        if not isinstance(r, dict):
            continue
        item = {"idx": i + 1}
        for k in ("event_id", "id", "title", "event_time", "date", "train_no",
                  "flightno", "depart_time", "arrive_time"):
            if r.get(k) not in (None, ""):
                item[k] = r.get(k)
        slim.append(item)
    with _LOCK:
        st = _STATES.get(session_id)
        if st is None:
            # 查询可能由 fast_path 直接执行，尚未经过 apply_context；
            # 必须同时建立查询任务，否则后续序号指代没有归属。
            inferred_task = (
                TASK_SCHEDULE_QUERY if tool == "query_events"
                else TASK_TRIP_QUERY if tool in ("query_trains", "query_flights")
                else None
            )
            st = _State(task=inferred_task)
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


_AFFIRMATIVE_RE = re.compile(
    r"^(确认|确认创建|确认新增|确认强制创建|确认仍要强制创建|确认强制新增|确认仍要强制新增|"
    r"确认强制修改|确认仍要强制修改|"
    r"确认修改|确认删除|强制创建|强制新增|仍要强制创建|仍要强制新增|强制修改|仍要强制修改|"
    r"确定|确定创建|确定新增|确定强制新增|确定修改|确定删除|同意|是的?|对的?|嗯|好的?|行|"
    r"可以的?|没错|就它|就这个|删吧|删除吧|改吧|修改吧|确认一下|确定一下)"
    # 允许“确认新增这条日程/确认删除这个提醒”等纯指代；不能附带新目标或后续指令。
    r"(?:(?:这条|这个|该)\s*(?:日程|事件|安排|提醒|操作)?|(?:日程|事件|安排|提醒|操作))?"
    r"([，,。!！\s]*(吧|啊|呀|了))*[，,。!！\s]*$"
)
_NEGATIVE_RE = re.compile(
    r"(不确定|不要|不是|不对|不好|不行|不可以|没有|没确认|"
    r"别删|别改|不删|不改|算了|不用|再想想|考虑一下|等等)"
)


def is_affirmative_only(text: str) -> bool:
    """纯确认回答；是否真的授权由 agent 的 pending/目标/历史校验决定。"""
    value = (text or "").strip()
    return bool(_AFFIRMATIVE_RE.match(value)) and not bool(_NEGATIVE_RE.search(value))


def _classify_task(text: str) -> Optional[str]:
    """判断输入是否明确开启一个新任务；不明确返回 None（交给 LLM）。"""
    t = text.strip()
    # 出行查询/订票（"查明天去北京的火车"中「查」与「火车」间可隔多个字）
    if re.search(r"(查|订|买|看).{0,14}(高铁|动车|火车票|火车|机票|航班|飞机|票)", t) or \
       re.search(r"从.{1,10}(到|去|飞).{1,10}", t) or \
       re.search(r"去.{1,6}(的)?(高铁|动车|火车|机票|航班|飞机)", t):
        return TASK_TRIP_QUERY
    # 日程创建。尾部“只查车次，不要创建日程”是只读查询的约束，
    # 不能覆盖前面的出行意图并触发创建缺槽追问。
    create_intent_text = re.sub(
        r"(?:不要|不用|不想|不准|不能|不可以|不会|不愿|不打算|不允许|"
        r"不|未|没|勿|别|请勿|禁止|严禁|无需|无须|"
        r"暂缓|推迟|延期|延后|先不|先别|稍后再|明天再处理)"
        r"(?:再|要|去|随便|随意|擅自|私自|主动|直接|现在|马上|给我|帮我)*"
        r"\s*(?:创建|新增|加|建立|添加)"
        r"\s*(?:任何|所有|新的|一个|一项|个|条)*"
        r"\s*(?:日程|会议|会|提醒|待办|事件)?",
        "", t, flags=re.I,
    )
    if re.search(r"(加|建|创建|新增).{0,4}(日程|会|提醒|待办)", create_intent_text) or \
       re.search(r"提醒我", create_intent_text):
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


_NON_CALENDAR_OBJECT_RE = re.compile(
    r"文件|文件夹|文档|相片|照片|图片|截图|视频|音频|音乐|电影|下载|"
    r"目录|进程|程序|软件|应用|任务窗口|磁盘|硬盘|压缩包|表格|"
    r"PDF|PPT|PowerPoint|Word|Excel|SMS|短信|邮件|会议纪要|纪要|附件|"
    r"安装包|安装程序|可执行文件|快捷方式|日志|缓存|"
    r"[A-Za-z]:[\\/]|\.(?:pdf|docx?|xlsx?|pptx?|zip|rar|7z|exe|msi|txt|png|jpe?g|mp4|mp3)(?![A-Za-z])",
    re.I,
)
_INDEX_REF_RE = re.compile(
    r"第\s*([一二两三四五六七八九十\d]+)\s*"
    r"(?:[个条趟次项]|(?![周期天年月日号]))"
)
_CN_INDEX_TOKEN = r"第?\s*[一二两三四五六七八九十\d]+\s*[个条趟次项]?"
_COORDINATED_INDEX_RE = re.compile(
    r"第\s*[一二两三四五六七八九十\d]+\s*[个条趟次项]?"
    r"\s*(?:和|与|跟|及|、|，|,)\s*"
    + _CN_INDEX_TOKEN
    + r"|第\s*[一二两三四五六七八九十\d]+\s*[个条趟次项]?"
    r"\s*第?\s*[一二两三四五六七八九十\d]+\s*[个条趟次项]?"
    r"(?=\s*(?:都|全|一起|一并|同时|删除|删掉|删去|删|修改|改|取消|移除))"
)
_EN_ORDINAL = r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
_EN_INDEX_RE = re.compile(
    r"\b(?:the\s+)?(?:" + _EN_ORDINAL
    + r"|item\s+(?:one|two|three|four|five|\d+))\b",
    re.I,
)
_EN_COORDINATED_INDEX_RE = re.compile(
    r"\b(?:" + _EN_ORDINAL + r"|item\s+(?:one|two|three|four|five|\d+))\b"
    r"[^.!?。！？]{0,40}?\b(?:and|,|，)\s*(?:the\s+)?"
    r"(?:" + _EN_ORDINAL + r"|one|two|three|four|five|\d+)\b",
    re.I,
)
_BARE_INDEX_RE = re.compile(
    r"^\s*第?\s*([一二两三四五六七八九十\d]+)\s*[个条趟次项]?"
    r"\s*(?:吧|啊|呀|谢谢|麻烦你)?\s*[。！!？?]?\s*$"
)
_EN_CALENDAR_OBJECT_RE = re.compile(
    r"\b(?:calendar|schedule|event|reminder|meeting(?!\s+minutes)|appointment)\b",
    re.I,
)
_CALENDAR_OBJECT_RE = re.compile(r"日程|会议|提醒|待办|安排|行程|事件|事项|约会")
_INDEX_ACTION_RE = re.compile(
    r"删除|删掉|删去|删了|移除|取消|修改|改到|改成|改期|调整|换成|换到|"
    r"延期|提前|预订|购买|买票|选择|就要|要|选"
)
_NEGATION_CONTEXT_RE = re.compile(
    r"(?:不要|不用|别|无需|不许|不能|不想|不打算|不希望|不愿|不|未|没有)"
    r"[^，,。；;！!？?]{0,10}$"
)


def _verb_is_negated(text: str, start: int) -> bool:
    """动词前同一小句是否有否定；“不要急着删除”也属于否定。"""
    prefix = re.split(r"[，,。；;！!？?]|然后|接着", text[:start])[-1]
    return bool(_NEGATION_CONTEXT_RE.search(prefix))


def _detect_index_reference(text: str) -> Optional[Tuple[int, str]]:
    """检测序号指代：返回 (1-based index, action)。action ∈ modify/delete/book。"""
    m = re.search(r"第\s*([一二两三四五六七八九十\d]+)\s*[个条趟次项]", text)
    bare = _BARE_INDEX_RE.fullmatch(text)
    if not m and bare:
        m = bare
    if not m:
        return None
    raw = m.group(1)
    if raw.isdigit():
        idx = int(raw)
    else:
        idx = _CN_NUM.get(raw)
        if idx is None:
            return None
    # “第二个PPT/短信/Word”等未知名词不得因有序号就映射成日程。
    # 只有明确日程对象、动作紧跟序号，或“把第二个改到…”等省略名词结构才允许。
    if not _CALENDAR_OBJECT_RE.search(text):
        after = text[m.end():]
        before = text[:m.start()]
        # 车票等非日程结果允许“我要第一个/选第二个”；日程写操作的
        # 未知名词保护在 apply_context 中按 task 再收紧。
        after_action = re.sub(
            r"^(?:(?:不要|不用|别|不|急着|先|再|也|都|还|要|想|马上|"
            r"给我|请|帮我|一下)\s*)+",
            "",
            after.lstrip(" ，,。:："),
        )
        before_action_only = (
            not re.sub(r"[\s，,。:：吧啊呀！!？?]", "", after)
            and bool(_INDEX_ACTION_RE.search(before[-12:]))
        )
        if re.search(r"火车|高铁|车票|航班|机票|酒店", text) or bare:
            before_action_only = True
        if not (_INDEX_ACTION_RE.match(after_action) or before_action_only
                or re.search(r"(?:把|将|对)\s*$", before)):
            return None
    # 已知文件/进程等非日程对象一律不映射。
    if _NON_CALENDAR_OBJECT_RE.search(text):
        return None
    # 按每个动词所在小句判断否定，允许“不要急着删除”“不删除也不修改”。
    delete_matches = list(re.finditer(r"删除|删掉|删去|取消|去掉|移除|删吧|删", text))
    modify_matches = list(re.finditer(
        r"修改|改到|改成|改期|调整|换成|换到|改一下|延期|提前|改", text,
    ))
    positive_delete = [m for m in delete_matches if not _verb_is_negated(text, m.start())]
    positive_modify = [m for m in modify_matches if not _verb_is_negated(text, m.start())]
    if positive_delete and positive_modify:
        action = "ambiguous"
    elif positive_delete:
        action = "delete"
    elif positive_modify:
        action = "modify"
    elif delete_matches or modify_matches:
        action = "negate"
    elif re.search(r"预订|订(?:一张|一个|票|酒店)?|购买|买票|选定|选择|就要", text):
        action = "book"
    else:
        # 保留原有省略动词的修改语义；“我要修改”不会因“要”误入预订。
        action = "modify"
    return (idx, action)


def _is_cancel(text: str) -> bool:
    t = text.strip()
    return bool(re.search(
        r"^(算了|不要了|不用了|不查了|不订了|取消|取消吧|重来|重新来|换个话题|没事了)"
        r"[吧啊呀了。！!，,\s]*$",
        t,
    ))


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

    # 确认/否定的解释权属于 agent 的待确认写操作闸门，不能把
    # “确认新增这条日程”重新分类成缺少日期的新创建任务。
    if is_affirmative_only(original):
        return ContextAction(text=original)

    st = _get(session_id)
    # 有任务 或 有最近查询结果（序号指代）都算有上下文
    has_ctx = st is not None and (st.task is not None or bool(st.last_results))

    # 1) 显式取消 → 清空上下文，原文透传
    if _is_cancel(original):
        clear(session_id)
        return ContextAction(text=original, reset_pending=True)

    # 多个序号目标不能压缩成一个 event_id；包括“第二和第三个”这种
    # 只在第一个目标出现“第”的协调结构，必须在模型执行前要求拆单。
    if (len(_INDEX_REF_RE.findall(original)) > 1
            or len(_EN_INDEX_RE.findall(original)) > 1
            or _EN_COORDINATED_INDEX_RE.search(original)
            or _COORDINATED_INDEX_RE.search(original)):
        return ContextAction(
            text=original,
            reply="一次只能确认一项或一个日程目标，请分开说明具体要处理哪一项。",
            reset_pending=True,
        )

    if _BARE_INDEX_RE.fullmatch(original) and not (st and st.last_results):
        return ContextAction(
            text=original,
            reply="请先查询日程或车票，再告诉我选择哪一项；当前没有可对应的列表。",
            allowed_write_tools=frozenset(), reset_pending=True,
        )

    # 文件、邮件、进程等不是日程对象；带序号或删除/修改/结束等写意图时，
    # 禁止模型擅自映射成日程 update/delete。“播放音乐”等媒体指令不在此列。
    unknown_index_object = False
    index_match = _INDEX_REF_RE.search(original) or _EN_INDEX_RE.search(original)
    if (index_match and not _BARE_INDEX_RE.fullmatch(original)
            and not _CALENDAR_OBJECT_RE.search(original)
            and not _EN_CALENDAR_OBJECT_RE.search(original)):
        after = original[index_match.end():].lstrip(" ，,。:：")
        after_action = re.sub(
            r"^(?:(?:不要|不用|别|不|急着|先|再|也|都|还|要|想|马上|"
            r"给我|请|帮我|一下)\s*)+",
            "", after,
        )
        unknown_index_object = bool(after) and not _INDEX_ACTION_RE.match(after_action)
        if _EN_INDEX_RE.search(original) and not _EN_CALENDAR_OBJECT_RE.search(original):
            unknown_index_object = True
    if ((_NON_CALENDAR_OBJECT_RE.search(original) or unknown_index_object)
            and (index_match
                 or re.search(r"删除|删掉|删去|移除|清空|抹掉|修改|改|更新|"
                              r"关闭|关掉|结束|终止|杀掉|杀死|强杀", original))):
        return ContextAction(
            text=original, allowed_write_tools=frozenset(), reset_pending=True,
        )

    # 1.5) 序号指代优先于“新任务”分类：「删除第二个日程」「取消第一个会议」
    #      本身也会被分类为修改任务，若先重建状态会清空 last_results。
    #      越界时明确提示，不任意选择，也不清空最近结果。
    if st is not None and st.last_results:
        ref = _detect_index_reference(original)
        if ref:
            idx, action = ref
            target = st.last_results[idx - 1] if 1 <= idx <= len(st.last_results) else None
            if target is None:
                return ContextAction(
                    text=original,
                    reply=f"没有找到第 {idx} 项。最近结果只有 {len(st.last_results)} 项，请重新查询或换个序号。",
                    reset_pending=True,
                )
            if action == "negate":
                clear_pending = _State(task=st.task, last_results=list(st.last_results))
                _touch(session_id, clear_pending)
                return ContextAction(
                    text=original, reply="好的，不会对这一项执行这些操作。",
                    reset_pending=True,
                )
            if action == "ambiguous":
                return ContextAction(
                    text=original,
                    reply="这句话里同时有修改和删除，请只保留一个明确操作，我不会猜测执行。",
                    reset_pending=True,
                )
            if _BARE_INDEX_RE.fullmatch(original) and st.task != TASK_TRIP_QUERY:
                return ContextAction(
                    text=original,
                    reply=f"你想对第 {idx} 项做什么？请明确说明修改、删除或其他操作。",
                    allowed_write_tools=frozenset(), reset_pending=True,
                )
            if action == "modify" and st.task == TASK_TRIP_QUERY:
                action = "book"
            full = _rewrite_index_ref(target, action, original)
            allowed_writes = {
                "modify": frozenset({"update_event"}),
                "delete": frozenset({"delete_event"}),
                "book": frozenset(),
            }.get(action)
            _touch(session_id, st)
            return ContextAction(
                text=full, rewritten=True, allowed_write_tools=allowed_writes,
            )

    # 2) 开启明确新任务 → 重置上下文为该任务，提取已知槽位，原文透传
    new_task = _classify_task(original)
    if new_task is not None:
        # 明确切换到不同任务时，旧查询结果/待补槽位不得串用；
        # 同类的“查日程”连续追问则保留最近结果，便于序号指代。
        previous_task = st.task if st is not None else None
        if previous_task != new_task or new_task == TASK_TRIP_QUERY:
            st = _State(task=new_task)
        else:
            st = _State(task=new_task, last_results=list(st.last_results) if st else [])
        if new_task == TASK_TRIP_QUERY:
            st.slots = _extract_trip_slots(original)
        elif new_task == TASK_SCHEDULE_CREATE:
            st.slots = _extract_schedule_create_slots(original)
            st.pending_task = TASK_SCHEDULE_CREATE
            missing = _schedule_create_missing(st.slots)
            if missing:
                st.pending_missing = missing
                _touch(session_id, st)
                return ContextAction(
                    text=original, reply=_ask_missing(missing),
                    rewritten=False, reset_pending=True,
                )
            # 「今晚/明晚」同时含日期和时段。齐全后直接给模型明确的 24h
            # 表达，避免它把晚上八点理解成 08:00 或再次追问日期。
            if st.slots.get("remind") and re.search(r"今晚|今夜|明晚|今早|明早|今日", original):
                full = _rewrite_schedule_create(st.slots)
                _touch(session_id, st)
                return ContextAction(text=full, rewritten=True)
        elif new_task in (TASK_SCHEDULE_QUERY, TASK_SCHEDULE_MODIFY):
            st.slots = _extract_schedule_create_slots(original)
        _touch(session_id, st)
        return ContextAction(text=original, reset_pending=True)

    # 3) 明确切换到无关任务或结束/退出：丢弃旧任务和结果。不能只列天气，
    #    否则“导航到天安门”中的“到天安门”会被当成出行目的地修改。
    #    这里只处理意图边界，不妨碍“有没有晚上出发的”等出行追问。
    if re.search(
        r"(天气|气温|温度|讲个?(?:笑话|故事)|说个?(?:笑话|故事)|"
        r"笑话|故事|你是谁|介绍一下你|"
        r"导航(?:到|去|前往)?|路线|怎么走|怎么去|"
        r"结束导航|停止导航|不用导航|不导了|"
        r"别听了|不听了|闭嘴|安静|退出吧|退下|先这样|不聊了|别说了|"
        r"(?:停止|结束|别|不要|暂停)(?:阅读|朗读|读一下)|"
        r"读一下|念一下|打开(?:浏览器|记事本|计算器|资源管理器|文件管理器|我的电脑|微信)|"
        r"音量|静音|大声|小声|大点声|小点声|声音(?:大|小|高|低|调|开|关)|"
        r"播放|暂停|停止播放|下一首|上一首|下一曲|上一曲|"
        r"(?:关闭|关掉|关了|结束|退出|切换|打开).{0,8}(?:网页|页面|标签页|浏览器)|"
        r"(?:把|将).{0,12}(?:网页|页面|标签页|浏览器|音乐|播放器|声音).{0,8}"
        r"(?:关闭|关掉|关了|暂停|停止|静音)|"
        r"(?:网页|页面|标签页|浏览器|音乐).{0,5}(?:关掉|关闭|关了|暂停|停止)|"
        r"截屏|截图|截个屏)",
        original,
    ):
        clear(session_id)
        return ContextAction(text=original, reset_pending=True)

    # 4) 无上下文 → 不干预，原文透传
    if not has_ctx:
        return ContextAction(text=original)

    assert st is not None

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
        # 复用日程标题剥离规则，避免把「今晚八点」当成要做的事。
        from intent import extract_title
        slots["title"] = extract_title(text, "add") or m2.group(1).strip()
        slots["remind"] = "1"
    # 日期。「今晚/明晚/今早」本身已经同时包含日期和时段，不能只识别
    # 「今天/明天」，否则会追问已经提供过的日期，或把晚上八点当成八点。
    relative_days = (
        ("大后天", "大后天", ""),
        ("后天", "后天", ""),
        ("明天", "明天", ""),
        ("今晚", "今天", "晚上"),
        ("今夜", "今天", "晚上"),
        ("明晚", "明天", "晚上"),
        ("今早", "今天", "早上"),
        ("明早", "明天", "早上"),
        ("今天", "今天", ""),
        ("今日", "今天", ""),
    )
    for word, date_word, period_word in relative_days:
        if word in text:
            slots["date"] = date_word
            if period_word:
                slots["period"] = period_word
            break
    else:
        m3 = re.search(r"(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}月\d{1,2}[日号])", text)
        if m3:
            slots["date"] = m3.group(1)
    # 时段只表示大致区间，不能替代具体钟点（否则「明天下午」会被误判为时间已齐）。
    # 明确说出的「晚上/下午」等优先于「今晚/明晚」中隐含的时段。
    period = slots.get("period", "")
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
    if slots.get("remind"):
        return f"{when}提醒我{title}。"
    return f"{when}加个{title}。"


def _rewrite_index_ref(target: Dict, action: str, original: str) -> str:
    """把序号指代改写成带真实目标 id 的请求。

    update_event 需要 event_id；仅写“第2项”模型只能猜，因此显式注入。
    delete/book 同样带上可用 id/编号，避免选错对象。
    """
    label = target.get("title") or target.get("flightno") or target.get("train_no") or f"第{target.get('idx')}项"
    t = target.get("event_time") or target.get("depart_time") or ""
    base = f"第{target.get('idx')}项"
    event_id = target.get("event_id")
    if event_id in (None, "") and not (target.get("train_no") or target.get("flightno")):
        # 只有日程类的通用 id 才能作为 event_id；车次/航班 id 不是日程标识。
        event_id = target.get("id")
    target_clause = (
        f"{base}（event_id={event_id}，{label}，{t}）"
        if event_id not in (None, "")
        else f"{base}（{label}，{t}）"
    )
    extra = ""
    if action == "modify":
        extra = "（原始要求：" + original + "；保留该日程未提及的标题、时间等字段）"
    elif action == "delete":
        return f"删除日程{target_clause}。"
    elif action == "book":
        return f"预订{target_clause}。"
    return f"修改日程{target_clause}{extra}"
