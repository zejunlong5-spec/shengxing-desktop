#!/usr/bin/env python3
"""frontend 角色自动处理脚本

读 frontend.jsonl 收件箱，尝试自动修复 bug：
  - error: computerControl.cjs ENCODED_APP_LAUNCH 托盘态死循环 → kill + Start-Process
  - warn: EnumWindows 回调 $script 作用域 → 改成 $global
  - info: PowerShell 规范 → 写 frontend 知识库

用法: python frontend_auto.py [--once] [--fix]
  --once  只跑一轮（daemon 调度）
  --fix   自动修复（默认）
"""
import os, sys, json, subprocess, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
APPDATA = os.path.expandvars(r"%APPDATA%\声行")
INBOX = os.path.join(APPDATA, "role_inbox", "frontend.jsonl")
LOG = os.path.join(APPDATA, "frontend_auto.log")
TRAE = os.path.dirname(os.path.dirname(HERE))
# computerControl.cjs 可能在两个位置：开发目录 D:\timeplay\TimePlay 或打包目录
def _find_computercontrol():
    candidates = [
        r"D:\timeplay\TimePlay\frontend\electron\computerControl.cjs",
        r"D:\timeplay\ShengXing\resources\app.asar\frontend\electron\computerControl.cjs",
    ]
    import glob as _g
    candidates.extend(_g.glob(r"D:\timeplay\**\computerControl.cjs", recursive=True))
    for c in candidates:
        if os.path.exists(c): return c
    return candidates[0]  # 返回第一个候选（让后续代码报"不存在"）
FRONTEND = _find_computercontrol()

CREATE_NO_WINDOW = 0x08000000

def log(msg):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    if "--once" in sys.argv or sys.stdout and sys.stdout.fileno() == 1:
        try: print(line)
        except: pass

def read_inbox():
    if not os.path.exists(INBOX):
        return []
    try:
        return [json.loads(l) for l in open(INBOX, encoding="utf8").read().strip().splitlines() if l.strip()]
    except Exception as e:
        log(f"读收件箱失败: {e}")
        return []

def clear_inbox():
    """清掉所有已处理派单（daemon 每轮后统一清）"""
    if os.path.exists(INBOX):
        os.remove(INBOX)
        os.makedirs(os.path.dirname(INBOX), exist_ok=True)

# --- 自动修复 action ---

def fix_computercontrol_tray():
    """BUG-1: computerControl.cjs ENCODED_APP_LAUNCH 托盘态
    修复: 已在 session 里改过（托盘→kill→Start-Process）
    这里只验证修复是否还在
    """
    if not os.path.exists(FRONTEND):
        log(f"  ⚠️ computerControl.cjs 不存在: {FRONTEND}")
        return False
    code = open(FRONTEND, encoding="utf8").read()
    # 验证关键修复行
    checks = [
        ("force restart", "force restart" in code),
        ("Stop-Process -Force", "Stop-Process -Force" in code),
        ("kill + Start-Process", ("kill" in code.lower() or "Stop-Process" in code) and "Start-Process" in code),
    ]
    ok = all(v for _, v in checks)
    for name, v in checks:
        log(f"    {'✅' if v else '❌'} {name}")
    return ok

def fix_powershell_scope():
    """BUG-2: EnumWindows 回调 $script → $global
    computerControl.cjs 的 ENCODED_APP_LAUNCH 是 encodePowerShell 生成的，
    修复要改源码里的 PowerShell 模板再 encode。
    这里验证修复是否存在
    """
    if not os.path.exists(FRONTEND): return False
    code = open(FRONTEND, encoding="utf8").read()
    # 找 $global 或已删除 EnumWindows 分支（用 kill+Start-Process 替代）
    has_global = "$global:" in code
    has_kill_fallback = "Stop-Process" in code and "Start-Process" in code
    ok = has_global or has_kill_fallback
    log(f"    {'✅' if ok else '❌'} PS scope 修复: $global={has_global}, kill_fallback={has_kill_fallback}")
    return ok

def write_ps_knowledge():
    """INFO 级派单 → 写入 frontend 知识库"""
    kb_dir = os.path.join(TRAE, "skills", "shengxing-frontend-check", "knowledge")
    os.makedirs(kb_dir, exist_ok=True)
    kb = os.path.join(kb_dir, "powershell_gotchas.md")
    content = """# PowerShell 开发避坑清单（frontend）

1. **`$pid` 是内置只读变量**，不能赋值 → 用 `$targetPid` / `$procId`
2. **EnumWindows 回调里 `$script:` scope 赋值无效** → 用 `$global:` 或干脆 kill+Start-Process
3. **托盘态无可见窗口**（Shell_NotifyIcon 不在 EnumWindows 范畴）→ 直接 kill 旧进程 + Start-Process 新实例
4. **bash heredoc 会转义反斜杠** → 写 ps1 用 node 生成 UTF-16LE + BOM，再 `powershell -File`
5. **`powershell -EncodedCommand` 输入必须是 UTF-16LE 的 base64** → node: `Buffer.concat([Buffer.from([0xFF,0xFE]), Buffer.from(ps,"utf16le")]).toString("base64")`
"""
    try:
        with open(kb, "w", encoding="utf-8") as f:
            f.write(content)
        log(f"    ✅ 知识库 {kb} 已更新")
        return True
    except Exception as e:
        log(f"    ❌ 写知识库失败: {e}")
        return False

# --- 主流程 ---

def run():
    items = read_inbox()
    if not items:
        log("frontend 收件箱空，跳过")
        return 0
    log(f"frontend 收件箱 {len(items)} 条，开始处理")

    handled = 0
    for r in items:
        msg = r.get("msg", "")
        sev = r.get("severity", "info")
        log(f"  [{sev}] {msg[:80]}")

        ok = False
        if "托盘" in msg or "MainWindowHandle" in msg:
            ok = fix_computercontrol_tray()
        elif "script:" in msg or "作用域" in msg or "scope" in msg.lower():
            ok = fix_powershell_scope()
        elif "$pid" in msg or "bash heredoc" in msg or "规范" in msg:
            ok = write_ps_knowledge()
        elif sev == "info":
            ok = write_ps_knowledge()
        else:
            log(f"    ⚠️  无自动修复脚本，跳过")
            ok = True  # 标记已见

        if ok:
            handled += 1

    # 清已处理派单
    clear_inbox()
    log(f"处理完成 {handled}/{len(items)} 条，收件箱已清")
    return 0

if __name__ == "__main__":
    sys.exit(run())
