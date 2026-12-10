# 声行：一句话办事的语音出行助手

> 第二十届“挑战杯”全国大学生课外学术科技作品竞赛 · 校内选拔赛
> 参赛类别：科技发明制作 B 类（信息技术） · 作品阶段：可运行系统

## 作品简介

声行是一款以「桌面宠物 + 语音一句话」为入口的智能出行助手。桌面宠物「小伴」常驻屏幕——透明置顶、不挡鼠标操作，能拖动、有表情、带右键菜单；喊一声「小伴」即可离线唤醒，随后自动完成语音识别、意图解析与语音播报，全程不用开 App、不用点按钮。

说一句话即可新增 / 查询 / 修改 / 删除日程，或直接发起火车票查询并生成行程计划（联动 12306、天气、地铁与高德导航）。全语音闭环让视障与双手被占用的用户也能独立把事办成。系统采用本地优先架构，前端 IndexedDB 缓存 + 后端 SQLite 双写，唤醒词与语音识别均可离线运行，弱网或后端不可用时仍可查看和编辑本地日程。

## 参赛信息

| 项目 | 内容 |
| --- | --- |
| 竞赛名称 | 第二十届“挑战杯”全国大学生课外学术科技作品竞赛校内选拔赛 |
| 参赛类别 | 科技发明制作 B 类 |
| 作品名称 | 声行：一句话办事的语音出行助手 |
| 申报单位 | 武汉工程大学武昌校区 · 计算机与信息工程学院 |
| 团队成员 | 龙泽俊（队长）、尚子浩、李瀚林、蔡亭 |
| 指导教师 | 朱思斯 |
| 负责人及联系方式 | 龙泽俊 17798372787 |

> 参赛信息集中配置在 `frontend/src/config/project.js`，页面标题、页脚与作品介绍页会自动同步，修改一处即全局生效。

## 主要功能

- 桌面宠物「小伴」：Electron 透明置顶常驻窗口，鼠标穿透不挡操作，支持拖动、多表情动画、右键菜单，可通过托盘或全局快捷键召唤。
- 唤醒词交互：喊「小伴」离线唤醒（前端 WASM，Sherpa-ONNX KWS），唤醒 → 识别 → 播报全语音闭环，免手操作。
- 语音日程：语音新增、查询、修改、删除日程，支持相对日期与时间段解析。
- 冲突检测：新增/改期时自动检测时段冲突，由用户确认后再写入。
- 主动提醒：后台轮询 + SSE 实时推送 + TTS 播报，不依赖页面常驻。
- 出行串联：识别出行意图后联动车站数据、12306 车次、天气与地铁信息生成行程计划，并打开高德导航。
- 音频自愈：被其他应用抢占麦克风或音频服务崩溃后，音频链路自动重启恢复。
- 本地优先：前端 IndexedDB 缓存，断网仍可查看与编辑，联网后自动同步；定位与日程数据默认不出本机。
- 成果统计：`/api/stats/overview` 实时汇总日程数量、语音请求量、成功率、平均响应耗时、近 7 天趋势等指标。
- 网页朗读：盲人不用念网址——在浏览器复制网址后，桌宠会主动语音提醒「说读一下即可」；说一声「读一下」，应用内打开页面、Readability 提取正文、LLM 提炼要点后逐段朗读，气泡与语音同步播报。
- 剪贴板感知：后台监听系统剪贴板，复制到新网址时桌宠主动提醒，把「记得先复制网址」的心智负担降到最低，老人与新用户也能上手。

## 常用快捷键与语音指令

声行以语音为主、键盘为辅。所有快捷键与阅读语音指令集中如下，记不住时可随时对照。

### 键盘快捷键

> 下面只列代码中真实实现的按键，并注明生效条件。全局快捷键的**实际组合以托盘提示和「作品介绍 → 常用快捷键」页显示为准**（被占用时会自动回退）。

| 范围 / 生效条件 | 按键 | 功能 |
| --- | --- | --- |
| 全局（在其他软件里也生效） | 本机实际组合，首选 `Ctrl+Alt+H` | 显示 / 隐藏桌宠「小伴」。若被占用，自动依次尝试 `Ctrl+Shift+H` → `Alt+H` → `Win+H` → `Ctrl+Alt+Shift+H`；托盘悬停与作品介绍页会显示当前实际生效的组合 |
| 对应输入框聚焦时 | `Enter` | 智能助手输入框发送消息；搜索框执行搜索；航班号输入框查询航班状态 |
| 任意界面（Windows 标准操作） | `Tab` / `Shift+Tab` | 在按钮、输入框、列表间移动焦点；安心模式主页两大卡片可用 Tab 选中后按 Enter |
| 智能助手页，且开启「消息可回听」，焦点不在输入框 | `←` 或 `J` | 朗读上一条助手消息（没听清可往回翻） |
| 同上 | `→` 或 `K` | 朗读下一条助手消息 |
| 同上 | `空格` | 停止当前朗读（输入框打字时不拦截；带 Ctrl/Alt 时不抢占） |
| 开启「我在哪」语音，焦点不在输入框 | `F1` | 「我在哪」：语音播报当前页面与今日日程数 |
| 智能助手页，开启「消息可回听」 | 消息旁「🔊 重听」按钮 | 单独重听某条消息；正在朗读的消息会高亮 |

