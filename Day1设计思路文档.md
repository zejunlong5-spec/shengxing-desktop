# Day1 设计思路文档

> 范围：后端基础架构搭建，从零到"所有 API 可通过 curl 调通"
> 产出：可独立运行的后端服务，不依赖前端即可验证全部功能

---

## 上午（4h）：数据层 + 时间解析 + 意图识别

### 一、SQLite 数据库设计

#### 1.1 为什么选 SQLite 而不是 JSON

原方案用 JSON 文件存储，存在三个硬伤：

第一，**无原子写入**。`json.dump` 写到一半进程崩溃，文件就废了。虽然原方案做了 `.bak` 备份，但备份和写入之间仍有窗口期。SQLite 的 WAL 日志模式天然保证写入要么完成要么回滚，不会出现半截数据。

第二，**全量读写**。每次改一个事件要把整个列表序列化再写回磁盘。100 条事件无所谓，1000 条就开始拖慢。SQLite 只改对应的 B-tree 页，写入量和事件总数无关。

第三，**索引靠手工维护**。原方案自己维护了一个 `date_index` 字典，增删改都要同步更新，漏了就数据不一致。SQLite 的索引由引擎自动维护，不会漏。

#### 1.2 表结构

```sql
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL,
    description TEXT    DEFAULT '',
    event_date  TEXT    NOT NULL,   -- 格式 YYYY-MM-DD，纯文本便于比较
    event_time  TEXT    NOT NULL,   -- 格式 HH:MM
    category    TEXT    DEFAULT 'default',
    reminder    INTEGER DEFAULT 1,  -- 0 关 / 1 开
    reminded    INTEGER DEFAULT 0,  -- 0 未提醒 / 1 已提醒
    created_at  TEXT    DEFAULT (datetime('now','localtime')),
    updated_at  TEXT    DEFAULT (datetime('now','localtime'))
);
```

**字段设计决策：**

`event_date` 和 `event_time` 拆成两列而非合并为一个 `datetime` 字段，原因有二：一是按日期查询是最高频操作（用户点击日历某天），单独列加索引后走等值查询最快；二是避免和 Python 的 `datetime` 模块命名冲突（原方案的 bug）。

`reminded` 字段解决原方案的重复提醒问题。提醒触发后置 1，下次扫描自动跳过。如果用户修改了事件时间，`UPDATE` 时同时重置 `reminded=0`，这样改时间后会重新提醒。

`category` 预留分类能力。初期只有 `default`，后续可扩展为"工作/生活/学习"等，几乎零成本。

#### 1.3 索引策略

```sql
-- 按日期查事件（日历视图的核心查询）
CREATE INDEX idx_event_date ON events(event_date);

-- 提醒扫描（每 30 秒跑一次，必须快）
CREATE INDEX idx_reminder_scan ON events(reminder, reminded, event_date, event_time);
```

第二个索引是复合索引，覆盖了提醒查询的全部 WHERE 条件（`reminder=1 AND reminded=0`）和排序字段（`event_date, event_time`），扫描时不需要回表。

#### 1.4 连接管理

```python
# db.py

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from loguru import logger

DB_PATH = Path(__file__).parent / "calendar.db"

def init_db():
    """启动时调用，建表 + 建索引（IF NOT EXISTS 保证幂等）"""
    with get_db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS events ( ... );
            CREATE INDEX IF NOT EXISTS idx_event_date ON events(event_date);
            CREATE INDEX IF NOT EXISTS idx_reminder_scan ON events(reminder, reminded, event_date, event_time);
        """)
    logger.info(f"数据库初始化完成: {DB_PATH}")

@contextmanager
def get_db():
    """
    每次操作获取独立连接，用完即关。
    
    设计决策：不用连接池。
    SQLite 是嵌入式数据库，连接开销极低（微秒级），
    单用户场景下连接池反而增加复杂度。
    """
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row          # 结果可用 row["column"] 访问
    conn.execute("PRAGMA journal_mode=WAL") # 写不阻塞读
    conn.execute("PRAGMA foreign_keys=ON")  # 未来加外键时自动生效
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

**为什么用 `contextmanager` 而非类封装：** 这是单用户本地工具，不需要 ORM 的抽象层。`with get_db() as conn` 是最直白的"用完即释放"模式，任何 Python 开发者一看就懂。

---

### 二、数据操作层（CRUD）

#### 2.1 设计原则

所有数据操作封装为纯函数，输入基本类型，输出字典或列表。不和 FastAPI 的 Request/Response 耦合，这样可以在定时任务、语音模块等非 HTTP 场景中直接复用。

```
FastAPI 接口 ──调用──→ CRUD 函数 ──操作──→ SQLite
定时提醒线程 ──调用──→ CRUD 函数 ──操作──→ SQLite
语音处理链 ──调用──→ CRUD 函数 ──操作──→ SQLite
```

#### 2.2 核心函数

```python
# crud.py

