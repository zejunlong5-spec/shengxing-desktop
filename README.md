# 声行 (ShengXing)

> **面向视障者与老年人的桌面语音日程与出行助手——一句话查询与确认，日程出行少切换**

Windows 桌面端（桌宠「小伴」+ 语音优先）。出门前一句话查清车次/航班与天气、经确认写入日程与提醒；在家用语音管理日程。人在路上用手机，声行不做连续导航（见下「场景定位」）。

## 目录

- [场景定位：出门前规划 + 在家日程管理](#sec-position)
- [与现成方案的差异（定性对比）](#sec-compare)
- [装机口径：家人装好，老人只说话](#sec-install)
- [核心亮点](#sec-highlights)
- [无障碍能力矩阵](#sec-accessibility)
- [AgentTeam（开发期工程保障，非用户功能）](#sec-agentteam)
- [近期主要改动（2026-12）](#sec-changes)
- [技术栈](#sec-tech)
- [项目结构](#sec-structure)
- [测试状态（统一口径，2026-12-30）](#sec-tests)
- [快速开始（Windows，照抄可跑）](#sec-quickstart)
- [密钥配置（家人装机时完成）](#sec-keys)
- [设计边界（诚实声明）](#sec-boundary)
- [License](#sec-license)


<a id="sec-position"></a>
### 场景定位：出门前规划 + 在家日程管理

声行解决的是**出门前那一段**和**在家里的日程管理**：出门前在电脑前一句话把车次/航班、天气查清，把要记的事经确认写进日程、设好提醒；在家用语音查、加、改日程。**人在路上时用手机**（如手机语音助手、高德无障碍导航、12306 适老版），声行负责出门前把行程查清、确认好，不冒充路上导航。

诚实说明：当前只有 Windows 桌面端，**没有手机端，不做连续步行/室内导航、不避障**，导航只是打开地图网页路线；购票、支付在官方/第三方页面由本人完成。目标人群收窄为**视障者与老年人**；双手不便者可兼顾使用，但不是本次申报的主人群。

<a id="sec-compare"></a>
### 与现成方案的差异（定性对比）

下表是**定性对比**，不是实测数据；同任务定量对照实验（同一步骤数/时长/成功率）待真人试用时补做，现阶段不编造数据。各方案定位不同、互补为主，不互相替代。

| 同一任务维度 | 声行（桌面） | 手机语音助手（如小爱/Siri/小艺） | 讲述人 / NVDA（读屏） | 12306 适老版 / 高德无障碍 |
|---|---|---|---|---|
| 大字日程 | 安心模式大字日程、极简主页，桌面大屏常驻 | 依赖手机日历 App 的字号与无障碍设置 | 朗读界面文字，不提供大字日程编排 | 不做日程管理 |
| 查票编排 | 一句话串联查车次/航班、天气，并经确认写入日程/提醒 | 能查单项信息，跨应用串联与写回日程能力因机型/助手而异 | 不查票，只读屏 | 12306 适老版查票购票强、高德找路导航强，但不与个人日程/提醒串联 |
| 桌面常开 | 桌宠常驻桌面、托盘/快捷键入口，不用先找 App | 随身可用，但需拿起/解锁手机 | 随系统常开，覆盖全部桌面软件 | 手机端使用，路上场景更合适 |
| 写入确认 | 新增/修改/删除日程先展示具体目标与参数、确认后才写入，防误操作 | 写入确认方式因助手而异 | 不负责业务写入确认 | 购票支付有官方确认流程，不涉及日程写入 |
| 读屏 / 识屏 | 提供网页朗读、读屏幕完整文字、小伴识屏（说出屏幕上是什么软件/界面/画面）等辅助，**不替代读屏器** | 有语音反馈，不替代系统读屏 | 系统级读屏，覆盖最全，是视障用户的基础工具 | 依赖手机系统读屏/无障碍功能 |

一句话：读屏解决「听见界面」，手机助手与官方适老版解决「路上随身办」，声行补的是「在家/出门前，在桌面上用一句话把查询与日程确认串起来」这一段。

<a id="sec-install"></a>
### 装机口径：家人装好，老人只说话

声行不假设老人/视障用户自己装机配置。现实路径是**家人（或社区志愿者）先装好、配好，老人日常只说话**。真实门槛如实说明：

- 需要一台 Windows 电脑、麦克风与扬声器；安装包体积较大，首次启动可能需联网下载依赖/模型，耗时与网速有关。
- 在线语音识别、大模型、查票/天气等联网能力需要**自备 API 密钥**并填入配置（安装包不含密钥）；没有密钥时降级为本地识别/规则兜底，效果会打折。
- 日常使用只需唤醒说话；装机、填密钥、排障由家人协助，这也是桌面端定位的一部分，不假装零门槛。

---

<a id="sec-highlights"></a>
## 核心亮点

| 特性 | 说明 |
|------|------|
| 🎤 **语音优先** | 唤醒词 → 语音指令 → 确认 → 执行，全程不用手 |
| 🖥️ **桌宠常驻** | 透明 Electron 桌宠，贴边吸附，不打扰其他窗口 |
| 📅 **日程管理** | 自然语音添加/查询日程，写回本地 SQLite |
| 🗓️ **工作日/节假日查询** | 「明天上班吗」「元旦放不放假」「这周六要不要补班」——chinese-calendar 开源库（国务院官方节假日安排，含调休补班），纯本地数据、断外网可用；未收录年份如实说查不了 |
| ✈️ **出门前出行查询** | 航班时刻表（飞猪实时 API）+ 航班状态（飞常准实时位置/延误）+ 车次余票（12306 公开接口）；「我的城市」同步火车/机票出发地，机场到达跟随火车到达城市，无机场城市（如东莞）提示附近可选城市，多机场城市下拉直接列出本城机场（北京→首都/大兴）；**2026-12-29 新增航班状态开放数据兜底**：飞常准不可用（账号 403/余额不足）时改查 adsbdb / adsb.lol 公开接口（呼号→实时位置与状态，2026-12-29 实测可用，不承诺第三方接口稳定性） |
| 🤖 **Agent 工具链** | LLM 三供应商可切换（智谱/DeepSeek/通义千问），工具清单以 `calendar_backend/agent/tools.py` 为准 |
| 🧭 **剪贴板入口** | 复制文字自动唤起，无需手动打开 |
| 🛡️ **规则兜底** | 参数确认 + 写回前二次确认，防止 LLM 幻觉误操作 |
| 🧭 **无障碍设施** | 直搜「无障碍卫生间/洗手间」「无障碍电梯」等真实 POI；武汉实测能搜到「无障碍洗手间（中核世纪广场）」等结果 |
| 🔍 **屏幕找字** | 「确定按钮在哪」→ 说出方位（上方/中间/下方 + 偏左/居中/偏右）。**2026-12-29 改为先查窗口控件树**（pywinauto UIA，只读、绝不点击，命中直接说「在『微信』窗口里找到 N 处：『确定』按钮在屏幕下方偏右」），控件树没命中再截屏本地 OCR 兜底；两者都看过仍没有时如实说「控件里没找到、截屏里也没认出任何文字」，不再含糊。方位按**物理像素**换算（150% 缩放实测修正），不依赖前端传图 |
| 🎧 **朗读今日新闻** | 时事热点口语播报（来源可核查、简报类伪源已过滤）；启动 8 秒预热，之后秒回 |
| 👕 **穿衣建议** | 把温度翻译成「穿羽绒服、戴帽子手套」，不说「最低 2 度」这种还要自己换算的数字 |
| 🌫️ **空气与日落** | 实时空气质量（AQI/PM2.5 + 戴口罩建议）、日落前提醒「还有 X 分钟天黑」 |
| 💻 **电脑自检** | 内存/CPU/电量/C 盘，超阈值才给「关几个程序」「马上充电」这类能照做的建议 |
| 📋 **朗读剪贴板** | 复制一段文字就能听（Windows 原生 API，零第三方依赖） |
| 🔍 **识物（拍照认东西 / 读二维码）** | 功能中心 →「识物（扫码/认东西）」：独立窗口里**电脑端优先**「🖼 选图片识物」选照片/截图（或把图片直接拖进窗口），也可开摄像头点「📸 拍当前画面识物」；摄像头开着时自动本地扫二维码，免费不联网 | 本轮升级：先本地 OpenCV 解二维码（保留原扫码读出），不是二维码就调视觉大模型用口语说出是什么（默认视觉模型 glm-4v-flash，免费额度可用；名称+特征+用途，药品/食品读包装关键信息）；断网或没配视觉模型密钥时改用**本地 YOLOX 离线识物**（`object_detect.py`，Apache-2.0 模型随包分发，CPU 约 20ms/帧、零密钥零联网：说出物品名称+左右方位+远近+画面明暗+主色）并叠本地 OCR 读出图上文字；网址二维码只提示「这是一个网址」不念长链接，可一键浏览器打开；不自动开摄像头 |
| 📄 **念本地文件** | 说「念念这个文件」，读 txt/md/csv/html 与图片（本地 OCR；没认出文字时再试本地二维码解码）。**2026-12-29 起支持 PDF 与 Word**：PDF 走 pypdf 读文字层（真实中文 PDF 实测 22 页 / 7376 字 / 0.25–0.79s），加密、损坏、没有文字层分别给不同的人话；扫描件 PDF 用本地 OCR 逐页认字（最多前 3 页，150dpi 渲染，会说明「我用文字识别读了前 N 页」）；.docx 按阅读顺序抽段落与表格（实测最大 27514 字 / 0.01–0.10s）；老式 `.doc`（真 OLE 格式）如实拒绝并建议另存为 .docx，扩展名是 .doc 但内容其实是 docx 的照读；组件没装好时明确说「重新安装声行可以修复」 |
| 🔎 **找电脑里的文件** | 「我的XX文件放哪了」→ 在**真实注册表路径**的桌面/文档/下载里按名字找（本机实测：桌面 `E:\my_desktop`、文档 `E:\OneDrive\文档`、下载 `E:\Downloads`，不是想当然的 `C:\Users\…\Desktop`），返回位置与大小（6 秒预算） |
| ⏭️ **下一件事还有多久** | 「我下一步该干嘛」→ 报下一件日程与剩余时间，今天过完看明天第一件 |
| 🧑‍🤝‍🧑 **AgentTeam（开发期工程保障）** | 仓库内 `agent-team/skills/` 18 个 Skill 目录（2026-12-28 核对）；是开发过程工具，不是用户功能，详见下文压缩说明 |
| 🧠 **语义记忆** | 自动从对话里抽取稳定信息（家/公司/学校、常坐车次航班、家人、身高体重生日、过敏忌口、语速偏好、方言、紧急联系人与带关系的电话）；召回为**本地语义向量 + FTS5 双路合并去重**——本地 BGE-small-zh-v1.5（ONNX int8，模型随包 `models/bge_small_zh/`，零密钥零联网，CPU 约 3ms/条）优先，命中带余弦相似度并按阈值 0.40 过滤无关记忆；云端智谱 embedding-3 仅在本地模型缺失时兜底（2026-12-29 实测该账号 embedding 返回 HTTP 429「余额不足或无可用资源包」）；**2026-12-29 新增会话长期记忆**：跨会话检索历史对话（`agent/session_memory.py`，向量存 `chat_message_vec_local`），问「我上次说过什么」不再只靠当前会话；「功能中心 → 记忆向量」面板可搜索 / 查看 / 删除 / 重建索引 |
| 流式语音 | WebSocket 流式 ASR（FunASR 两层引擎，失败回退批处理）；听障实时字幕另走独立窗口 + 分片 `/asr-partial` / 整句 `/asr?raw=1` |
| 💬 **回复流式气泡（2026-12-30）** | 小伴对话改走 `/api/agent/chat/stream`（SSE）：气泡边生成边刷新（≥80ms 节流），第一个字出来就显示，不用等整段想完；生成完再用权威完整回复统一朗读（不逐字念）；取消或中途中断保留已显示的部分；仅网络层异常或服务端明确 http 错误才回退非流式，避免工具副作用重复 |
| 🖼️ **小伴识屏（2026-12-30）** | 说「识屏」或右键菜单「识屏（看看屏幕上是什么）」→ 说清当前是什么软件、界面或画面（`/api/vision/recognize-screen`：视觉模型 → 本地场景检测+OCR → 仅 OCR 三层降级，全失败才如实报错），结果气泡+语音同步播报；**与读屏不同**：读屏是把屏幕文字**完整读一遍**（`mode=full`：本地 OCR 全文最多 1500 字，超出截断并提示；无 OCR 时走视觉模型全文朗读），识屏是说出「屏幕上是什么」 |
| 🪟 **截屏/录屏/读屏/识屏统一选屏 + 语音确认（2026-12-30）** | 右键菜单/主界面快捷项点这四项，先弹独立「选屏器」窗口（主屏/扩展屏/各窗口缩略图+图标+名称，主屏排第一并标「主屏幕」，Esc 或取消不执行；不列出小伴自己与选屏器），选中全屏或某个窗口后才开始；语音触发时若没说清操作（如「看看屏幕」）先追问读屏还是识屏，没说清全屏还是窗口先追问范围，再复述「我这就……可以吗？」得到确认才真正执行；所选窗口中途关掉会如实提示「所选窗口已经关闭，请重新选择」 |

主线功能是语音日程（带写入确认）、出门前出行查询编排、安心模式/消息回听与桌宠入口。手语识别、表情识别、工作流录制、新闻等属**探索/实验能力**，不作为本次申报的主线能力（手语不等同中国手语，见设计边界）。手语识别、表情识别与识物统一放在**功能中心打开的独立窗口**（`vision.html`）里：识别时仍可正常使用声行主界面，关掉独立窗口不影响主程序。表情/手势识别到时，桌宠小伴**气泡 + 语音同步说话**（不是只弹气泡）。

<a id="sec-accessibility"></a>
### 无障碍能力矩阵（视障为主线，兼顾听障/老年/通用）

> 分层原则：**视障是主线**，功能完整、可复现实跑；听障/聋哑、老年、普通用户按"开发测试阶段"标注——能用但不作为申报主线，也不夸大。三天内补齐的能力一律标注"本轮新增"，并附实测数据。

**第一层 · 视障（主线，已实跑）**

| 能力 | 怎么用 | 状态与实测 |
|---|---|---|
| 语音日程（含写回确认） | 说话 → 确认 → 写入 | 已实跑 |
| 出门前查车次/航班/天气 | 一句话串联 | 已实跑（12306 实时余票、飞猪实时航班、Open-Meteo 实时天气） |
| 读屏（整页/全屏文字完整朗读） | 桌宠说「读屏」或右键菜单，先选全屏/窗口并确认 | 已实跑：`mode=full` 完整读屏（2026-12-30 端到端验证）；**小伴识屏**（说出屏幕上是什么）同日上线 |
| **屏幕找字（说出按钮在哪）** | 「帮我找屏幕上的确定」 | 本轮新增，实测「确定」→ 屏幕偏左 |
| **无障碍设施搜索** | 「附近有无障碍卫生间」 | 本轮新增，武汉实测返回「无障碍洗手间（中核世纪广场）」等 3 条 |
| 公交换乘口语播报 | 「怎么坐公交去黄鹤楼」 | 本轮新增，武汉站→黄鹤楼 69 分钟 / 5 号线 15 站 / ¥5 |
| 空气·日落·紫外·穿衣 | 「今天穿什么」「空气怎么样」 | 本轮补齐 |
| 朗读剪贴板 | 「念念我刚复制的」 | 本轮新增 |
| **识物（拍照认东西 / 二维码 / 条形码朗读）** | 功能中心 →「识物（扫码/认东西）」（独立窗口）：**选图片识物 / 拖入图片**（电脑端推荐）或开摄像头后拍当前画面识物 | 本轮升级：先本地 OpenCV `QRCodeDetector` 解二维码，二维码解不出时用 `zxing-cpp` 解码兜底；商品条形码（EAN-13 / Code128 等）由 `zxing-cpp` 本地解码（不联网），有包装可读文字时再调视觉大模型口语总结品名（需联网），断网仅报条码数字并提示靠近拍包装正面；不是码就调视觉大模型口语识物（`/api/vision/recognize-object`），断网改走本地 YOLOX 离线识物（物品/方位/远近/明暗/主色，`source=local_detect` / `local_scene`，可叠加 OCR 读字）；网址只提示类型并可一键浏览器打开；不自动开摄像头 |
| 电脑卡顿/电量自检 | 「电脑怎么这么卡」 | 本轮新增 |
| 朗读今日新闻 | 「念念今天的新闻」 | 本轮新增（启动预热后秒回） |
| **朗读语速可调（0.75–2 倍）** | 设置面板 → 朗读语速滑块（六档） | 本轮打通：后端 edge-tts 原生支持 `rate`，前端此前只存不传，现已接穿透到主路径与浏览器兜底路径 |
| **方言语音输入（11 个方言区）** | 粤、川渝、河南、东北、吴、湖北、北方通用（京/津/冀/鲁）、闽南、客家、湘、晋。可直接说「听日下昼三点提我开会」「明仔载下晡三点提醒我开会」「天光日朝晨七点提醒我出门」「今儿个下午三点开会」 | 本地主 ASR 为 SenseVoice（普通话口音/抗噪强，实测 12dB 噪声下仍准确）；在线通道 `ASR_CLOUD=qwen` 走 Qwen3-ASR-Flash（实测 0.60–0.65 秒、保留方言词；官方语言枚举 `zh` 覆盖普通话/四川话/闽南语/吴语、`yue` 粤语，其余口音依赖归一与词表；需在 `.env` 配 `QWEN_API_KEY`，开启后音频会上传，失败熔断回退本地）。进模型前先做方言词归一（`normalize_dialect`，33 条单测），`/voice/asr`、`/voice/recognize`、`/agent/chat` 出口统一归一（桌宠反问/确认词也走）；模型侧配 11 套方言词表；粤语可用粤语回话。湖北词表专做厚（50+ 条），武汉话端到端 4/4；闽南/客家/北方通用/湘语端到端 5/5 都对。**不是全量方言词典**：离线时非粤语真实方言口音的声学识别仍受限，词表只覆盖各区最常用时间词与高频词，没收录的土话由模型按整句猜并复述确认，不要求用户改口说普通话 |

**第二层 · 听障 / 聋哑（开发测试阶段）**

| 能力 | 说明 | 状态 |
|---|---|---|
| 文字 → 语音（念给对方听） | 打字后由 TTS 朗读，回复本身即会被念 | 可用（依赖既有 TTS，未单独为听障优化） |
| 手语识别 | 演示级、词汇有限，**不等同中国手语**；独立窗口打开，不挡主界面 | 实验能力，不作主线 |
| 表情识别 | 演示级；独立窗口打开，不挡主界面；识别到表情时小伴气泡+语音同步（本地 SAPI 快速通道约 0.5 秒出声）；MediaPipe Face Landmarker 人脸关键点 + 52 个表情系数，6 类（微笑/皱眉/惊讶/眨眼/张嘴/中性），人脸框/关键点与预览画面按 cover+镜像换算严格对齐，可关镜像开关，停止摄像头/关窗会清空叠加层，面板上直接显示引擎状态与失败原因；识别到表情时小伴气泡 + 语音同步播报（同一种表情 8 秒冷却防吵） | 实验能力 |
| 手势识别 | 演示级；静态手势识别到时小伴气泡 + 语音同步播报「我看到你比了 XX」（同手势 5 秒去重；独立窗口已在跨窗口声音仲裁里放行 vision，本地 SAPI 快速通道约 0.5 秒出声） | 实验能力 |
| **实时字幕（对方/电脑说话 → 大字显示）** | 功能中心 →「实时字幕（听障辅助）」打开独立窗口 `captions.html`：可选「💻 电脑声音（网课/视频/会议，Windows 回环采集，真实扬声器外放已实测可用）」或「🎤 麦克风（面对面说话）」，**点窗口内「▶ 开始字幕」才开始采集，不会自动打开麦克风/抓屏幕**；界面有实时收音电平条和「没听到声音」提醒；说话时约每 0.7 秒用当前这一句最近 5 秒音频请求 `/api/voice/asr-partial?captions=1` 显示黄色临时字幕（联网时临时结果优先千问，更快更准；失败回退本地 SenseVoice），停顿约 1 秒或最长 12 秒自动提交整句到 `/api/voice/asr?raw=1`（逐字转写：保留「嗯/好」等口语，不做指令过滤和方言词归一）；后端用 Silero VAD（字幕阈值 0.35，更照顾轻声/演唱）先拦截纯音乐/伴奏/纯噪声片段（不出字、不调用识别），云端返回空文本时不再回退本地以避免幻觉字，前端过滤纯标点与重复拟声词；支持 24–72px 大字、窗口置顶、复制全文、清空；字幕记录只保存在本机（联网识别时当前句音频会发给千问） | 本轮增强（听障辅助，开发测试阶段）。实测纯音乐 6s WAV：整句 292ms 返回空、partial 13ms 返回空；3.5s SAPI 语音整句千问 0.608s、加背景音乐仍准确；千问短句 partial 1.0/1.5/2.0/3.0s 分别 445/363/408/574ms；前端字幕引擎 11 条单测。局限：不是专业助听/速记设备，系统声音回环依赖 Windows 声卡与播放设备；纯音乐/伴奏没有人声不会出字、不能识别歌名（有歌词/人声才转写，歌曲演唱转写准确率低于正常说话，个别字可能听错或漏字）；方言口音、嘈杂环境或多人同时说话仍需人工核对 |

**第三层 · 老年 / 需要便捷的普通用户**

| 能力 | 说明 | 状态 |
|---|---|---|
| 安心模式大字日程 | 极简主页、大字号 | 已实跑 |
| 一句话查票/记账（不用找 App） | 桌宠常驻桌面 | 已实跑 |
| 穿衣/带伞/空气/天黑提醒 | 不说数字，直接给指令 | 本轮补齐 |
| 电脑变慢时给可照做的建议 | 内存/CPU/电量/磁盘 | 本轮新增 |


<!-- AGENT_TEAM:BEGIN（原由 cleaner.py --doc-sync 自动维护；2026-12-28 已按仓库实物压缩口径，若自动同步仍在运行需同步更新其数据源，否则会覆盖本节） -->
<a id="sec-agentteam"></a>
## AgentTeam（开发期工程保障，非用户功能）

AgentTeam 是开发期用 AI 辅助巡检/整理的工程保障手段，不占用户功能叙事。只报仓库内可核对的实物（2026-12-28 核对）：

- `agent-team/skills/` 下有 **18 个 Skill 目录**（ai-trainer、architect、backend、cleaner、computer-function-check、docs-curator、frontend、manager、memory-trainer、optimizer、popup-silent-guard、qa、release、review、security、version-on-start、voice、watchdog）。
- `agent-team/knowledge-base/` 有 5 篇知识库 + README；`agent-team/README.md` 为目录总览。
- 旧的角色/Skill 数字与仓库实物对不上，已删除；编排/守护脚本位于仓库外的 `.trae/agent-team/`，评审在仓库内看不到其本体，故不在此宣称守护周期与自动闭环效果。
- 团队成员分工见 [docs/团队分工.md](docs/团队分工.md)（待团队填写，不以 AgentTeam 代替学生分工）。
<!-- AGENT_TEAM:END -->

<a id="sec-changes"></a>
### 近期主要改动（2026-12）

| 方向 | 改动要点 |
|------|---------|
| 语义记忆 | `agent/local_embedding.py`（BGE-small-zh-v1.5 本地向量，零密钥零联网）优先 + `agent/embedding.py`（智谱 embedding-3）兜底；sqlite-vec 缺失时降级 FTS5 / LIKE |
| 流式语音 | `routes/voice.py` 新增 `/api/voice/ws-stream`；`funasr_streaming.py` 两层引擎；`useRecorder.js` 状态机重写 |
| 工作流 | 录制/回放独立 SQLite；向量语义检索；Agent 工具 `search_workflow` / `run_workflow` |
| 手语与训练 | 静态手势 7 类（张开手掌、拳头、向上指、点赞、拇指向下、剪刀、比心，MediaPipe GestureRecognizer 模型已接通）+ 启发式兜底；序列模型 5 类手语词（你好/再见/谢谢/早上好/休息，30 帧输入，仓库自带模型，样本 200 条、自测准确率 0.7）。静态保持的手势按整段多数表决直接成词（👍→好的、✌️→耶），有动作的序列才交给 5 词模型（运动量闸门，避免静止手型被硬猜成动态词）；手在画面里即时显示当前手势，序列只推主手（修复双手混帧）；手离开摄像头后 0.5 秒自动结算并拼句、可朗读。**均不等同于中国手语**，属演示能力 |
| 语音识别与方言 | **2026-12-29**：本地主 ASR 由 faster-whisper-medium 切到 SenseVoice（`funasr_runtime`，短句实测 0.66–1.00 秒、长句 1.85–1.91 秒、12dB 噪声下仍准确，失败先回退 whisper 再回退 vosk；对比旧 Whisper medium 3 秒语音耗时约 6.9 秒且听错）；部分识别 `/asr-partial` 优先 SenseVoice 再回退 Vosk；在线通道新增千问 Qwen3-ASR-Flash（`ASR_CLOUD=qwen`，实测 0.60–0.65 秒、保留方言词，带熔断与本地降级，开启后音频上传）；`normalize_dialect` 湖北词表补 乌滴/乌地/屋地/屋头→家里 |
| 识物补给 | **2026-12-29**：识物支持商品条形码：`zxing-cpp` 本地解 EAN-13/Code128 等（OpenCV 解不出时兜底二维码），有包装文字时视觉模型口语总结品名，断网降级只报条码数字与提示；前端识物页新增「📊 条形码」标签与摄像头帧识别；`requirements.txt` 追加 `zxing-cpp==3.2.3` |
| 听障实时字幕 | **2026-12-29**：新增独立大字字幕窗口（`captions.html` + `src/captions/`，功能中心入口）：电脑声音回环 / 麦克风二选一、手动点「开始字幕」才采集；**增强**：真实 Windows 回环实测通过；实时收音电平条 + 2.5 秒静音提醒；临时字幕约每 0.7 秒用当前句最近 5 秒音频（联网优先千问、失败回退本地 SenseVoice），停顿约 1 秒或最长 12 秒提交整句，修掉旧版临时字幕带上一句残留和纯标点成句（拉长分段/临时窗口避免歌曲歌词被 6 秒硬切掉尾字）；后端 Silero VAD（字幕阈值 0.35）拦截纯音乐/伴奏（纯音乐 6s 整句 292ms/partial 13ms 返回空，不调用识别），云端返回空文本不再回退本地（避免「TheThe.」等幻觉）；前端过滤纯标点与重复「嗯嗯嗯」拟声词；字号调节/置顶/复制/清空；主进程新增 `display-capture` 权限与 Windows `audio: 'loopback'` 处理 |
| 视觉独立窗口 | 手语识别 / 表情识别 / 识物移到「功能中心」打开的独立窗口（`vision.html` + `electron/main.cjs` 的 `openVisionWindow`）：独立 BrowserWindow、默认 session 拿摄像头授权、后台不降频，识别时主界面照常使用，关掉窗口不影响主程序；再次点菜单复用同一窗口并切换页签。**识物（原扫码读出升级）**：先本地 OpenCV 解二维码（`/api/vision/decode-qr`，摄像头开着时每 700ms 本地轮询、免费），不是二维码再调视觉大模型口语识物（`/api/vision/recognize-object`，需联网），断网退回本地 OCR 读字；电脑端「🖼 选图片识物」/拖入图片，摄像头可「📸 拍当前画面识物」。表情识别修复三处问题（`ImageFormat` 报错 500、表情系数为空、微笑键名错误）+ 人脸框按 cover+镜像对齐、关摄像头清叠加层；**表情与手势识别到时小伴气泡+语音同步播报**（手势 5s 去重、表情 8s 冷却，context 播报不抢小伴回答）；桌宠头像改负外边距居中修复拖不动 |
| 桌宠 | 事件→状态触发 `petTrigger.js`，带持续时间自动回落；新增表情贴图；修复头像被浮动动画覆盖 `translateX(-50%)` 导致偏到窗口右侧、半个身子出窗而拖不动的问题（改为固定负外边距居中，命中框 20px→10px） |
| 稳定性 | 修复读屏润色字段读取、Windows 端口 TIME_WAIT、`.env` 加载路径、后端重启复用 |
| 弹窗治理 | 后台进程无窗口启动；`popup_killer.py` 按完整路径放行声行自身 python |
| 团队沉淀 | `agent-team/skills/` 18 个 Skill 目录与 5 篇知识库（2026-12-28 核对） |
| 离线识物与记忆增强 | **2026-12-29**：识物断网不再直接失败——新增 `calendar_backend/object_detect.py`（YOLOX-nano ONNX，Apache-2.0，模型随包 `models/yolox_nano.onnx`），云端视觉模型不可用时本地给出物品名称、左右方位、远近、画面明暗与主色，并叠加本地 OCR 文字；前端识物页新增「📷 离线识物（本地模型）/ 离线场景」标签。记忆侧：`auto_extract` 覆盖面扩到身高/体重/生日/过敏/忌口/语速/方言/紧急联系人/带关系的电话（疑问句仍不提取），召回改为向量+FTS5 双路合并，`/api/memory/add` 返回真实主键 id |
| 本地语义向量 + 记忆面板修复 | **2026-12-29**：记忆语义召回原本只靠云端智谱 embedding-3，实测该账号欠费（HTTP 429「余额不足或无可用资源包」）导致整条语义腿静默失效、只剩字面匹配（「家在哪儿」捞不到 home=…）。新增 `calendar_backend/agent/local_embedding.py`（BGE-small-zh-v1.5 ONNX int8，24MB 随包分发，内置纯 Python WordPiece 分词、不依赖 tokenizers/transformers），向量存新表 `user_memory_vec_local`（512 维，与云端 2048 维表分开，避免维度混用让查询整条报错），命中按余弦相似度阈值 0.40 + 相对窗口 0.10 过滤无关记忆；新增 `/api/memory/reindex` 与面板「重建向量」按钮。同时修掉「功能中心 → 记忆向量」面板按裸数据解析包装响应，导致「全部记忆」恒空、搜索永远没结果、状态行不显示、添加成功却提示 id=undefined 的问题（新增 `frontend/src/utils/apiEnvelope.js` 与 13 条前端回归测试） |
| 念本地文件（PDF/Word） | **2026-12-29**：`_read_file` 原本对 .pdf/.docx/.doc 一律回「暂时读不了」，而 PyMuPDF / python-docx 早已装在运行时却全仓库没有一行 import——典型「功能当摆设」。新增 `calendar_backend/file_readers.py`：PDF 走 pypdf（BSD-3-Clause）→ PyMuPDF（AGPL-3.0）兜底，扫描件走本地 OCR（最多前 3 页），.docx 按阅读顺序抽段落+表格，真 OLE 的 .doc 如实拒绝并建议另存；`requirements.txt` 补 pypdf / python-docx / PyMuPDF；13 条单测 + 6 个真实中文文档实测（PDF 22 页 / 7376 字 / 0.25–0.79s，docx 最大 27514 字） |
| 屏幕找字（控件树优先） | **2026-12-29**：`list_active_window_controls` 新增 `with_rect`（默认关闭，既有调用方拿到的结构与耗时完全不变；实测默认 12 控件 40ms、带 rect 14 控件 42ms）；`_find_on_screen` 改为控件树优先（纯只读、绝不点击）+ 截屏 OCR 兜底；修掉 DPI 参考系错位——本机进程 DPI 不感知（`GetProcessDpiAwareness=0`），`GetSystemMetrics` 给 1707x1067 逻辑像素而 UIA 坐标是 2560x1600 物理像素，现优先取 UIA 桌面窗口矩形；OCR 一个字都没认出时的文案改诚实；12 条单测 |
| 记忆清洗 / 会话长期记忆 / 航班兜底 / 依赖体检 | **2026-12-29**：记忆抽取清洗（旧正则锚点误抽的 home=「里人克医院」与 3 条 E2E 残留归档进 `user_memory_archive`，真库保留 8 条有效记忆）；会话长期记忆（`agent/session_memory.py` + `chat_message_vec_local` 跨会话检索）；航班状态开放数据兜底（`flight_open.py`，adsbdb / adsb.lol）；新增只读依赖体检 `.trae/agent-team/scripts/dep_audit.py`（源码 import 扫描 + 打包/部署双运行时探测 + `requirements.txt` 比对），并把 pypdf / docx / pymupdf / pywinauto / rapidocr 加进打包闸门 `verify-packaged-runtime.cjs`——漏装即构建失败，不再让功能静默降级 |
| 隐患排查（v36） | **2026-12-29 深夜**：① 会话长期记忆的回填与召回把「只要真实会话」下推到 SQL——原实现按 id 倒序取最近 N 条、再在 Python 里剔测试会话，真库 204 条 user/assistant 里真实只有 11 条且更旧，回填只索引到 4 条（其余被测试会话挤出窗口），「回忆以前」近乎摆设；改后内容 ≥6 字的真实消息全部索引（实测 4→7）并补回归测试。② 巡警 `patrol.py` 的 crash 检查原本只读最后 30 行、窗口里永远是 watchdog 心跳 → 长期假 OK，改为读 800 行并跳过心跳 / GPU 降级行、只看 15 分钟内记录。③ 桌宠拖动诊断（clamp / pet:move / mouse-through）每帧写 crash.log（实测拖 2 秒 400+ 行）改为同类 500ms 节流。④ 打包闸门自检加 `-B`（`-I` 会忽略 PYTHON* 环境变量，`PYTHONDONTWRITEBYTECODE` 不生效），包内不再留 `__pycache__`。⑤ 修掉 `test_next_up.py` 的时间炸弹（22:00 后 +2h 跨午夜，事件被判已过，断言必失败）。⑥ 巡警关键词改为「先剔正常行 + 逐行匹配 + `lock` 收紧」，修掉开机必报的假警：正常启动行 `pet init … size locked 240x320` 里的 locked 会命中 `lock`，每次开机误报一次 WARN 并给后端工程师派单；10 条正反用例实跑全过（真库 4/4 OK）。⑦ v36 已打包部署到 `D:\timeplay\ShengXing` 并验收：包内非运行时 `__pycache__` 0 个、无 `workflow/workflows.db`；部署版 PDF 37 页 / 33,351 字、docx 1,939 字、控件树 + OCR 找字、记忆 8/8 向量覆盖、会话记忆 7 条真实消息全部索引且纯语义召回可用（查「上次说的那个」关键词 0 命中仍靠 sem 0.486 捞回） |
| 离线神经 TTS + 昵称/清理（v37） | **2026-12-29 23:10–23:28**：① `sherpa_onnx 2.0.3` + `onnxruntime 1.32.0` 早已在打包运行时里却从没被后端用过——新增 `calendar_backend/offline_tts.py`（VITS 中文模型 `vits-zh-hf-fanchen-C`：115.65MB ONNX + lexicon/tokens/3 个 fst + jieba dict，18 文件 118.2MB，Apache-2.0 k2-fsa/sherpa-onnx，放 `models/` 不进 git 随包走），插进 `tts.py` 在 edge-tts / DashScope 之后、SAPI 之前当第 3 层：超 80 字 / 缺模型 / 失败自动落 SAPI；实测（2 线程 CPU）首句含加载 1.6–1.96s、12–21 字 0.7–1.6s、68 字 4.87s；新增 `tests/test_offline_tts.py` 9 条单测（含真模型合成）；② 真库 `user_memory` 昵称改为「小泽」并 reindex 8 条（不写死代码：别人装是空库，说「叫我XX」由 `agent/memory.py` 自学习）；③ 清掉两份残留 `calendar.db`（1,163,264B / 946,176B，已移至 `%TEMP%\sx_stray_db_backup`）；④ 打包闸门加 `sherpa_onnx` + `offline_tts.model_files_ok()` 断言。v37 部署验收：部署版 `synthesize_wav` 1.62s / 65,992B RIFF；模拟 edge 失败时 0.71s 走离线合成而非 SAPI；126 字自动跳过离线直落 SAPI |
| 记忆向量修复（v38） | **2026-12-29 23:33–23:45**：交付前排查发现「本地语义向量」在安装版里**整条失效**——`sqlite-vec` 从未写进 `requirements.txt`，打包源 `package-python-runtime/Lib/site-packages/sqlite_vec/` 只剩 `__pycache__`（`__init__.py` 与 `vec0.dll` 丢失），`_query_vec` 直接返回 None，安装版只剩 FTS5 字面匹配；`/api/memory/status` 却仍硬编码上报 `sqlite-vec (cosine)`。修法：① 把 `sqlite_vec` 0.1.9（MIT/Apache）补回打包源并在 `requirements.txt` 钉 `sqlite-vec==0.1.9`；② `agent/memory.py::_query_vec` 增加 numpy 纯 Python 余弦兜底（字段/排序与扩展路径一致），扩展再丢也不静默失效；③ `/api/memory/status` 与 `/api/memory/search` 的 backend 字段改为实测上报；④ 打包闸门新增「`sqlite_vec` 真加载 + 真算一次 `vec_distance_cosine`」；⑤ 删掉 VITS 模型目录里上游自带的 export 脚本（曾被依赖体检当成必需模块 `onnx`/`torch` 报阻断）。新增 `tests/test_memory_vec_fallback.py` 6 条。全量 **1055 passed / 85.23s**；`dep_audit` 阻断 0 警告 0；v38 已打包部署：包内 `vec0.dll` 就位、闸门 PASS 含「记忆向量(sqlite-vec 真加载+余弦)」，部署版 `/api/memory/status` backend=`sqlite-vec (cosine)`、`/api/memory/search`「我喜欢坐什么样的位置」→ `preference/seat=靠窗` sim 0.5364、「我叫什么名字」→ `nickname=小泽` 0.4622 / `name=龙泽俊` 0.4551，`backend.log` 不再刷 sqlite-vec 不可用，巡警 4/4 OK |
| 唤醒门限修复（v39） | **2026-12-30 00:15–00:32**：补测唤醒时，39 条 TTS 样本里唯一漏网的是「小伴，明天下午三点提醒我开会」（VITS 女声 1.0 语速、逗号停顿）——门限 0.15 下连续 3 次 0 命中，逐档扫描其 KWS 得分落在 0.12~0.15（0.12 起即命中）。把 `useWakeWord.js` 的 `KWS_THRESHOLD` 从 0.15 降到 **0.10** 留余量，`useWakeWord.test.js` 新增断言锁死 0.10。复验（与前端同款 gain=2.0 + tanh）：**正例 21/21 全命中**（含五种语速的该句、导航/火车票/天气/双唤醒/小小伴），**负例 18/18 零误触**（小王/小李/小朋友/小心/小编/小兵/小声/伙伴/办法等；0.06 门限下仍 0 误触）。vitest 全量 39 文件 416 passed（23.60s）；v39 打包部署：闸门 PASS（asar 与 dist 逐字节一致），后端 pid 3328、`/api/health` ok，启动日志 spotter ready + 麦克风阵列 + tracks=1，巡警 4/4 OK |
| 流式气泡 + 读屏/识屏 + 统一选屏 + 语音确认（v40） | **2026-12-30 00:33–01:57**：① **流式气泡**：桌宠回复改走 `/api/agent/chat/stream`（SSE，新增 `src/pet/chatStream.js` + 10 条单测），首个增量即展示、后续 ≥80ms 节流刷新，完成后用完整回复统一朗读；取消/中断保留已出部分，仅网络异常或 `code=http` 回退非流式。② **读屏改真读完**：`/api/vision/read-screen` 加 `mode=full`（本地 OCR 全文上限 1500 字，超出截断提示；无 OCR 走视觉模型全文朗读）。③ **新增小伴识屏**：`/api/vision/recognize-screen`（视觉模型→本地场景+OCR→仅 OCR→503 如实报错），说出屏幕上是什么软件/界面/画面，气泡+语音播报。④ **统一选屏**：新增独立选屏器窗口（`picker.html` + `src/picker/main.js`），截屏/录屏/读屏/识屏点菜单或快捷项后都先选「整个屏幕（主屏幕）/扩展屏/某个窗口」，Esc 取消不执行；选中来源按物理像素取图（窗口封顶 2560×1600），所选窗口已关闭时如实提示重选。⑤ **语音唤醒+确认**：`utils/screenCommands.js` 解析读屏/识屏/截屏/录屏/停止录屏与全屏/窗口范围；说不清操作（「看看屏幕」）先追问读屏还是识屏，缺范围追问全屏/窗口，再复述确认「可以吗」得到肯定答复才执行（最多重试 3 次，可取消）。⑥ 测试：后端 `test_vision_screen_features.py` 11 条、前端 `screenCommands` 33 条、`chatStream` 10 条、`screenRecorder` +2 条；全量 pytest **1064 passed / 85.24s**（71 个 `test_*.py`）、vitest `src+electron/pet` **45 文件 / 552 passed / 20.86s**（其中 `src` 41 文件 / 459 passed）、Electron **10 文件 / 65 passed**。⑦ **端到端实测**（部署版 v40b，mock TTS/视觉/LLM 零付费调用）：桌宠语音/菜单 15 项 + 选屏器/录屏 6 项全 PASS——选主屏/选窗口截图各生成有效 PNG、识屏 Esc 取消不调接口、语音识屏先复述确认再执行、模糊指令先追问、读屏先问范围再确认且请求 `mode=full`、流式气泡 5 段中间态且首段比全文早 3.2s、录屏开始→停止生成有效 webm；另实测选中瞬时关闭的通知窗口时如实回复「所选窗口已经关闭，请重新选择。」⑧ **E2E 抓到并修掉一个真 bug**：`pickCaptureSource()` 引用了函数作用域外的 `DIST` 报 `ReferenceError: DIST is not defined`，导致选屏器打不开；改为 `path.join(__dirname, '..', 'dist', 'picker.html')` 后重打包 v40b（`声行安装程序.exe` 1,373,920,533B / 01:52）重新部署复测全过；部署实例主进程 pid 4012 / 后端 pid 50580、`/api/health` ok、spotter ready + 麦克风 tracks=1、巡警 4/4 OK。说明：本轮所有 E2E 均 mock TTS/视觉模型/LLM 避免付费，真实视觉模型输出质量与真人喊「小伴」唤醒仍需小泽现场确认 |
| 最终测试 + 作品介绍页/目录 + 打包（v41） | **2026-12-30 02:05–02:20**：交付前收尾：① 全量复跑：pytest **1064 passed / 82.68s**、vitest `src` **41 文件 / 459 passed / 24.77s**、`src+electron/pet` **45 文件 / 552 passed / 21.59s**、Electron **65/65**；② 应用内「作品介绍」页（`frontend/src/components/ProjectIntro.vue`）更新到 v40 口径：hero 补流式气泡/小伴识屏/四功能先选屏+语音确认，近期改动表加 v40 行，新增 3 张亮点卡（N 读屏完整朗读+小伴识屏、O 四功能选屏+语音追问确认、P 流式气泡），验证数据改 1064/459/552/65 与本轮实跑耗时，桌宠右键菜单、语音指令、离线边界的读屏/识屏/选屏器条目同步；③ README 新增「## 目录」（14 条锚点链接，已脚本核对 14/14 一一对应无缺漏），项目结构补 `picker.html/src/picker` 与 docs 说明；④ 重新 `vite build`（exit 0，12.99s）并打包 v41（exit 0）：`声行安装程序.exe` **1,373,922,816B / 02:15:55**、`app.asar` **117,266,536B / 02:12:51**，闸门 `[frontend-verify] PASS`（`asar.dist-matches-build` 47 文件逐字节一致）+ `[runtime-verify] PASS`；⑤ 部署到 `D:\timeplay\ShengXing`（robocopy 复制 76 文件 0 失败），部署版 `app.asar` 与包内哈希一致；CDP 实测打包后的「作品介绍」页：点击顶栏「作品介绍」正常渲染（正文 21985 字，含 N/O/P 三张新亮点卡与右键菜单/语音新条目，无 1055/416 passed/63/63/截取当前屏幕 残留，无运行时异常），README 目录 14 链接全部命中锚点 |

> 细节与踩坑记录见 `agent-team/knowledge-base/`。

<a id="sec-tech"></a>
## 技术栈

| 层 | 技术 |
|----|------|
| 桌面壳 | Electron ^45.6.1（`frontend/package.json`，2026-12-28 核对） |
| 前端 | Vue ^3.4 + Vite ^6 + Pinia ^2.2（同上） |
| 后端 | FastAPI + Python（依赖见 `calendar_backend/requirements.txt`） |
| 唤醒/ASR | Sherpa-ONNX 本地唤醒；识别多通道：默认本地 SenseVoice（funasr，失败回退 faster-whisper → Vosk）；可选 `ASR_CLOUD=qwen` 千问 Qwen3-ASR-Flash 在线通道（带熔断，失败回退本地），以 `.env` 配置为准 |
| TTS | edge-tts（XiaoxiaoNeural 女声） |
| LLM | 智谱 GLM / DeepSeek / 通义千问 |
| 数据库 | SQLite；voice_metrics 614 条为开发者日常使用记录（文档自述，非目标用户试用证据） |
| 文档解析 | pypdf 7.4.2（BSD-3-Clause）读 PDF 文字层；python-docx 1.2.0（MIT）读 .docx；PyMuPDF 2.2（**AGPL-3.0 或 Artifex 商业许可**，仅作 pypdf 失败时的兜底） |
| 屏幕控件树 | pywinauto 0.6.8（BSD-3-Clause）UIA 后端，只读枚举控件与矩形；本地 OCR 用 rapidocr-onnxruntime 1.4.4（Apache-2.0） |

<a id="sec-structure"></a>
## 项目结构

```
TimePlay/
├── README.md / 项目解说文稿.md
├── docs/                  # 设计文档、本轮优化记录（本轮优化-20261228.md）、测试与已知失败、参赛材料
├── agent-team/            # 开发期工程保障：skills/（18 个目录）+ knowledge-base/（5 篇 + README）
├── assets/                # 应用图标（app-icon.ico/png/jpg 等 4 个文件）
├── test-regression.ps1    # 回归脚本：后端 pytest + 前端 vitest + Electron node:test
│
├── frontend/              # Electron + Vue 3 前端
│   ├── picker.html        # 选屏器独立窗口页面（截屏/录屏/读屏/识屏选全屏或窗口）
│   ├── electron/          # 主进程 main.cjs 等 + 10 个 *.test.cjs
│   ├── src/               # App.vue、components/、pet/、picker/、composables/、stores/、api/、config/、db/、utils/、assets/
│   ├── public/            # 唤醒词模型等静态资源
│   └── package.json       # 脚本：dev / build / electron / test / test:electron / dist:win
│
└── calendar_backend/      # FastAPI 后端（扁平结构，无 app/、无 services/）
    ├── main.py            # FastAPI 入口（uvicorn main:app）
    ├── config.py / db.py / crud.py 等根目录模块
    ├── routes/            # 16 个路由模块（events/agent/voice/agenda/flights/vision/workflow/sign/face/memory/news/stats/llm/stations/sse/tts）
    ├── agent/             # Agent 核心（agent.py、tools.py、llm.py、embedding.py 等）
    ├── agenda/            # 行程/查票编排
    ├── workflow/ / utils/ # 工作流与工具
    ├── training/          # 手语等训练脚本（实验）
    ├── models/ / funasr_runtime/  # 本地语音模型（体积大，见装机口径）
    ├── tests/             # 71 个 test_*.py + conftest.py（2026-12-30 实数）
    └── requirements.txt
```

> AgentTeam 编排/守护脚本在仓库外的 `.trae/agent-team/`，不在本仓库内；仓库内只有 `agent-team/` 的 Skill 与知识库。

<a id="sec-tests"></a>
## 测试状态（统一口径，2026-12-30）

只留一个口径：以可复现命令的最近一次实跑为准。**2026-12-30 凌晨（v40）pytest 1064 passed（82.68s，71 个 `test_*.py`）、vitest `src` 41 文件 459 passed（24.77s）、`src+electron/pet` 45 文件 552 passed（21.59s）、Electron 10 文件 65 passed；合计 1588 个用例 0 失败**（旧文档中互相矛盾的通过数已删除，不再引用）。

| 套件 | 文件数（2026-12-30 实数） | 复现命令 | 最近实跑结果 |
|---|---|---|---|
| pytest 后端 | `calendar_backend/tests/` 71 个 `test_*.py` + `conftest.py` | 在 `calendar_backend/` 下 `.venv\Scripts\python -m pytest -q` | **2026-12-30 凌晨 v41 收尾在 Windows 本机实跑：1064 passed，0 failed，1 warning（82.68s）**；那 1 条 warning 是 pywinauto 的 STA COM 线程提示，不影响结果（较 v39 的 1055 新增 `test_vision_screen_features.py` 11 条：读屏 full/识屏/降级分支） |
| vitest 前端 | `frontend/src/` 41 个测试文件；连同 `electron/pet/` 共 45 个 | 在 `frontend/` 下 `npm test`（`vitest run src`）；四套用 `npm run test:all`（`vitest run src electron/pet/` + Electron） | **2026-12-30 凌晨 v41 收尾在 Windows 本机实跑：`src` 41 文件 / 459 passed（24.77s）；`src+electron/pet` 45 文件 / 552 passed（21.59s），0 失败**；新增 `chatStream.test.js` 10 条、`screenCommands.test.js` 33 条 |
| Electron 桌面壳 | `frontend/electron/` 10 个 `*.test.cjs` | 在 `frontend/` 下 `npm run test:electron`（即 `node --test electron/*.test.cjs`） | **2026-12-30 凌晨 v41 收尾在 Windows（本机）实跑：65 用例全过、0 失败、0 跳过**（Node v22.23.2，逐文件传入 10 个 `*.test.cjs`；较 v39 的 63 新增 `screenRecorder.test.cjs` 2 条选源用例）。此前 Linux（VM）实跑的 38 用例 36 过 2 败属平台性质（微信/QQ 路径拼接用宿主 `path`、`screenRecorder` 顶层 `require('electron')` 脱离 Electron 时报错），Windows 下不出现 |

一键回归：仓库根目录 `.\test-regression.ps1`（串联以上三套；注意它不跑 `electron/pet/` 下的测试文件）。

其他记录口径：voice_metrics 614 条是**开发者日常使用记录**（11 天累积，文档自述），不是视障/老年目标用户的试用或对照实验结果；目标用户真人试用与同任务定量对照实验尚待补做。

<a id="sec-quickstart"></a>
## 快速开始（Windows，照抄可跑）

### 后端

```powershell
cd calendar_backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

注意入口是 `main:app`（`calendar_backend/main.py`）。API 文档：http://127.0.0.1:8000/docs 。

### 前端 / 桌面端（另开终端）

```powershell
cd frontend
npm install
npm run build
npm run electron
```

只调前端页面时可用 `npm run dev`（Vite 开发服务器）。打包 Windows 版：`npm run dist:win`（产物目录以 `frontend/electron-builder.yml` 为准）。

<a id="sec-keys"></a>
### 密钥配置（家人装机时完成）

API 密钥不在仓库/安装包里，需自备。安装版从 `%APPDATA%\声行\.env` 读取，开发态按后端配置读取 `.env`；常用键名：

```ini
ZHIPU_API_KEY=xxx
DEEPSEEK_API_KEY=xxx
QWEN_API_KEY=xxx
AMAP_WEB_KEY=xxx
```

没有密钥时在线识别/大模型/联网查询不可用，降级为本地识别与规则兜底。首次启动可能需联网下载依赖/本地语音模型，体积与耗时见上「装机口径」。

<a id="sec-boundary"></a>
## 设计边界（诚实声明）

声行是**场景化试点**，不是完整无障碍读屏器，目标人群收窄为**视障者与老年人**（双手不便者可兼顾，非主人群）：

- ❌ 不替代 Windows 讲述人 / VoiceOver
- ❌ 手语识别仅支持有限静态手势（演示口径 7 类左右）+ 5 个演示手语词（你好/再见/谢谢/早上好/休息，模型自带、样本仅 200 条），**不能替代中国手语翻译，也尚未为聋哑人解决沟通问题**
- ❌ 桌宠表情联动可用，但"识别用户表情"仍属实验；生产链路没有本地微调模型
- ❌ 不声称已落地社区或获得政策背书
- ❌ 尚无视障/老年目标用户的真人试用与对照实验（voice_metrics 614 条为开发者日常使用记录）；定量对照实验待真人试用时补做
- ❌ 无手机端、不做连续步行/室内导航与避障；路上场景用手机，声行负责出门前规划与在家日程
- ⚠️ 需求背景的人口数字（旧材料中的占比/人数）无出处，已不在本文引用；待补可核查出处与年份后再写回
- ❌ 不直接购票支付（只做查询和页面入口）
- ⚠️ 实时航班走飞猪/飞常准外部 API，不承诺第三方接口稳定性；余票查询受 12306 cookie 时效影响
- ⚠️ 航班状态开放数据兜底（adsbdb / adsb.lol）同样是第三方公开接口，不承诺稳定性；查不到时如实说「没查到实时位置」，不编造状态
- ⚠️ 念 PDF/Word 的边界：扫描件 PDF 只用本地 OCR 读前 3 页（再多会明显拖慢），加密 / 损坏 / 老式 `.doc` 如实说读不了的原因，不猜内容
- ⚠️ 屏幕找字只读不点击：控件树与截屏 OCR 都看过仍没找到时如实说没找到，不会「猜一个位置」，更不会替用户点下去
- ✅ 车站/机场数据有本地快照文件（`stations_snapshot.json` 等）作联网失败时降级；自动化测试按上表命令可复现

<a id="sec-license"></a>
## License

本项目为挑战杯参赛作品，暂不开放商用。

随包分发的第三方组件许可（2026-12-29 按包内元数据核对，如实标注）：pypdf 7.4.2 — BSD-3-Clause；python-docx 1.2.0 — MIT；PyMuPDF 2.2 — **AGPL-3.0 或 Artifex 商业许可**（仅作 PDF 解析兜底，未修改其源码）；pywinauto 0.6.8 — BSD-3-Clause；rapidocr-onnxruntime 1.4.4 — Apache-2.0；YOLOX-nano 离线识物模型 — Apache-2.0。其余依赖见 `calendar_backend/requirements.txt`。

---

> **挑战杯 B 类 · 科技发明制作** · 2026-12 · 大一学生 + AI 协作完成
