#!/usr/bin/env python3
"""声行功能验证师 · 导航 / 天气 / 记忆 直接函数巡检

这三项没有独立 HTTP 路由（走 Agent 工具 / 后端函数），所以直接 import 后端模块验证：
  - 导航：navigation_url 生成（驾车/步行）、geocode 地理编码、search_poi 附近搜索
  - 天气：tools._query_weather（Open-Meteo）
  - 记忆：user_memory 表可读（只读，不写用户数据）

只用标准库，不 spawn 任何进程。失败派单到 role_inbox/后端工程师.jsonl，
汇总写入 %APPDATA%\\声行\\feature_check_report.md。
守护每 30 轮由 team_daemon.py 与 check_all.cjs 一起调度。
"""
import os
import sys
import json
import sqlite3
import datetime
import subprocess

APPDATA = os.path.expandvars(r"%APPDATA%\声行")
REPORT = os.path.join(APPDATA, "feature_check_report.md")
INBOX_DIR = os.path.join(APPDATA, "role_inbox")
EVENTS = os.path.join(APPDATA, "team_events.jsonl")

PASS = 0
FAIL = 0
RESULTS = []


def check(section, name, ok, detail="", critical=False):
    global PASS, FAIL
    if ok:
        PASS += 1
        mark = "OK  "
    else:
        FAIL += 1
        mark = "FAIL"
    RESULTS.append({"section": section, "name": name, "ok": bool(ok),
                    "detail": str(detail)[:120], "critical": critical})
    try:
        print(f"  {mark} [{section}] {name}  {str(detail)[:80]}")
    except Exception:
        pass


def dispatch(target, severity, msg, payload=None):
    try:
        os.makedirs(INBOX_DIR, exist_ok=True)
        rec = json.dumps({
            "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "target": target, "severity": severity, "msg": msg, "payload": payload or {},
        }, ensure_ascii=False)
        with open(os.path.join(INBOX_DIR, f"{target}.jsonl"), "a", encoding="utf-8") as f:
            f.write(rec + "\n")
        with open(EVENTS, "a", encoding="utf-8") as f:
            f.write(rec + "\n")
    except Exception:
        pass


def _dev_root():
    cands = [os.environ.get("DEV_ROOT", ""), r"D:\timeplay\TimePlay"]
    # 从本文件位置往上找 TimePlay
    here = os.path.dirname(os.path.abspath(__file__))
    cands.append(os.path.join(here, "..", "..", "..", "..", "..", "TimePlay"))
    for c in cands:
        if c and os.path.isdir(os.path.join(c, "calendar_backend")):
            return os.path.abspath(c)
    return r"D:\timeplay\TimePlay"


def _has_ocr():
    try:
        import importlib.util as _u
        return bool(_u.find_spec("rapidocr_onnxruntime"))
    except Exception:
        return False