from datetime import datetime
from typing import Optional, List, Dict, Any

def add_event(title: str, date: str, time: str,
              description: str = "", category: str = "default",
              reminder: bool = True) -> int:
    """
    添加事件，返回新事件 ID。
    
    为什么返回 ID 而不是整个事件对象？
    调用方拿到 ID 后可以决定是否需要再查一次完整数据，
    避免每次添加都返回完整字段的浪费。
    """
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


def get_events_by_date(date_str: str) -> List[Dict]:
    """按日期查询，结果按时间升序排列"""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events WHERE event_date=? ORDER BY event_time",
            (date_str,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_events_by_month(year: int, month: int) -> List[Dict]:
    """
    按月查询，返回该月所有事件。
    用于日历视图标记哪些日期有事件（圆点提示）。
    
    用 LIKE 而非 BETWEEN：避免处理月末天数差异。
    """
    prefix = f"{year:04d}-{month:02d}"
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events WHERE event_date LIKE ? ORDER BY event_date, event_time",
            (f"{prefix}%",)
        ).fetchall()
        return [dict(r) for r in rows]


def update_event(event_id: int, **fields) -> bool:
    """
    部分更新：只改传入的字段。
    
    设计决策：用 **kwargs 而非固定参数列表。
    好处是调用方可以只传需要改的字段：
      update_event(42, title="新标题")
      update_event(42, event_date="2026-06-01", event_time="10:00")
    不需要每次传完整对象。
    
    特殊逻辑：如果修改了日期或时间，自动重置 reminded=0，
    这样改过时间的事件会重新触发提醒。
    """
    allowed = {"title", "description", "event_date", "event_time", "category", "reminder"}
    updates = {k: v for k, v in fields.items() if k in allowed and v is not None}

    if not updates:
        return False

    # 时间变了 → 重新提醒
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
    """删除事件，返回是否真的删了（防止删不存在的 ID 时静默成功）"""
    with get_db() as conn:
        affected = conn.execute("DELETE FROM events WHERE id=?", (event_id,)).rowcount
        return affected > 0


def search_events(keyword: str, date: Optional[str] = None) -> List[Dict]:
    """
    关键词搜索，用于语音删除/修改时的模糊匹配。
    
    例：用户说"取消明天的开会"
      → date="2026-05-30", keyword="开会"
      → 返回明天标题含"开会"的事件列表
    
    如果匹配到多条，交给上层（API / 语音模块）让用户选择。
    """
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
    """
    获取当前需要提醒的事件。
    
    时间窗口逻辑：
    - 检查间隔 30 秒，窗口 90 秒
    - 90 > 30×2 保证每个事件至少被扫到 2 次，不会因为一次检查恰好慢了就漏掉
    - reminded=0 过滤已提醒的，不会重复
    """
    now = datetime.now()
    now_str = now.strftime("%Y-%m-%d %H:%M")
    # 往后看 90 秒（提前一点提醒，体验更好）
    from datetime import timedelta
    future = (now + timedelta(seconds=90)).strftime("%Y-%m-%d %H:%M")

    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM events "
            "WHERE reminder=1 AND reminded=0 "
            "AND (event_date || ' ' || event_time) >= ? "
            "AND (event_date || ' ' || event_time) <= ?",
            (now_str, future)
        ).fetchall()
        return [dict(r) for r in rows]


def mark_reminded(event_id: int):
    """提醒触发后标记，防止重复"""
    with get_db() as conn:
        conn.execute("UPDATE events SET reminded=1 WHERE id=?", (event_id,))
