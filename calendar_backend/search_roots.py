# -*- coding: utf-8 -*-
"""找文件用的搜索根目录解析（2026-12-29 新增）。

为什么需要这个模块
------------------
原来的 `find_file` 写死扫 `~/Desktop`、`~/Documents`、`~/Downloads`。
2026-12-29 在用户真机上实测：

* `C:\\Users\\Loen\\Desktop` **根本不存在**——真实桌面被重定向到 `E:\\my_desktop`
  （注册表 `HKCU\\...\\Explorer\\User Shell Folders\\Desktop`）。
* 真实「文档」在 `E:\\OneDrive\\文档`（`Personal`），`~/Documents` 是空壳。
* 结果：用户说「帮我找 XX 文件」，工具在三个错误/空目录里搜，必然「没找到」。
  这就是典型的「功能在，但当摆设」。

本模块按优先级给出**真实存在**的搜索根：

1. 注册表 `User Shell Folders`（两个常见路径都试）：Desktop / Personal / Downloads / My Pictures
2. `~/Desktop`、`~/Documents`、`~/Downloads`、`~/Pictures` 兜底
3. OneDrive：`%OneDrive%` 等环境变量、`~/OneDrive`、以及各盘符下的 `X:\\OneDrive`
   （用户把 OneDrive 放非系统盘很常见）
4. 声行自己的数据目录
5. 用户自定义根（数据库表 `search_roots`，可用 add_search_root / remove_search_root 增删）

所有根都做 realpath 去重（OneDrive 可能是 junction，同一个目录不能搜两遍）。
"""

from __future__ import annotations

import os
import string
from typing import Dict, List, Optional

try:
    from loguru import logger
except ImportError:  # pragma: no cover
    import logging
    logger = logging.getLogger("search_roots")

# 注册表里可能存放 shell folder 的两个位置（不同 Windows 版本/优化工具会落在不同处）
_SHELL_KEYS = (
    r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
    r"Software\Microsoft\Windows\CurrentVersion\User Shell Folders",
)
# 角色 → 注册表值名（Downloads 用 GUID，个别系统写作 Downloads）
_SHELL_VALUES: Dict[str, tuple] = {
    "desktop": ("Desktop",),
    "documents": ("Personal",),
    "downloads": ("{374DE290-123F-4565-9164-39C4925E467B}", "Downloads"),
    "pictures": ("My Pictures",),
}

MAX_CUSTOM = 12
# 明确拒绝的根：全盘扫既慢又没意义，还可能把系统文件念给用户听
_DENY_PREFIXES = (
    r"c:\windows", r"c:\program files", r"c:\program files (x86)",
    r"c:\programdata", r"c:\$recycle.bin",
)


# ── 注册表 ──────────────────────────────────────────────────────────────────
def _read_shell_folders() -> Dict[str, str]:
    """读真实桌面/文档/下载/图片路径；读不到返回空 dict（调用方有兜底）。"""
    if os.name != "nt":
        return {}
    try:
        import winreg
    except Exception:  # pragma: no cover
        return {}
    out: Dict[str, str] = {}
    for key_path in _SHELL_KEYS:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                for role, value_names in _SHELL_VALUES.items():
                    if role in out:
                        continue
                    for value_name in value_names:
                        try:
                            raw, _ = winreg.QueryValueEx(key, value_name)
                        except OSError:
                            continue
                        path = os.path.expandvars(str(raw or "").strip())
                        if path:
                            out[role] = path
                            break
        except OSError:
            continue
    return out


# ── OneDrive ────────────────────────────────────────────────────────────────
def _onedrive_candidates() -> List[str]:
    cands: List[str] = []
    for env in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        value = (os.environ.get(env) or "").strip()
        if value:
            cands.append(value)
    cands.append(os.path.join(os.path.expanduser("~"), "OneDrive"))
    if os.name == "nt":
        # 一层盘符探测：实测本机 OneDrive 在 E:\OneDrive，不在 C 盘
        for letter in string.ascii_uppercase:
            cands.append(f"{letter}:\\OneDrive")
    return cands


# ── 组装 ────────────────────────────────────────────────────────────────────
def _db_dir() -> Optional[str]:
    try:
        from db import DB_PATH
        return os.path.dirname(str(DB_PATH))
    except Exception:  # noqa: BLE001
        return None


def _key(path: str) -> str:
    """去重用：realpath + normcase（junction / 软链指向同一目录时只算一次）。"""
    try:
        return os.path.normcase(os.path.realpath(path))
    except Exception:  # noqa: BLE001
        return os.path.normcase(os.path.abspath(path))


def _dedupe_existing(paths: List[str]) -> List[str]:
    out: List[str] = []
    seen = set()
    for p in paths:
        if not p:
            continue
        try:
            if not os.path.isdir(p):
                continue
        except Exception:  # noqa: BLE001
            continue
        k = _key(p)
        if k in seen:
            continue
        seen.add(k)
        out.append(p)
    return out


