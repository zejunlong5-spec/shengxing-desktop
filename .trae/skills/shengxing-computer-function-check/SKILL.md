---
name: shengxing-computer-function-check
description: 电脑控制功能验证师。每 30 轮端到端验证声行电脑控制的 6 个应用（微信/QQ/浏览器/记事本/计算器/资源管理器）+ 音量/媒体控制 + 截图。失败自动派单到角色守护。当用户说电脑控制验证、功能测试、测打开微信、测右键菜单、电脑操作回归时触发。
---

# 声行电脑控制功能验证师

## 定位

声行电脑控制链路（右键菜单 / 语音指令 → Electron main → computerControl.cjs → PowerShell / 系统 API）的**端到端质量守门人**。

## 覆盖范围

| 类别 | 测试项 |
|------|--------|
| **打开应用** | `open_app(wechat / qq / browser / notepad / calculator / explorer)` — 6 项 |
| **媒体控制** | `volume_up / down / mute` + `media_play_pause / next / previous` — 6 项 |
| **截图** | `screenshot` — 1 项 |

共 **13 项**。每轮跑一次。

## 调用方式

```bash
# 守护自动（每 30 轮）
node .trae/skills/shengxing-computer-function-check/scripts/check_all.cjs

# 手动
node check_all.cjs
```

## 失败派单规则

| 失败项 | 派给谁 | severity |
|--------|--------|----------|
| `open_app(wechat)` / `open_app(qq)` | **角色守护** | `error`（高频入口，影响用户体验） |
| 其他 | **角色守护** | `warn` |

角色守护拿到派单后应检查：
1. `D:\timeplay\TimePlay\frontend\electron\computerControl.cjs` 的 PowerShell 脚本有没有写错
2. `registryValueCandidates` 能不能从 registry 拿到正确路径
3. `normalizeAppTarget` 的白名单有没有覆盖 exe 名
4. 实际 exe 路径是否存在（`E:\weixin\Weixin.exe` / `E:\QQ.exe`）

## 报告产出

`%APPDATA%\声行\computer_function_report.md` — 每次运行覆盖写。

## 与 QA 回归的边界

| 角色 | 测什么 | 怎么测 |
|------|--------|--------|
| **功能验证师**（本 Skill） | 电脑控制链路 | 直接 `require computerControl.cjs` → 调用 `executeAction` |
| QA 回归 | 全链路事件 CRUD + 后端/前端 | 通过 HTTP / IPC / Electron 端到端 |