### 桌宠鼠标操作（不用记键盘）

| 操作 | 功能 |
| --- | --- |
| 空闲时双击小伴 | 开始语音对话（等同喊唤醒词） |
| 录音 / 思考 / 播报中单击小伴 | 停止并取消本轮；网页或导航模式下单击则退出该模式 |
| 按住左键拖动 | 移动小伴位置 |

> 安心模式：设置 → ⚙️ 设置 → 安心模式（老人 / 视障友好：大字、极简主页、全程语音反馈、确认闸门、提醒重复播报）。也可在设置里单独开启「消息可回听」「我在哪」等便捷项；**未开启时对应的快捷键不会生效**。

### 阅读器语音指令（仅在正在朗读网页时有效，直接说，不用按键）

| 说这些话 | 作用 |
| --- | --- |
| 继续 / 接着 / 往下 / 下一段 / 再读 / 还有呢 / 后面 / 然后呢 | 让 AI 补充更多要点（最多补充 2 次，不是逐页念原文） |
| 再读一遍 / 重读 / 重复 / 再说一遍 | 重读最近一次的内容 |
| 不念了 / 停止 / 闭嘴 / 别读了 / 停下 / 不用读了 | 停止朗读，退出阅读 |

### 常用语音说法（盲人主要靠说，不必记快捷键）

| 说这些话 | 作用 |
| --- | --- |
| 「小伴」 | 唤醒并开始说话（也可双击桌宠） |
| 复制网址后说「读一下」 | 朗读剪贴板里的网址；话里直接带网址也可以 |
| 「读一下屏幕」/「读取屏幕」 | 截取当前屏幕并读出关键信息 |
| 「今日简报」/「听今日简报」/「今天的安排摘要」 | 立即播报今天的真实日程与简报；也可右键桌宠 →「听今日简报」 |
| 「查明天去北京的火车」→「改成高铁」→「后天的」→「有没有晚上出发的」 | 多轮追问自动继承目的地、日期、车型和时段；说「算了」清空当前任务 |
| 「帮我加个会」→「明天下午」→「三点」 | 缺少日期或时间时只追问缺失项，齐槽并确认后才创建 |
| 「音量大一点 / 静音 / 下一首 / 暂停」 | 控制本机音量与媒体播放（只发送固定系统按键） |
| 「截屏」/「打开计算器 / 记事本 / 浏览器 / 文件资源管理器 / 微信」 | 保存 PNG 截图到图片文件夹的「声行」目录，或打开白名单应用；不接受任意命令、路径或网站 |
| 「确认 / 是的 / 对」 | 确认删除、订票等危险操作闸门 |
| 「不用了 / 谢谢 / 结束导航 / 先这样」 | 结束当前对话或导航，恢复唤醒待命 |

### 每日简报与实时数据大屏

- **每日简报**：设置 → 每日简报，可设定时间并开启主动播报；**默认关闭，默认时间 08:30**。开启后当天最多自动播报一次，录音、网页朗读或导航期间会延后，跨天自动重置。手动「今日简报」不受自动去重限制。定时调度只在桌宠常驻运行时生效；取数使用本地 IndexedDB 中的当日日程，简报生成依赖后端与已配置的 LLM，失败时会给出中文提示。
- **实时数据大屏**：作品介绍页 →「实时成果数据」→「打开实时大屏」。每 10 秒自动刷新，页面不可见时暂停，支持手动刷新与 Esc 关闭；数据来自本机 `/api/stats/overview`。
- **离线边界**：未配置云端 Key，或云端首轮请求失败且尚未执行工具时，可查询本地日程；补齐日期、具体时间、事项并经确认后可新增日程。天气指令可走确定性解析，但实时天气仍依赖天气服务。查票、导航、网页摘要、电脑控制以及开放域闲聊不属于该离线日程兜底，仍需相应桌面通道、联网服务或云端模型，不能宣称“全部功能离线”。
- **可选 Qwen 本地路由**：默认关闭；将 `SHENGXING_LOCAL_ROUTER_ENABLED` 设为 `1` 且本地 OpenAI 兼容服务（默认 `http://127.0.0.1:8001/v1`）可用时，本地 Qwen + LoRA 学生模型仅辅助新会话首轮的只读工具选择；写操作、超时、异常或参数不合格都会回退既有云端/规则路径。可用 `SHENGXING_LOCAL_ROUTER_URL`、`SHENGXING_LOCAL_ROUTER_MODEL`、`SHENGXING_LOCAL_ROUTER_TIMEOUT` 调整配置，健康状态见 `GET /api/stats/local-router/health`。模型与适配器不随安装包自动分发，路由准确率以独立 held-out 评测为准。

