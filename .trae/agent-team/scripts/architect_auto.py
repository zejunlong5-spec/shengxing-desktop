#!/usr/bin/env python3
"""architect 角色自动处理脚本

读 architect.jsonl 收件箱，生成架构规范/写知识库：
  - PowerShell + bash heredoc 坑 → 生成 dev_cookbook.md
  - daemon helper 规范 → 追加到 team_daemon 规范文档

用法: python architect_auto.py --once
"""
import os, sys, json, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
APPDATA = os.path.expandvars(r"%APPDATA%\声行")
INBOX = os.path.join(APPDATA, "role_inbox", "architect.jsonl")
LOG = os.path.join(APPDATA, "architect_auto.log")
TRAE = os.path.dirname(os.path.dirname(HERE))
AGENT = os.path.dirname(HERE)

def log(msg):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg}\n")
    except Exception: pass
    if "--once" in sys.argv:
        try: print(f"[{ts}] {msg}")
        except: pass

def read_inbox():
    if not os.path.exists(INBOX): return []
    try:
        return [json.loads(l) for l in open(INBOX, encoding="utf8").read().strip().splitlines() if l.strip()]
    except: return []

def clear_inbox():
    if os.path.exists(INBOX):
        os.remove(INBOX)
        os.makedirs(os.path.dirname(INBOX), exist_ok=True)

def write_dev_cookbook():
    """bash heredoc + PowerShell 踩坑 → 开发者规范"""
    cookbook = os.path.join(AGENT, "DEV_COOKBOOK.md")
    content = f"""# 声行 AgentTeam 开发者避坑规范
（自动生成 {datetime.datetime.now().strftime('%Y-%m-%d')}）

## 1. Bash heredoc + PowerShell

**问题**: Bash heredoc 会吞反斜杠，PowerShell 看到 `E:weixinWeixin.exe` 而不是 `E:\\weixin\\Weixin.exe`

**正确做法**:
```python
# Node 写 UTF-16LE + BOM 的 .ps1 文件
const buf = Buffer.concat([
  Buffer.from([0xFF, 0xFE]),           # UTF-16 LE BOM
  Buffer.from(psScript, "utf16le")
]);
fs.writeFileSync("C:/Temp/script.ps1", buf);
# 然后: powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:/Temp/script.ps1
```

## 2. PowerShell 变量作用域

| 写法 | 有效范围 | 在回调里能用吗 |
|------|----------|---------------|
| `$script:var = $h` | 脚本作用域 | ❌ 无效（PowerShell 闭包不支持回调里写 script scope）|
| `$global:var = $h` | 全局作用域 | ✅ 能用 |
| 直接用 EnumWindows 返回值 | — | ✅ 最干净 |

**经验**: 托盘态直接 kill 旧进程 + Start-Process 新实例，不用 EnumWindows 找窗口

## 3. daemon 子进程无窗口

```python
# python 子进程
subprocess.run([PYTHONW, script], creationflags=0x08000000, ...)

# node 子进程
subprocess.run([NODE, script], 
               creationflags=0x08000000,
               startupinfo=STARTUPINFO(dwFlags=1, wShowWindow=0),
               windowsHide=True)

# PowerShell / cmd
creationflags=0x08000000  # CREATE_NO_WINDOW
```

## 4. 中文路径处理

- PowerShell 用正斜杠 `E:/weixin/Weixin.exe` 而不是反斜杠
- 写文件永远 `encoding="utf-8"`
- node Buffer 处理中文要先转 UTF-16LE 再 base64
"""
    try:
        with open(cookbook, "w", encoding="utf-8") as f:
            f.write(content)
        log(f"  ✅ DEV_COOKBOOK.md 更新完成 ({len(content)} 字)")
        return True
    except Exception as e:
        log(f"  ❌ 写 DEV_COOKBOOK.md 失败: {e}")
        return False

def write_daemon_naming():
    """daemon helper 命名规范 → 追加规范"""
    spec = os.path.join(AGENT, "DAEMON_SPEC.md")
    header = "# daemon 调度规范\n"
    body = f"""
## 子进程 Helper 规范

| Helper | 用途 | 命令 |
|--------|------|------|
| `run_py(path)` | 跑 Python 脚本 | pythonw.exe + CREATE_NO_WINDOW |
| `run_node(path)` | 跑 Node 脚本 | Trae node.exe + CREATE_NO_WINDOW + windowsHide |
| `_find_node()` | 定位 node.exe | 硬编码 `C:\\Users\\Loen\\.trae-cn\\binaries\\node\\versions\\*\\node.exe` |

## 调度时机

| 轮次 | 角色 | 说明 |
|------|------|------|
| 每 1 轮 | 后端健康 + 声行状态 | 基础巡检 |
| 每 5 轮 | 巡警 + 弹窗盯哨 | 深度巡检 |
| 每 15 轮 | 角色守护 | 知识库 + 快照 |
| 每 30 轮 | 前端探测 + QA 回归 + 功能验证 + frontend_auto + architect_auto + func_check_auto | **自动处理派单** |
| 每 60 轮 | 各专项角色全量体检 | DEEP_ROLES |
| 每 360 轮 | GitHub 侦察 | 版本守护 |
| 每 720 轮 | LLM E2E（火车/机票/记忆） | 端到端回归 |

## emoji print 保护

daemon 代码里 log() 的 print 必须只在 python.exe 下执行：
```python
if PY.endswith("python.exe") or "--once" in sys.argv:
    try: print(line)
    except: pass
```
"""
    try:
        existing = ""
        if os.path.exists(spec):
            existing = open(spec, encoding="utf8").read()
        if not existing:
            existing = header
        with open(spec, "w", encoding="utf-8") as f:
            f.write(existing.rstrip() + body)
        log(f"  ✅ DAEMON_SPEC.md 已追加规范")
        return True
    except Exception as e:
        log(f"  ❌ 写 DAEMON_SPEC.md 失败: {e}")
        return False

def run():
    items = read_inbox()
    if not items:
        log("architect 收件箱空，跳过")
        return 0
    log(f"architect 收件箱 {len(items)} 条，开始处理")

    ok_count = 0
    for r in items:
        msg = r.get("msg", "")
        log(f"  [{r.get('severity','?')}] {msg[:80]}")
        if "heredoc" in msg or "PowerShell" in msg or "规范" in msg:
            write_dev_cookbook()
            ok_count += 1
        if "daemon" in msg.lower() or "helper" in msg or "creationflags" in msg:
            write_daemon_naming()
            ok_count += 1
        if ok_count == 0:
            # 默认：两个都写（派单少时全生成）
            write_dev_cookbook()
            write_daemon_naming()
            ok_count = 2

    clear_inbox()
    log(f"处理完成，收件箱已清")
    return 0

if __name__ == "__main__":
    sys.exit(run())
