---
name: shengxing-pet-animation
description: 声行桌宠形象增强（Phase 3）。Three.js 方盒机器人已有 6 状态状态机 + 透明窗口 + 鼠标穿透，本次新增 idle 状态微动画（眨眼 / 眼神飘动 / 随机点头）。当用户说桌宠、形象、表情、动画、Live2D、宠物时触发。
---

# 声行桌宠形象

## 已有能力（Electron 层全部就绪）

| 能力 | 实现 | 文件 |
|---|---|---|
| 透明窗口 | `transparent: true` + `alpha: true` | `electron/main.cjs:createPetWindow()` |
| 鼠标穿透 | `setIgnoreMouseEvents({ forward: true })` | `electron/main.cjs:togglePetPassthrough()` |
| 置顶浮窗 | `setAlwaysOnTop(true, 'floating')` | `electron/main.cjs` |
| 不占任务栏 | `setSkipTaskbar(true)` | `electron/main.cjs` |
| 硬件加速 | `app.disableHardwareAcceleration()` + `disable-gpu` | 规避 NVIDIA TDR |

## 已有能力（Three.js 渲染层）

| 能力 | 说明 |
|---|---|
| 6 状态状态机 | idle / listening / speaking / confirm / gesture / puzzled |
| 呼吸动画 | idle 时 `sin(t*2)*0.02` 上下浮动 |
| 音波条 | speaking 时 5 根 teal 色条 `sin(t*6+i*0.8)` 跳动 |
| 平滑过渡 | `THREE.MathUtils.damp` 所有关节 |
| 透明渲染 | `WebGLRenderer({ antialias, alpha: true })` + `setClearColor(0x000000, 0)` |

## Phase 3 新增：idle 微动画

| 动画 | 触发间隔 | 实现 |
|---|---|---|
| 眨眼 | 3-5s 随机 | 眼睛 `scale.y` 1→0.15→1，damp λ=20 |
| 眼神飘动 | 2-4s 换方向 | 眼睛 position x/y ±0.12，damp λ=3 |
| 随机点头 | 8-15s 随机 | 头部 rotation.x，sin 波 0→0.12→0，0.5s 完成 |

**设计原则**：
- 只在 idle 状态叠加，listening/speaking 时自动重置
- 全部用现有的 Math.sin + THREE.MathUtils.damp，不引入新依赖
- 时间间隔随机化（不是固定节奏），避免机械感

## Live2D 可选升级（工程量巨大）

声行桌宠用 **Three.js**，不是 Pixi.js。Live2D 主流渲染库 `pixi-live2d-display` 依赖 Pixi.js。

要引入 Live2D 需要：
1. 加 `pixi.js` + `pixi-live2d-display` → 打包体积 +500KB+
2. 重构渲染层（从 Three.js 切换/并存 Pixi.js）
3. 获得 Cubism 2/4 格式的 .model.json 模型文件（免费模型少）
4. 写情绪参数映射（LLM 输出 → Live2D expression 参数）

**建议**：保持 Three.js，未来用 Blender 导出的 `.glb` 真人模型替换方盒机器人。avatar.js 头部注释已预留 `GLTFLoader` 接入入口。
