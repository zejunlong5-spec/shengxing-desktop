# 完整实现链路

> 📌 **历史设计留档（非当前操作手册）**：本文记录 Day1 阶段的设计决策，部分依赖、接口与 UI 已演进。当前功能、快捷键、环境变量与启动方式以 [README.md](README.md) 为准；整体架构与演示解说见 [项目解说文稿.md](项目解说文稿.md)。

> 本文档整合三轮设计讨论的所有决策，给出一份可直接照着实现的完整链路。
>
> **决策来源**
> - Day1 设计文档：SQLite 数据层、CRUD、FastAPI 接口、SSE 推送
> - 讨论补丁①：LLM API 接管 NLP 解析，正则/dateparser 退为 fallback
> - 讨论补丁②：语音识别三层兜底（音频预校验 + 多模型降级 + 置信度分级）

---

## 一、项目结构

```
calendar_backend/
├── main.py               # 应用入口：lifespan + 路由注册 + broadcast 注入
├── db.py                 # 数据库连接（WAL 模式，contextmanager）
├── crud.py               # 数据操作纯函数（与 HTTP 层解耦）
├── schemas.py            # Pydantic 请求/响应模型
├── response.py           # 统一响应工具 ok() / fail()
│
├── voice_validator.py    # [新增] 音频预校验：格式 + 时长 + 静音
├── voice.py              # [重写] Whisper 多模型降级链 + 置信度评分
├── nlp_parser.py         # [新增] LLM 结构化解析（主路径）
├── intent.py             # [降级] 正则意图识别（fallback）
├── time_parser.py        # [降级] 多源时间解析（fallback）
├── reminder.py           # [补全] 后台提醒线程 + TTS 播报
│
├── routes/
│   ├── events.py         # CRUD API（不变）
│   ├── voice.py          # [重写] 识别 + 解析路由
│   └── sse.py            # SSE 推送（不变）
│
├── requirements.txt
└── calendar.db           # 运行时自动创建
```

---

## 二、模块依赖关系

```
main.py
  ├── db.init_db()
  ├── reminder.start_reminder_loop()
  ├── reminder.set_broadcast(sse.broadcast)    ← 注入，避免循环导入
  └── routers: events / voice / sse

routes/voice.py
  ├── voice_validator  →  voice.py（识别链）
  └── nlp_parser       →  intent + time_parser（解析链，fallback）

routes/events.py
  └── crud.py  →  db.py  →  SQLite

reminder.py
  ├── crud.get_pending_reminders()
  ├── crud.mark_reminded()
  └── sse.broadcast()（注入）
```

---

## 三、四条核心链路

### 3.1 添加事件链路

```
① 用户录音
       ↓
② POST /api/voice/recognize
   voice_validator → 格式/时长/静音检查
   voice.py → Whisper small → base → tiny（降级链）
   → { text, confidence, action }

③ action 分支：
   proceed         → 直接进入 ④
   confirm_required → 前端弹可编辑框，用户确认后进入 ④
   manual_input    → 前端切 Web Speech API 或手动输入，确认后进入 ④

④ POST /api/voice/parse  { text }
   nlp_parser.parse_with_llm()
     → 失败时 fallback：detect_intent() + parse_time()
   → { intent:"add", add:{ date, time, title }, confidence, ambiguity }

⑤ 前端弹确认表单（预填 date/time/title）
   用户确认 → POST /api/events
   schemas.EventCreate 校验
   crud.add_event() → db → SQLite
   → { id, title, event_date, event_time, ... }

⑥ reminder=true 时：
   30s 后 reminder 线程扫到 → mark_reminded → SSE broadcast
   前端收到推送 → 弹提醒通知
```

### 3.2 查询事件链路

```
① POST /api/voice/recognize → text（同上）

② POST /api/voice/parse
   → { intent:"query", query:{ start_date, end_date, keyword } }

③ 前端根据 query 字段拼接请求：
   单日查询：GET /api/events?date=YYYY-MM-DD
   范围查询：GET /api/events?year=Y&month=M
   关键词：  GET /api/events?keyword=开会
   crud.get_events_by_date() / get_events_by_month() / search_events()
   → 事件列表

④ 前端直接渲染，无需额外确认
```

### 3.3 删除事件链路

```
① POST /api/voice/parse
   → { intent:"delete", delete:{ date, keyword } }

② GET /api/events?keyword=开会&date=2026-06-01
   crud.search_events() → 匹配列表

③ 分支：
   匹配到 1 条 → 前端弹"确认删除 [标题]？"
   匹配到多条 → 前端展示列表，用户选择

④ DELETE /api/events/{id}
   crud.delete_event() → SQLite
   → { status:"success", message:"事件已删除" }
```

### 3.4 修改事件链路