## 技术架构

| 层级 | 技术 |
| --- | --- |
| 桌宠层 | Electron 透明置顶窗口、鼠标穿透 / 拖动 / 右键菜单、多表情动画、托盘 + 全局快捷键 |
| 语音层 | Sherpa-ONNX 唤醒词（前端 WASM 离线）、faster-whisper / Vosk 离线 ASR（可切阿里云，失败自动回退）、edge-tts 播报、音频看门狗自愈 |
| 交互层 | Vue 3、Vite、Element Plus、Pinia、IndexedDB、Electron 桌面端 |
| 语义层 | LLM 意图解析、规则引擎兜底、模糊事件匹配、出行领域编排 |
| 业务服务层 | FastAPI、日程 CRUD、冲突检测、SSE、12306 / 天气 / 地铁 / 高德导航 |
| 数据层 | SQLite（WAL）、本地优先双写同步、运行指标埋点 |

## 快速启动

### 环境要求

- Python 3.12（后端依赖见 `calendar_backend/requirements.txt`）
- Node.js 22+（前端）
- ffmpeg（语音音频校验与解码）

### 本地启动

```bash
# 后端
cd calendar_backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m uvicorn main:app --host 127.0.0.1 --port 8000

# 前端（另开终端）
cd frontend
npm install
npm run dev
```

访问 http://127.0.0.1:5173/ ，后端 API 文档在 http://127.0.0.1:8000/docs 。
桌面端（Electron）的启动与打包见下文「桌面端」小节，双击安装后即为含桌面宠物「小伴」的完整应用。

### 自动化测试与回归

提交改动前建议运行一键回归（Windows PowerShell；会分别执行后端 pytest 和前端 Vitest，不需要启动正式后端）：

```powershell
.\test-regression.ps1
# 也可只跑一侧：
.\test-regression.ps1 -BackendOnly
.\test-regression.ps1 -FrontendOnly
```

也可以分别运行：

```powershell
cd calendar_backend
.venv\Scripts\python.exe -m pytest -q

cd ..\frontend
npm test              # 渲染层 Vitest 单次运行
npm run test:electron # Electron 主进程电脑控制 node:test
npm run test:watch    # 监听文件变化自动重跑
```

后端测试使用系统临时目录中的独立数据库，并强制关闭本地路由模型，不会读写正式 `calendar.db`；前端测试覆盖文本/网址/阅读意图、TTS 分句、简报调度和统计看板等纯逻辑。修复 bug 时请同步补充对应回归用例，避免旧问题复发。

### 桌面端（Electron · 含桌面宠物「小伴」）

桌面端把前端打包成 Electron 应用，启动时自动拉起后端、关闭时自动回收，并提供常驻桌面的宠物「小伴」与全局唤醒词。

```bash
cd frontend
npm install
# 开发模式运行（Electron 会尝试自动拉起后端；也可先按上面的方式手动启动 8000 端口）
npm run electron
# 打包 Windows 安装包
npm run dist:win
```

打包产物输出目录见 `frontend/electron-builder.yml` 的 `directories.output`；安装后双击运行，桌面宠物「小伴」会随应用常驻屏幕，喊「小伴」即可唤醒。

### 离线语音模型

语音识别支持三种后端，由 `ASR_BACKEND` 选择（默认 `whisper`，本地 faster-whisper；加载失败时自动回退 `vosk`，仅一次）：

- **faster-whisper（默认，本地）**：模型目录由 `WHISPER_MODEL_PATH` 指定，默认 `calendar_backend/models/faster-whisper-small`。优先读取随包/本地模型；目录不存在时开发环境会尝试从 Hugging Face 下载，现场部署建议提前放好模型。
- **Vosk（本地离线）**：`ASR_BACKEND=vosk`。小模型约 42MB，下载 https://alphacephei.com/vosk/models/vosk-model-small-cn-0.22.zip ，解压后确保目录为 `calendar_backend/models/vosk-model-small-cn-0.22/`（内含 `am/`、`conf/` 等）；也可用 `VOSK_MODEL_PATH` 指向更大的中文模型。
- **阿里云 NLS（在线）**：`ASR_BACKEND=aliyun`，需配置 `ALI_NLS_APP_KEY` 与 `ALIBABA_ACCESS_KEY_ID/SECRET`。

