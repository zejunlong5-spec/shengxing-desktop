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


def main():
    dev_root = _dev_root()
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