```
① POST /api/voice/parse
   → { intent:"update", update:{ search_date, keyword, new_date, new_time, new_title } }

② GET /api/events?keyword=开会&date=search_date
   → 匹配列表（同删除链路的搜索步骤）

③ 前端展示"将 [原事件] 改为 [新信息]？"确认框

④ PUT /api/events/{id}  { event_date?, event_time?, title? }
   crud.update_event()
   ↳ 若改了时间 → 自动 reminded=0（会重新提醒）
   → 更新后的完整事件
```

### 3.5 后台提醒链路

```
服务启动
  → reminder.start_reminder_loop(interval=30)
  → 守护线程每 30s 执行一次：

  crud.get_pending_reminders()
  ┌ 时间窗口：当前时刻 ~ 当前时刻+90s
  └ WHERE reminder=1 AND reminded=0

  for event in pending:
    crud.mark_reminded(event.id)     ← 先标记，防重复
    sse.broadcast({ type, event })   ← 推送到所有前端
    pyttsx3.say("提醒您：" + title)  ← 本地 TTS（失败不影响）

前端持续监听 GET /sse/reminders
  → EventSource 断线自动重连
  → 收到 reminder 事件 → 弹出通知
```

---

## 四、完整代码

### 4.1 `db.py`

```python
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from loguru import logger

DB_PATH = Path(__file__).parent / "calendar.db"

_DDL = """
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL,
    description TEXT    DEFAULT '',
    event_date  TEXT    NOT NULL,
    event_time  TEXT    NOT NULL,
    category    TEXT    DEFAULT 'default',
    reminder    INTEGER DEFAULT 1,
    reminded    INTEGER DEFAULT 0,
    created_at  TEXT    DEFAULT (datetime('now','localtime')),
    updated_at  TEXT    DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_event_date
    ON events(event_date);
CREATE INDEX IF NOT EXISTS idx_reminder_scan
    ON events(reminder, reminded, event_date, event_time);
"""

def init_db():
    with get_db() as conn:
        conn.executescript(_DDL)
    logger.info(f"数据库初始化完成: {DB_PATH}")

@contextmanager
def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"数据库操作失败，已回滚: {e}")
        raise
    finally:
        conn.close()
```

---

### 4.2 `crud.py`

```python
from datetime import datetime, timedelta
from typing import Optional, List, Dict
from db import get_db


def add_event(title: str, date: str, time: str,
              description: str = "", category: str = "default",
              reminder: bool = True) -> int:
    with get_db() as conn:
        cursor = conn.execute(
            "INSERT INTO events (title, description, event_date, event_time, category, reminder) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (title, description, date, time, category, int(reminder))
        )
        return cursor.lastrowid


def get_event_by_id(event_id: int) -> Optional[Dict]:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        return dict(row) if row else None


def get_all_events() -> List[Dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events ORDER BY event_date, event_time"
        ).fetchall()
        return [dict(r) for r in rows]


def get_events_by_date(date_str: str) -> List[Dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events WHERE event_date=? ORDER BY event_time",
            (date_str,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_events_by_month(year: int, month: int) -> List[Dict]:
    prefix = f"{year:04d}-{month:02d}"
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events WHERE event_date LIKE ? ORDER BY event_date, event_time",
            (f"{prefix}%",)
        ).fetchall()
        return [dict(r) for r in rows]


def update_event(event_id: int, **fields) -> bool:
    allowed = {"title", "description", "event_date", "event_time", "category", "reminder"}
    updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not updates:
        return False
    if "event_date" in updates or "event_time" in updates:
        updates["reminded"] = 0
    updates["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    set_clause = ", ".join(f"{k}=?" for k in updates)
    values = list(updates.values()) + [event_id]
    with get_db() as conn:
        affected = conn.execute(
            f"UPDATE events SET {set_clause} WHERE id=?", values
        ).rowcount
        return affected > 0


def delete_event(event_id: int) -> bool:
    with get_db() as conn:
        affected = conn.execute("DELETE FROM events WHERE id=?", (event_id,)).rowcount
        return affected > 0


def search_events(keyword: str, date: Optional[str] = None) -> List[Dict]:
    with get_db() as conn:
        if date:
            rows = conn.execute(
                "SELECT * FROM events WHERE event_date=? AND title LIKE ? ORDER BY event_time",
                (date, f"%{keyword}%")
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM events WHERE title LIKE ? ORDER BY event_date, event_time",
                (f"%{keyword}%",)
            ).fetchall()
        return [dict(r) for r in rows]


def get_pending_reminders() -> List[Dict]:
    now    = datetime.now()
    start  = now.strftime("%Y-%m-%d %H:%M")
    end    = (now + timedelta(seconds=90)).strftime("%Y-%m-%d %H:%M")
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events "
            "WHERE reminder=1 AND reminded=0 "
            "AND (event_date || ' ' || event_time) >= ? "
            "AND (event_date || ' ' || event_time) <= ?",
            (start, end)
        ).fetchall()
        return [dict(r) for r in rows]


def mark_reminded(event_id: int):
    with get_db() as conn:
        conn.execute("UPDATE events SET reminded=1 WHERE id=?", (event_id,))
```

