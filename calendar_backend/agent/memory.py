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
import os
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
        # 异步存向量（本地模型几毫秒、云端 embedding 可能慢，都不阻塞写入）
        if memory_id:
            _upsert_vec_async(memory_id, category, key, value)
    return True


def get_memory_id(category: str, key: str, user_id: str = DEFAULT_USER) -> Optional[int]:
    """查一条记忆的真实主键 id（remember 只返回是否成功，路由需要 id）。"""
    with get_db() as conn:
        row = conn.execute(
            "SELECT id FROM user_memory WHERE user_id=? AND category=? AND key=?",
            (user_id, _norm_category(category), (key or "").strip()),
        ).fetchone()
    return int(row[0]) if row else None


def _write_vec(table: str, memory_id: int, blob: bytes) -> None:
    """把向量写进指定向量表（云端表 / 本地表），同 id 覆盖。

    写入前先确认记忆还在：向量是后台线程写的，记忆可能已被删除，
    直接插会触发外键失败并在日志里刷 ERROR（回滚后数据其实没问题）。
    """
    with get_db() as conn:
        if not conn.execute("SELECT 1 FROM user_memory WHERE id = ?", (memory_id,)).fetchone():
            return
        conn.execute(
            f"""
            INSERT INTO {table}(memory_id, embedding) VALUES(?, ?)
            ON CONFLICT(memory_id) DO UPDATE SET embedding=excluded.embedding
            """,
            (memory_id, blob),
        )


def _upsert_vec_async(memory_id: int, category: str, key: str, value: str) -> None:
    """后台线程存向量。优先本地 BGE（零密钥零联网），云端向量改为可选。

    云端默认不再写：智谱 embedding 欠费时每条记忆都会打一次注定失败的请求。
    需要云端向量可设 MEMORY_CLOUD_VEC=1（两张表分开存，维度不同不会互相污染）。
    """
    import threading

    def _do():
        try:
            from agent import local_embedding as le
            if le.available():
                blob = le.embed(le.index_text(category, key, value))
                if blob:
                    _write_vec("user_memory_vec_local", memory_id, blob)
        except Exception:  # noqa: BLE001
            pass
        if os.getenv("MEMORY_CLOUD_VEC", "0") != "1":
            return
        try:
            from agent.embedding import embed
            blob = embed(f"{key}={value}")
            if blob:
                _write_vec("user_memory_vec", memory_id, blob)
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
    # ── 向量 + 全文双路召回 ──
    if query and not category and not key:
        results = _hybrid_search(query, user_id, limit=limit)
        if results:
            return results
        # 都没命中 → 继续走下面的 LIKE 精确匹配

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


def _hybrid_search(query: str, user_id: str, limit: int = 10) -> Optional[List[Dict[str, Any]]]:
    """向量 + FTS5 双路召回后合并去重。

    以前是"向量有结果就只返回向量"：向量靠云端 embedding，一旦语义召回偏了，
    字面完全匹配的新记忆就再也捞不回来。现在两路合并，向量结果在前（带 cosine_dist），
    FTS5 命中补位；两路都空才返回 None，交给调用方退回 LIKE。
    """
    merged: List[Dict[str, Any]] = []
    seen: set = set()
    for rows in (_vec_search(query, user_id, limit=limit), _fts_search(query, user_id)):
        if not rows:
            continue
        for r in rows:
            k = (r.get("category", ""), r.get("key", ""))
            if k in seen:
                continue
            seen.add(k)
            merged.append(dict(r))
    if not merged:
        return None
    return merged[:limit]


_MIN_SIM_DEFAULT = 0.40   # 实测：正确命中 0.41~0.61，无关查询最高 0.45（见 local_embedding 注释）
_SIM_WINDOW_DEFAULT = 0.10
_LOCAL_INDEX_DONE: set = set()


def _min_sim() -> float:
    try:
        return float(os.getenv("MEMORY_VEC_MIN_SIM", str(_MIN_SIM_DEFAULT)))
    except Exception:  # noqa: BLE001
        return _MIN_SIM_DEFAULT


def _sim_window() -> float:
    try:
        return float(os.getenv("MEMORY_VEC_WINDOW", str(_SIM_WINDOW_DEFAULT)))
    except Exception:  # noqa: BLE001
        return _SIM_WINDOW_DEFAULT