```

#### 2.3 验证方式

上午完成后，用一个简单脚本验证全部 CRUD：

```python
# test_crud.py（手动跑一次即可，非正式测试框架）

from db import init_db
from crud import *

init_db()

# 添加
id1 = add_event("团队周会", "2026-06-01", "10:00", category="工作")
id2 = add_event("看医生",   "2026-06-01", "15:00")
id3 = add_event("端午吃粽子", "2026-06-14", "12:00")
print(f"添加了 3 个事件: {id1}, {id2}, {id3}")

# 按日期查
events = get_events_by_date("2026-06-01")
assert len(events) == 2
print(f"6月1日有 {len(events)} 个事件 ✓")

# 按月查
events = get_events_by_month(2026, 6)
assert len(events) == 3
print(f"6月共 {len(events)} 个事件 ✓")

# 修改
update_event(id1, title="团队周会（线上）", event_time="10:30")
updated = get_event_by_id(id1)
assert updated["title"] == "团队周会（线上）"
assert updated["event_time"] == "10:30"
assert updated["reminded"] == 0  # 时间改了，reminded 重置
print("修改成功 ✓")

# 搜索
results = search_events("周会", "2026-06-01")
assert len(results) == 1
print("搜索成功 ✓")

# 删除
delete_event(id2)
events = get_events_by_date("2026-06-01")
assert len(events) == 1
print("删除成功 ✓")

print("\n全部通过 ✅")
```

---

### 三、时间解析模块

#### 3.1 设计思路

时间解析是整个项目最容易踩坑的模块。用户的自然语言时间表达非常多样：

```
"明天下午3点"        → 明确日期 + 明确时间
"下周三"             → 明确日期 + 无时间
"端午节"             → 节日 → 日期 + 无时间
"后天早上"           → 明确日期 + 模糊时间
"3号"               → 模糊日期（本月还是下月？）+ 无时间
```

原方案的三级解析（dateparser → borax → AI）有两个问题：第一，AI 兜底需要联网；第二，各级之间没有协作——如果 dateparser 解析出了日期但没解出时间，直接跳到下一级重来，浪费了已有结果。

改进思路：**各级解析器各取所长，结果可以组合。**

```
输入文本
  │
  ├──→ dateparser 提取 → 得到日期？得到时间？
  ├──→ 节日库匹配   → 得到日期？
  ├──→ 关键词映射   → 得到模糊时间？
  │
  ▼
组合器：取最佳日期 + 最佳时间 → 输出
```

#### 3.2 实现

```python
# time_parser.py

import re
from datetime import datetime, date, timedelta
from typing import Optional, Tuple
import dateparser
from loguru import logger

# ========== 节日库 ==========
# 用 borax 获取农历节日对应的公历日期
# 如果 borax 安装有问题，退化为内置常见节日表

try:
    from borax.calendars.festivals2 import FestivalLibrary
    _festival_lib = FestivalLibrary.load_builtin()
    FESTIVAL_AVAILABLE = True
except ImportError:
    FESTIVAL_AVAILABLE = False
    logger.warning("borax 未安装，节日解析不可用")


def _resolve_festival(text: str) -> Optional[date]:
    """从文本中识别节日，返回最近一次的公历日期"""
    if not FESTIVAL_AVAILABLE:
        return None

    for festival in _festival_lib:
        if festival.name in text:
            try:
                d = festival.at(year=datetime.now().year)
                # 如果今年的已过，取明年
                if d < date.today():
                    d = festival.at(year=datetime.now().year + 1)
                return d
            except Exception:
                continue
    return None


# ========== 模糊时间关键词 ==========
# 用户说"下午"但没说几点，需要给一个合理默认值

TIME_KEYWORDS = {
    "凌晨": "03:00", "清晨": "06:00", "早晨": "07:00",
    "早上": "08:00", "上午": "09:00", "中午": "12:00",
    "下午": "14:00", "傍晚": "18:00", "晚上": "20:00",
    "深夜": "23:00",
}

def _extract_keyword_time(text: str) -> Optional[str]:
    """提取模糊时间段"""
    for kw, t in TIME_KEYWORDS.items():
        if kw in text:
            return t
    return None


# ========== 数字时间提取 ==========
# 处理"3点半"、"下午2点15"等 dateparser 可能漏掉的格式