---

### 4.3 `schemas.py`

```python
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
    model_used:    str            # small / base / tiny / none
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


# ── 通用请求 ────────────────────────────────────────────────────

class VoiceParseRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=500)
```

---

### 4.4 `response.py`

```python
from fastapi import HTTPException

def ok(data=None, msg="success"):
    return {"status": "success", "message": msg, "data": data}

def fail(msg: str, code: int = 400):
    raise HTTPException(
        status_code=code,
        detail={"status": "error", "message": msg, "data": None}
    )
```

---

### 4.5 `voice_validator.py`

```python
import io
from dataclasses import dataclass
from typing import Optional
from pydub import AudioSegment
from pydub.silence import detect_silence
from loguru import logger

MIN_DURATION_MS  = 300
MAX_DURATION_MS  = 60_000
SILENCE_THRESH   = -50      # dBFS
MIN_NONSILENT_MS = 250

FORMAT_MAP = {
    "audio/webm":  "webm",
    "audio/ogg":   "ogg",
    "audio/wav":   "wav",
    "audio/mp4":   "mp4",
    "audio/m4a":   "m4a",
    "audio/x-m4a": "m4a",
    "audio/mpeg":  "mp3",
    "audio/flac":  "flac",
}


@dataclass
class AudioValidation:
    valid:       bool
    reason:      Optional[str]       = None
    duration_ms: Optional[int]       = None
    audio_seg:   Optional[AudioSegment] = None   # 校验通过时返回，供调用方复用


def validate_audio(audio_bytes: bytes, content_type: str = "") -> AudioValidation:
    """
    三步预检：格式解析 → 时长 → 静音。

    在进入 Whisper 之前拦截无效音频，节省推理资源，
    同时给用户比"未识别到语音"更精确的错误提示。
    """
    # 1. 格式解析
    fmt = FORMAT_MAP.get(content_type, "webm")
    try:
        seg = AudioSegment.from_file(io.BytesIO(audio_bytes), format=fmt)
    except Exception as e:
        logger.warning(f"音频格式解析失败 ({content_type}): {e}")
        return AudioValidation(False, reason="音频格式不支持，请重新录制")

    duration = len(seg)

    # 2. 时长校验
    if duration < MIN_DURATION_MS:
        return AudioValidation(False, f"录音太短（{duration}ms），请重新录制", duration)
    if duration > MAX_DURATION_MS:
        return AudioValidation(False, "录音超过 60 秒，请缩短后重试", duration)

    # 3. 静音检测
    silence_ranges = detect_silence(seg, min_silence_len=100, silence_thresh=SILENCE_THRESH)
    silent_ms      = sum(end - start for start, end in silence_ranges)
    nonsilent_ms   = duration - silent_ms

    if nonsilent_ms < MIN_NONSILENT_MS:
        return AudioValidation(False, "未检测到有效语音，请检查麦克风", duration)

    return AudioValidation(True, duration_ms=duration, audio_seg=seg)
```

---

### 4.6 `voice.py`