def _query_vec(table: str, q_blob: bytes, user_id: str, limit: int) -> Optional[List[Dict[str, Any]]]:
    """在指定向量表里按余弦距离取最近邻。

    优先 sqlite-vec 扩展；扩展缺失或加载失败时用 numpy 全量余弦兜底
    （记忆条数很少，O(N) 足够）——避免打包运行时漏装 sqlite-vec 时语义召回整条静默失效。
    连兜底都失败才返回 None（调用方降级为只走 FTS5）。
    """
    try:
        with get_db() as conn:
            # ── 首选：sqlite-vec 扩展 ──
            try:
                import sqlite_vec  # type: ignore
                conn.enable_load_extension(True)
                sqlite_vec.load(conn)
                conn.enable_load_extension(False)
                rows = conn.execute(
                    f"""
                    SELECT m.category, m.key, m.value, m.updated_at,
                           vec_distance_cosine(v.embedding, ?) AS cosine_dist
                    FROM {table} v
                    JOIN user_memory m ON m.id = v.memory_id AND m.user_id = ?
                    ORDER BY cosine_dist ASC
                    LIMIT ?
                    """,
                    (q_blob, user_id, limit),
                ).fetchall()
                return [dict(r) for r in rows]
            except Exception:  # noqa: BLE001
                pass
            # ── 兜底：numpy 纯 Python 余弦（输出字段与 sqlite-vec 路径一致）──
            raw = conn.execute(
                f"""
                SELECT m.category, m.key, m.value, m.updated_at, v.embedding
                FROM {table} v
                JOIN user_memory m ON m.id = v.memory_id AND m.user_id = ?
                """,
                (user_id,),
            ).fetchall()
        import numpy as np
        qv = np.frombuffer(q_blob, dtype="<f4").astype(np.float32)
        qn = float(np.linalg.norm(qv)) or 1.0
        scored = []
        for r in raw:
            blob = r["embedding"]
            if not blob or len(blob) != len(q_blob):
                continue
            v = np.frombuffer(blob, dtype="<f4").astype(np.float32)
            vn = float(np.linalg.norm(v)) or 1.0
            dist = 1.0 - float(np.dot(qv, v)) / (qn * vn)
            scored.append({
                "category": r["category"],
                "key": r["key"],
                "value": r["value"],
                "updated_at": r["updated_at"],
                "cosine_dist": dist,
            })
        scored.sort(key=lambda x: x["cosine_dist"])
        return scored[:limit]
    except Exception:  # noqa: BLE001
        return None


def _filter_by_similarity(rows) -> List[Dict[str, Any]]:
    """按相似度阈值 + 相对窗口过滤，避免把无关记忆塞进提示词。

    本地模型对任何查询都会返回 top-N 最近邻，不设阈值的话「今天天气怎么样」
    也会捞回一堆记忆。阈值与窗口可用环境变量调。
    """
    items = []
    for r in rows or []:
        d = r.get("cosine_dist")
        if d is None:
            continue
        sim = 1.0 - float(d)
        if sim >= _min_sim():
            items.append((sim, dict(r)))
    if not items:
        return []
    top = max(s for s, _ in items)
    win = _sim_window()
    return [r for s, r in items if s >= top - win]


def _ensure_local_index(user_id: str = DEFAULT_USER, force: bool = False) -> int:
    """给缺少本地向量的记忆补齐（本地推理几毫秒一条，同步做即可）。"""
    if not force and user_id in _LOCAL_INDEX_DONE:
        return 0
    try:
        from agent import local_embedding as le
        if not le.available():
            return 0
        with get_db() as conn:
            rows = conn.execute(
                """
                SELECT m.id, m.category, m.key, m.value
                FROM user_memory m
                LEFT JOIN user_memory_vec_local v ON v.memory_id = m.id
                WHERE m.user_id = ? AND v.memory_id IS NULL
                """,
                (user_id,),
            ).fetchall()
        done = 0
        for r in rows:
            blob = le.embed(le.index_text(r["category"], r["key"], r["value"]))
            if not blob:
                continue
            _write_vec("user_memory_vec_local", int(r["id"]), blob)
            done += 1
        _LOCAL_INDEX_DONE.add(user_id)
        if done:
            try:
                from loguru import logger
                logger.info(f"本地语义向量补齐 {done} 条（user={user_id}）")
            except Exception:  # noqa: BLE001
                pass
        return done
    except Exception:  # noqa: BLE001
        return 0