HOUR_PATTERN = re.compile(
    r"(\d{1,2})\s*[点时:：]"
    r"(?:\s*(\d{1,2})\s*[分]?|半)?"
)

def _extract_explicit_time(text: str) -> Optional[str]:
    """正则提取明确时间"""
    m = HOUR_PATTERN.search(text)
    if not m:
        return None
    hour = int(m.group(1))
    if m.group(0).endswith("半"):
        minute = 30
    elif m.group(2):
        minute = int(m.group(2))
    else:
        minute = 0

    # 修正 12 小时制：如果文本含"下午/晚上"且 hour<12，加 12
    if hour < 12 and any(k in text for k in ["下午", "晚上", "傍晚"]):
        hour += 12

    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return f"{hour:02d}:{minute:02d}"
    return None


# ========== 主解析函数 ==========

def parse_time(text: str) -> Tuple[Optional[str], Optional[str], str]:
    """
    解析自然语言时间，返回 (date_str, time_str, method)。
    
    method 取值：
      "dateparser"  - dateparser 完整解析
      "festival"    - 节日库匹配
      "composite"   - 多源组合（如 dateparser 出日期 + 关键词出时间）
      "failed"      - 解析失败
    
    设计决策：为什么返回 method？
    前端可以据此给用户不同提示：
      "dateparser" → "识别为 6月1日 15:00"
      "festival"   → "识别为端午节（6月14日）"
      "composite"  → "识别为明天下午（默认14:00），可调整时间"
    让用户知道系统是怎么理解的，增加信任感。
    """
    logger.debug(f"开始解析: '{text}'")

    parsed_date = None   # str: YYYY-MM-DD
    parsed_time = None   # str: HH:MM
    method_parts = []

    # ---- 尝试 dateparser ----
    dt = dateparser.parse(
        text,
        languages=["zh"],
        settings={
            "PREFER_DATES_FROM": "future",
            "RETURN_AS_TIMEZONE_AWARE": False,
        }
    )
    if dt:
        parsed_date = dt.strftime("%Y-%m-%d")
        # dateparser 在没有明确时间时会返回当前时刻，需要判断
        # 如果原文没有任何时间数字/关键词，认为 dateparser 只解析了日期
        has_time_in_text = (
            HOUR_PATTERN.search(text) is not None
            or any(k in text for k in TIME_KEYWORDS)
        )
        if has_time_in_text and (dt.hour != 0 or dt.minute != 0):
            parsed_time = dt.strftime("%H:%M")
            method_parts.append("dateparser")

        if parsed_date:
            method_parts.append("dateparser:date")

    # ---- 尝试节日库 ----
    if not parsed_date:
        festival_date = _resolve_festival(text)
        if festival_date:
            parsed_date = festival_date.strftime("%Y-%m-%d")
            method_parts.append("festival")

    # ---- 尝试补全时间 ----
    if not parsed_time:
        # 优先用正则提取的明确时间
        explicit = _extract_explicit_time(text)
        if explicit:
            parsed_time = explicit
            method_parts.append("regex:time")
        else:
            # 其次用模糊关键词
            keyword_time = _extract_keyword_time(text)
            if keyword_time:
                parsed_time = keyword_time
                method_parts.append("keyword:time")

    # ---- 最终兜底 ----
    if parsed_date and not parsed_time:
        parsed_time = "09:00"  # 默认早上 9 点
        method_parts.append("default:time")

    if not parsed_date:
        logger.warning(f"解析失败: '{text}'")
        return None, None, "failed"

    method = "dateparser" if method_parts == ["dateparser"] else \
             "festival"   if "festival" in method_parts else \
             "composite"

    logger.info(f"解析结果: {parsed_date} {parsed_time} ({method})")
    return parsed_date, parsed_time, method
```

#### 3.3 测试用例

```python
# 验证时间解析覆盖度
test_cases = [
    ("明天下午3点开会",       "dateparser",  True,  True),
    ("后天早上",             "composite",   True,  True),
    ("下周三",               "composite",   True,  True),   # 日期OK，时间用默认
    ("端午节吃粽子",          "festival",    True,  True),
    ("3点半",                "composite",   False, True),   # 无日期（需要上层处理）
    ("吃饭",                 "failed",      False, False),  # 完全无时间信息
]