```python
import os
import tempfile
import numpy as np
import whisper
from dataclasses import dataclass
from typing import Optional
from loguru import logger
from fastapi import UploadFile

from voice_validator import validate_audio, FORMAT_MAP

# 降级链：(模型尺寸, 最低可接受置信度)
# 满足阈值即返回，不继续向下；全部低于阈值则返回最佳结果
WHISPER_MODEL_CHAIN = [
    ("small", 0.65),
    ("base",  0.50),
    ("tiny",  0.0),     # 兜底，不设下限
]

_model_cache: dict = {}


def _load_model(size: str) -> whisper.Whisper:
    if size not in _model_cache:
        logger.info(f"加载 Whisper {size}（首次）")
        _model_cache[size] = whisper.load_model(size)
    return _model_cache[size]


def _calc_confidence(result: dict) -> float:
    """
    综合 avg_logprob（对数概率）和 no_speech_prob（无语音概率）
    得出 0–1 置信度。
    avg_logprob ∈ (-∞, 0]，映射到 [0,1]；no_speech 高时大幅降权。
    """
    segs = result.get("segments", [])
    if not segs:
        return 0.0
    avg_logprob = float(np.mean([s["avg_logprob"]    for s in segs]))
    no_speech   = float(np.mean([s["no_speech_prob"] for s in segs]))
    base     = float(np.clip(avg_logprob + 1.0, 0.0, 1.0))
    adjusted = base * (1.0 - no_speech)
    return round(adjusted, 3)


def _transcribe(audio_path: str, model_size: str) -> dict:
    return _load_model(model_size).transcribe(
        audio_path, language="zh", task="transcribe",
        fp16=False, verbose=False
    )


@dataclass
class RecognitionResult:
    text:          str
    confidence:    float
    model_used:    str
    fallback_used: bool
    warning:       Optional[str]


async def recognize(file: UploadFile) -> RecognitionResult:
    audio_bytes  = await file.read()
    content_type = file.content_type or ""

    # ── 预校验 ──────────────────────────────────────────────────
    val = validate_audio(audio_bytes, content_type)
    if not val.valid:
        return RecognitionResult("", 0.0, "none", False, val.reason)

    # ── 写临时文件 ───────────────────────────────────────────────
    suffix   = "." + FORMAT_MAP.get(content_type, "webm")
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
            f.write(audio_bytes)
            tmp_path = f.name

        best: Optional[RecognitionResult] = None

        for i, (model_size, min_conf) in enumerate(WHISPER_MODEL_CHAIN):
            try:
                raw  = _transcribe(tmp_path, model_size)
                conf = _calc_confidence(raw)
                text = raw["text"].strip()

                logger.info(f"Whisper {model_size}: '{text[:30]}' conf={conf}")

                if not text:
                    continue

                r = RecognitionResult(
                    text=text, confidence=conf,
                    model_used=model_size, fallback_used=(i > 0),
                    warning=None if conf >= 0.65
                            else f"识别置信度偏低（{conf:.0%}），请确认结果"
                )
                if conf >= min_conf:
                    return r                         # 达标，立即返回
                if best is None or conf > best.confidence:
                    best = r                         # 记录最佳

            except Exception as e:
                logger.error(f"Whisper {model_size} 异常: {e}")

        if best:
            logger.warning(f"全链置信度不足，返回最佳 conf={best.confidence}")
            return best

        return RecognitionResult("", 0.0, "none", True, "recognition_failed")

    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)
```

---

### 4.7 `nlp_parser.py`

```python
"""
LLM 结构化解析器（主路径）。

将用户自然语言转为 ParseResult schema 对应的结构化数据。
失败时由调用方 fallback 到 intent.py + time_parser.py。

LLM 可替换：只需换 client / model / base_url，其余文件不受影响。
当前对接：阿里千问（DashScope，OpenAI 兼容模式）。
如需切换到其他 LLM（如 Claude / DeepSeek / GLM），改本文件即可。
"""

import json
import os
from datetime import datetime
from typing import Optional
from openai import OpenAI
from loguru import logger

client = OpenAI(
    api_key=os.environ["DASHSCOPE_API_KEY"],
    base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
)

_SYSTEM = """
你是日历助手的 NLP 解析器，将用户指令解析为结构化 JSON。
今日：{today}（{weekday}）

输出严格遵循以下格式（纯 JSON，不含注释和 markdown）：
{{
  "intent":  "add" | "query" | "delete" | "update",
  "add":     {{ "date":"YYYY-MM-DD"|null, "time":"HH:MM"|null, "title":"string", "description":"string" }},
  "query":   {{ "start_date":"YYYY-MM-DD"|null, "end_date":"YYYY-MM-DD"|null, "keyword":"string"|null }},
  "delete":  {{ "date":"YYYY-MM-DD"|null, "keyword":"string" }},
  "update":  {{ "search_date":"YYYY-MM-DD"|null, "keyword":"string", "new_date":"YYYY-MM-DD"|null, "new_time":"HH:MM"|null, "new_title":"string"|null }},
  "confidence": 0.0,
  "ambiguity": null
}}

规则：
- 仅填写与 intent 对应的字段，其他三个置为 null
- 日期基于今日计算；time 未说明时返回 null，不要猜
- 同一字段有歧义时（如"3号"不确定月份），在 ambiguity 中说明
- intent 不明确时默认 add
"""

_WEEKDAY_MAP = ["星期一","星期二","星期三","星期四","星期五","星期六","星期日"]


def parse_with_llm(text: str) -> dict:
    """
    调用千问 API 将文本解析为结构化 dict。
    返回的 dict 与 schemas.ParseResult 字段对应。
    抛出异常由调用方处理（触发 fallback）。
    """
    now     = datetime.now()
    today   = now.strftime("%Y-%m-%d")
    weekday = _WEEKDAY_MAP[now.weekday()]

    resp = client.chat.completions.create(
        model="qwen-plus",      # 可换 qwen-max / qwen-turbo
        max_tokens=512,
        messages=[
            {"role": "system", "content": _SYSTEM.format(today=today, weekday=weekday)},
            {"role": "user", "content": text},
        ],
    )

    raw = resp.choices[0].message.content.strip()
    # 去除可能的 markdown fence
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    result = json.loads(raw.strip())
    result["method"] = "llm"
    logger.info(f"LLM 解析: intent={result.get('intent')} conf={result.get('confidence')}")
    return result
```

