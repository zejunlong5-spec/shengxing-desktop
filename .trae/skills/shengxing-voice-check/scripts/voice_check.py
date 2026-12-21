#!/usr/bin/env python3
"""声行语音体验体检（只读）"""
import os, sys, sqlite3, json, urllib.request, datetime

DB = os.path.expandvars(r"%APPDATA%\声行\calendar.db")
CRASH = os.path.expandvars(r"%APPDATA%\声行\crash.log")
OUT = os.path.expandvars(r"%APPDATA%\声行\voice_report.md")

def check_routes():
    try:
        with urllib.request.urlopen("http://localhost:8000/openapi.json", timeout=4) as r:
            spec = json.loads(r.read().decode())
        paths = [p for p in spec.get("paths", {}) if "/voice" in p.lower()]
        return paths
    except Exception as e:
        return [f"后端不可用: {e}"]

def check_metrics():
    if not os.path.exists(DB):
        return None
    conn = sqlite3.connect(DB)
    try:
        rows = conn.execute(
            "SELECT kind, COUNT(*), AVG(latency_ms), MAX(latency_ms), "
            "SUM(CASE WHEN success=1 THEN 1 ELSE 0 END) FROM voice_metrics "
            "GROUP BY kind ORDER BY COUNT(*) DESC").fetchall()
        return rows
    except Exception as e:
        print("查询 voice_metrics 失败:", e)
        return []
    finally:
        conn.close()

def check_crash():
    if not os.path.exists(CRASH):
        return []
    with open(CRASH, "r", encoding="utf-8", errors="replace") as f:
        tail = f.readlines()[-300:]
    kws = ["todesk", "virtual audio", "tts timeout", "edge-tts", "audio device", "sinkid"]
    return [l.strip() for l in tail if any(k in l.lower() for k in kws)][-5:]

def main():
    print("=" * 50)
    print("声行语音体验体检")
    print("=" * 50)
    routes = check_routes()
    print(f"\n语音路由: {len(routes)} 个")
    for p in routes:
        print("  ", p)

    rows = check_metrics()
    print("\nvoice_metrics 按 kind 统计:")
    if rows:
        for kind, cnt, avg, mx, ok in rows:
            rate = (ok or 0) / cnt * 100 if cnt else 0
            print(f"  {kind}: {cnt} 条, 成功率 {rate:.0f}%, 平均 {avg or 0:.0f}ms, 最大 {mx or 0:.0f}ms")
    else:
        print("  无数据")

    hits = check_crash()
    print("\ncrash.log 音频异常关键词:", len(hits))
    for h in hits:
        print("  ", h[:120])

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(f"# 语音体检报告 {datetime.datetime.now():%Y-%m-%d %H:%M}\n\n")
        f.write(f"- 语音路由: {len(routes)}\n- 指标分组: {len(rows or [])}\n- 音频异常日志: {len(hits)}\n")
    print(f"\n报告已写入 {OUT}")

if __name__ == "__main__":
    main()