def reindex_local(user_id: str = DEFAULT_USER) -> int:
    """全量重建本地语义向量（换模型/改索引文本后用）。返回重建条数。"""
    try:
        from agent import local_embedding as le
        if not le.available():
            return 0
        with get_db() as conn:
            conn.execute(
                "DELETE FROM user_memory_vec_local WHERE memory_id IN "
                "(SELECT id FROM user_memory WHERE user_id = ?)",
                (user_id,),
            )
        _LOCAL_INDEX_DONE.discard(user_id)
        return _ensure_local_index(user_id, force=True)
    except Exception:  # noqa: BLE001
        return 0


def _vec_search(query: str, user_id: str, limit: int = 10) -> Optional[List[Dict[str, Any]]]:
    """语义召回。本地 BGE 优先（零密钥零联网），本地不可用才退回云端 embedding-3。

    返回值带 cosine_dist；本地模型可用但没有相关记忆时返回空列表（不再问云端，
    避免两套向量空间混用导致结果不可解释）。sqlite-vec 不可用返回 None（调用方降级）。
    """
    try:
        from agent import local_embedding as le
        if le.available():
            _ensure_local_index(user_id)
            q_blob = le.embed(query)
            if not q_blob:
                return []
            rows = _query_vec("user_memory_vec_local", q_blob, user_id, max(limit * 3, 10))
            if rows is None:
                return None
            hits = _filter_by_similarity(rows)
            try:
                from loguru import logger
                logger.debug(
                    f"本地语义召回: query='{query[:20]}' 候选 {len(rows)} 条 → 命中 {len(hits)} 条"
                )
            except Exception:  # noqa: BLE001
                pass
            return hits[:limit]
    except Exception:  # noqa: BLE001
        pass
    # ── 云端兜底（智谱 embedding-3，账号欠费/断网时这里会静默失败）──
    try:
        from agent.embedding import embed
        q_blob = embed(query, use_cache=False, timeout=5.0)
        if not q_blob:
            return None
        rows = _query_vec("user_memory_vec", q_blob, user_id, limit)
        if rows:
            return rows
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

# ── 值清洗：宁可不记，也不能把垃圾当记忆 ────────────────────────────────────
# 2026-12-29 实测污染样本：`home = 里人克医院`。
# 根因：home/work/school 的锚点（"在/住/是"）是**可选**的，任何含「家」的句子
# （如「家里人…」）都会被抽成 home。现在锚点强制 + 值必须像地名/人名才入库。
_FUNC_CHARS = set("我你他她它们这那哪吗呢吧啊哦嗯呀嘛哈不没别很太真是了")
_NAME_STOP = set("叫是在了的我你他她这那哪谁什吗呢吧啊哦嗯呀嘛和与就也都还又只把被让给向往从到对为以之其个位些点")
# 名字里不会出现这些动词/动作字（「我是来修电脑的」→ 来修电脑 不是名字）
_NAME_VERB_CHARS = set("来去修做说看听吃买找写读学玩逛跑走坐开用打拿放带送接等干弄洗扫擦拖搬运")
_ACTIVITY_WORDS = (
    "看病", "吃饭", "买菜", "逛街", "上班", "工作", "出差", "旅游", "散步", "跑步",
    "健身", "看电影", "唱歌", "喝酒", "喝茶", "聊天", "买东西", "学习", "读书",
    "考试", "面试", "开会", "加班", "取钱", "寄快递", "接人", "送人", "等人", "找人",
    "修车", "洗车", "理发", "洗澡", "睡觉", "起床", "回家", "出门",
)
_PLACE_SUFFIXES = (
    "省", "市", "区", "县", "镇", "乡", "村", "街道", "街", "路", "弄", "巷", "号",
    "里", "园", "苑", "小区", "大厦", "广场", "中心", "城", "大学", "学院", "学校",
    "中学", "小学", "医院", "公司", "厂", "店", "站", "港", "机场", "火车站",
    "汽车站", "地铁站", "公交站", "家园", "公寓", "宿舍", "楼", "栋", "单元", "室",
    "馆", "院", "部", "处", "科", "园区", "科技园", "工业区", "开发区", "高新区",
    "口岸", "大道", "花园", "新村", "山庄", "湾", "岛", "桥", "门",
)
_GENERIC_VALUES = {
    "这里", "那里", "那边", "这边", "那个", "这个", "什么", "哪里", "哪儿", "家里",
    "家中", "老家", "学校", "公司", "单位", "医院", "不知道", "忘了", "没有", "不是",
    "一样", "随便", "都可以", "都行", "好的", "可以", "现在", "今天", "明天", "昨天",
    "自己", "大家", "别人", "有人", "没人", "时候", "地方", "东西", "事情", "问题",
}
# 「我是 XX」里的 XX 常见不是名字（学生/老师/盲人…），命中就拒绝
_NOT_NAMES = {
    "学生", "老师", "工人", "农民", "医生", "护士", "司机", "程序员", "工程师", "设计师",
    "男人", "女人", "男生", "女生", "大人", "小孩", "老人", "中国人", "武汉人", "北京人",
    "外地人", "本地人", "新手", "小白", "用户", "玩家", "观众", "听众", "盲人", "视障",
    "聋人", "听障", "残障", "志愿者", "干部", "党员", "团员", "群众", "同学", "同事",
    "朋友", "家人", "亲戚", "邻居", "老板", "员工", "领导", "下属", "客户", "患者",
    "病人", "家属", "游客", "乘客", "市民", "居民", "村民", "网友", "粉丝", "博主",
    "主播", "作者", "读者", "一个", "一名", "一位", "个", "人",
}
_KEY_REJECT = {
    # 「我不吃饭」不是忌口
    "avoid_food": {"饭", "了", "东西", "这个", "那个", "什么", "它", "这", "那", "吃", "不吃"},
}
# 按正则拒的（值里出现指代词/泛指词就不是真忌口）
_KEY_REJECT_RE = {
    "avoid_food": _re.compile(r"^(?:这|那|它|什|哪)|东西|什么|这个|那个|这些|那些"),
}