---

### 4.8 `intent.py`（降级用，不变）

```python
import re
from typing import Optional
from loguru import logger

INTENT_RULES = [
    ("delete", re.compile(r"取消|删除|删掉|去掉|不要了|不去了|移除|清除")),
    ("update", re.compile(r"改[到为成]|推迟|提前[到至]|延[期后]|换[到成]|调整[到为]|挪[到]")),
    ("query",  re.compile(r"有什么|什么事|查[一看]|看看|有没有|几[个件]事|安排了|日程|行程")),
    ("add",    re.compile(r"提醒我|添加|新[建增]|加[一个]|安排|记[一下住]|帮我[记加]|别忘")),
]

def detect_intent(text: str) -> str:
    for intent, pattern in INTENT_RULES:
        if pattern.search(text):
            return intent
    return "add"

def extract_title(text: str, intent: str,
                  date_str: Optional[str] = None,
                  time_str: Optional[str] = None) -> str:
    result = text
    for _, pattern in INTENT_RULES:
        result = pattern.sub("", result)
    time_words = [
        "今天","明天","后天","大后天",
        "下周","这周","本周","周一","周二","周三","周四","周五","周六","周日",
        "上午","下午","早上","晚上","中午","傍晚","凌晨",
        r"\d{1,2}[点时号日月]\s*\d{0,2}[分半]?",
    ]
    for w in time_words:
        result = re.sub(w, "", result)
    result = re.sub(r"[的了吧呢啊哦嗯，。！？、]", "", result).strip()
    return result or text[:20]
```

---

### 4.9 `time_parser.py`（降级用，不变）

```python
import re
from datetime import datetime, date, timedelta
from typing import Optional, Tuple
import dateparser
from loguru import logger

try:
    from borax.calendars.festivals2 import FestivalLibrary
    _festival_lib = FestivalLibrary.load_builtin()
    FESTIVAL_AVAILABLE = True
except ImportError:
    FESTIVAL_AVAILABLE = False

TIME_KEYWORDS = {
    "凌晨":"03:00","清晨":"06:00","早晨":"07:00","早上":"08:00",
    "上午":"09:00","中午":"12:00","下午":"14:00","傍晚":"18:00",
    "晚上":"20:00","深夜":"23:00",
}
HOUR_PATTERN = re.compile(r"(\d{1,2})\s*[点时:：](?:\s*(\d{1,2})\s*[分]?|半)?")

def _resolve_festival(text: str) -> Optional[date]:
    if not FESTIVAL_AVAILABLE:
        return None
    for festival in _festival_lib:
        if festival.name in text:
            try:
                d = festival.at(year=datetime.now().year)
                if d < date.today():
                    d = festival.at(year=datetime.now().year + 1)
                return d
            except Exception:
                continue
    return None

def _extract_explicit_time(text: str) -> Optional[str]:
    m = HOUR_PATTERN.search(text)
    if not m:
        return None
    hour   = int(m.group(1))
    minute = 30 if m.group(0).endswith("半") else (int(m.group(2)) if m.group(2) else 0)
    if hour < 12 and any(k in text for k in ["下午","晚上","傍晚"]):
        hour += 12
    return f"{hour:02d}:{minute:02d}" if 0 <= hour <= 23 and 0 <= minute <= 59 else None

def _extract_keyword_time(text: str) -> Optional[str]:
    for kw, t in TIME_KEYWORDS.items():
        if kw in text:
            return t
    return None

def parse_time(text: str) -> Tuple[Optional[str], Optional[str], str]:
    parsed_date, parsed_time, parts = None, None, []
    dt = dateparser.parse(text, languages=["zh"],
                          settings={"PREFER_DATES_FROM":"future","RETURN_AS_TIMEZONE_AWARE":False})
    if dt:
        parsed_date = dt.strftime("%Y-%m-%d")
        has_time = HOUR_PATTERN.search(text) or any(k in text for k in TIME_KEYWORDS)
        if has_time and (dt.hour != 0 or dt.minute != 0):
            parsed_time = dt.strftime("%H:%M")
            parts.append("dateparser")
        parts.append("dateparser:date")
    if not parsed_date:
        fd = _resolve_festival(text)
        if fd:
            parsed_date = fd.strftime("%Y-%m-%d")
            parts.append("festival")
    if not parsed_time:
        t = _extract_explicit_time(text) or _extract_keyword_time(text)
        if t:
            parsed_time = t
    if parsed_date and not parsed_time:
        parsed_time = "09:00"
    if not parsed_date:
        return None, None, "failed"
    method = "dateparser" if parts == ["dateparser"] else \
             "festival"   if "festival" in parts else "composite"
    return parsed_date, parsed_time, method
```