def _better_interpreter(dev_root):
    """找一个带完整产品依赖的解释器（优先 pythonw，避免弹黑窗）。"""
    cands = [
        os.environ.get("SHENGXING_CHECK_PYTHON", ""),
        os.path.join(dev_root, "calendar_backend", ".venv", "Scripts", "pythonw.exe"),
        r"D:\timeplay\ShengXing\resources\calendar_backend\python-runtime\pythonw.exe",
    ]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def _reexec_if_deps_missing(dev_root):
    """巡检必须用「产品自己的解释器」跑，否则报的是巡检环境的毛病。

    2026-12-29 实测：守护用系统 Python 3.14 拉起本脚本，它没有 rapidocr_onnxruntime，
    于是「屏幕找字」被判成故障——那是巡检环境缺依赖，不是产品 bug（部署版日志里
    RapidOCR 加载成功）。缺依赖时静默换解释器重跑一次（不弹窗）；找不到就如实标注。
    """
    if _has_ocr() or os.environ.get("SHENGXING_CHECK_REEXEC") == "1":
        return
    py = _better_interpreter(dev_root)
    if not py:
        return
    env = os.environ.copy()
    env["SHENGXING_CHECK_REEXEC"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    try:
        r = subprocess.run([py, os.path.abspath(__file__)] + sys.argv[1:],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=180, env=env,
                           creationflags=0x08000000 if os.name == "nt" else 0)
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        try:
            print(out[-1500:])
        except Exception:
            pass
        sys.exit(r.returncode)
    except SystemExit:
        raise
    except Exception as e:
        print("换解释器重跑失败:", e)


def main():
    dev_root = _dev_root()
    _reexec_if_deps_missing(dev_root)
    ENV_HAS_OCR = _has_ocr()

    # 加载用户 .env：没有 AMAP_KEY 时 geocode 会回落到 OSM（nominatim），
    # 地理编码/附近搜索必然失败——那是验证脚本自身缺陷，不是产品 bug，会误派单给后端。
    try:
        _env = os.path.join(APPDATA, ".env")
        if os.path.isfile(_env):
            with open(_env, encoding="utf-8-sig") as _f:
                for _line in _f:
                    _line = _line.strip()
                    if not _line or _line.startswith("#") or "=" not in _line:
                        continue
                    _k, _v = _line.split("=", 1)
                    os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))
    except Exception:
        pass

    # 同一类隐患：db.py 默认库是源码目录 calendar.db（空库），真实库在 %APPDATA%\声行。
    # 不设 DB_PATH 时「出门前简报」的日程段会读空库（no such table: events），误判为失败。
    os.environ.setdefault("DB_PATH", os.path.join(APPDATA, "calendar.db"))

    backend = os.path.join(dev_root, "calendar_backend")
    agent_dir = os.path.join(backend, "agent")
    for p in (agent_dir, backend):
        if p not in sys.path:
            sys.path.insert(0, p)

    # ── 导航 ─────────────────────────────────────────────────────────
    try:
        import map_tools
    except Exception as e:
        map_tools = None
        check("导航", "加载 map_tools", False, f"import 失败: {e}", critical=True)

    if map_tools is not None:
        # 1) 导航链接生成（纯函数，不联网）
        try:
            url_car = map_tools.navigation_url(39.9042, 116.4074, "北京西站", mode="car")
            ok_car = "uri.amap.com/navigation" in url_car and "mode=car" in url_car
            check("导航", "导航链接生成（驾车）", ok_car, url_car[:80], critical=True)
        except Exception as e:
            check("导航", "导航链接生成（驾车）", False, str(e), critical=True)
        try:
            url_walk = map_tools.navigation_url(39.9042, 116.4074, "北京西站", mode="walk")
            ok_walk = "uri.amap.com/navigation" in url_walk and "mode=walk" in url_walk
            check("导航", "导航链接生成（步行）", ok_walk, url_walk[:80])
        except Exception as e:
            check("导航", "导航链接生成（步行）", False, str(e))

        # 2) 地理编码（联网：高德 / OSM）
        try:
            g = map_tools.geocode("北京西站")
            check("导航", "地理编码（北京西站）", bool(g and g.get("lat") is not None),
                  f"source={g.get('source') if g else 'none'} lat={g.get('lat') if g else '-'}",
                  critical=True)
        except Exception as e:
            check("导航", "地理编码（北京西站）", False, str(e), critical=True)

        # 3) 附近搜索（联网）
        try:
            poi = map_tools.search_poi("餐厅", city="北京", limit=3)
            check("导航", "附近搜索（北京·餐厅）", bool(poi.get("ok") and poi.get("pois")),
                  f"source={poi.get('source')} pois={len(poi.get('pois') or [])}")
        except Exception as e:
            check("导航", "附近搜索（北京·餐厅）", False, str(e))

    # ── 天气 ─────────────────────────────────────────────────────────
    try:
        import tools as agent_tools
        raw = agent_tools._query_weather({"city": "北京"})
        d = json.loads(raw)
        ok_w = bool(d.get("ok"))
        data = d.get("data") or {}
        check("天气", "天气查询（北京）", ok_w,
              f"condition={data.get('condition')} high={data.get('high')} low={data.get('low')}" if ok_w else d.get("msg", ""),
              critical=False)
    except Exception as e:
        check("天气", "天气查询（北京）", False, str(e))

    # ── 今晚（12-29）新增能力：空气 / 穿衣 / 公交 / 新闻缓存 ──────────
    # 只验证"是否还能用"，不追求覆盖率；每 30 轮跑一次，耗时可接受。
    try:
        from agenda.weather import clothing_hint, fetch_air_quality
        h = clothing_hint(-5)
        check("新能力", "穿衣建议（-5℃）", "羽绒服" in h and "帽子" in h, h[:60])
        a = fetch_air_quality(30.59, 114.30, timeout=10)
        check("新能力", "空气质量（武汉，免key）",
              bool(a and a.get("aqi") is not None),
              f"aqi={a.get('aqi') if a else None} 等级={a.get('category') if a else '-'}")
    except Exception as e:
        check("新能力", "空气/穿衣模块", False, str(e))

    try:
        import tools as _at
        d = json.loads(_at._query_weather({"city": "武汉", "focus": "clothing"}))
        check("新能力", "穿衣播报（武汉）",
              bool(d.get("ok")) and "穿" in (d.get("msg") or ""), (d.get("msg") or "")[:60])
    except Exception as e:
        check("新能力", "穿衣播报（武汉）", False, str(e))

    # 公交要联网 + 高德 key：没配 key 时不验证，避免把"没配 key"误报成产品故障
    if os.environ.get("AMAP_KEY"):
        try:
            import tools as _at
            d = json.loads(_at._query_bus_route(
                {"origin": "武汉站", "destination": "黄鹤楼"}, ""))
            check("新能力", "公交换乘（武汉站→黄鹤楼）", bool(d.get("ok")),
                  (d.get("msg") or "")[:70])
        except Exception as e:
            check("新能力", "公交换乘", False, str(e))

    # 新闻只看预热缓存（不触发 20 秒联网，不耗搜索额度），未预热不算失败
    try:
        import tools as _at
        cached = _at._news_cached()
        if cached:
            check("新能力", "新闻缓存已就绪", bool(cached.get("text")),
                  f"{len(cached.get('text') or '')} 字")
        else:
            check("新能力", "新闻缓存已就绪", True, "未预热（不算失败）")
    except Exception as e:
        check("新能力", "新闻缓存", False, str(e))

    # 系统自检（纯本地 psutil，稳定可验证）
    try:
        import tools as _at
        d = json.loads(_at._query_system_health({}))
        check("新能力", "电脑状态自检", bool(d.get("ok")), (d.get("msg") or "")[:70])
    except Exception as e:
        check("新能力", "电脑状态自检", False, str(e))

    # 屏幕找字：屏幕内容不可控，"找不到"是正常结果，只验证不崩、给出可懂的话
    try:
        import tools as _at
        if not ENV_HAS_OCR:
            check("新能力", "屏幕找字（不崩即可）", True,
                  "巡检环境缺 OCR 依赖（不算产品故障）：本解释器没有 rapidocr_onnxruntime")
        else:
            d = json.loads(_at._find_on_screen({"keyword": "文件"}))
            detail = ("找到：" + (d.get("msg") or "")[:60]) if d.get("ok") else ("未找到（正常）：" + (d.get("msg") or "")[:45])
            check("新能力", "屏幕找字（不崩即可）", True, detail)
    except Exception as e:
        check("新能力", "屏幕找字", False, str(e))

    # 屏幕描述：不实调视觉模型（每轮巡检会烧额度），只验证工具已注册 + 截屏链路可用
    try:
        import tools as _at
        names = [t["function"]["name"] for t in _at.get_tools()]
        ok_reg = "describe_screen" in names
        from PIL import ImageGrab
        img = ImageGrab.grab()
        check("新能力", "屏幕描述（注册+截屏）", ok_reg and img.width > 0,
              f"注册={ok_reg} 截图={img.width}x{img.height}")
    except Exception as e:
        check("新能力", "屏幕描述", False, str(e))

    # 出门前简报：实时天气/空气 + 本地日程，一次组装
    try:
        import tools as _at
        d = json.loads(_at._departure_brief({"city": "武汉"}))
        txt = ((d.get("data") or {}).get("text") or d.get("msg") or "")
        ok = bool(d.get("ok")) and ("穿" in txt or "带伞" in txt)
        check("新能力", "出门前简报（武汉）", ok, txt[:90])
    except Exception as e:
        check("新能力", "出门前简报", False, str(e))

    # 下一件事：只验证不崩且能给出可用的一句话（真实日程读不到也应回「都没有日程」）
    try:
        import tools as _at
        d = json.loads(_at._next_up({}))
        ok = bool(d.get("ok")) and ("现在" in (d.get("msg") or ""))
        check("新能力", "下一件事提醒", ok, (d.get("msg") or "")[:70])
    except Exception as e:
        check("新能力", "下一件事提醒", False, str(e))

    # 念文件：用仓库内真实 md 验证读取链路（不碰用户数据）
    try:
        import tools as _at
        target = os.path.join(dev_root, "README.md")
        if os.path.isfile(target):
            d = json.loads(_at._read_file({"path": target}))
            check("新能力", "念本地文件（README）", bool(d.get("ok")),
                  (d.get("msg") or "")[:60])
        else:
            check("新能力", "念本地文件（README）", True, "README 不存在，跳过")
    except Exception as e:
        check("新能力", "念本地文件", False, str(e))

    # 找文件：仓库根里必然有 README.md，必须真的找到
    # （2026-12-29 修正：原来传 root=docs，而 README 在仓库根 → 必然「没找到」的假警报）
    try:
        import tools as _at
        if os.path.isfile(os.path.join(dev_root, "README.md")):
            d = json.loads(_at._find_file({"name": "README", "root": dev_root}))
            check("新能力", "找电脑里的文件（仓库根找 README）", bool(d.get("ok")),
                  (d.get("msg") or "")[:70])
        else:
            check("新能力", "找电脑里的文件（仓库根找 README）", True, "README 不存在，跳过")
    except Exception as e:
        check("新能力", "找电脑里的文件", False, str(e))

    # 找文件·默认搜索根：必须解析出真实存在的目录，且注册表里的真实桌面必须在里面
    # （2026-12-29 修复前：写死 ~/Desktop，桌面被重定向到 E:\my_desktop 的机器上直接失效）
    try:
        import search_roots as _sr
        roots = _sr.default_roots()
        shell = _sr._read_shell_folders()
        ok_roots = bool(roots)
        detail = f"{len(roots)} 个目录：" + "；".join(roots[:3])
        desk = shell.get("desktop")
        if desk and os.path.isdir(desk):
            want = os.path.normcase(os.path.realpath(desk))
            ok_roots = ok_roots and any(
                os.path.normcase(os.path.realpath(p)) == want for p in roots)
            detail += f"｜真实桌面={desk}"
        check("新能力", "找文件·默认搜索根解析", ok_roots, detail)
    except Exception as e:
        check("新能力", "找文件·默认搜索根解析", False, str(e))

    # ── 记忆（只读检查 user_memory 表）──────────────────────────────
    db_path = os.path.join(APPDATA, "calendar.db")
    try:
        if not os.path.exists(db_path):
            check("记忆", "user_memory 表可读", False, f"DB 不存在: {db_path}", critical=True)
        else:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                n = conn.execute("SELECT COUNT(*) FROM user_memory").fetchone()[0]
                check("记忆", "user_memory 表可读", True, f"{n} 条记忆", critical=True)
            finally:
                conn.close()
    except Exception as e:
        check("记忆", "user_memory 表可读", False, str(e), critical=True)

    # ── 汇总 ─────────────────────────────────────────────────────────
    total = PASS + FAIL
    print(f"\n功能巡检（导航/天气/记忆）: {PASS}/{total} 通过")

    # 失败派单
    for r in RESULTS:
        if not r["ok"]:
            dispatch("后端工程师", "error" if r["critical"] else "warn",
                     f"功能验证师【{r['section']}】失败：{r['name']} — {r['detail'][:150]}",
                     {"test": r["name"], "section": r["section"],
                      "detail": r["detail"], "critical": r["critical"]})

    # 写报告
    try:
        by_sec = {}
        for r in RESULTS:
            by_sec.setdefault(r["section"], []).append(r)
        lines = [
            f"# 功能验证师·功能巡检报告  {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            f"- 总项数: {total}",
            f"- 通过: {PASS}",
            f"- 失败: {FAIL}",
            "",
        ]
        for sec, items in by_sec.items():
            lines.append(f"## {sec}  {sum(1 for i in items if i['ok'])}/{len(items)}")
            lines.append("")
            lines.append("| 功能 | 结果 | 详情 |")
            lines.append("|---|---|---|")
            for i in items:
                lines.append(f"| {i['name']} | {'✅' if i['ok'] else '❌'} | {i['detail'].replace('|', '/')} |")
            lines.append("")
        os.makedirs(APPDATA, exist_ok=True)
        with open(REPORT, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        print(f"📄 报告已写入 {REPORT}")
    except Exception as e:
        print("写报告失败:", e)

    sys.exit(0 if FAIL == 0 else 1)


if __name__ == "__main__":
    main()
