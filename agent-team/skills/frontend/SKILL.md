---
name: sx-frontend
description: 声行前端与 Electron 开发。负责 Vue 界面、Electron 主进程、桌宠、录音与流式语音链路、安装包构建。
---

# 🎨 前端开发（Frontend）

## 职责

- Vue 3 界面：`frontend/src/App.vue`、`components/*`、`composables/*`、`pet/*`。
- Electron 主进程：`frontend/electron/main.cjs`、`preload.cjs`、`watchdog.cjs`、`pet/main.js`、`pet/petTrigger.js`。
- 语音采集：`composables/useRecorder.js`（16kHz 单声道 PCM，流式 WebSocket）。
- 构建打包：`vite build`、`electron-builder --win --x64`、asar 校验。

## 工作流程

1. 改完跑 `node --check` 检查语法。
2. 跑前端与 Electron 测试。
3. `vite build` 必须成功；安装包构建需通过 `afterPack` 校验。
4. 打包后在 `agent-team/knowledge-base/02-recent-changes.md` 记录。

## 常用命令

```powershell
cd D:\timeplay\TimePlay\frontend
node --check electron\main.cjs
node --check electron\watchdog.cjs
node node_modules\vitest\vitest.mjs run src
node --test electron\*.test.cjs
node node_modules\vite\bin\vite.js build
node node_modules\electron-builder\cli.js --win --x64
```

## 近期相关改动

- `main.cjs`：去掉开发 venv `PYTHONPATH` 注入；端口占用探测与后端复用；音量/媒体控制走 `computerAction`。
- `watchdog.cjs`：`doRestart` 异步化，后端独立存活时跳过清理。
- `petTrigger.js`：事件→桌宠状态映射，带持续时间自动回落。
- `useRecorder.js`：录音状态机重写，接入流式 ASR。
- `MemoryPanel.vue`：记忆列表/搜索/删除对接新接口。
- `assets/pet/expr_*.png`：新增表情贴图。

## 红线

- 不在渲染进程直接执行系统命令，统一走 preload 暴露的 `window.electron`。
- 打包后 `resources/calendar_backend` 与 `python-runtime` 不得被 asar 覆盖或遗漏。
- 不把 `.env`、数据库、模型打进安装包。