---

### 4.10 `reminder.py`

```python
"""
后台提醒线程。

设计决策：
- broadcast 函数通过 set_broadcast() 由 main.py 注入，
  避免与 routes/sse.py 之间产生循环导入。
- pyttsx3 引擎单例化，只初始化一次，减少开销。
- mark_reminded 在 broadcast 之前执行，防止广播失败时重复提醒。
"""

import threading
import time as time_module
from typing import Callable, Optional
from loguru import logger
from crud import get_pending_reminders, mark_reminded

_broadcast_fn: Optional[Callable] = None
_tts_engine = None


def set_broadcast(fn: Callable):
    global _broadcast_fn
    _broadcast_fn = fn


def _get_tts():
    global _tts_engine
    if _tts_engine is None:
        try:
            import pyttsx3
            _tts_engine = pyttsx3.init()
            _tts_engine.setProperty("rate", 150)
        except Exception as e:
            logger.warning(f"TTS 初始化失败（语音提醒不可用）: {e}")
    return _tts_engine


def _notify_tts(title: str):
    engine = _get_tts()
    if not engine:
        return
    try:
        engine.say(f"提醒您：{title}")
        engine.runAndWait()
    except Exception as e:
        logger.warning(f"TTS 播报失败: {e}")


def _tick():
    events = get_pending_reminders()
    for event in events:
        eid = event["id"]
        try:
            mark_reminded(eid)                      # 先标记，防重复
            if _broadcast_fn:
                _broadcast_fn({"type": "reminder", "event": event})
            _notify_tts(event["title"])
            logger.info(f"提醒已触发 [{eid}] {event['title']}")
        except Exception as e:
            logger.error(f"处理提醒 [{eid}] 失败: {e}")


def start_reminder_loop(interval: int = 30):
    def loop():
        logger.info(f"提醒线程启动，扫描间隔 {interval}s")
        while True:
            try:
                _tick()
            except Exception as e:
                logger.error(f"提醒扫描异常: {e}")
            time_module.sleep(interval)

    threading.Thread(target=loop, daemon=True, name="reminder").start()
```

---

### 4.11 `routes/events.py`

```python
from fastapi import APIRouter
from typing import Optional
from schemas import EventCreate, EventUpdate
from response import ok, fail
from crud import (
    add_event, get_event_by_id, get_all_events,
    get_events_by_date, get_events_by_month,
    update_event, delete_event, search_events
)

router = APIRouter(prefix="/api/events", tags=["事件管理"])


@router.get("")
def list_events(
    date:    Optional[str] = None,
    year:    Optional[int] = None,
    month:   Optional[int] = None,
    keyword: Optional[str] = None,
):
    if keyword and date:
        return ok(search_events(keyword, date))
    if keyword:
        return ok(search_events(keyword))
    if date:
        return ok(get_events_by_date(date))
    if year and month:
        return ok(get_events_by_month(year, month))
    return ok(get_all_events())


@router.get("/{event_id}")
def get_event(event_id: int):
    event = get_event_by_id(event_id)
    if not event:
        fail("事件不存在", 404)
    return ok(event)


@router.post("")
def create_event(body: EventCreate):
    eid   = add_event(body.title, body.event_date, body.event_time,
                      body.description, body.category, body.reminder)
    event = get_event_by_id(eid)
    return ok(event, "事件已创建")


@router.put("/{event_id}")
def modify_event(event_id: int, body: EventUpdate):
    if not get_event_by_id(event_id):
        fail("事件不存在", 404)
    fields = body.model_dump(exclude_none=True)
    if not fields:
        fail("没有可更新的字段")
    update_event(event_id, **fields)
    return ok(get_event_by_id(event_id), "事件已更新")


@router.delete("/{event_id}")
def remove_event(event_id: int):
    if not delete_event(event_id):
        fail("事件不存在", 404)
    return ok(msg="事件已删除")
```

---

### 4.12 `routes/voice.py`

