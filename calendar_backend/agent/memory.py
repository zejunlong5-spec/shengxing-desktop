"""agent/memory.py —— 用户长期记忆（跨会话持久化）。

桌面应用是单用户，user_id 固定 'default'。记忆分 category：
  - preference：用户偏好（如「喜欢靠窗座位」「播报简洁点」）
  - location：常去地点（如「家=北京海淀XX」「公司=望京XX」）
  - route：常用路线（如「通勤=北京南→上海虹桥」）
  - person：相关人物（如「老婆电话」）
  - other：其它

agent 通过 tools.py 暴露的 remember / recall 工具读写；run_agent 启动时
把全部记忆注入 system prompt，让模型「知道」用户的长期信息。
"""
import json
from typing import List, Dict, Any, Optional

from db import get_db

DEFAULT_USER = "default"
VALID_CATEGORIES = {"preference", "location", "route", "person", "other"}


def _norm_category(c: str) -> str:
    c = (c or "other").strip().lower()
    return c if c in VALID_CATEGORIES else "other"


def remember(category: str, key: str, value: str,
             user_id: str = DEFAULT_USER) -> bool:
    """存/更新一条记忆。同 (user, category, key) 已存在则覆盖 value。"""
    category = _norm_category(category)
    key = (key or "").strip()
    value = (value or "").strip()
    if not key or not value:
        return False
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO user_memory (user_id, category, key, value)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id, category, key) DO UPDATE SET
                value = excluded.value,
                updated_at = datetime('now','localtime')
            """,
            (user_id, category, key, value),
        )
    return True


def recall(category: Optional[str] = None, key: Optional[str] = None,
           query: Optional[str] = None, user_id: str = DEFAULT_USER) -> List[Dict[str, Any]]:
    """查记忆。
    - 传 category/key：精确匹配
    - 传 query：在 key/value 里模糊搜（不区分大小写）
    - 都不传：返回全部
    """
    sql = "SELECT category, key, value, updated_at FROM user_memory WHERE user_id = ?"
    params: List[Any] = [user_id]
    if category:
        sql += " AND category = ?"
        params.append(_norm_category(category))
    if key:
        sql += " AND key = ?"
        params.append(key.strip())
    if query:
        sql += " AND (key LIKE ? OR value LIKE ?)"
        q = f"%{query}%"
        params.extend([q, q])
    sql += " ORDER BY updated_at DESC"
    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def list_memory(user_id: str = DEFAULT_USER) -> List[Dict[str, Any]]:
    """列出全部记忆（run_agent 注入 system prompt 用）。"""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT category, key, value FROM user_memory WHERE user_id = ? "
            "ORDER BY category, updated_at DESC",
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def forget(category: str, key: str, user_id: str = DEFAULT_USER) -> int:
    """删除一条记忆，返回删除行数。"""
    with get_db() as conn:
        cur = conn.execute(
            "DELETE FROM user_memory WHERE user_id = ? AND category = ? AND key = ?",
            (user_id, _norm_category(category), (key or "").strip()),
        )
        return cur.rowcount


def format_for_prompt(user_id: str = DEFAULT_USER) -> str:
    """把全部记忆格式化成可读文本，注入 system prompt。无记忆返回空串。"""
    items = list_memory(user_id)
    if not items:
        return ""
    cat_label = {
        "preference": "偏好",
        "location": "常去地点",
        "route": "常用路线",
        "person": "相关人物",
        "other": "其它",
    }
    lines: List[str] = []
    cur_cat = None
    for it in items:
        c = it["category"]
        if c != cur_cat:
            lines.append(f"【{cat_label.get(c, c)}】")
            cur_cat = c
        lines.append(f"- {it['key']}：{it['value']}")
    return "\n".join(lines)
