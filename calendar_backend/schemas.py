from pydantic import BaseModel, Field, field_validator
from typing import Optional, List, Dict, Any
from datetime import date as date_type


# ── 事件 CRUD 模型 ──────────────────────────────────────────────

class EventCreate(BaseModel):
    title:       str  = Field(..., min_length=1, max_length=100)
    event_date:  str  = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    event_time:  str  = Field(..., pattern=r"^\d{2}:\d{2}$")
    description: str  = Field("", max_length=500)
    category:    str  = Field("default", max_length=20)
    reminder:    bool = True

    @field_validator("event_date")
    @classmethod
    def validate_date(cls, v):
        try:
            date_type.fromisoformat(v)
        except ValueError:
            raise ValueError(f"日期格式无效: {v}")
        return v

    @field_validator("event_time")
    @classmethod
    def validate_time(cls, v):
        h, m = int(v.split(":")[0]), int(v.split(":")[1])
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError(f"时间范围无效: {v}")
        return v


class EventUpdate(BaseModel):
    title:       Optional[str]  = Field(None, min_length=1, max_length=100)
    event_date:  Optional[str]  = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    event_time:  Optional[str]  = Field(None, pattern=r"^\d{2}:\d{2}$")
    description: Optional[str]  = Field(None, max_length=500)
    category:    Optional[str]  = Field(None, max_length=20)
    reminder:    Optional[bool] = None


# ── 语音识别响应 ────────────────────────────────────────────────

class RecognizeResponse(BaseModel):
    """POST /api/voice/recognize 的 data 字段"""
    text:          str            # 识别文本（可能为空）
    confidence:    float          # 0–1
    model_used:    str            # "ali_isi" / "none"
    fallback_used: bool
    warning:       Optional[str]  # 展示给用户的提示
    action:        str            # proceed / confirm_required / manual_input
    intent:        Optional[str]  # action=proceed 时有值


# ── NLP 解析响应 ────────────────────────────────────────────────

class AddInfo(BaseModel):
    date:        Optional[str]
    time:        Optional[str]
    title:       str
    description: str = ""

class QueryInfo(BaseModel):
    start_date: Optional[str]
    end_date:   Optional[str]
    keyword:    Optional[str]

class DeleteInfo(BaseModel):
    date:    Optional[str]
    keyword: str

class UpdateInfo(BaseModel):
    search_date: Optional[str]
    keyword:     str
    new_date:    Optional[str]
    new_time:    Optional[str]
    new_title:   Optional[str]

class ParseResult(BaseModel):
    """POST /api/voice/parse 的 data 字段"""
    intent:     str                   # add / query / delete / update
    add:        Optional[AddInfo]     = None
    query:      Optional[QueryInfo]   = None
    delete:     Optional[DeleteInfo]  = None
    update:     Optional[UpdateInfo]  = None
    confidence: float
    ambiguity:  Optional[str]         = None
    method:     str                   # llm / fallback


# ── 语音指令请求（Day3 voice_command）────────────────────────────

class VoiceCommandReq(BaseModel):
    """POST /api/voice/command 请求体"""
    text: str = Field(..., min_length=1, max_length=500, description="用户语音识别后的文本")


# ── 通用请求 ────────────────────────────────────────────────────

class VoiceParseRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=500)


# ════════════════════════════════════════════════════════════════════
# ── Day4 新增：行程分析模型 ────────────────────────────────────────
# ════════════════════════════════════════════════════════════════════

class AgendaRequest(BaseModel):
    """POST /api/agenda/analyze 请求体；全部可缺省（后端有兜底范围/城市）。"""
    start_date: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date:   Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    home_city:  Optional[str] = Field(None, max_length=20)
    sections:   Optional[List[str]] = None    # 子集：["analysis","briefing","booking"]
    # 前端 IndexedDB 中的事件（日历唯一真相源）。显式传 [] 也表示「零事件」，
    # 此时绝不能回退查 SQLite；只有 None（老客户端/内部调用）才查后端库。
    events:     Optional[List[Dict[str, Any]]] = Field(None, max_length=5000)


# ── 响应模型（文档型，仅说明 data 结构；路由实际返回 dict，风格同 Day1）──

class DayBrief(BaseModel):
    date:    str
    weekday: str
    summary: str
    tips:    List[str] = []


class DataAnalysis(BaseModel):
    range:            Dict[str, Optional[str]]
    total_events:     int
    days_with_events: int
    busiest_day:      Optional[Dict]            # {date, count} | None
    by_category:      Dict[str, int]
    by_day:           List[Dict]                # [{date, count, first, last}]
    tight_pairs:      List[Dict]                # [{date, a, a_time, b, b_time, gap_minutes}]
    reminders_on:     int


class DailyBriefing(BaseModel):
    briefs: List[Dict]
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
    outbound:       Dict
    return_:        Optional[Dict] = Field(None, alias="return")
    notes:          str


class BookingPlan(BaseModel):
    home_city:          str
    transit_buffer_min: int
    trips:              List[Dict]
    disclaimer:         str


class AgendaReport(BaseModel):
    """/api/agenda/analyze 的 data 字段。"""
    scope:         Dict[str, str]
    home_city:     str
    generated_at:  str
    data_analysis: Optional[Dict] = None
    daily_briefing: Optional[Dict] = None
    booking_plan:  Optional[Dict] = None


# ════════════════════════════════════════════════════════════════════
# ── Day4 增强：火车票实时查询模型 ──────────────────────────────────
# ════════════════════════════════════════════════════════════════════

class TrainQueryRequest(BaseModel):
    """POST /api/agenda/query-trains 请求体"""
    from_station: str = Field(..., min_length=1, max_length=30, description="出发城市/站名")
    to_station:   str = Field(..., min_length=1, max_length=30, description="目的城市/站名")
    start_date:   Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date:     Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class CandidateTrain(BaseModel):
    """单趟车次信息"""
    train_no:        str
    depart_time:     str              # "08:30"
    arrive_time:     str              # "12:15"
    duration:        str              # "03:45"
    seats:           Dict             # {"二等座": "有", "一等座": "无", ...}
    has_conflict:    bool = False     # 是否与日历事件冲突
    conflict_titles: List[str] = []   # 冲突事件标题
    available:       bool = False     # 是否满足"空闲"条件
    deeplink:        str = ""         # 12306 跳转链接


# ════════════════════════════════════════════════════════════════════
# ── Day5 新增：行程规划 + 车次选定模型 ─────────────────────────────
# ════════════════════════════════════════════════════════════════════

class PlanTripRequest(BaseModel):
    """POST /api/agenda/plan-trip 请求体
    支持两模式：
      - manual: 传 from_station + to_station（站名，前端手动填的）
      - auto:   传 from_city + to_city（城市名，日历探测的）
    """
    mode:            str  = Field("manual", pattern=r"^(manual|auto)$")
    from_station:    Optional[str] = Field(None, max_length=30)
    to_station:      Optional[str] = Field(None, max_length=30)
    from_city:       Optional[str] = Field(None, max_length=20)
    to_city:         Optional[str] = Field(None, max_length=20)
    dates:           List[str] = Field(default_factory=list, max_length=4)
    period:          str = Field("any", pattern=r"^(am|pm|any)$")
    anchor_event_id: Optional[int] = None


class SelectTrainRequest(BaseModel):
    """POST /api/agenda/select-train 请求体"""
    trip:            Dict                # Trip 对象
    train:           Dict                # 选中的车次
    anchor_event_id: Optional[int] = None