```python
from fastapi import APIRouter, UploadFile
from response import ok, fail
from voice import recognize
from nlp_parser import parse_with_llm
from intent import detect_intent, extract_title
from time_parser import parse_time
from schemas import VoiceParseRequest
from loguru import logger

router = APIRouter(prefix="/api/voice", tags=["语音交互"])


def _action(confidence: float, text: str) -> str:
    """将置信度映射为前端指令"""
    if not text:          return "manual_input"
    if confidence >= 0.65: return "proceed"
    if confidence >= 0.40: return "confirm_required"
    return "manual_input"


@router.post("/recognize")
async def voice_recognize(file: UploadFile):
    """
    音频 → 文字识别。

    响应字段：
      text          识别文本
      confidence    置信度 0–1
      model_used    使用的模型
      fallback_used 是否触发了降级
      warning       需展示给用户的提示（null 表示正常）
      action        proceed / confirm_required / manual_input
      intent        仅 action=proceed 时有值
    """
    result = await recognize(file)
    action = _action(result.confidence, result.text)
    intent = detect_intent(result.text) if action == "proceed" and result.text else None

    return ok({
        "text":          result.text,
        "confidence":    result.confidence,
        "model_used":    result.model_used,
        "fallback_used": result.fallback_used,
        "warning":       result.warning,
        "action":        action,
        "intent":        intent,
    })


@router.post("/parse")
def voice_parse(body: VoiceParseRequest):
    """
    文本 → 结构化意图。

    主路径：LLM 解析（覆盖所有自然语言场景）
    Fallback：正则意图 + dateparser 时间解析（离线兜底）

    前端拿到 ParseResult 后的处理：
      intent=add    → 弹预填确认表单 → POST /api/events
      intent=query  → 直接 GET /api/events?... 并展示
      intent=delete → 搜索匹配事件 → 让用户选择 → DELETE /api/events/{id}
      intent=update → 搜索原事件 + 展示新信息 → PUT /api/events/{id}
    """
    text = body.text

    # ── 主路径：LLM ──────────────────────────────────────────────
    try:
        result = parse_with_llm(text)

    except Exception as e:
        # ── Fallback：正则 + dateparser ───────────────────────────
        logger.warning(f"LLM 解析失败，降级到规则解析: {e}")
        intent              = detect_intent(text)
        date_str, time_str, _ = parse_time(text)
        title               = extract_title(text, intent)

        result = {
            "intent":     intent,
            "add":        {"date": date_str, "time": time_str,
                           "title": title, "description": ""} if intent == "add" else None,
            "query":      {"start_date": date_str, "end_date": None,
                           "keyword": None}                     if intent == "query" else None,
            "delete":     {"date": date_str, "keyword": title} if intent == "delete" else None,
            "update":     {"search_date": date_str, "keyword": title,
                           "new_date": None, "new_time": None,
                           "new_title": None}                   if intent == "update" else None,
            "confidence": 0.5,
            "ambiguity":  None,
            "method":     "fallback",
        }

    # ── 基础验证：add/delete/update 必须有时间信息 ───────────────
    if result.get("intent") in ("add", "delete", "update"):
        sub = result.get(result["intent"]) or {}
        has_date = sub.get("date") or sub.get("search_date")
        if not has_date:
            fail("无法识别时间，请说得更具体一些")

    return ok(result)
```

---

### 4.13 `routes/sse.py`

```python
import asyncio
import json
from fastapi import APIRouter
from sse_starlette.sse import EventSourceResponse

router = APIRouter(tags=["推送"])

_subscribers: list = []


async def _event_generator():
    queue = asyncio.Queue()
    _subscribers.append(queue)
    try:
        while True:
            data = await queue.get()
            yield {"event": "reminder", "data": json.dumps(data, ensure_ascii=False)}
    finally:
        _subscribers.remove(queue)


def broadcast(data: dict):
    """由 reminder 线程调用，向所有连接的前端推送"""
    for q in _subscribers:
        q.put_nowait(data)


@router.get("/sse/reminders")
async def sse_reminders():
    """
    前端建立长连接后持续接收提醒推送。
    EventSource 内置断线重连，无需额外处理。
    """
    return EventSourceResponse(_event_generator())
```

---

### 4.14 `main.py`

```python
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from db import init_db
from reminder import start_reminder_loop, set_broadcast
from routes.events import router as events_router
from routes.voice  import router as voice_router
from routes.sse    import router as sse_router
from routes.sse    import broadcast


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── 启动 ────────────────────────────────────────────────────
    init_db()
    set_broadcast(broadcast)       # 注入 broadcast，解除循环依赖
    start_reminder_loop(interval=30)
    logger.info("声行服务启动")
    yield
    # ── 关闭 ────────────────────────────────────────────────────
    logger.info("服务关闭")


app = FastAPI(title="声行 API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(events_router)
app.include_router(voice_router)
app.include_router(sse_router)
```

---

### 4.15 `requirements.txt`

```txt
# Web 框架
fastapi==0.115.*
uvicorn[standard]==0.32.*
pydantic==2.*
python-multipart
sse-starlette

# 语音识别
openai-whisper
pydub                  # 音频预校验
numpy                  # 置信度计算
# 系统依赖（需单独安装）：ffmpeg

# NLP 解析
openai                 # LLM 主路径（千问 DashScope，需 DASHSCOPE_API_KEY 环境变量）
dateparser             # 时间解析 fallback
borax                  # 节日解析 fallback

# 提醒播报
pyttsx3

# 日志
loguru
```

---

## 五、启动与验证

### 5.1 首次启动

