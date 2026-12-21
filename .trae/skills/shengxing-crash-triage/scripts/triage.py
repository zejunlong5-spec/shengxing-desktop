#!/usr/bin/env python3
"""
声行 crash.log 自动诊断
- 解析 UTC 时间转北京时间
- 匹配已知崩溃类型
- 给出修复建议

用法: python3 triage.py [log_path]
默认: %%APPDATA%%\\声行\\crash.log
"""
import os, re, sys, datetime

DEFAULT_LOG = os.path.expandvars(r"%APPDATA%\声行\crash.log")

# 崩溃类型 → (关键词列表, 崩溃类型名, 修复建议)
# 关键词要足够"崩溃态"，避免匹配到正常运行日志
CRASH_PATTERNS = [
    (["SingletonLock", "single instance", "requestSingleInstanceLock"],
     "单实例锁冲突",
     "清锁 + 杀旧进程 → 重启。执行 Skill: shengxing-rebuild-smoke-test Step 1-2"),

    (["Unhandled Exception", "TypeError", "ReferenceError", "SyntaxError", "FATAL ERROR"],
     "JS 未捕获异常",
     "看完整 stack trace，通常是打包后逻辑错。执行 Skill: shengxing-runtime-check 确认同步状态"),

    (["Renderer crashed", "renderer process", "webContents crashed"],
     "渲染进程崩溃",
     "前端页面 crash，查 Console 看具体错误。可能是 vite terser 干掉了 log，用 console.error 排查"),

    (["backend not responding", "not responding after", "Python crashed", "Python exited"],
     "Python 后端无响应",
     "Python 崩了。taskkill //F //IM python.exe → 重启声行"),

    (["port 8000 already in use", "address already in use", "EADDRINUSE"],
     "端口冲突",
     "旧 Python 没退干净。netstat -ano | findstr 8000 → taskkill /F /PID"),

    (["ImportError", "ModuleNotFoundError", "cannot import", "No module named"],
     "Python 模块缺失",
     "生产目录 Python 没同步或缺依赖。执行 Skill: shengxing-python-sync 同步"),

    (["database is locked", "SQLITE_BUSY", "sqlite3.OperationalError"],
     "SQLite DB 锁",
     "两个 Python 实例同时写 DB。杀所有 python.exe → 清 cache → 重启"),

    (["选中.*ToDesk", "选中.*Virtual Audio", "没有.*Senary.*Audio", "audio.*not found"],
     "音频设备被劫持",
     "默认设备被切到 ToDesk 虚拟声卡。Windows 声音设置 → 通信设备 → 切回 Senary Audio"),

    (["edge-tts.*timeout", "edge-tts.*fail", "tts.*timeout", "tts.*error", "TTS server down"],
     "TTS 问题",
     "edge-tts 服务超时。检查网络，重启后端，可尝试浏览器 SpeechSynthesis 作为 fallback"),

    (["watchdog.*parentAlive=false", "watchdog.*restart", "watchdog restarted backend"],
     "watchdog 重启了后端",
     "Python 崩了后 watchdog 自动拉起。但如果频繁 restart，根因在 Python 崩，看更早的错误日志"),

    (["ksnapsho.*fail", "kraken.*load.*fail", "native module load failed", "dll.*not found"],
     "Native 模块加载失败",
     "koffi.node 等 native 模块可能被杀毒软件拦截。检查 ShengXing/resources/koffi/ 是否完整"),
]

def utc_to_beijing(ts_str):
    """把 '2026-12-20T16:52:44.872Z' 转北京时间 '2026-12-21 00:52:44'"""
    try:
        dt = datetime.datetime.strptime(ts_str[:19], "%Y-%m-%dT%H:%M:%S")
        bj = dt + datetime.timedelta(hours=8)
        return bj.strftime("%Y-%m-%d %H:%M:%S")
    except:
        return ts_str

def parse_log(path, max_lines=200):
    if not os.path.exists(path):
        print(f"❌ crash.log 不存在: {path}")
        return None

    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    lines = lines[-max_lines:]  # 只看最新
    return lines

def triage(lines):
    if not lines:
        return

    # 1. 时间范围
    time_re = re.compile(r"\[(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})")
    timestamps = [time_re.search(l) for l in lines]
    timestamps = [m.group(1) for m in timestamps if m]

    print("═" * 50)
    print("声行 crash.log 自动诊断")
    print("═" * 50)

    if timestamps:
        start = utc_to_beijing(timestamps[0])
        end = utc_to_beijing(timestamps[-1])
        print(f"时间范围: {start} → {end}")
        print(f"UTC 原始: {timestamps[0]}Z → {timestamps[-1]}Z")
    print(f"日志行数: {len(lines)} (最新)")
    print()

    # 2. 匹配崩溃类型
    found_types = []
    for keywords, label, advice in CRASH_PATTERNS:
        hits = []
        for line in lines:
            line_lower = line.lower()
            for kw in keywords:
                kw_lower = kw.lower()
                # 带通配符的关键词用 regex 匹配
                if ".*" in kw_lower or "(" in kw_lower:
                    if re.search(kw_lower, line_lower):
                        hits.append(line.strip()); break
                else:
                    if kw_lower in line_lower:
                        hits.append(line.strip()); break
        if hits:
            found_types.append((label, hits, advice))

    if not found_types:
        # 看有没有心跳
        heartbeats = [l for l in lines if "watchdog" in l and "心跳" in l]
        if heartbeats:
            print("✅ 日志只有 watchdog 心跳，应用正常运行")
            last_hb = heartbeats[-1]
            m = time_re.search(last_hb)
            if m:
                print(f"   最后心跳: {utc_to_beijing(m.group(1))}")
            print(f"   watchdog 连续 {len(heartbeats)} 次心跳 parentAlive=true → 没崩")
        else:
            print("⚠️ 没匹配到已知崩溃模式")
            print("   可能是首次启动 / 正常关闭 / 日志还没写")
        return

    # 3. 打印诊断
    print(f"⚠️ 发现 {len(found_types)} 个问题类型:")
    for label, hits, advice in found_types:
        print(f"\n  【{label}】")
        # 最多显示 5 条相关日志
        for h in hits[:5]:
            # 截取日志正文（去掉时间戳前缀）
            clean = re.sub(r"^\[\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z\]\s*", "", h)
            print(f"    {clean[:100]}")
        if len(hits) > 5:
            print(f"    ... 还有 {len(hits)-5} 条")
        print(f"  👉 修复: {advice}")

    print("\n" + "═" * 50)
    print("📋 推荐 Skill 组合:")
    print("   runtime-check → 体检")
    print("   python-sync → 同步代码（如需要）")
    print("   rebuild-smoke-test → 全量重启+冒烟")
    print("═" * 50)

def main():
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_LOG
    lines = parse_log(path)
    if lines is not None:
        triage(lines)

if __name__ == "__main__":
    main()
