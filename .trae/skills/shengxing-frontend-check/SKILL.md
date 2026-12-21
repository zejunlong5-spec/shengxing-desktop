---
name: shengxing-frontend-check
description: 修复 computerControl.cjs 的 ENCODED_APP_LAUNCH PowerShell 脚本（托盘态激活/微信QQ弹窗失败/$pid 只读变量等），以及 Electron 前端构建链路（vite build → asar 打包 → 重启声行）。涉及修改 ENCODED_APP_LAUNCH PowerShell 代码、node encodePowerShell() 重新编码、npm run build、asar 打包、声行重启，是电脑控制功能回归的核心修复入口。
trigger:
  - computerControl
  - ENCODED_APP_LAUNCH
  - 托盘态
  - MainWindowHandle
  - 打开微信/QQ
  - $pid
  - PowerShell 作用域
  - electron build
  - asar 打包
scripts:
  - path: E:\OneDrive\文档\Trae-CN\default\.trae\agent-team\scripts\frontend_auto.py
    desc: 读 role_inbox/frontend.jsonl → 验证 computerControl.cjs 修复 → 写 powershell_gotchas.md 知识库 → 清已处理派单
    run: python frontend_auto.py --once
knowledge:
  - path: E:\OneDrive\文档\Trae-CN\default\.trae\skills\shengxing-frontend-check\knowledge\powershell_gotchas.md
    desc: PowerShell 避坑（$pid 只读、EnumWindows 闭包 scope、托盘态无窗口、bash heredoc 吞反斜杠、EncodingCommand UTF-16LE base64）
paths:
  dev_root: D:\timeplay\TimePlay
  computercontrol: D:\timeplay\TimePlay\frontend\electron\computerControl.cjs
  build_cmd: npm run build （需在 D:\timeplay\TimePlay\frontend 下跑）
  asar_target: D:\timeplay\ShengXing\resources\app.asar
  shengxing_exe: D:\timeplay\ShengXing\声行.exe
  ps_launch_section: computerControl.cjs line ~206-263 (ENCODED_APP_LAUNCH)
  encoded_call: computerControl.cjs line ~738 (EncodedCommand 调用)
bugs_covered:
  - id: BUG-1
    title: 右键菜单"打开微信/QQ"返回 ok:true 但没真弹出
    root: PowerShell 脚本 line 257-259 "进程存在但没窗口 → exit 0" 什么都不干
    fix: 托盘态 Stop-Process -Force + Start-Process（新实例弹主窗口）
  - id: BUG-2
    title: EnumWindows 回调 $script:foundHwnd = $h scope 无效
    root: PowerShell 闭包不支持 script scope 在回调里写
    fix: 用 $global: 或干脆 kill+Start-Process（托盘态本来 EnumWindows 也找不到 Shell_NotifyIcon）
  - id: BUG-3
    title: $pid 是内置只读变量，不能赋值
    root: PowerShell 保留变量
    fix: 用 $targetPid / $procId
  - id: BUG-4
    title: 小伴打开的微信/QQ 版本太低（命中旧版残留）
    root: resolveAppTarget 先扫硬编码 fallback（C:\Program Files\Tencent\Weixin），再查 Registry。旧版残留被先命中
    fix: APP_REGISTRY_KEYS 排第一（HKCU 是微信/QQ 自己写的安装路径，最准），fallback 兜底
    files:
      - D:\timeplay\TimePlay\frontend\electron\computerControl.cjs line ~557-569
    verify: 微信 Registry InstallPath=E:\weixin=4.2.1.57，QQ Registry 没写值但 fallback 扫到 E:\QQ.exe=9.9.38（唯一且最新）
  - id: BUG-5
    title: "帮我打开计算器，我输完啦" 被拒绝（明明在白名单里）
    root: _STOP_PHRASE_RE 正则主体写死"我输完了"，但用户说的是"我输完啦"（了 vs 啦 是两个完全不同的汉字）；且前/后只认空白 \s* 不认中文标点 ，
    fix: "我输完[了啦呀啊]?" + 前后都改成 [\s，,。!！?？；;]* 允许中文标点
    files:
      - D:\timeplay\TimePlay\calendar_backend\agent\computer_control.py line ~178-190
    test: parse_command("帮我打开计算器，我输完啦") → action={'action':'open_app','appId':'calculator'}
    caution: 别把了/啦/啊/呀 当"后缀"，它们是主体可替换的字
  - id: BUG-6
    title: resolveAppTarget 顺序（Registry → fallback）
    root: 旧代码 buildAppCandidates 排第一，APP_REGISTRY_KEYS 排第二
    fix: 交换顺序。Registry 最准（应用自己写的），fallback 兜底扫
    files: computerControl.cjs line ~557-569
build_pipeline:
  - step: 改 computerControl.cjs 的 ENCODED_APP_LAUNCH 源码
  - step: node encodePowerShell() 重新编码成 UTF-16LE base64
  - step: npm run build (在 frontend 目录)
  - step: 把 dist/ 重新 asar 打包覆盖 D:\timeplay\ShengXing\resources\app.asar
  - step: cmd //c start "" "D:/timeplay/ShengXing/声行.exe"
  - step: 手动测试：托盘状态下点"打开微信"，应该弹出主窗口
---

# frontend 工程师 Skill

## 触发词
出现以下关键词时激活：
- `computerControl` / `ENCODED_APP_LAUNCH`
- `托盘态` / `MainWindowHandle=0`
- `打开微信` / `打开QQ` 但没弹出来
- `PowerShell $pid` 或 `作用域` / `scope`

## 快速定位
```
D:\timeplay\TimePlay\frontend\electron\computerControl.cjs
  line ~206  ENCODED_APP_LAUNCH 常量（PowerShell 脚本源码）
  line ~257  托盘态死循环 bug 区
  line ~738  EncodedCommand 调用点
```

## 托盘态修复模板（已验证）
```powershell
# 托盘态（MainWindowHandle=0）→ kill 旧进程 + Start-Process 新实例
if ($foundHwnd -eq [IntPtr]::Zero) {
    Write-Host "Process $appName in tray — force restart"
    Get-Process -Name $appName -ErrorAction SilentlyContinue | Stop-Process -Force
    Start-Sleep -Milliseconds 500
    Start-Process -FilePath $target
    exit 0
}
```

## 构建链路
```bash
cd D:\timeplay\TimePlay\frontend
npm run build              # vite build → dist/
# 然后把 dist/ asar 打包覆盖安装目录的 app.asar
cmd //c start "" "D:/timeplay/ShengXing/声行.exe"  # 重启
```

## 自动修复脚本
daemon 每 30 轮调用：
```bash
python frontend_auto.py --once
# → 读 role_inbox/frontend.jsonl
# → 验证 computerControl.cjs 修复是否存在
# → 写 powershell_gotchas.md 知识库
# → 清已处理派单
```


## ENCODED_APP_LAUNCH 修复后的构建验证流程

修复 computerControl.cjs 的 ENCODED_APP_LAUNCH（托盘态 kill+Start-Process）后，**必须**走完整链路：

```bash
# 开发目录改完代码 → 一键 build → asar → 覆盖安装目录 → 重启
python .trae/agent-team/scripts/build_and_pack.py --force --restart

# 验证新 asar 时间戳 + 声行进程起来
python .trae/agent-team/scripts/build_and_pack.py --dry-run
```

**别直接复制 dist/ 到安装目录**——必须打 asar（Electron 生产环境只读 asar，不读裸 dist）。

**版本差自动触发**：daemon 每 30 轮检查 git HEAD vs asar mtime，差 > 60s 自动重打。