# 某些 key 必须有上下文词才采信（防止「我喜欢吃辣的」被当成座位偏好）
_CTX_GUARDS = {
    ("preference", "seat"): r"座位|位置|位子|靠窗|靠过道|靠走道|前排|后排|中间|第一排|最后排",
}


def _strip_particles(v: str) -> str:
    return (v or "").strip().strip("的了呢啊吧呀嘛哦嗯")


def _has_cjk(v: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fa5" for ch in v)


def _looks_like_place(v: str) -> bool:
    if not v or v in _GENERIC_VALUES or not _has_cjk(v):
        return False
    if any(ch in _FUNC_CHARS for ch in v):
        return False
    if any(w in v for w in _ACTIVITY_WORDS):
        return False
    if len(v) <= 6:
        return True
    # 长的必须以地名后缀结尾（「光谷软件园」可以；「里人克医院」这种靠锚点已挡住）
    return v.endswith(_PLACE_SUFFIXES)


def _looks_like_name(v: str) -> bool:
    if not v or v in _GENERIC_VALUES or v in _NOT_NAMES or not _has_cjk(v):
        return False
    if len(v) > 4:
        return False
    if any(ch in _NAME_STOP or ch in _NAME_VERB_CHARS for ch in v):
        return False
    return True


# 紧急联系人常见是「我姐姐」「我妈妈」这种关系词，不是人名，单独放行
_RELATION_VALUES = _re.compile(
    r"^我?(?:妈妈|母亲|爸爸|父亲|儿子|女儿|老婆|妻子|老公|丈夫|爷爷|奶奶|外公|外婆|"
    r"哥哥|姐姐|弟弟|妹妹|朋友|同学|老师|家人|亲戚|邻居|同事|领导|老板|室友|"
    r"辅导员|班主任|保姆|护工)$"
)


def _clean_value(cat: str, key: str, value: str) -> Optional[str]:
    """把抽出来的原始值洗成能入库的值；不合格返回 None（宁可不记）。"""
    v = _strip_particles(value)
    if not v or v in _GENERIC_VALUES:
        return None
    reject = _KEY_REJECT.get(key)
    if reject and v in reject:
        return None
    reject_re = _KEY_REJECT_RE.get(key)
    if reject_re and reject_re.search(v):
        return None
    if key == "emergency_contact":
        return v if (_RELATION_VALUES.match(v) or _looks_like_name(v)) else None
    if cat == "location":
        return v if _looks_like_place(v) else None
    if cat == "person":
        return v if _looks_like_name(v) else None
    return v


_MEM_PATTERNS: List[tuple] = [
    # (category, key, regex, value_extract_group[, min_len])
    # 注意：所有锚点都是**强制**的——锚点可选会把「家里人…」抽成 home。
    ("location", "home",  r"(?:我家|咱家|(?<![\u4e00-\u9fa5])家)(?:在|住在|住于|住|是|就是)\s*([^\s，。！？、；]{2,15})", 1),
    ("location", "work",  r"(?:我)?(?:上班|工作)(?:的地方)?(?:在|于|是|就是)\s*([^\s，。！？、；]{2,15})", 1),
    ("location", "work",  r"我(?:在|去)\s*([^\s，。！？、；]{2,15}?)\s*(?:上班|工作)", 1),
    ("location", "school", r"(?:我)?(?:上学|学校|读书)(?:的地方)?(?:在|于|是|就是)\s*([^\s，。！？、；]{2,15})", 1),
    ("location", "school", r"我(?:在|去)\s*([^\s，。！？、；]{2,15}?)\s*(?:上学|读书)", 1),
    ("route",    "train", r"(?:我|我们)?(?:常坐|经常坐|习惯坐|常乘|经常乘)\s*([GgDd][0-9一二三四五六七八九十]{1,4})\s*次?", 1),
    ("route",    "train", r"(?:坐|乘)\s*([GgDd][0-9一二三四五六七八九十]{1,4})\s*次?(?:回家|上班|去[^，。！？]{1,10})", 1),
    ("route",    "plane", r"(?:我|我们)?(?:常坐|经常坐)\s*([A-Za-z]{2}[0-9]{2,4})\s*航班", 1),
    ("route",    "plane", r"(?:坐|乘)\s*([A-Za-z]{2}[0-9]{2,4})\s*航班(?:去[^，。！？]{1,10})", 1),
    # 「我是」只在值像名字（2-4 字、无虚词、非身份词）时才采信，见 _looks_like_name
    ("person",   "nickname",
     r"(?:以后叫我|你可以叫我|请叫我|叫我|我叫|我是)\s*([^\s，。！？、；]{1,6}?)"
     r"(?:就好|就行|好了|就行啦|啊|呀|哦|呢|吧|嘛)?(?=[，。！？、；\s]|$)", 1),
    ("person",   "wife",
     r"我(?:老婆|妻子)(?:叫|名字是|名字叫|是)\s*([^\s，。！？、；]{1,6}?)"
     r"(?:就好|就行|好了|啊|呀|哦|呢|吧|嘛)?(?=[，。！？、；\s]|$)", 1),
    ("person",   "husband",
     r"我(?:老公|丈夫)(?:叫|名字是|名字叫|是)\s*([^\s，。！？、；]{1,6}?)"
     r"(?:就好|就行|好了|啊|呀|哦|呢|吧|嘛)?(?=[，。！？、；\s]|$)", 1),
    ("person",   "father",
     r"我(?:爸|爸爸|父亲)(?:叫|名字是|名字叫|是)\s*([^\s，。！？、；]{1,6}?)"
     r"(?:就好|就行|好了|啊|呀|哦|呢|吧|嘛)?(?=[，。！？、；\s]|$)", 1),
    ("person",   "mother",
     r"我(?:妈|妈妈|母亲)(?:叫|名字是|名字叫|是)\s*([^\s，。！？、；]{1,6}?)"
     r"(?:就好|就行|好了|啊|呀|哦|呢|吧|嘛)?(?=[，。！？、；\s]|$)", 1),
    ("person",   "child",
     r"我(?:儿子|女儿|孩子)(?:叫|名字是|名字叫|是)\s*([^\s，。！？、；]{1,6}?)"
     r"(?:就好|就行|好了|啊|呀|哦|呢|吧|嘛)?(?=[，。！？、；\s]|$)", 1),
    # 座位偏好必须有座位上下文（_CTX_GUARDS），否则「我喜欢吃辣的」会被抽成座位
    ("preference", "seat", r"(?:我|我是|我会)?(?:喜欢|偏好|倾向)(?:坐|选)\s*([^\s，。！？、；]{2,10})", 1),
    # 播报风格只认白名单词，避免「播报的时候」被抽成风格
    ("preference", "announce_style",
     r"(?:播报|说话|念|回答|回复)(?:尽量|要|最好|请|麻烦)?\s*"
     r"(简洁|简短|详细|慢一点|快一点|慢点|快点|大声点|小声点|大点声|小点声|清楚|明白|"
     r"干脆|啰嗦|重复|温柔|严肃|幽默|口语化|通俗)(?:点|些|一点)?", 1),
    ("location",  "hangout", r"(?:我常去|经常去|常去)\s*([^\s，。！？、；]{2,15})", 1),
    ("route",     "route_home", r"从([^\s，。！？、；]{2,10})到([^\s，。！？、；]{2,10})(?:是|为)?(?:我的|我走的)(?:路线|通勤)", 2),
    # ── 身体与健康（老人/术后/慢病用户最常被问到的信息） ──
    ("other",     "height",  r"我?身高(?:是|有|大概|约)?\s*(\d{2,3}\s*(?:cm|CM|厘米|公分))", 1),
    ("other",     "weight",  r"我?(?:体重|现在重)(?:是|有|大概|约)?\s*(\d{2,3}\s*(?:斤|公斤|kg|KG|千克))", 1),
    ("other",     "birthday", r"我?(?:的)?生日(?:是|在)?\s*(\d{1,2}\s*月\s*\d{1,2}\s*[日号])", 1),
    ("preference", "allergy", r"我?对\s*([^\s，。！？、；]{1,10}?)\s*过敏", 1),
    # 忌口常见单字（辣、肉、鱼、蛋），最小长度放宽到 1
    ("preference", "avoid_food", r"我(?:不吃|不能吃|忌口)\s*([^\s，。！？、；]{1,10})", 1, 1),
    # ── 交互偏好（直接影响播报/识别链路） ──
    ("preference", "voice_speed", r"(?:说话|播报|念|读|声音)(?:得|的)?\s*(慢一点|快一点|慢点|快点|大声点|小声点|大点声|小点声)", 1),
    ("preference", "dialect", r"我(?:说|讲|习惯说|平时说)\s*([^\s，。！？、；]{2,6}话)", 1),
    ("person",    "emergency_contact", r"(?:紧急联系人|紧急联系|联系人)(?:是|叫|为|姓名是)\s*([^\s，。！？、；]{2,8})", 1),
]

# key 需要跟着匹配内容变的模式：(category, 编译好的正则, builder)
# builder(match) -> (key, value) 或 None
_RELATIONS = "妈妈|母亲|爸爸|父亲|儿子|女儿|老婆|妻子|老公|丈夫|爷爷|奶奶|外公|外婆|哥哥|姐姐|弟弟|妹妹|朋友|同学|老师"
_DYNAMIC_PATTERNS = [
    (
        "person",
        _re.compile(
            rf"(?:我)?({_RELATIONS})?(?:的)?(?:电话|手机|手机号|号码)(?:是|为|：|:)?\s*(1[3-9]\d{{9}})"
        ),
        lambda m: (
            f"phone_{m.group(1) or 'other'}",
            f"{m.group(1) or ''}{m.group(2)}".strip(),
        ),
    ),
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
    返回实际新增/更新的记忆条目列表（每项是 {category, key, value}，方便打日志/统计）。
    """
    if not user_text or len(user_text) < 3:
        return []
    # 疑问句不提取——LLM 可能先 recall 再回答，但用户只是在问问题
    if _INTERROGATIVE_HINTS.search(user_text):
        return []
    added: List[Dict[str, Any]] = []
    for pattern in _MEM_PATTERNS:
        cat, key_pat, regex, grp = pattern[:4]
        min_len = pattern[4] if len(pattern) > 4 else 2
        guard = _CTX_GUARDS.get((cat, key_pat))
        if guard and not _re.search(guard, user_text):
            continue
        try:
            m = _re.search(regex, user_text)
        except _re.error:
            continue
        if not m:
            continue
        raw_value = m.group(grp).strip()
        # 过滤太泛的值（"我家在武汉"ok，"我家在这里"不行）
        if len(raw_value) < min_len or raw_value in _GENERIC_VALUES:
            continue
        # 值清洗：不像地名/人名的一律不入库（宁可不记，也不让垃圾进长期记忆）
        value = _clean_value(cat, key_pat, raw_value)
        if not value:
            continue
        # 动态 key 生成
        k = key_pat or value[:4]
        try:
            if remember(category=cat, key=k, value=value, user_id=user_id):
                added.append({"category": cat, "key": k, "value": value})
            if len(added) >= _MAX_PER_ROUND:
                return added
        except Exception:
            pass

    # key 会变的模式（联系人电话按关系分键）
    for cat, regex, builder in _DYNAMIC_PATTERNS:
        m = regex.search(user_text)
        if not m:
            continue
        try:
            built = builder(m)
        except Exception:  # noqa: BLE001
            continue
        if not built:
            continue
        key, value = built
        if len(value) < 2:
            continue
        try:
            if remember(category=cat, key=key, value=value, user_id=user_id):
                added.append({"category": cat, "key": key, "value": value})
            if len(added) >= _MAX_PER_ROUND:
                break
        except Exception:
            pass
    return added