def default_roots() -> List[str]:
    """按优先级返回真实存在的默认搜索根。"""
    shell = _read_shell_folders()
    ordered: List[str] = []
    for role in ("desktop", "documents", "downloads", "pictures"):
        if shell.get(role):
            ordered.append(shell[role])
    home = os.path.expanduser("~")
    for name in ("Desktop", "Documents", "Downloads", "Pictures"):
        ordered.append(os.path.join(home, name))
    ordered.extend(_onedrive_candidates())
    data_dir = _db_dir()
    if data_dir:
        ordered.append(data_dir)
    return _dedupe_existing(ordered)


# ── 自定义根（数据库）────────────────────────────────────────────────────────
def _ensure_table() -> None:
    from db import get_db
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS search_roots (
                path       TEXT PRIMARY KEY,
                label      TEXT DEFAULT '',
                created_at TEXT DEFAULT (datetime('now','localtime'))
            )
            """
        )


def custom_roots() -> List[Dict[str, str]]:
    """用户自己加的搜索根（按添加顺序）。表不存在时自动建，不抛异常。"""
    try:
        _ensure_table()
        from db import get_db
        with get_db() as conn:
            rows = conn.execute(
                "SELECT path, label, created_at FROM search_roots ORDER BY created_at, rowid"
            ).fetchall()
        return [{"path": r["path"], "label": r["label"] or "", "created_at": r["created_at"]}
                for r in rows]
    except Exception as e:  # noqa: BLE001
        logger.warning(f"读取自定义搜索根失败: {e}")
        return []


def _validate(path: str) -> Optional[str]:
    """返回错误说明；None 表示可以加。"""
    p = (path or "").strip().strip('"').strip("'")
    if not p:
        return "没给目录路径"
    if len(p) > 260:
        return "路径太长了，换一个更具体的文件夹"
    low = p.lower().rstrip("\\/")
    if low in ("c:", "c:\\"):
        return "整个 C 盘太大了，扫不动；给一个具体的文件夹"
    for deny in _DENY_PREFIXES:
        if low.startswith(deny):
            return "这是系统目录，找文件不用扫这里；换一个你自己的文件夹"
    if not os.path.isdir(p):
        return f"「{p}」这个目录不存在，先确认路径（可以在资源管理器里复制地址栏）"
    return None


def add_custom_root(path: str, label: str = "") -> Dict[str, object]:
    """加一个常驻搜索根。返回 {ok, path, label, total, roots, error}。"""
    err = _validate(path)
    if err:
        return {"ok": False, "error": err}
    p = (path or "").strip().strip('"').strip("'")
    try:
        _ensure_table()
        from db import get_db
        with get_db() as conn:
            exists = conn.execute("SELECT 1 FROM search_roots WHERE path = ?", (p,)).fetchone()
            if exists:
                return {"ok": True, "path": p, "label": label or "", "already": True,
                        "total": len(all_roots()), "roots": [r["path"] for r in custom_roots()],
                        "error": None}
            n = conn.execute("SELECT COUNT(*) AS c FROM search_roots").fetchone()["c"]
            if n >= MAX_CUSTOM:
                return {"ok": False,
                        "error": f"自定义搜索目录已经有 {MAX_CUSTOM} 个了，先删掉不用的再加"}
            conn.execute("INSERT INTO search_roots(path, label) VALUES (?, ?)",
                         (p, (label or "").strip()))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"添加自定义搜索根失败: {e}")
        return {"ok": False, "error": f"保存失败：{e}"}
    return {"ok": True, "path": p, "label": (label or "").strip(), "already": False,
            "total": len(all_roots()), "roots": [r["path"] for r in custom_roots()],
            "error": None}


def remove_custom_root(path: str) -> Dict[str, object]:
    p = (path or "").strip().strip('"').strip("'")
    if not p:
        return {"ok": False, "error": "没给要删的目录路径"}
    try:
        _ensure_table()
        from db import get_db
        with get_db() as conn:
            cur = conn.execute("DELETE FROM search_roots WHERE path = ?", (p,))
            removed = cur.rowcount or 0
    except Exception as e:  # noqa: BLE001
        logger.warning(f"删除自定义搜索根失败: {e}")
        return {"ok": False, "error": f"删除失败：{e}"}
    if not removed:
        return {"ok": False, "error": f"「{p}」不在自定义搜索目录里"}
    return {"ok": True, "path": p, "total": len(all_roots()),
            "roots": [r["path"] for r in custom_roots()], "error": None}


def all_roots(include_custom: bool = True) -> List[str]:
    """自定义根 + 默认根（都只保留真实存在的目录）。

    自定义根排在前面：用户亲手加的目录就是他放东西的地方，优先级最高；
    默认根里 OneDrive 这类大目录容易把 6 秒预算吃光，不能让它挡在前面。
    """
    ordered: List[str] = []
    if include_custom:
        ordered.extend(r["path"] for r in custom_roots())
    ordered.extend(default_roots())
    return _dedupe_existing(ordered)


def describe_roots(roots: Optional[List[str]] = None) -> str:
    """把搜索根说成人听得懂的一句话（播报用，最多列 5 个）。"""
    roots = roots if roots is not None else all_roots()
    if not roots:
        return "常用目录"
    names = []
    for p in roots[:5]:
        base = os.path.basename(p.rstrip("\\/")) or p
        names.append(base)
    text = "、".join(names)
    if len(roots) > 5:
        text += f" 等 {len(roots)} 个目录"
    return text
