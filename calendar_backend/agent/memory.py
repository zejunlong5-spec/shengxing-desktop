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


def _fts_query(text: str) -> str:
    """把自然语言 query 转成 FTS5 MATCH 语法。

    unicode61 tokenizer 把连续中文当一个 token，所以：
    - 整串 query 直接 MATCH（精确短语匹配）
    - 英文单词/数字保留
    - 去掉 FTS5 特殊字符（* 引号 括号等）
    """
    import re as _re
    # 去掉 FTS5 特殊字符
    cleaned = _re.sub(r'[*"\'()-:]', ' ', text)
    # 英文单词/数字保持，中文整串保留（unicode61 会自动处理）
    tokens = cleaned.split()
    if not tokens:
        return text
    # 用 AND 连接（更严格），或换成 OR（更宽松）
    # 用空格连接 = AND（FTS5 默认 AND）
    return " ".join(tokens)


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
        cur = conn.execute(
            """
            INSERT INTO user_memory (user_id, category, key, value)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id, category, key) DO UPDATE SET
                value = excluded.value,
                updated_at = datetime('now','localtime')
            """,
            (user_id, category, key, value),
        )
        memory_id = cur.lastrowid
        if not memory_id:
            # ON CONFLICT 触发 → 需要查现有 id
            row = conn.execute(
                "SELECT id FROM user_memory WHERE user_id=? AND category=? AND key=?",
                (user_id, category, key),
            ).fetchone()
            memory_id = row[0] if row else None
        # 异步存向量（embedding API 可能慢，不阻塞写入）
        if memory_id:
            _upsert_vec_async(memory_id, f"{key}={value}")
    return True


def _upsert_vec_async(memory_id: int, text: str) -> None:
    """后台线程调 embedding API，存向量。失败静默降级。"""
    import threading
    def _do():
        try:
            from agent.embedding import embed
            blob = embed(text)
            if not blob:
                return
            from db import get_db
            with get_db() as conn:
                conn.execute(
                    """
                    INSERT INTO user_memory_vec(memory_id, embedding) VALUES(?, ?)
                    ON CONFLICT(memory_id) DO UPDATE SET embedding=excluded.embedding
                    """,
                    (memory_id, blob),
                )
        except Exception:  # noqa: BLE001
            pass
    threading.Thread(target=_do, daemon=True).start()


def recall(category: Optional[str] = None, key: Optional[str] = None,
           query: Optional[str] = None, user_id: str = DEFAULT_USER,
           limit: int = 10) -> List[Dict[str, Any]]:
    """查记忆。
    - 传 category/key：精确匹配
    - 传 query：向量相似度优先（sqlite-vec），失败降级 FTS5 BM25
    - 都不传：返回全部
    """
    # ── 向量语义召回优先 ──
    if query and not category and not key:
        results = _vec_search(query, user_id, limit=limit)
        if results:
            return results
        # 向量没命中 → FTS5 兜底
        results = _fts_search(query, user_id)
        if results:
            return results
        # 都没命中 → LIKE 兜底
        pass  # fall through 到下面的 LIKE 精确匹配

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


def _vec_search(query: str, user_id: str, limit: int = 10) -> Optional[List[Dict[str, Any]]]:
    """sqlite-vec 向量相似度召回，L2 距离越小越相似。失败返回 None（调用方降级）。"""
    try:
        from agent.embedding import embed
        from db import get_db
        q_blob = embed(query, use_cache=False, timeout=5.0)
        if not q_blob:
            return None
        with get_db() as conn:
            # sqlite-vec 扩展每连接需 load
            try:
                import sqlite_vec  # type: ignore
                conn.enable_load_extension(True)
                sqlite_vec.load(conn)
                conn.enable_load_extension(False)
            except Exception:  # noqa: BLE001
                return None
            rows = conn.execute(
                """
                SELECT m.category, m.key, m.value, m.updated_at,
                       vec_distance_cosine(v.embedding, ?) AS cosine_dist
                FROM user_memory_vec v
                JOIN user_memory m ON m.id = v.memory_id AND m.user_id = ?
                ORDER BY cosine_dist ASC
                LIMIT ?
                """,
                (q_blob, user_id, limit),
            ).fetchall()
        if rows:
            logger = __import__("loguru", fromlist=["logger"]).logger
            logger.debug(f"vec recall: query='{query[:20]}' → {len(rows)} 条")
            return [dict(r) for r in rows]
    except Exception:  # noqa: BLE001
        pass
    return None


def _fts_search(query: str, user_id: str) -> Optional[List[Dict[str, Any]]]:
    """FTS5 BM25 全文搜索，没命中或失败返回 None（调用方退回 LIKE）。

    unicode61 tokenizer 把连续中文当一个 token，所以：
    - "靠窗" 能 MATCH "靠窗"
    - "窗户" 不能 MATCH "靠窗"（语义相似但字面不同 → 退回 LIKE，再以后升级 embedding）
    """
    try:
        with get_db() as conn:
            rows = conn.execute(
                """
                SELECT m.category, m.key, m.value, m.updated_at
                FROM user_memory_fts fts
                JOIN user_memory m ON m.id = fts.rowid AND m.user_id = ?
                WHERE user_memory_fts MATCH ?
                ORDER BY bm25(user_memory_fts)
                LIMIT 20
                """,
                (user_id, _fts_query(query)),
            ).fetchall()
        if rows:
            return [dict(r) for r in rows]
    except Exception:  # noqa: BLE001
        pass
    return None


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