for text, expected_method, has_date, has_time in test_cases:
    d, t, m = parse_time(text)
    assert (d is not None) == has_date, f"FAIL: '{text}' date"
    assert (t is not None) == has_time, f"FAIL: '{text}' time"
    print(f"  '{text}' → {d} {t} ({m}) ✓")
```

---

### 四、意图识别模块

#### 4.1 为什么需要这个模块

原方案没有意图识别，用户说什么都当作"添加事件"处理。但实际语音交互至少有四种意图：

```
"提醒我明天开会"       → 添加
"明天有什么事"         → 查询
"取消明天的开会"       → 删除
"把开会改到后天"       → 修改
```

这四种意图对应完全不同的后续流程。如果不先判断意图，后续的时间解析和事件操作都无法正确执行。

#### 4.2 设计决策

**为什么用正则而不用 NLP 模型？**

本项目是离线工具，加载一个分类模型（即使是轻量的）也要几百 MB 内存和数秒加载时间。而日历场景的意图空间很小（就 4 种），关键词覆盖率足够高。正则匹配耗时微秒级，零额外依赖。

如果后续发现关键词覆盖不足，可以换成 jieba 分词 + TF-IDF，仍然保持离线。

#### 4.3 实现

```python
# intent.py

import re
from typing import Tuple, Optional
from loguru import logger

# 意图关键词（优先级从高到低排列）
# 删除和修改在前，因为它们比添加更"明确"——
# 用户说"取消"一定是删除，但没有关键词时默认添加更安全

INTENT_RULES = [
    ("delete", re.compile(
        r"取消|删除|删掉|去掉|不要了|不去了|移除|清除"
    )),
    ("update", re.compile(
        r"改[到为成]|推迟|提前[到至]|延[期后]|换[到成]|调整[到为]|挪[到到]"
    )),
    ("query", re.compile(
        r"有什么|什么事|查[一看]|看看|有没有|几[个件]事|安排了|日程|行程"
    )),
    ("add", re.compile(
        r"提醒我|添加|新[建增]|加[一个]|安排|[设定]个|记[一下住]|帮我[记加]|别忘"
    )),
]

def detect_intent(text: str) -> str:
    """
    识别用户意图。
    
    返回: "add" | "query" | "delete" | "update"
    
    无匹配时默认 "add"——
    因为最常见的语音指令是"明天下午3点开会"这种不带动词的，
    用户期望它直接添加。
    """
    for intent, pattern in INTENT_RULES:
        if pattern.search(text):
            logger.info(f"意图识别: '{text}' → {intent}")
            return intent

    logger.info(f"意图识别: '{text}' → add (默认)")
    return "add"


def extract_title(text: str, intent: str, date_str: Optional[str] = None,
                  time_str: Optional[str] = None) -> str:
    """
    从语音文本中提取事件标题。
    
    思路：把时间词、意图词、语气词都去掉，剩下的就是标题。
    
    例：
      "提醒我明天下午三点开会" 
       → 去掉"提醒我"(意图) → 去掉"明天下午三点"(时间) → "开会"
      
      "后天早上和李总吃饭"
       → 去掉"后天早上"(时间) → "和李总吃饭"
    """
    result = text

    # 去意图关键词
    for _, pattern in INTENT_RULES:
        result = pattern.sub("", result)

    # 去时间关键词（复用 time_parser 的关键词列表）
    time_words = [
        "今天", "明天", "后天", "大后天",
        "下周", "这周", "本周", "周一", "周二", "周三", "周四", "周五", "周六", "周日",
        "上午", "下午", "早上", "晚上", "中午", "傍晚", "凌晨",
        r"\d{1,2}[点时号日月]\s*\d{0,2}[分半]?",
    ]
    for w in time_words:
        result = re.sub(w, "", result)

    # 去语气词和标点
    result = re.sub(r"[的了吧呢啊哦嗯，。！？、]", "", result)
    result = result.strip()

    # 如果全删光了，返回原文前 20 字作为标题
    if not result:
        result = text[:20]

    return result
