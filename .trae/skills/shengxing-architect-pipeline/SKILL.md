---
name: shengxing-architect-pipeline
description: 设计和维护 AgentTeam 的 daemon 自动调度闭环机制。核心是三个"手动派单→auto脚本自动处理"的角色：frontend_auto、architect_auto、func_check_auto，每 30 轮由 daemon 自动触发读 .jsonl 收件箱→执行修复→写知识库→清派单。同时覆盖 daemon 子进程无窗口（CREATE_NO_WINDOW + pythonw.exe）、Trae node.exe 硬编码、HKCU Run 开机自启、dry-run 模式避免弹窗等踩坑规范。
trigger:
  - daemon 调度
  - 自动派单
  - role_inbox
  - .jsonl 收件箱
  - frontend_auto
  - architect_auto
  - func_check_auto
  - pythonw.exe 无窗口
  - HKCU Run 开机自启
  - dry-run 模式
  - CREATE_NO_WINDOW
  - windowsHide
scripts:
  - path: E:\OneDrive\文档\Trae-CN\default\.trae\agent-team\scripts\team_daemon.py
    desc: 主 daemon 循环，每 60s 一轮，每 30 轮触发三个 auto 脚本
    run: pythonw team_daemon.py --daemon
  - path: E:\OneDrive\文档\Trae-CN\default\.trae\agent-team\scripts\architect_auto.py
    desc: 读 role_inbox/architect.jsonl → 生成 DEV_COOKBOOK.md + DAEMON_SPEC.md → 清派单
    run: python architect_auto.py --once
  - path: E:\OneDrive\文档\Trae-CN\default\.trae\agent-team\scripts\role_bus.py
    desc: 公共派单总线，负责 .jsonl 收件箱追加、文件锁（Windows 多进程安全）
    run: python role_bus.py dispatch --target frontend --severity warn --msg "..."
  - path: E:\OneDrive\文档\Trae-CN\default\.trae\agent-team\scripts\install_team_autostart.py
    desc: AgentTeam 开机自启安装/卸载/状态查询，写 HKCU Run registry key
    run: python install_team_autostart.py --install
  - path: E:\OneDrive\文档\Trae-CN\default\.trae\agent-team\scripts\github_scout.py
    desc: GitHub 项目侦察，每 360 轮由 daemon 触发，扫描 upstream 活跃度和可复用开源
    run: python github_scout.py --scout
  - path: E:\OneDrive\文档\Trae-CN\default\.trae\agent-team\scripts\optimizer_probe.py
    desc: 优化师巡检，每 60 轮跑 patch_queue / Git remote / 训练资产；--scout 额外跑 GitHub
    run: python optimizer_probe.py --scout
  - path: E:\OneDrive\文档\Trae-CN\default\.trae\agent-team\scripts\daemon_guard.py
    desc: daemon 守护自愈，每 5 分钟检查 pid+进程存活，死了自动拉起
    run: pythonw daemon_guard.py
configs:
  - path: HKCU\Software\Microsoft\Windows\CurrentVersion\Run
    key: ShengXingTeamDaemon
    value: "pythonw.exe E:\\OneDrive\\文档\\Trae-CN\\default\\.trae\\agent-team\\scripts\\team_daemon.py --daemon"
docs:
  - path: E:\OneDrive\文档\Trae-CN\default\.trae\agent-team\DEV_COOKBOOK.md
    desc: bash heredoc + PowerShell + daemon helper + 中文路径 避坑规范（每 30 轮自动生成）
  - path: E:\OneDrive\文档\Trae-CN\default\.trae\agent-team\DAEMON_SPEC.md
    desc: daemon 调度时机表 + 子进程 helper 规范（每 30 轮自动生成）
踩坑记录:
  - pitfall: pythonw.exe 下 print emoji 会 'gbk' codec error
    fix: log() 只在 python.exe 或 --once 模式下 print；daemon 用 pythonw.exe 启动
  - pitfall: run_node 找不到 node.exe (PATH 没它)
    fix: _find_node() 硬编码 C:\Users\Loen\.trae-cn\binaries\node\versions\*\node.exe
  - pitfall: run_node windowsHide 参数错误 (subprocess.run 不支持)
    fix: 用 creationflags=CREATE_NO_WINDOW (0x08000000) + startupinfo=STARTUPINFO(dwFlags=1, wShowWindow=0)
  - pitfall: Startup 目录 Permission denied 不让写自启
    fix: 换 HKCU\...\Run registry key（用户级，不需要管理员权限）
  - pitfall: 功能验证师自动触发弹一堆窗口
    fix: check_all.cjs 加 --dry-run 模式跳过 open_app；daemon 默认 --dry-run，手动 --force 才真开应用
  - pitfall: daemon 每 5 轮就 crash 一次
    fix: daemon_guard.py 每 5 分钟检查 pid + 进程存活，死了自动拉起
---

# architect 架构师 Skill

## 触发词
- `daemon 调度` / `自动派单` / `role_inbox`
- `pythonw.exe 无窗口` / `CREATE_NO_WINDOW`
- `开机自启` / `HKCU Run`
- `dry-run 模式` / `不弹窗`

## 闭环设计

```
daemon 每 N 轮巡检
  ↓
发现问题 → dispatch() 写 role_inbox/<角色>.jsonl
  ↓
每 30 轮调度块
  ↓
frontend_auto.py    ← 读收件箱 → 验证修复 → 写知识库 → 清派单
architect_auto.py   ← 读收件箱 → 写规范文档 → 清派单
func_check_auto.py  ← 读收件箱 → 跑 check_all.cjs --dry-run → 清派单
  ↓
清理师 --doc-sync  ← 更新 README.md + ProjectIntro.vue
清理师 --push      ← 双端 git commit + push
```

## daemon 子进程无窗口三保险

```python
CREATE_NO_WINDOW = 0x08000000  # 或 subprocess.CREATE_NO_WINDOW
startupinfo = subprocess.STARTUPINFO(dwFlags=0x00000001, wShowWindow=0)
# ⚠️ windowsHide 是 Popen 参数，subprocess.run 不支持！
subprocess.run([...], creationflags=CREATE_NO_WINDOW, startupinfo=startupinfo)
```

## pythonw.exe 保护

- daemon 用 pythonw.exe 启动（PE=WINDOWS 子系统，零 conhost）
- log() 里 print 只在 python.exe 或 --once 模式执行
- daemon_guard.py 每 5 分钟自愈

## 开机自启

```powershell
# 写 HKCU Run （绕开 Startup 目录 Permission denied）
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v ShengXingTeamDaemon /t REG_SZ /d "pythonw.exe E:\...\team_daemon.py --daemon" /f
```

## dry-run vs force

| 模式 | 参数 | 行为 |
|------|------|------|
| daemon 默认 | `--dry-run` | 跳 open_app，只跑 6 媒体+截图 |
| 手动全量 | `--force` | 真开 6 应用测试 |
