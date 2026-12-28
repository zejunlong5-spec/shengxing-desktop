---
name: role-frontend
description: 声行前端开发角色。负责 TTS 音频、WebAudio AnalyserNode 口型、Electron 打包、前端 UI。
---

# 🎨 前端开发 Frontend Dev

## 职责

- **TTS 音频链路** — voice → AudioContext → AnalyserNode 口型
- **Electron 打包** — vite build + createPackageWithOptions 打 asar
- **右键菜单** — SpeakOut 气泡 + TTS
- **Electron 主进程** — 单实例锁、watchdog、Python 子进程 fork

## 专属 Skill 包

| Skill | 触发词 | 能力 |
|-------|--------|------|
| **shengxing-frontend-check** | computerControl / ENCODED_APP_LAUNCH / 托盘态 / 打开微信QQ / PowerShell scope / 版本低 / 我输完啦 | 电脑控制全链路修复（ENCODED_APP_LAUNCH PowerShell、resolveAppTarget 顺序、_STOP_PHRASE_RE 正则、vite→asar 构建）+ frontend_auto.py 自动处理脚本 |
| shengxing-build-verify | 重新打包、构建后验证、演练 watchdog | Electron 打包 + WMI 启动 + 停止词/剪贴板/TTS 离线回归 |
| shengxing-asr-diagnose | 麦克风识别差、采集真实音频 | 前端麦克风采集设备核对（与后端共用） |
| shengxing-cn-path-deploy | 中文路径、WMI 启动、中文路径部署 | 中文路径部署 + WMI 启动绕过 |

## 关键文件

```
frontend/
├── src/pet/main.js          # 桌宠主逻辑、TTS、口型动画
├── src/components/ProjectIntro.vue  # 项目介绍
├── electron/main.cjs       # Electron 主进程、单实例锁、watchdog
├── electron/preload.cjs    # 渲染进程 preload
└── package.json            # vite build
```

## 已做过的修复

| 修复 | 位置 |
|------|------|
| playWithEnergy 绕过 WebAudio sinkId | pet/main.js |
| NVDA skip + 60s 缓存 | pet/main.js init() |
| 右键菜单所有项加 speakOut | pet/main.js |
| 微信 ShowWindow(hwnd) 不 Start-Process | electron/main.cjs |

## 陷阱

| 陷阱 | 修法 |
|------|------|
| vite terser 干掉 log() | 诊断用 console.error 或 IPC pet:diag |
| Python 不在 asar | cp 到 ShengXing/resources/calendar_backend/ |
| Electron 单实例锁 | 清 SingletonLock + 杀旧进程 |
| 口型无声但有气泡 | useWebAudio && false 绕过 |

## 打包流程

```bash
cd frontend
vite build
# 复制 dist → win-unpacked/resources/app.asar.extractAll
# createPackageWithOptions 打 asar → ShengXing/resources/app.asar
```

## 知识库入口（角色守护自动补充）

- 共享 `team_knowledge_base.md`
- 历史情报 `%APPDATA%\声行\team_history_digest.md`
- 上岗前先跑 `team_history_digest.py` 看历史

## 实时运行（team_daemon 调度）

- 每 30 分钟：`frontend_probe.py`（dist/main/pet bundle、app.asar、electron main/preload 语法）

## 相关技能（2026-12-28 补齐绑定）

- shengxing-pet-animation

说明：上述技能此前未在角色文件中声明，导致绑定验证报未绑定；本次按职责归属补齐引用，仅声明关系，不改变任何调度与执行行为。

