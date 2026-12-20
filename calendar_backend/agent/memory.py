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


# ────────────────────────────────────────────────────────────────────────
# 自动记忆提取：不依赖 LLM 主动调 remember function call，
# 从用户输入文本里用正则/关键词抽取应该长期记住的稳定信息。
# 这是解决"数据库 0 条记忆"的根本方案。
# ────────────────────────────────────────────────────────────────────────
import re as _re
_MEM_PATTERNS: List[tuple] = [
    # (category, key, regex, value_extract_group)
    ("location", "home",  r"(?:我家|家)(?:在|住(?:在|于)?|是|就是)?\s*([^\s，。！？]{2,15})",           1),
    ("location", "work",  r"(?:我)?(?:上班|工作)(?:在|于|是)?\s*([^\s，。！？]{2,15})",              1),
    ("location", "work",  r"我公司(?:在|于|是)?\s*([^\s，。！？]{2,15})",                      1),
    ("location", "school",r"(?:我)?(?:上学|学校)(?:在|于|是)?\s*([^\s，。！？]{2,15})",             1),
    ("route",    "train", r"(?:我|我们)?(?:常坐|经常坐|习惯坐|常乘|经常乘)\s*([GgDd][0-9一二三四五六七八九十]{1,4})\s*次?", 1),
    ("route",    "train", r"(?:坐|乘)\s*([GgDd][0-9一二三四五六七八九十]{1,4})\s*次?(?:回家|上班|去[^，。！？]{1,10})", 1),
    ("route",    "plane", r"(?:我|我们)?(?:常坐|经常坐)\s*([A-Za-z]{2}[0-9]{2,4})\s*航班",            1),
    ("route",    "plane", r"(?:坐|乘)\s*([A-Za-z]{2}[0-9]{2,4})\s*航班(?:去[^，。！？]{1,10})",      1),
    ("person",   "nickname", r"(?:以后叫我|叫我|我叫|我是)\s*([^\s，。！？]{1,6})(?:就好|就行|好了)?", 1),
    ("person",   "wife",  r"我(?:老婆|妻子)(?:叫|名字是)?\s*([^\s，。！？]{2,6})",             1),
    ("person",   "husband", r"我(?:老公|丈夫)(?:叫|名字是)?\s*([^\s，。！？]{2,6})",           1),
    ("person",   "father", r"我(?:爸|爸爸|父亲)(?:叫|名字是)?\s*([^\s，。！？]{2,6})",         1),
    ("person",   "mother", r"我(?:妈|妈妈|母亲)(?:叫|名字是)?\s*([^\s，。！？]{2,6})",         1),
    ("person",   "child", r"我(?:儿子|女儿|孩子)(?:叫|名字是)?\s*([^\s，。！？]{2,6})",        1),
    ("preference", "seat", r"(?:我|我是|我会)(?:喜欢|偏好|倾向)(?:坐|选)?([^\s，。！？]{2,15})(?:的位置|座位|的座位)?", 1),
    ("preference", "announce_style", r"(?:播报|说话)(?:尽量|要)?([^\s，。！？]{2,8})(?:点|些)?", 1),
    ("location",  "hangout", r"(?:我常去|经常去|常去)([^\s，。！？]{2,15})",                      1),
    ("route",     "route_home", r"从([^\s，。！？]{2,10})到([^\s，。！？]{2,10})(?:是|为)?(?:我的|我走的)(?:路线|通勤)", 2),
]

# 避免一次性提取太多，每轮最多加这么多条
_MAX_PER_ROUND = 3


# 疑问句拦截：包含这些标记的句子，auto_extract 直接跳过
# 只拦明确的疑问标记，不拦"叫/问"等在陈述句里也常见的词
_INTERROGATIVE_HINTS = _re.compile(
    r"[\?？]|(?:吗|呢|什么|哪|怎么|多少|几(?:个|点)?|有没有|是不是|好不好|想知道)"
)


def auto_extract(user_text: str, user_id: str = DEFAULT_USER) -> List[Dict[str, Any]]:
    """从用户输入文本自动提取应该长期记住的稳定信息。
    返回实际新增/更新的记忆条目列表（方便打日志）。
    """
    if not user_text or len(user_text) < 3:
        return []
    # 疑问句不提取——LLM 可能先 recall 再回答，但用户只是在问问题
    if _INTERROGATIVE_HINTS.search(user_text):
        return []
    added: List[Dict[str, Any]] = []
    for cat, key_pat, regex, grp in _MEM_PATTERNS:
        try:
            m = _re.search(regex, user_text)
        except _re.error:
            continue
        if not m:
            continue
        value = m.group(grp).strip()
        # 过滤太泛的值（"我家在武汉"ok，"我家在这里"不行）
        if len(value) < 2 or value in ("这里", "那里", "那边", "那边"):
            continue
        # 动态 key 生成
        k = key_pat or value[:4]
        try:
            item = remember(category=cat, key=k, value=value, user_id=user_id)
            added.append(item)
            if len(added) >= _MAX_PER_ROUND:
                break
        except Exception:
            pass
    return added