模型文件未打包进提交压缩包；缺失时仅语音识别不可用，手动日程等其余功能不受影响。唤醒词「小伴」是前端独立的 Sherpa-ONNX WASM 模型，不依赖后端 ASR。

### Docker 部署

```bash
docker compose up --build
```

默认映射 8000 端口；数据持久化在 `./data`。

### 环境变量

复制 `calendar_backend/.env.example` 为 `.env`，按需填写：

- `ASR_BACKEND`：语音识别后端，默认 `whisper`（本地 faster-whisper）；可选 `vosk`（本地离线）或 `aliyun`（在线）。主后端失败会自动回退一次 Vosk
- `WHISPER_MODEL_PATH` / `VOSK_MODEL_PATH`：对应本地模型目录
- `ALI_NLS_APP_KEY` / `ALIBABA_ACCESS_KEY_ID` / `ALIBABA_ACCESS_KEY_SECRET`：仅 `ASR_BACKEND=aliyun` 时需要
- `LLM_PROVIDER`：Agent 大模型供应商，可选 `zhipu`（默认）/ `deepseek` / `qwen`；不配置密钥时部分能力降级为规则/模板
- `ZHIPU_API_KEY` / `ZHIPU_MODEL`：智谱 GLM（默认模型 `glm-4-plus`，可设 `glm-4-flash` 走免费额度；视觉读屏也复用该 Key）
- `DEEPSEEK_API_KEY` / `DEEPSEEK_MODEL`：DeepSeek（默认 `deepseek-v4-flash`）
- `QWEN_API_KEY`（或 `DASHSCOPE_API_KEY`）/ `QWEN_MODEL`：阿里千问（默认 `qwen4-max`）
- `DASHSCOPE_API_KEY`：edge-tts 失败时的备用 TTS，以及每日简报等阿里云能力
- `JUHE_FLIGHT_KEY` / `VARIFLIGHT_API_KEY`：航班时刻 / 实时状态（可选，不配则对应功能不可用）
- `RAIL_COOKIE`：12306 会话（可选，自动获取公开会话）

## 成果统计接口

每次语音识别都会向本地 `voice_metrics` 表写入一条指标（意图、动作、解析路径、置信度、耗时、成功与否）。
作品介绍页通过 `GET /api/stats/overview` 读取实时统计，不使用预设数据：

```json
{
  "events": { "total": 0, "today": 0, "this_week": 0, "this_month": 0 },
  "voice": { "total": 0, "success_rate": 0, "avg_latency_ms": 0, "daily": [] },
  "system": { "stations": 3694, "db_size_kb": 0, "llm_configured": true }
}
```

## 目录结构

```
calendar_backend/    FastAPI 后端（routes / agenda / utils / metrics.py）
frontend/            Vue 3 前端（components / composables / stores / config）
docker-compose.yml   Docker 部署
Dockerfile           多阶段构建（前端产物 + 后端）
```

## 文档地图

| 文档 | 用途 |
| --- | --- |
| `README.md` / `README.en.md` | 中英文项目说明、功能、快捷键、启动与配置（**当前权威说明**） |
| `项目解说文稿.md` | 答辩解说、整体架构、演示路线与踩坑经验 |
| `frontend/src/components/ProjectIntro.vue` | 应用内「作品介绍」页，含实时统计与完整快捷键/语音指令表 |
| `实现文档_本地优先架构改造.md` | IndexedDB 本地优先改造记录（主体仍适用，后续补充了 Agent 回写与多窗口同步） |
| `压力测试清单_可执行.md` | 本地优先/提醒链路的回归测试参考（历史清单） |
| `Day1`~`Day5`、`声行_Day3实现文档.md`、`声行工具改进方案.md`、`Day5_§十二_出行贯通链路.md` | 各阶段设计与实现留档，**不是当前操作手册**；与源码/README 不一致时以源码和 README 为准 |
| `扩展方向.md` | 多人协作、分享与投票等未来规划，**非当前已上线功能** |
| `debug-active-session-not-restored.md` | 单次问题的历史排障记录 |

## 说明

本作品为在校学生课外学术科技作品，代码与文档均为团队原创；引用第三方开源库已在依赖清单中注明。
