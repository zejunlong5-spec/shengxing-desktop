from pydantic import BaseModel, Field, field_validator
from typing import Optional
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