```

#### 4.4 验证

```python
# 意图识别测试
assert detect_intent("提醒我明天开会")     == "add"
assert detect_intent("明天有什么事")       == "query"
assert detect_intent("取消明天的开会")     == "delete"
assert detect_intent("把开会改到后天")     == "update"
assert detect_intent("后天下午两点开会")   == "add"     # 无关键词 → 默认添加
print("意图识别全部通过 ✅")

# 标题提取测试
assert extract_title("提醒我明天下午三点开会", "add") == "开会"
assert extract_title("后天早上和李总吃饭", "add")     == "和李总吃饭"
print("标题提取全部通过 ✅")
```

---

## 下午（4h）：FastAPI 接口 + Pydantic + CORS

### 五、项目启动配置

#### 5.1 依赖安装

```txt
# requirements.txt
fastapi==0.115.*
uvicorn[standard]==0.32.*
pydantic==2.*
python-multipart       # 文件上传需要
sse-starlette          # SSE 推送
dateparser
borax
openai-whisper
pyttsx3
loguru
```

#### 5.2 入口文件结构

```python
# main.py — 整体骨架

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from loguru import logger

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    应用生命周期管理。
    
    为什么用 lifespan 而非 @app.on_event？
    FastAPI 官方已废弃 on_event，lifespan 是推荐写法，
    且能确保"启动初始化"和"关闭清理"成对执行。
    """
    # ---- 启动 ----
    init_db()
    start_reminder_loop()
    logger.info("语音日历服务启动")
    yield
    # ---- 关闭 ----
    logger.info("服务关闭")

app = FastAPI(title="语音日历 API", lifespan=lifespan)

# CORS 配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",   # Vite 开发服务器
        "http://127.0.0.1:5173",
        "http://localhost:4173",   # Vite 预览
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)
```

---

### 六、Pydantic 模型设计

#### 6.1 设计原则

请求模型和响应模型分开定义。请求模型做严格校验（格式、长度、必填），响应模型做字段筛选（不暴露内部字段如 `reminded`）。

```python
# schemas.py

from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import date, time


class EventCreate(BaseModel):
    """创建事件的请求体"""
    title:       str = Field(..., min_length=1, max_length=100, examples=["团队周会"])
    event_date:  str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", examples=["2026-06-01"])
    event_time:  str = Field(..., pattern=r"^\d{2}:\d{2}$", examples=["10:00"])
    description: str = Field("", max_length=500)
    category:    str = Field("default", max_length=20)
    reminder:    bool = True

    # 自定义校验：确保日期是合法的
    from pydantic import field_validator

    @field_validator("event_date")
    @classmethod
    def validate_date(cls, v):
        try:
            date.fromisoformat(v)
        except ValueError:
            raise ValueError(f"日期格式无效: {v}")
        return v

    @field_validator("event_time")
    @classmethod
    def validate_time(cls, v):
        parts = v.split(":")
        h, m = int(parts[0]), int(parts[1])
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError(f"时间范围无效: {v}")
        return v


class EventUpdate(BaseModel):
    """修改事件的请求体（所有字段可选）"""
    title:       Optional[str] = Field(None, min_length=1, max_length=100)
    event_date:  Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    event_time:  Optional[str] = Field(None, pattern=r"^\d{2}:\d{2}$")
    description: Optional[str] = Field(None, max_length=500)
    category:    Optional[str] = Field(None, max_length=20)
    reminder:    Optional[bool] = None


class EventResponse(BaseModel):
    """返回给前端的事件对象（隐藏 reminded 等内部字段）"""
    id:          int
    title:       str
    event_date:  str
    event_time:  str
    description: str
    category:    str
    reminder:    bool
    created_at:  str
    updated_at:  str


class VoiceParseRequest(BaseModel):
    """语音文本解析请求"""
    text: str = Field(..., min_length=1, max_length=200)


class ApiResponse(BaseModel):
    """统一响应格式"""
    status:  str = "success"
    message: str = ""
    data:    Optional[object] = None
```

#### 6.2 为什么要统一响应格式

前端只需要判断 `res.data.status === "success"`，不需要区分 HTTP 200/201/204 的语义差异。出错时 `message` 字段直接用于 Toast 提示，前端零额外处理。

```python
# response.py — 响应工具函数

from fastapi import HTTPException

def ok(data=None, msg="success"):
    return {"status": "success", "message": msg, "data": data}

def fail(msg: str, code: int = 400):
    """
    抛出 HTTPException，FastAPI 会自动捕获并返回 JSON。
    
    为什么用异常而非 return？
    因为 fail 经常在嵌套逻辑中调用，异常可以中断执行流，
    不需要每层都 return。
    """
    raise HTTPException(
        status_code=code,
        detail={"status": "error", "message": msg, "data": None}
    )
```

---

### 七、API 接口实现

#### 7.1 事件 CRUD 接口

```python
# routes/events.py

from fastapi import APIRouter
from schemas import EventCreate, EventUpdate, EventResponse
from response import ok, fail
from crud import (
    add_event, get_event_by_id, get_events_by_date,
    get_events_by_month, update_event, delete_event, search_events
)
from typing import Optional

router = APIRouter(prefix="/api/events", tags=["事件管理"])


@router.get("")
def list_events(date: Optional[str] = None,
                year: Optional[int] = None,
                month: Optional[int] = None,
                keyword: Optional[str] = None):
    """
    查询事件（多条件可选）。
    
    调用方式：
      GET /api/events?date=2026-06-01         → 某天的事件
      GET /api/events?year=2026&month=6       → 某月的事件（日历视图用）
      GET /api/events?keyword=开会            → 搜索
      GET /api/events                         → 全部事件
    
    设计决策：一个接口用 query param 区分，而非拆成 4 个接口。
    前端调用更灵活，参数可自由组合。
    """
    if keyword and date:
        return ok(search_events(keyword, date))
    if keyword:
        return ok(search_events(keyword))
    if date:
        return ok(get_events_by_date(date))
    if year and month:
        return ok(get_events_by_month(year, month))
    # 无参数：返回全部（后续可加分页）
    return ok(get_events_by_date(None))  # 需要在 crud 加一个 get_all


@router.get("/{event_id}")
def get_event(event_id: int):
    event = get_event_by_id(event_id)
    if not event:
        fail("事件不存在", 404)
    return ok(event)


@router.post("")
def create_event(body: EventCreate):
    """
    创建事件，返回新事件的完整数据。
    
    为什么返回完整数据而非只返回 ID？
    前端创建后需要立即更新列表，返回完整数据可以直接 push 进数组，
    省一次 GET 请求。
    """
    eid = add_event(
        title=body.title,
        date=body.event_date,
        time=body.event_time,
        description=body.description,
        category=body.category,
        reminder=body.reminder,
    )
    event = get_event_by_id(eid)
    return ok(event, "事件已创建")


@router.put("/{event_id}")
def modify_event(event_id: int, body: EventUpdate):
    """部分更新事件"""
    if not get_event_by_id(event_id):
        fail("事件不存在", 404)

    fields = body.model_dump(exclude_none=True)
    if not fields:
        fail("没有可更新的字段")

    update_event(event_id, **fields)
    event = get_event_by_id(event_id)
    return ok(event, "事件已更新")


@router.delete("/{event_id}")
def remove_event(event_id: int):
    if not delete_event(event_id):
        fail("事件不存在", 404)
    return ok(msg="事件已删除")
```

#### 7.2 语音接口

```python
# routes/voice.py

from fastapi import APIRouter, UploadFile
from response import ok, fail
from time_parser import parse_time
from intent import detect_intent, extract_title
from schemas import VoiceParseRequest

router = APIRouter(prefix="/api/voice", tags=["语音交互"])


@router.post("/recognize")
async def voice_recognize(file: UploadFile):
    """
    接收音频 → Whisper 识别 → 返回文本。
    
    前端发送 FormData，包含一个 audio 文件。
    返回识别文本 + 自动检测的意图。
    """
    from voice import recognize
    text = await recognize(file)

    if not text:
        return ok({"text": "", "intent": None}, "未识别到语音")

    intent = detect_intent(text)
    return ok({
        "text": text,
        "intent": intent,
    })


@router.post("/parse")
def voice_parse(body: VoiceParseRequest):
    """
    文本 → 意图 + 时间 + 标题，一次返回全部结果。
    
    前端拿到这个结果后的处理逻辑：
      intent=add    → 弹出预填表单让用户确认
      intent=query  → 直接调 GET /api/events?date=xxx 并展示
      intent=delete → 调 search 接口找匹配事件，让用户选择
      intent=update → 找到原事件 + 解析新时间，让用户确认
    """
    text = body.text
    intent = detect_intent(text)
    date_str, time_str, method = parse_time(text)
    title = extract_title(text, intent, date_str, time_str)

    if intent in ("add", "delete", "update") and not date_str:
        fail("无法识别时间，请说得更具体一些")

    return ok({
        "intent":  intent,
        "date":    date_str,
        "time":    time_str,
        "title":   title,
        "method":  method,  # 告知前端解析方式
    })
```

#### 7.3 SSE 推送接口

```python
# routes/sse.py

from fastapi import APIRouter
from sse_starlette.sse import EventSourceResponse
import asyncio
import json

router = APIRouter(tags=["推送"])

# 简单的发布-订阅
_subscribers = []

async def event_generator():
    """为每个连接创建一个独立的消息队列"""
    queue = asyncio.Queue()
    _subscribers.append(queue)
    try:
        while True:
            data = await queue.get()
            yield {"event": "reminder", "data": json.dumps(data, ensure_ascii=False)}
    finally:
        _subscribers.remove(queue)

def broadcast(data: dict):
    """供 reminder 模块调用，向所有前端推送"""
    for queue in _subscribers:
        queue.put_nowait(data)

@router.get("/sse/reminders")
async def sse_reminders():
    """
    前端连接此接口后，持续接收提醒推送。
    
    SSE 而非 WebSocket 的理由：
    - 只需要服务器→客户端单向推送
    - 浏览器原生支持 EventSource，不需要额外库
    - 断线自动重连（EventSource 内置）
    """
    return EventSourceResponse(event_generator())
```

#### 7.4 路由注册

```python
# main.py（续）

from routes.events import router as events_router
from routes.voice import router as voice_router
from routes.sse import router as sse_router

app.include_router(events_router)
app.include_router(voice_router)
app.include_router(sse_router)
```

---

### 八、接口验证清单

下午结束时，用 curl 逐条验证：

```bash
BASE=http://127.0.0.1:8000/api

# 1. 创建事件
curl -X POST "$BASE/events" \
  -H "Content-Type: application/json" \
  -d '{"title":"团队周会","event_date":"2026-06-01","event_time":"10:00"}'
# 期望：status=success, data 含完整事件和 id

# 2. 查某天事件
curl "$BASE/events?date=2026-06-01"
# 期望：返回包含周会的数组

# 3. 查某月事件
curl "$BASE/events?year=2026&month=6"
# 期望：返回 6 月全部事件

# 4. 修改事件
curl -X PUT "$BASE/events/1" \
  -H "Content-Type: application/json" \
  -d '{"title":"团队周会（线上）","event_time":"10:30"}'
# 期望：title 和 time 已更新

# 5. 搜索事件
curl "$BASE/events?keyword=周会"
# 期望：返回标题含"周会"的事件

# 6. 语音文本解析
curl -X POST "$BASE/voice/parse" \
  -H "Content-Type: application/json" \
  -d '{"text":"提醒我明天下午3点开会"}'
# 期望：intent=add, date=明天日期, time=15:00, title=开会

# 7. 删除事件
curl -X DELETE "$BASE/events/1"
# 期望：status=success

# 8. 删除不存在的事件
curl -X DELETE "$BASE/events/999"
# 期望：404, message=事件不存在

# 9. 校验不合法请求
curl -X POST "$BASE/events" \
  -H "Content-Type: application/json" \
  -d '{"title":"","event_date":"bad-date","event_time":"25:99"}'
# 期望：422, 包含具体校验错误
```

---

### 九、Day1 完成标志

上午结束时能做到：

- `python test_crud.py` 全部通过
- 时间解析测试用例全部通过
- 意图识别测试用例全部通过
- `calendar.db` 文件自动创建并含正确表结构

下午结束时能做到：

- `uvicorn main:app --reload` 启动无报错
- 上述 9 条 curl 命令全部返回预期结果
- 浏览器访问 `http://localhost:8000/docs` 能看到自动生成的 Swagger 文档
- SSE 端点 `http://localhost:8000/sse/reminders` 能保持连接

此时后端可以独立交付给前端开发对接，不依赖任何前端代码。