```bash
# 1. 安装系统依赖
brew install ffmpeg          # macOS
# apt-get install ffmpeg     # Ubuntu

# 2. 安装 Python 依赖
pip install -r requirements.txt

# 3. 配置 API Key
export DASHSCOPE_API_KEY=sk-...

# 4. 启动服务
uvicorn main:app --reload --port 8000
```

启动日志应出现：
```
INFO  数据库初始化完成: .../calendar.db
INFO  提醒线程启动，扫描间隔 30s
INFO  声行服务启动
INFO  Uvicorn running on http://127.0.0.1:8000
```

---

### 5.2 完整验证清单

#### 数据层

```bash
python -c "
from db import init_db
from crud import *
init_db()
id1 = add_event('周会', '2026-06-01', '10:00', category='工作')
id2 = add_event('看医生', '2026-06-01', '15:00')
assert len(get_events_by_date('2026-06-01')) == 2
update_event(id1, event_time='10:30')
assert get_event_by_id(id1)['reminded'] == 0   # 时间改了，自动重置
assert len(search_events('周会')) == 1
delete_event(id2)
assert len(get_events_by_date('2026-06-01')) == 1
print('数据层全部通过 ✅')
"
```

#### 解析层

```bash
python -c "
from nlp_parser import parse_with_llm

cases = [
    ('提醒我明天下午3点开会',  'add'),
    ('明天有什么事',           'query'),
    ('取消明天的开会',         'delete'),
    ('把开会改到后天下午2点',  'update'),
]
for text, expected in cases:
    r = parse_with_llm(text)
    assert r['intent'] == expected, f'FAIL: {text} → {r[\"intent\"]}'
    print(f'  \"{text}\" → {r[\"intent\"]} ({r[\"confidence\"]:.0%}) ✓')
print('解析层全部通过 ✅')
"
```

#### API 层

```bash
BASE=http://127.0.0.1:8000/api

# 创建事件
curl -s -X POST "$BASE/events" \
  -H "Content-Type: application/json" \
  -d '{"title":"团队周会","event_date":"2026-06-01","event_time":"10:00"}' | jq .

# 查某天
curl -s "$BASE/events?date=2026-06-01" | jq .

# 查某月
curl -s "$BASE/events?year=2026&month=6" | jq .

# 修改
curl -s -X PUT "$BASE/events/1" \
  -H "Content-Type: application/json" \
  -d '{"event_time":"10:30"}' | jq .

# 搜索
curl -s "$BASE/events?keyword=周会" | jq .

# LLM 解析（主路径）
curl -s -X POST "$BASE/voice/parse" \
  -H "Content-Type: application/json" \
  -d '{"text":"提醒我明天下午3点开会"}' | jq .

# 删除
curl -s -X DELETE "$BASE/events/1" | jq .

# 删除不存在的
curl -s -X DELETE "$BASE/events/999" | jq .
# 期望：404

# 非法请求
curl -s -X POST "$BASE/events" \
  -H "Content-Type: application/json" \
  -d '{"title":"","event_date":"bad","event_time":"99:99"}' | jq .
# 期望：422
```

#### SSE 连接

```bash
# 终端 1：监听推送
curl -N http://127.0.0.1:8000/sse/reminders

# 终端 2：添加一个 2 分钟内的事件触发提醒
python -c "
from datetime import datetime, timedelta
from crud import add_event
t = (datetime.now() + timedelta(minutes=1)).strftime('%H:%M')
d = datetime.now().strftime('%Y-%m-%d')
add_event('测试提醒', d, t)
print('已添加，等待约 1 分钟...')
"
# 期望：终端 1 收到 event: reminder 推送
```

---

## 六、接口速查表

| 方法 | 路径 | 用途 |
|------|------|------|
| POST | `/api/voice/recognize` | 音频 → 文字（含置信度 + action） |
| POST | `/api/voice/parse` | 文字 → 结构化意图（LLM 主路径） |
| GET  | `/api/events` | 查询事件（date / year+month / keyword） |
| GET  | `/api/events/{id}` | 查单条事件 |
| POST | `/api/events` | 创建事件 |
| PUT  | `/api/events/{id}` | 部分更新事件 |
| DELETE | `/api/events/{id}` | 删除事件 |
| GET  | `/sse/reminders` | 持久连接，接收提醒推送 |
| GET  | `/docs` | Swagger 自动文档 |

---

## 七、Day1 完成标志

上午（数据层）：
- `python test_crud.py` 全部通过
- `calendar.db` 自动创建，表结构和索引正确

下午（接口层）：
- `uvicorn main:app --reload` 启动无报错，日志三行齐全
- 上述 curl 验证清单全部返回预期结果
- `http://localhost:8000/docs` 能看到 8 个接口
- SSE 端点能保持连接并收到提醒推送

此时后端可独立交付给前端对接，不依赖任何前端代码。
