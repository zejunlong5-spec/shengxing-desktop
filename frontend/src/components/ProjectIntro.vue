<template>
  <div class="intro-page">
    <!-- ── 作品信息 ─────────────────────────────────────────── -->
    <section class="intro-hero">
      <div class="hero-badge">{{ p.competition }} · {{ p.stage }}</div>
      <h2 class="hero-title">{{ p.name }}</h2>
      <p class="hero-slogan">{{ p.slogan }}</p>
      <div class="hero-highlight">
        <span>🪟 桌面宠物「小伴」常驻桌面</span>
        <span>🎙️ 唤醒模型离线运行 · 效果受麦克风与环境影响</span>
        <span>🗓️ 语音管日程 · 新增、修改、删除先确认再保存</span>
        <span>🚆 查车票、航班与天气 · 结果以第三方服务为准</span>
        <span>🧠 语义记忆 · 自动提取偏好 · 向量 + 关键词双路召回</span>
        <span>🗣️ 流式语音识别 · FunASR 实时转写 · 多引擎降级</span>
        <span>💻 电脑控制 · 打开应用 / 音量媒体 / UIAutomation 精准点击</span>
        <span>📸 右键桌宠截屏 / 录屏 · 先选全屏或窗口 · 自动存入图片与视频文件夹</span>
        <span>💬 流式气泡 · 边生成边显示，整段完成再统一朗读</span>
        <span>🖼️ 小伴识屏 · 说出屏幕上是什么软件 / 界面 / 画面（与「读屏」全文朗读分开）</span>
        <span>🪟 截屏 / 录屏 / 读屏 / 识屏统一先选全屏或窗口 · 语音没说清先追问、确认后才执行</span>
        <span>♿ 语音辅助 · 减少看屏与手动操作</span>
        <span>🔍 屏幕找字 · 说出「确定」按钮在屏幕哪个方位</span>
        <span>🧭 无障碍设施搜索 · 无障碍卫生间/电梯真实 POI</span>
        <span>🌫️ 实时空气 / 日落回家提醒 / 穿衣建议</span>
        <span>🗒️ 出门前一站式简报 · 一句话说清穿什么、带不带伞、几个日程</span>
        <span>📄 念文件（含 PDF / Word）/ 找文件 / 下一件事还有多久</span>
        <span>🪟 视觉识别独立窗口 · 手语 / 表情 / 识物不占主界面</span>
      </div>
      <div class="hero-tags">
        <el-tag effect="dark" type="primary">{{ p.category }}</el-tag>
        <el-tag effect="plain">{{ p.field }}</el-tag>
        <el-tag effect="plain" type="success">具备演示条件，需提前检查</el-tag>
      </div>
      <div class="hero-meta">
        <span><em>申报单位</em>{{ p.school }}</span>
        <span><em>团队成员</em>{{ p.team }}</span>
        <span><em>指导教师</em>{{ p.advisors }}</span>
      </div>
    </section>

    <!-- ── 01 项目背景 ──────────────────────────────────────── -->
    <section class="intro-block">
      <h3><span>01</span>项目背景与要解决的问题</h3>
      <p class="block-text">
        日程分散在聊天记录、纸质便签和多个 App 中，记录门槛高、提醒易遗漏；临时出行还要在日历、
        地图、购票平台之间反复切换。通用 AI 能回答出行问题，但本作品重点补足本机日程、白名单电脑控制、
        网页朗读和桌宠语音入口，让视障与双手被占用的用户少切换、少记操作。
        作品以语音交互为入口，尝试把查票、购票页面引导、天气、地图网页导航与日程确认衔接起来；
        具体环节能否完成取决于识别、网络、Key、定位和第三方服务。桌面宠物「小伴」常驻屏幕，可在唤醒成功后开始对话。
        购票、支付仍由用户在官方或第三方页面完成，应用不直接下单，也不保证每次自动完成全部出行步骤。
      </p>
      <div class="pain-grid">
        <div class="pain-card" v-for="item in pains" :key="item.title">
          <div class="pain-icon">{{ item.icon }}</div>
          <strong>{{ item.title }}</strong>
          <p>{{ item.desc }}</p>
        </div>
      </div>
      <div class="audience-grid">
        <div class="audience-card" v-for="item in audiences" :key="item.title">
          <strong>{{ item.title }}</strong>
          <p>{{ item.desc }}</p>
        </div>
      </div>
      <p class="block-note">
        需求背景：我国 60 岁及以上人口占 23.0%，残疾人约 8500 万（该数不能等同于视障人数）。本作品响应智慧助老与无障碍方向，
        仅为场景化试点，不代表获得规划背书或立项；不声称国内外首创或全面优于通用 AI/Agent。
      </p>
    </section>

    <!-- ── 02 系统架构 ──────────────────────────────────────── -->
    <section class="intro-block">
      <h3><span>02</span>系统架构与技术路线</h3>
      <div class="arch">
        <div class="arch-row" v-for="layer in archLayers" :key="layer.name">
          <div class="arch-name">{{ layer.name }}</div>
          <div class="arch-items">
            <span v-for="item in layer.items" :key="item">{{ item }}</span>
          </div>
        </div>
      </div>
      <p class="block-note">
        桌面端基于 Electron，桌面宠物「小伴」是透明置顶小窗，透明区域可鼠标穿透，头像与菜单仍可交互，支持拖动、表情和右键菜单；
        唤醒词「小伴」由前端 Sherpa-ONNX WASM 模型离线运行，但是否能在具体设备上稳定唤醒仍取决于麦克风、环境噪声和模型加载状态；
        语音识别默认采用本地 SenseVoice（funasr，失败先回退 faster-whisper 再回退 Vosk；也可配置 `ASR_CLOUD=qwen` 千问 Qwen3-ASR-Flash 或智谱在线通道，开启在线通道后语音会上传，失败按策略回退本地），在线 edge-tts 失败后可按策略使用本地 SAPI 兜底，语义解析采用 LLM 主路径并以规则引擎兜底；
        音频与后端进程带看门狗和恢复策略，但不保证所有设备故障都能恢复。仅断外网且本机后端正常时，日程查看与手动编辑、明确的高频语音新增/查询及本地识别具备继续运行的条件；云端能力按实际网络与配置降级。
      </p>
    </section>

    <!-- ── 03 创新点 ────────────────────────────────────────── -->
    <section class="intro-block">
      <h3><span>03</span>核心亮点 · 与通用 AI 的差距</h3>
      <div class="feature-grid">
        <div class="feature-card" v-for="item in features" :key="item.title">
          <div class="feature-index">{{ item.index }}</div>
          <strong>{{ item.title }}</strong>
          <p>{{ item.desc }}</p>
        </div>
      </div>
    </section>

    <!-- ── 03b AgentTeam 协作运维（让声行能自己维护自己） ─────── -->
    <section class="intro-block">
      <h3><span>🧑‍🤝‍🧑</span>{{ agentTeamOverview.title }}</h3>
      <p class="block-text">{{ agentTeamOverview.desc }}</p>
      <p class="block-note">
        AgentTeam 是声行的<strong>工程保障层</strong>而非面向用户的功能：让桌面应用在用户不感知的情况下保持后端健康、无弹窗打扰、版本同步和回归通过。
        所有守护进程均为 pythonw.exe 无窗口启动，弹窗治理有路径白名单覆盖声行自身进程；角色 Skill 与知识库真实存放在仓库
        <code>agent-team/</code> 目录，随代码版本管理；<strong>不随安装包分发</strong>（安装包只含后端、前端与 Python 运行时），编排与守护脚本本身位于仓库外的 <code>.trae/agent-team/</code>。
      </p>

      <div class="shortcut-group">
        <h4>{{ agentTeamRoles.length }} 角色分工（由常驻守护每 60s 一轮调度，默认只读：不改数据库、不杀声行进程；整理目录、文档同步、git 推送等写操作由 <code>SHENGXING_TEAM_ALLOW_WRITE</code> 开关控制，交付冻结期关闭；每个角色的 Skill 与知识库真实存放在仓库 <code>agent-team/skills/&lt;角色&gt;/SKILL.md</code> 与 <code>agent-team/knowledge-base/</code>）</h4>
        <table class="shortcut-table">
          <thead>
            <tr><th class="sc-key">角色</th><th class="sc-role">定位</th><th class="sc-desc">具体职责 / 产出</th></tr>
          </thead>
          <tbody>
            <tr v-for="r in agentTeamRoles" :key="r.name">
              <td class="sc-key">{{ r.name }}</td>
              <td class="sc-role">{{ r.role }}</td>
              <td class="sc-desc">{{ r.duty }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="shortcut-group">
        <h4>守护调度周期（按轮次触发；需后端的探测/QA/E2E 在声行未运行时跳过；整理目录、文档同步与 git 推送属写操作，由 <code>SHENGXING_TEAM_ALLOW_WRITE</code> 控制，交付冻结期显示为 SKIP）</h4>
        <table class="shortcut-table">
          <thead>
            <tr><th class="sc-key">触发</th><th class="sc-desc">任务</th></tr>
          </thead>
          <tbody>
            <tr v-for="s in agentTeamSchedule" :key="s.every">
              <td class="sc-key">{{ s.every }}</td>
              <td class="sc-desc">{{ s.task }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <p class="block-note">
        协作产出写入位置：角色状态 → <code>%APPDATA%\声行\team_live_status.md</code>，守护日志 →
        <code>team_daemon.log</code>，异常派单 → <code>role_inbox/&lt;角色&gt;.jsonl</code>，事件流 →
        <code>team_events.jsonl</code>，Git 改进先进 <code>patch_queue</code>（声行重启后应用）。
        编排脚本与角色 Skill 内置于应用资源目录，随声行一同打包发布。
      </p>
    </section>

    <!-- ── 03c 近期改动与能力边界（诚实声明） ─────────────────── -->
    <section class="intro-block">
      <h3><span>🧾</span>近期改动与能力边界</h3>
      <div class="shortcut-group">
        <h4>近期主要改动（简表，细节见仓库 <code>agent-team/knowledge-base/02-recent-changes.md</code>）</h4>
        <table class="shortcut-table">
          <thead>
            <tr><th class="sc-key">方向</th><th class="sc-desc">改动要点</th></tr>
          </thead>
          <tbody>
            <tr><td class="sc-key">语义记忆</td><td class="sc-desc">智谱 embedding-3 向量 + sqlite-vec 向量表，与 FTS5 / LIKE 融合召回（2026-12-29 起改为<strong>向量 + FTS5 双路合并去重</strong>，字面命中不再被向量结果挤掉）；自动提取覆盖面扩到身高/体重/生日/过敏/忌口/语速/方言/紧急联系人与带关系的电话；依赖缺失时自动降级，不阻塞启动；2026-12-29 新增<strong>会话长期记忆</strong>（跨会话检索历史对话，向量存 <code>chat_message_vec_local</code>），并清洗掉旧正则误抽与测试残留（真库保留 8 条有效记忆，垃圾值归档进 <code>user_memory_archive</code>）</td></tr>
            <tr><td class="sc-key">流式语音</td><td class="sc-desc">新增 WebSocket 流式 ASR（FunASR 两层引擎，失败回退批处理）；录音状态机重写，保留停止短语与 VAD 自动停</td></tr>
            <tr><td class="sc-key">工作流</td><td class="sc-desc">录制与回放（独立 SQLite），支持向量检索；Agent 可检索并执行已录制工作流</td></tr>
            <tr><td class="sc-key">桌宠与读屏</td><td class="sc-desc">事件触发桌宠状态并自动回落；修复读屏润色读取响应字段错误；修复后端重启端口占用与 .env 加载路径</td></tr>
            <tr><td class="sc-key">流式气泡 · 识屏 · 统一选屏（v40）</td><td class="sc-desc">桌宠回复改走 SSE 流式接口 <code>/api/agent/chat/stream</code>，气泡边生成边刷新（≥80ms 节流），首个增量即显示，整段完成后再用完整回复统一朗读；取消/中断保留已显示的部分，仅网络异常或服务端明确 http 错误才回退非流式避免工具副作用重复。「读屏」改为完整模式 <code>mode=full</code>：本地 OCR 全文（上限 1500 字，超出截断并提示），无 OCR 时走视觉模型全文。新增「小伴识屏」<code>/api/vision/recognize-screen</code>：视觉模型 → 本地场景检测+OCR → 仅 OCR 三层降级，全失败才如实报错，说出屏幕上是什么软件/界面/画面。截屏、录屏、读屏、识屏点击后统一弹出独立选屏器（主屏/扩展屏/各窗口缩略图+图标+名称，主屏排第一并标「主屏幕」，Esc 或取消不执行，不列出小伴与选屏器自己）。语音唤醒时没说清操作（如「看看屏幕」）先追问读屏还是识屏，没说清全屏还是窗口先追问范围，再复述「我这就……可以吗？」得到肯定答复才执行（最多重试 3 次，可取消）；所选窗口中途关闭会如实提示「所选窗口已经关闭，请重新选择」</td></tr>
            <tr><td class="sc-key">体验治理</td><td class="sc-desc">后台进程统一无窗口启动；弹窗巡检按完整路径放行声行自身进程，避免误杀导致重启循环</td></tr>
            <tr><td class="sc-key">视觉独立窗口</td><td class="sc-desc">手语识别、表情识别、识物（原扫码读出升级）统一放到「功能中心」打开的独立窗口（vision.html）：识别时主界面照常使用，关掉窗口不影响主程序，再次点菜单复用同一窗口并切页签；识物先本地 OpenCV 解二维码（不联网），不是二维码再调视觉大模型用口语说出是什么（需联网，断网退回本地 OCR 读字），电脑端支持「🖼 选图片识物」/拖入图片、摄像头「📸 拍当前画面识物」；表情识别修复 mediapipe 无法识别问题（接口 500、表情系数为空、微笑键名错误），人脸框/关键点与镜像预览按 cover 换算对齐、停止摄像头清空叠加层，面板显示引擎状态；表情/手势识别到时小伴气泡 + 语音同步播报，桌宠头像修复偏移拖不动</td></tr>
            <tr><td class="sc-key">语音识别与方言</td><td class="sc-desc">本地主 ASR 由 faster-whisper-medium 切到 SenseVoice（funasr_runtime，实测短句 0.66–1.00 秒、长句 1.85–1.91 秒、12dB 噪声下仍准确，失败回退 whisper → vosk）；部分识别优先 SenseVoice 再回退 Vosk；在线通道新增千问 Qwen3-ASR-Flash（`ASR_CLOUD=qwen`，实测 0.60–0.65 秒、保留方言词，带熔断与本地降级，开启后音频上传）；湖北词表补 乌滴/乌地/屋地/屋头→家里</td></tr>
            <tr><td class="sc-key">识物支持条形码</td><td class="sc-desc">识物新增商品条形码：`zxing-cpp` 本地解 EAN-13 / Code128 等（不联网；OpenCV 解不出时兜底二维码），有包装可读文字时再调视觉大模型口语总结品名（需联网），断网仅报条码数字并提示靠近拍包装正面；前端识物页新增「📊 条形码」标签与摄像头帧识别</td></tr>
            <tr><td class="sc-key">离线识物与记忆增强</td><td class="sc-desc">识物在断网或没配视觉模型密钥时不再直接失败：新增本地 YOLOX-nano ONNX 离线识物（<code>calendar_backend/object_detect.py</code>，Apache-2.0，模型随包分发，CPU 约 20ms/帧、零密钥零联网），说出物品名称、左右方位、远近、画面明暗与主色，并叠加本地 OCR 读出的文字；前端识物页新增「📷 离线识物（本地模型）/ 离线场景」标签。记忆侧：自动提取覆盖面扩大，召回改为向量 + FTS5 双路合并，<code>/api/memory/add</code> 返回真实主键 id</td></tr>
            <tr><td class="sc-key">听障实时字幕</td><td class="sc-desc">独立大字字幕窗口（captions.html，功能中心入口）：可选「电脑声音回环（Windows 网课/视频/会议）」或「麦克风（面对面）」，<strong>点窗口内「开始字幕」才开始采集，不自动打开麦克风或抓屏</strong>；界面有实时收音电平条和「没听到声音」提醒；说话时约每 0.7 秒用当前这一句最近 5 秒音频显示临时字幕（联网时临时结果优先千问，更快更准），停顿约 1 秒或最长 12 秒提交整句 `/api/voice/asr?raw=1` 逐字转写（保留「嗯/好」等口语，不做指令过滤）；后端用 Silero VAD（字幕阈值 0.35，更照顾轻声/演唱）拦截纯音乐/伴奏无人声片段（不出字、不调用识别），云端返回空文本时不再回退本地以免产生幻觉字；前端过滤纯标点与重复拟声词；支持 24–72px 大字、置顶、复制全文、清空，字幕记录只保存在本机（联网识别时当前句音频会发给千问）</td></tr>
            <tr><td class="sc-key">AgentTeam</td><td class="sc-desc">18 个角色的 Skill 与知识库以真实文件落地在仓库 <code>agent-team/</code>，随代码版本管理</td></tr>
          </tbody>
        </table>
      </div>
      <p class="block-note">
        <strong>能力边界：</strong>手语识别目前支持 MediaPipe 静态手势 7 类（张开手掌、拳头、向上指、点赞、拇指向下、剪刀、比心）+ 启发式兜底，以及仓库自带的 5 个演示手语词序列模型（你好 / 再见 / 谢谢 / 早上好 / 休息，30 帧输入，样本 200 条、自测准确率 0.7）。静态保持的手势按整段多数表决直接成词（👍→好的、✌️→耶 等），有动作的序列才交给 5 词模型；手在画面里时即时显示当前手势，手离开摄像头 0.5 秒后自动结算拼句、可朗读。仍在测试与数据积累阶段，
        <strong>不能替代中国手语翻译，也尚未为聋哑人解决沟通问题</strong>；手语识别、表情识别、识物和听障实时字幕都在「功能中心」打开的独立窗口里运行（不影响主界面继续使用）；识物先本地解二维码/商品条形码（条码数字本地解码，包装品名总结需联网），非码内容交给视觉大模型描述，断网或无密钥时改用本地 YOLOX 模型给出物品/方位/远近/明暗/主色（<strong>只能识别 COCO 80 类常见物品，不认识具体品牌、型号和药品名</strong>），<strong>破损、严重反光或低清晰度的码不保证识别，识物结果需本人核对</strong>；听障实时字幕为开发测试阶段辅助功能，<strong>不是专业助听/速记设备</strong>，系统声音回环依赖 Windows 声卡与播放设备；纯音乐/伴奏没有人声时不会出字，也不能识别歌名（有歌词/人声才转写，歌曲演唱的转写准确率低于正常说话，个别字可能听错或漏字），方言口音、嘈杂环境或多人同时说话时仍需人工核对；桌宠表情联动可用，但"识别用户表情/手势"仍属实验；
        生产链路没有本地微调模型。当前主要受众是<strong>老年人、视障人士，以及希望更省事地完成日常事务的人</strong>。读屏/识屏依赖所选窗口的实际内容：读屏完整模式最多读 1500 字（超出截断并提示），本地 OCR 没认出文字时才调在线视觉模型；识屏优先在线视觉模型，失败降级为本地场景检测+OCR / 仅 OCR，结果可能出错需本人核对；选屏器不列出小伴自己与选屏器窗口，所选窗口中途关闭会如实提示重选。
      </p>
    </section>

    <!-- ── 04 成果量化 ──────────────────────────────────────── -->
    <section class="intro-block">
      <div class="block-head">
        <h3><span>04</span>测试结果与实时成果数据</h3>
        <div class="block-actions">
          <el-button size="small" type="primary" @click="statsVisible = true">打开实时大屏</el-button>
          <el-button size="small" :loading="loading" @click="loadStats">刷新数据</el-button>
        </div>
      </div>
      <div class="verification-grid">
        <div class="verification-card" v-for="item in verification" :key="item.title">
          <strong>{{ item.title }}</strong>
          <p>{{ item.desc }}</p>
        </div>
      </div>

      <div class="metric-grid">
        <div class="metric-card" v-for="m in metricCards" :key="m.label">
          <div class="metric-value">{{ m.value }}<small>{{ m.unit }}</small></div>
          <div class="metric-label">{{ m.label }}</div>
        </div>
      </div>

      <div class="trend-card">
        <div class="trend-head">
          <strong>近 7 天成功记录的语音请求</strong>
          <span>单位：次；失败记录不计入趋势</span>
        </div>
        <div class="trend-bars">
          <div class="trend-col" v-for="d in trend" :key="d.date">
            <div class="trend-bar-wrap">
              <div class="trend-bar" :style="{ height: barHeight(d.count) + '%' }">
                <span v-if="d.count">{{ d.count }}</span>
              </div>
            </div>
            <div class="trend-date">{{ d.date }}</div>
          </div>
        </div>
      </div>

      <div class="intent-row">
        <div class="intent-item" v-for="i in intentLabels" :key="i.key">
          <span>{{ i.label }}</span>
          <strong>{{ intentCount(i.key) }}</strong>
        </div>
        <div class="intent-item">
          <span>LLM 解析 / 规则兜底</span>
          <strong>{{ stats.voice?.llm_count || 0 }} / {{ stats.voice?.rule_count || 0 }}</strong>
        </div>
      </div>
      <p class="block-note">
        数据来源：本机 <code>/api/stats/overview</code> 对后端 SQLite 现有记录的实时汇总，不使用预设或虚构数值。
        日程数量来自后端数据库，可能与尚未同步的 IndexedDB 本地更改存在差异；语音指标只覆盖已接入
        <code>record_voice_metric</code> 的请求（如 wake / recognize / trip），不包含未写该表的文本聊天。
        “请求处理成功率”= 成功记录数 / 全部已记录请求数；平均耗时、近 7 天趋势、意图和 LLM/规则分布只统计成功记录。
        这些数值不是 ASR 汉字准确率、真人唤醒率或端到端任务成功率，也不代表比赛现场表现。
        当前后端数据库大小 {{ stats.system?.db_size_kb || 0 }} KB；
        {{ stats.system?.stations || 0 }} 为车站 / 机场基础节点数，不是实时余票、航班动态或覆盖城市数。
      </p>
    </section>

    <!-- ── 05 应用价值 ──────────────────────────────────────── -->
    <section class="intro-block">
      <h3><span>05</span>应用价值与推广前景</h3>
      <ul class="value-list">
        <li v-for="v in values" :key="v">{{ v }}</li>
      </ul>
      <div class="stage-info">
        <span>作品阶段：可运行系统 + 完整源码</span>
        <span>可展示形式：现场演示、源码、运行截图</span>
        <span>运行平台：Windows 桌面端；暂无手机端</span>
        <span>下一步计划：应用内步行语音导航（持续定位 + 拐点提醒）；记忆管理入口；经独立分组 held-out 评估后再宣称本地路由优势</span>
      </div>
    </section>

    <!-- ── 现场演示路线 ─────────────────────────────────────── -->
    <section class="intro-block">
      <h3><span>06</span>建议演示路线（约 3 分钟，按现场情况调整）</h3>
      <ol class="demo-steps">
        <li><strong>先做本地能力：</strong>准备一条带明确日期和时间的测试日程，演示本地查看、语音查询，以及“新增 → 展示参数 → 确认/取消”。写操作只有明确确认后才提交，不能把尚未写入说成成功。</li>
        <li><strong>唤醒小伴（可选）：</strong>在安静、麦克风正常的环境喊「小伴」或双击桌宠开始对话。若唤醒失败，直接使用双击或文字输入继续，不把模型存在说成已验证真人唤醒率。</li>
        <li><strong>语音查票（联网可选）：</strong>说“明天从武汉到北京的高铁”，仅展示 12306 当时实际返回的车次、席别与参考信息；接口失败或需要验证时如实说明，不编造余票，也不现场支付。设置「我的城市」后火车/机票出发地自动同步；机场到达城市跟随火车到达城市，无民航机场的城市（如东莞）会提示附近可选城市，多机场城市下拉直接列出本城机场。</li>
        <li><strong>出行串联（联网与配置可选）：</strong>说“明天去上海”，根据实际识别和上游返回展示查票、天气或行程建议；是否生成日程、打开地图或购票页由具体参数和你的选择决定，不承诺每次自动完成全部环节。</li>
        <li><strong>找地方并跳转（定位/Key/网络可选）：</strong>说“带我去最近的地铁站”，只有在定位、附近搜索和地图服务成功时才展示 POI 与路线网页；定位失败可手动选择城市，或改演示已准备好的地图链接。</li>
        <li><strong>无障碍辅助（服务可选）：</strong>复制一个可公开访问的网址，在桌宠提醒后说“读一下”；网页提取、LLM 摘要和 TTS 可用时再展示。视觉读屏依赖已配置的在线视觉模型，失败时改展示消息回听、大字模式和本页快捷键。</li>
        <li><strong>适老与回听：</strong>打开安心模式，展示大字/极简主页；在智能助手页且焦点不在输入框时用「🔊 重听」或 ←/J、→/K 翻听消息。开启“我在哪”后按 F1，注意首页与其他页面的播报内容不同。</li>
        <li><strong>数据说话：</strong>停留在本页或打开统计大屏，展示本机已有记录，并主动说明“请求处理成功率”不是识别准确率，趋势只含成功记录。</li>
      </ol>
      <p class="block-note">
        演示前检查：后端 8000、麦克风与扬声器、本地 ASR/唤醒模型、所需 LLM Key、网络、系统定位和第三方接口。
        任一外部服务失败时，切换到本地日程、已有会话历史或手动操作作为备选；不要把第三方实时返回、真人唤醒、定位成功或现场朗读写成必然结果。
      </p>
    </section>

    <!-- ── 07 常用快捷键与语音指令 ─────────────────────────────── -->
    <section class="intro-block">
      <h3><span>07</span>常用快捷键与语音指令</h3>
      <p class="block-text">
        声行以语音辅助、键盘兜底。这里集中列出主要自定义快捷键、标准焦点操作，以及朗读网页时的语音指令；
        并非穷举 Windows、浏览器、Element Plus 和输入法的全部按键。老人或新用户记不住时，可按实际生效条件翻到本页对照。
      </p>
      <div class="shortcut-groups">
        <div class="shortcut-group" v-for="g in shortcutGroups" :key="g.title">
          <h4>{{ g.title }}</h4>
          <table class="shortcut-table">
            <tbody>
              <tr v-for="r in g.rows" :key="r.key">
                <td class="sc-key"><kbd>{{ r.key }}</kbd></td>
                <td class="sc-desc">{{ r.desc }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
      <div class="shortcut-group">
        <h4>阅读器语音指令（正在朗读网页时，直接说这些话即可，不用按键）</h4>
        <table class="shortcut-table">
          <tbody>
            <tr v-for="c in readerVoiceCmds" :key="c.cmd">
              <td class="sc-key">{{ c.cmd }}</td>
              <td class="sc-desc">{{ c.desc }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="shortcut-group">
        <h4>常用语音说法（不用记快捷键，直接说）</h4>
        <table class="shortcut-table">
          <tbody>
            <tr v-for="c in petVoiceCmds" :key="c.cmd">
              <td class="sc-key">{{ c.cmd }}</td>
              <td class="sc-desc">{{ c.desc }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- ── 08 离线能力清单（区分代码支持、测试与实测） ──────────── -->
    <section class="intro-block">
      <h3><span>08</span>离线能力边界：仅断外网、本机后端正常时</h3>
      <p class="block-text">
        这里的「离线」指<strong>外网断开、但本机 8000 后端及所需本地模型仍正常运行</strong>，不是整台电脑断网或后端退出。
        声行并非断网后全部 AI 能力可用。本地日程、离线意图、停止词、TTS 降级、watchdog、电脑控制和简报调度等已有专项回归；
        下一阶段将继续扩大物理断网、不同麦克风与噪声环境、长时间运行和多机型兼容测试。
      </p>
      <div class="shortcut-group">
        <h4>具备本地运行条件的能力（仍有前提）</h4>
        <table class="shortcut-table">
          <tbody>
            <tr><td class="sc-key">本地日程管理</td><td class="sc-desc">前端 IndexedDB 支持查看、搜索和手动新增/修改/删除，外网断开本身不影响本地读写；隔离 UI 已验证日程增改删及确认流程。后端同步和跨窗口一致性是另一条链路，不等同离线时也能完成云端同步。</td></tr>
            <tr><td class="sc-key">语音查日程</td><td class="sc-desc">「今天 / 明天有什么安排」等明确日期问法可走本地规则/SQLite 路径，相关离线意图与查询有自动化回归；实际使用仍需麦克风、ASR 和后端正常。</td></tr>
            <tr><td class="sc-key">语音新增日程</td><td class="sc-desc">明确的高频新增可走离线规则：缺槽位时追问，补齐后展示参数并要求确认，「确认」才写入、「取消」不写；相关已加入回归的句式通过，不代表所有自然语言和否定句都能正确理解。离线语音<strong>修改、删除日程不支持</strong>。</td></tr>
            <tr><td class="sc-key">多通道语音识别</td><td class="sc-desc">完整安装包携带 faster-whisper-small 与 Vosk small-cn，Vosk 仅在主后端异常等既定路径回退，均需后端运行；只有未启用阿里云或智谱在线通道时，才能把识别理解为完全本地。本机当前运行配置已启用智谱 GLM-ASR；安装包不含密钥，新设备需自行配置。开启后音频会上传至相应在线服务，并带熔断与本地降级。2026-12-17 对 round4+round5 共 10 条历史真人麦克风录音的同批复测中，智谱请求成功 10/10、规范化完全一致 6/10；本地 small 为 2/10、空或拦截 2/10。不同通道均仍有错听或多余文本，该批样本较早且 round3 标签错位，不能据此宣称普遍字准率或完成新的真人 UAT。</td></tr>
            <tr><td class="sc-key">唤醒词「小伴」</td><td class="sc-desc">前端 Sherpa-ONNX WASM 模型可离线加载，不依赖云端唤醒或后端 ASR；模型、音频图与停止词链路已有专项测试，后续将扩充不同麦克风、噪声和距离下的唤醒样本。</td></tr>
            <tr><td class="sc-key">本地语音朗读兜底</td><td class="sc-desc">在线 TTS 失败后可按策略回退 Windows SAPI；两条中文测试音频均成功生成 WAV，TTS 重试、空音频和 Key 缺失分支已通过离线回归。现场播放前只需确认设备音量与扬声器状态。</td></tr>
            <tr><td class="sc-key">到点提醒</td><td class="sc-desc">主界面挂载时每分钟扫描 IndexedDB 并触发应用内通知、桌宠状态和语音；后端另有约 30 秒轮询/SSE。语音依赖主界面和 TTS 路径，不是完全脱离页面常驻；非秒级，退出、休眠或主界面卸载时不保证。</td></tr>
            <tr><td class="sc-key">限定电脑控制</td><td class="sc-desc">主进程与 IPC 安全测试 64 项、前端动作测试 4 项通过，覆盖音量/媒体固定按键、截屏（存 图片\屏幕截图\）、录屏（存 视频\录屏\）和白名单应用启动（浏览器、记事本、计算器、资源管理器、微信——已运行时激活已有窗口不重复多开），并验证任意命令、路径和越权字段会被拒绝；不提供代发微信消息或任意命令入口。</td></tr>
            <tr><td class="sc-key">本地统计数据</td><td class="sc-desc">本机事件、车站与已记录语音指标可由本地后端查询，无需外网；只反映数据库现有记录，统计口径见第 04 板块。</td></tr>
            <tr><td class="sc-key">工作日/节假日查询</td><td class="sc-desc">「明天上班吗」「元旦放不放假」「这周六要不要补班」由 chinese-calendar 开源库判定，内置国务院官方节假日安排（含调休补班），纯本地数据、断外网可用；未收录年份如实说查不了，不猜。</td></tr>
            <tr><td class="sc-key">识物（扫码 / 认东西）</td><td class="sc-desc">本地 OpenCV QRCodeDetector 优先解二维码（不联网、不调大模型），解不出用 `zxing-cpp` 兜底；商品条形码（EAN-13 / Code128 等）由 `zxing-cpp` 本地解码（不联网），有包装可读文字时再调视觉大模型总结品名（需联网），断网时只报条码数字并提示靠近拍包装正面；不是码再调视觉大模型用口语描述物品（需联网）；断网或没配视觉模型密钥时改用本地 YOLOX 模型说出物品名称、左右方位、远近、画面明暗与主色（只能识别 COCO 80 类常见物品，不认识品牌/型号/药名），并叠加本地 OCR 读图上文字。独立窗口里<strong>选图片识物 / 把图片拖进窗口</strong>，或开摄像头后「📸 拍当前画面识物」（摄像头开着时自动本地扫二维码/条码）。网址只提示类型不念长链接。破损、严重反光或低清晰度的码不保证识别；识物结果需本人核对。</td></tr>
            <tr><td class="sc-key">念本地文件（PDF / Word）</td><td class="sc-desc">txt/md/csv/html 与图片（本地 OCR）之外，2026-12-29 起支持 PDF（pypdf 读文字层；加密、损坏、没有文字层分别如实说明原因；扫描件用本地 OCR 读前 3 页）与 .docx（python-docx 按阅读顺序抽段落与表格）；老式 .doc（真 OLE 格式）如实拒绝并建议另存为 .docx。全部本地解析、不联网；真实中文 PDF 实测 22 页 / 7376 字 / 0.25–0.79s，docx 最大 27514 字。</td></tr>
            <tr><td class="sc-key">屏幕找字（控件树 + OCR）</td><td class="sc-desc">先查窗口控件树（pywinauto UIA，<strong>纯只读、绝不点击</strong>），没命中再本地截屏 + 本地 OCR；方位按物理像素换算（150% 缩放实测修正）。两者都看过仍没找到时如实说没找到，不猜位置、更不替用户点击。需后端运行与截图权限。</td></tr>
            <tr><td class="sc-key">读屏（完整模式）与选屏器</td><td class="sc-desc">读屏优先走本地 OCR 全文（最多 1500 字，超出截断并提示），不需要外网；选屏器基于 Electron desktopCapturer 本地枚举屏幕与窗口，选中后截屏 PNG、录屏 webm 均可全本地完成（截图存图片文件夹「屏幕截图」，录屏存视频文件夹「录屏」）。只有本地 OCR 没认出文字时读屏才调在线视觉模型做全文朗读；截屏/录屏/读屏/识屏都必须先由用户选择全屏或窗口，语音触发时还要经复述确认才执行。</td></tr>
            <tr><td class="sc-key">小伴识屏</td><td class="sc-desc">优先调用在线视觉模型（需网络与密钥）说出屏幕上是什么软件/界面/画面；不可用时降级为本地场景检测 + 本地 OCR，再不行只报本地 OCR 文字，全失败才如实报错。与读屏不同：读屏是<strong>把文字完整念一遍</strong>，识屏是<strong>说出屏幕上是什么</strong>；识屏结果可能出错，需本人核对。</td></tr>
          </tbody>
        </table>
      </div>
      <div class="shortcut-group">
        <h4>断网后基本不能用（仍需联网或云端）</h4>
        <table class="shortcut-table">
          <tbody>
            <tr><td class="sc-key">实时天气</td><td class="sc-desc">能识别「查天气」这句话，但天气数据仍要访问天气服务。</td></tr>
            <tr><td class="sc-key">地图 / 出行</td><td class="sc-desc">定位、附近搜索、路线规划、导航、火车票、机票、航班动态（飞常准不可用时改查 adsbdb / adsb.lol 开放数据，同样是第三方公开接口，查不到就如实说没查到）、新闻。</td></tr>
            <tr><td class="sc-key">网页朗读与摘要</td><td class="sc-desc">网页正文提取与 AI 摘要、智能朗读依赖联网与 LLM。</td></tr>
            <tr><td class="sc-key">开放域聊天</td><td class="sc-desc">写作、知识问答、复杂多步 Agent、自然音色在线 TTS。</td></tr>
            <tr><td class="sc-key">任意电脑操作</td><td class="sc-desc">发微信、任意打开软件、管理文件、执行命令——不在白名单内，离线 / 在线都不支持。</td></tr>
          </tbody>
        </table>
      </div>
      <p class="block-note">
        两种情况要区分：① 只断外网、本机后端仍运行 → 上述本地功能具备运行条件，具体仍取决于模型、麦克风、设置和指令句式；② 连 8000 本机后端也没启动或崩溃 → 日历界面的本地查看和手动编辑仍可用，但语音助手、语音识别和 Agent 操作会失效。
        另外，后端不可用时部分日程修改会进入内存同步队列，IndexedDB 本地写入仍受浏览器存储状态和写入结果影响；
        <strong>内存队列不等于持久化待同步任务，也不保证应用重启后自动补同步到后端 SQLite</strong>。
      </p>
    </section>

    <!-- 全屏实时数据大屏（v-model 控制；Esc/关闭按钮由组件内部处理） -->
    <StatsDashboard v-model="statsVisible" />
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { getStatsOverview } from '@/api'
import projectInfo from '@/config/project'
import StatsDashboard from './StatsDashboard.vue'

const p = projectInfo
const loading = ref(false)
const stats = ref({ events: {}, voice: {}, system: {} })
const statsVisible = ref(false)

// AGENT_TEAM:BEGIN（由 cleaner.py --doc-sync 自动维护，勿手改）
const agentTeam = { roles: 18, skills: 18, intervalSec: 60, round: 0, updatedAt: '2026-12-29 21:40' }
// AGENT_TEAM:END

// 角色分工与调度表（结构稳定，手改后手动跑 doc-sync 同步一次；doc-sync 不会覆盖标记块外的数组）
const agentTeamRoles = [
  { name: '📋 团队经理',       role: '调度总控',    duty: `每 ${agentTeam.intervalSec}s 一轮，按周期派单、监督在岗与交付、写状态到 team_live_status` },
  { name: '🏗️ 架构师',         role: '架构与体检',  duty: 'DB 完整性、Python 同步、运行时体检、后端入口与端口治理（TIME_WAIT / .env 路径）' },
  { name: '💻 后端开发',       role: '后端能力',    duty: '日程/火车/机票/记忆/语音/手语/工作流路由与 Agent 工具；pytest 回归' },
  { name: '🎨 前端开发',       role: '前端与桌面',  duty: 'Vue 界面、Electron 主进程与 watchdog、桌宠、录音流式语音；vite + 安装包构建' },
  { name: '🧪 测试工程师',     role: '回归门禁',    duty: 'pytest / vitest / node --test 三层回归与发布前冒烟' },
  { name: '🔍 质量审校',       role: '根因与知识库',duty: 'crash.log 解读、根因定位、维护 03-bugs-and-fixes 踩坑记录' },
  { name: '🚀 优化师',         role: '巡检与侦察',  duty: '巡检策略、GitHub 开源侦察、patch_queue 管理与体验优化建议' },
  { name: '🧹 后台清理师',     role: '清理与推送',  duty: '安全清缓存与残留 .bak/_asar_*（白名单）；整理目录、同步 README 与介绍页、双端推送属写操作，受写开关控制' },
  { name: '🧠 AI 训练师',      role: '效果与蒸馏',  duty: '对话样本采集、工具调用成功率评估、提示词/规则优化、离线蒸馏评测' },
  { name: '🧩 记忆训练大师',   role: '记忆质量',    duty: '审计 user_memory、挖掘候选记忆、评估 FTS5 与向量召回命中率' },
  { name: '🎙️ 语音体验官',     role: '语音体检',    duty: 'ASR/TTS 路由探活、ws-stream 流式会话、延迟与成功率、音频设备检查' },
  { name: '🔐 安全审计师',     role: '密钥与隐私',  duty: '扫描 API key 泄漏、敏感文件与推送风险、个人记忆数据边界' },
  { name: '📦 发布管理员',     role: '发布与回滚',  duty: '发布就绪检查、最新安装包构建与安装、重启前备份、版本与回滚点' },
  { name: '📚 文档管理员',     role: '文档一致',    duty: 'README/介绍页/解说稿与代码一致、去夸大、维护知识库与能力边界' },
  { name: '🐕 后台巡警',       role: '只读巡检',    duty: '定时只读巡检后端健康 / Python 同步 / DB / crash，异常写告警日志，不杀进程不重启' },
  { name: '🚫 弹窗盯哨',       role: '无弹窗保障',  duty: '巡检控制台黑窗来源，维护路径白名单与无窗口 spawn，避免打扰用户' },
  { name: '✅ 功能验证师',     role: '端到端验证',  duty: '确定性验证 10 大能力域，失败自动派单；轻量项不弹窗' },
  { name: '🔢 版本守护',       role: '版本对比',    duty: '对比开发/生产/远端 HEAD，落后时报告；同步构建属写操作，受写开关控制' },
]
const agentTeamSchedule = [
  { every: '每 1 轮（60s）',   task: '经理刷新 team_live_status.md / json' },
  { every: '每 5 轮（5min）',  task: '巡警 patrol.py 只读巡检' },
  { every: '每 10 轮（10min）',task: '清理师 --clean 安全清理 + backend_probe.py 后端探测' },
  { every: '每 15 轮（15min）',task: 'role_guardian.py --fix 自动修复' },
  { every: '每 30 轮（30min）',task: 'frontend_probe.py + qa_probe.py 前端/QA 回归；清理师 --organize --apply / --doc-sync / --push 属写操作，冻结期 SKIP' },
  { every: '每 60 轮（60min）',task: '语音/安全/发布/文档/AI训练/记忆训练/优化师全量巡检' },
  { every: '每 360 轮（6h）',  task: 'optimizer_probe.py --scout GitHub 项目侦察' },
  { every: '每 720 轮（12h）', task: 'query_trains / query_flights / memory_test_safe.py 火车/机票/记忆端到端检查' },
]

const pains = [
  { icon: '⌨️', title: '记录成本高', desc: '打开 App、选日期、填表单，临时想法常常来不及记录。' },
  { icon: '🔀', title: '一件事要在多个 App 里拼', desc: '查票、看天气、排日程、找路，每个环节换一个 App，全靠自己串联收尾。' },
  { icon: '🤖', title: '通用问答与本机操作之间仍有断点', desc: '通用 AI 的能力因产品而异；本作品针对的是查到信息后，记录本机日程、打开白名单应用或地图网页、衔接桌宠入口等仍需手动操作的环节。' },
]

const audiences = [
  { title: '老年人：降低菜单和记忆负担', desc: '可用大字、极简入口、常用需求按钮、消息回听和重复提醒；首次配置、授权和异常处理提供引导与键盘兜底，后续将通过社区试用持续优化。' },
  { title: '视障用户：补充信息获取，不替代完整读屏', desc: '提供网页/屏幕内容辅助阅读、语音查询、消息回听和键盘操作；视觉摘要可能出错，安装配置和复杂确认仍可能需要读屏兼容改造或人工协助。' },
  { title: '普通用户：少切换、少重复输入', desc: '可语音查询和确认日程、查车次/天气、打开地图或购票页面、启动白名单应用；不直接下单支付，也不保证第三方服务每次成功。' },
]

const competitors = [
  { type: '系统读屏', desc: 'Windows 讲述人/VoiceOver 等更完整，声行是补充不替代。' },
  { type: '通用 AI/Agent', desc: '豆包/千问/Copilot 等开放问答更强；声行重点在本机日程和固定工作流。' },
  { type: '出行平台', desc: '12306/携程/地图掌握实时库存与支付；声行只做查询、提醒和页面入口。' },
]

const archLayers = [
  { name: '桌宠层', items: ['Electron 透明置顶窗口', '鼠标穿透 / 拖动 / 右键菜单', '多表情动画', '托盘 + 全局快捷键'] },
  { name: '语音层', items: ['Sherpa-ONNX 唤醒词「小伴」（前端 WASM 离线）', '本地主 ASR：SenseVoice（失败回退 faster-whisper → Vosk）；可选千问 Qwen3-ASR-Flash 在线方言通道（失败熔断回退本地）', 'edge-tts 语音播报 + 本地 SAPI 兜底', '听障实时字幕独立窗口（电脑声音回环 / 麦克风，手动开始，Silero VAD 拦截纯音乐，实时电平）', '音频看门狗、云通道熔断与按策略恢复'] },
  { name: '交互层', items: ['Vue 3', 'Element Plus', 'Pinia', 'IndexedDB 本地缓存', 'Electron 桌面端'] },
  { name: '语义层', items: ['LLM 意图解析', '规则引擎兜底', '模糊事件匹配', '出行领域编排'] },
  { name: '业务服务层', items: ['FastAPI', '日程 CRUD', '冲突检测', 'SSE 主动提醒', '12306 / 机票与机场查询 / 天气 / 高德', '受来源约束的新闻摘要'] },
  { name: '数据层', items: ['SQLite（WAL）', '本地优先双写同步', '运行指标埋点'] },
  { name: '工程协作层', items: [`AgentTeam ${agentTeam.roles} 角色 × ${agentTeam.skills} Skill`, `常驻守护每 ${agentTeam.intervalSec}s 巡检（无窗口启动）`, '共享知识库 team_knowledge_base', 'role_inbox 派单 / patch_queue 待应用', '写操作开关 SHENGXING_TEAM_ALLOW_WRITE（默认关，冻结期不自动重打包/不推送）'] },
]

const features = [
  {
    index: 'A',
    title: '桌面宠物「小伴」：常驻桌面，提供语音入口',
    desc: '透明置顶小窗的透明区域可鼠标穿透，头像和菜单仍可交互；支持拖动、表情和右键菜单（头像水平居中改用固定负外边距，不再被浮动动画覆盖偏移；命中框放宽，头像边缘也能按住拖动）。麦克风、模型和音频链路正常时，喊「小伴」可开始聆听，也可双击桌宠直接进入对话。表情/手势识别到时气泡 + 语音同步播报。唤醒模型在前端以 WASM 离线运行，并有停止词和音频恢复回归保障。',
  },
  {
    index: 'B',
    title: '语音辅助，减少看屏与手动操作',
    desc: '从唤醒、说话到结果播报，查询、消息回听和页面位置提示可减少看屏与点击；链接由你选择是否打开，日程在确认具体内容后才写入。提供键盘焦点操作、F1 页面位置播报、←/→ 消息翻听和大字安心模式；声行定位为系统读屏的补充，复杂安装与授权环节仍可借助键鼠或读屏完成。',
  },
  {
    index: 'C',
    title: '不止问答：可衔接日程与出行入口',
    desc: '一句「明天去上海出差」，可在参数与服务可用时串联查票、天气、行程建议和日程确认；需要时再由你选择打开购票或地图页面。机票计划按航司能力分级：已验证深链保留官网主入口，南航可在 Electron 安全窗口尝试填写三项查询条件，其余航司统一优先打开带航线和日期的携程查询，并明确提示官网需手动填写。应用不直接下单，也不承诺每次自动完成全部步骤。',
  },
  {
    index: 'D',
    title: '端侧整合，够得到你电脑里的东西',
    desc: '在获得系统定位权限时读取本机位置，用于附近 POI 和地图路线；也可管理本地日程、打开白名单应用及购票/地图网页。定位可能受系统权限、网络和浏览器策略影响，并非始终街道级准确；不执行任意命令或代付。',
  },
  {
    index: 'E',
    title: '本地优先，基础日程与唤醒具备离线运行条件',
    desc: 'IndexedDB 保存本机日程，仅断外网时仍可查看和手动编辑；本地 ASR 需后端运行，唤醒模型本身不依赖后端 ASR。备份恢复和 Agent 写入均有明确确认，在线地图、天气或 LLM 只在使用相应在线功能时发送必要内容。离线日程、语音意图、TTS 降级和 watchdog 已纳入专项回归，后续继续扩大断网场景覆盖。',
  },
  {
    index: 'F',
    title: '领域确定性编排，减少断链漏步',
    desc: '出行使用确定性领域编排，尝试减少完全依赖模型临场决定下一步造成的漏步和上下文断链；音频链路带看门狗，被其他应用抢占麦克风或音频服务异常后按既定策略尝试恢复，不保证所有故障均可恢复。',
  },
  {
    index: 'G',
    title: '网页朗读：复制网址后说「读一下」，提取要点读给你听',
    desc: '减少输入或念读长网址：桌宠和剪贴板监听运行时，复制新网址可提醒「说读一下即可」；说「读一下」后，在网络、网页可访问性和 LLM 可用时，用 Readability 提取正文、提炼要点并朗读，气泡与语音同步。部分网页可能无法提取；阅读中可说「继续」「再读一遍」「不念了」控制进度。',
  },
  {
    index: 'H',
    title: '安心模式：提供大字、大按钮与语音辅助',
    desc: '可开启大字、极简主页两大入口与常用需求大按钮；消息可逐条重听，在智能助手页且焦点不在输入框时可用 ←/→ 或 J/K 翻听。开启“我在哪”后可按 F1 或在切页时获取位置提示；出错时提供可点的下一步。开启重复提醒后，未应答会按设定间隔重复。各辅助项可单独开关，便于按用户习惯组合使用。',
  },
  {
    index: 'I',
    title: '每日时事热点：先检索来源，再整理可核对摘要',
    desc: '设置页可手动获取新闻，也可在开启后按两个时间点自动播报，并在限定时段内补播。后端先调用智谱联网搜索，再要求模型只依据搜索素材摘要、保留来源链接；无法映射回素材的条目会被丢弃。该功能默认关闭，需要网络、智谱搜索与 LLM 配置，可能产生接口费用；AI 摘要仍应打开来源核对，退出应用后不运行。',
  },
  {
    index: 'J',
    title: '实时天气补齐：空气、日落、紫外线与穿衣建议',
    desc: '除温度外还给出空气质量（AQI/PM2.5，免密钥 Open-Meteo CAMS 数据）、日落时间并在天黑前提醒回家、紫外线强度与未来 3 小时降水概率。问「今天穿什么」时直接回答「穿羽绒服、戴帽子手套」这类可执行指令，不念需要自己换算的温度数字。空气质量与降水概率均为模型预报值，会与实际体感有偏差；相关接口不可用时降级为基础天气，不影响主流程。',
  },
  {
    index: 'K',
    title: '屏幕找字与无障碍设施：把「在哪」说清楚',
    desc: '读屏会把整页文字念一遍，但听完仍可能不知道「确定」按钮在屏幕哪个位置。本作品新增「屏幕找字」：先查窗口控件树（pywinauto UIA，<strong>纯只读、绝不点击</strong>），命中直接说「在『微信』窗口里找到 1 处：『确定』按钮在屏幕下方偏右」；控件树没命中再本地截屏 + 本地 OCR 兜底，回答「在屏幕中间偏右」，不依赖前端传图、不需要联网。方位按物理像素换算（150% 缩放实测修正）。另提供「小伴识屏」：截屏后用视觉模型说清这是哪个软件、什么界面、最关键的信息是什么、现在能做什么（详见下方条目）。查询「无障碍卫生间」「无障碍电梯」时直接检索真实 POI（高德数据，武汉实测可返回「无障碍洗手间」等结果，并播报距离与地理方位）。控件树与截屏 OCR 都看过仍没找到时，会明确说「控件里没找到、截屏里也没认出文字」，不会瞎猜位置，更不会替用户点下去。',
  },
  {
    index: 'L',
    title: '出门前一站式简报：一次说清，不用连问五遍',
    desc: '一句话「出门前帮我理一下」，就把今天温度、该穿什么、带不带伞、空气质量、几点天黑、今天有几个日程串成一段话念完。这是本作品最核心的一处编排：视障用户出门前最怕的是逐个问题问五遍；本作品把散点信息合成一条广播。数据全部来自实时接口（Open-Meteo 天气与空气质量、本地日程库），任一接口失败时只跳过该段，不影响其余内容。',
  },
  {
    index: 'M',
    title: '听得懂方言：老人不用改口说普通话',
    desc: '面向老年视障用户，说家乡话也能用。本地主通道为 SenseVoice（普通话口音与抗噪强，实测短句 0.66–1.00 秒、长句 1.85–1.91 秒、加 12dB 白噪声仍准确；粤语可原样转写），失败时回退 faster-whisper 与 Vosk；联网且配置 `ASR_CLOUD=qwen` 时优先走千问 Qwen3-ASR-Flash（实测 0.60–0.65 秒、能保留“搞么子/为么斯/乌滴”等方言词；官方语言枚举 `zh` 覆盖普通话/四川话/闽南语/吴语、`yue` 覆盖粤语，开启后音频会上传，失败熔断后回退本地）。理解层在进模型前先做一次确定性的方言词归一（听日、明儿、明朝、下昼、克一哈、莫慌莫急、七饭、为么斯、要不得、唔使、几时、今仔日、天光日、今儿个 等，33 条单测覆盖），`/voice/asr`、`/voice/recognize`、`/agent/chat` 出口统一归一（桌宠低置信度反问/确认词也走这套），再配合 11 个方言区词表：粤语、川渝、河南、东北、吴语、湖北（武汉，专做厚 50+ 条，本轮补 乌滴/乌地/屋地/屋头→家里）、北方通用（京/津/冀/鲁/晋/陕甘）、闽南、客家、湘语、晋语。实测四川、河南、东北、武汉、粤语、吴语各一句 7/7 走对；武汉话补测 4/4、闽南/客家/北方通用/湘语补测 5/5，都能正确落到具体日期和时间。要说明的是：离线时非粤语真实方言口音的声学识别仍受本地模型限制；全国方言无法穷举（仅闽语就分厦漳泉、潮汕、雷州、海南等），词表覆盖的是各区最常用的时间词和高频词，没收录的土话会由模型按整句推断并用普通话复述确认，不要求用户改口。',
  },
{
    index: 'N',
    title: '读屏完整朗读 + 小伴识屏：听见文字，也看清「这是什么」',
    desc: '两者不是一回事：「读屏」是把所选全屏或窗口上的文字<strong>完整读一遍</strong>（<code>mode=full</code>：本地 OCR 全文，上限 1500 字，超出会截断并提示；本地 OCR 没认出文字时才走视觉模型全文朗读）；「小伴识屏」是说出屏幕上是<strong>什么软件、什么界面、什么画面</strong>（<code>/api/vision/recognize-screen</code>：视觉模型 → 本地场景检测+OCR → 仅 OCR 三层降级，全失败才如实报错）。两者都可右键菜单或语音触发，结果气泡+语音同步播报；识屏结果可能出错，需本人核对。',
  },
  {
    index: 'O',
    title: '截屏 / 录屏 / 读屏 / 识屏：先选全屏或窗口，语音没说清先追问再确认',
    desc: '右键菜单或主界面快捷项点这四项，都会先弹独立「选屏器」：列出「整个屏幕（主屏幕）」、扩展屏和各窗口的缩略图、图标与名称，主屏排第一并标「主屏幕」，Esc 或取消不做任何操作，不列出小伴自己与选屏器窗口；选中后截屏按所选来源出 PNG、录屏按所选来源录 webm、读屏/识屏只读所选来源。<strong>语音唤醒触发时</strong>：像「看看屏幕」这种没说清操作会先追问是读文字还是识屏；只说「读屏/识屏」没说范围会追问全屏还是窗口；信息齐全后再复述「我这就……，可以吗？」，得到肯定答复才真正执行（没听清最多重试 3 次，可取消）。所选窗口中途关闭时会如实提示「所选窗口已经关闭，请重新选择」。',
  },
  {
    index: 'P',
    title: '流式气泡回复：边想边说，不用干等整段',
    desc: '桌宠小伴的对话改走 SSE 流式接口 <code>/api/agent/chat/stream</code>：第一个字一出来就显示在气泡里，后续增量按 ≥80ms 节流刷新，整段生成完后再用完整回复统一朗读（不逐字念）；取消或中途断开会保留已经显示的部分。只有网络层异常或服务端明确返回 http 错误时才回退非流式接口，避免工具类操作被执行两遍。',
  },
]

// AgentTeam 角色分工与调度（工程保障层，模板里单独渲染）
const agentTeamOverview = {
  title: `AgentTeam 协作运维：${agentTeam.roles} 角色 × ${agentTeam.skills} Skill 保障声行稳定运行`,
  desc: `围绕本作品建立 ${agentTeam.roles} 个角色与 ${agentTeam.skills} 个专属 Skill 的协作体系，不靠人工逐项触发。常驻守护每 ${agentTeam.intervalSec}s 一轮后台巡检，异常自动写入 role_inbox 派单，改进先进 patch_queue 待声行重启后生效。默认只读：不改数据库、不杀声行进程，清理师仅清安全白名单缓存；整理目录、文档同步、自动重打包与 git 推送等写操作由 SHENGXING_TEAM_ALLOW_WRITE 开关控制，交付冻结期关闭（看板上显示为 SKIP）。角色与 Skill 数量按仓库实物核对（${agentTeam.updatedAt} 核对：agent-team/skills/ 下 ${agentTeam.skills} 个 Skill 目录、knowledge-base/ 5 篇 + README），不是自动同步的实时数字。`,
}

// 常用快捷键：只列代码里真实实现、且标注生效条件的条目（新增快捷键时同步更新此处）
const activeHotkey = ref('')   // 本机实际注册成功的组合（可能因占用从 Ctrl+Alt+H 回退）
function hotkeyLabel(acc) {
  return String(acc || '').replace(/Control/gi, 'Ctrl').replace(/Super/gi, 'Win')
    .replace(/\+/g, ' + ')
}
const hotkeyCandidates = 'Ctrl+Alt+H（首选）；被占用时自动依次尝试 Ctrl+Shift+H → Alt+H → Win+H → Ctrl+Alt+Shift+H'

const shortcutGroups = computed(() => [
  {
    title: '全局快捷键（在其他软件里也能用）',
    rows: [
      {
        key: activeHotkey.value ? hotkeyLabel(activeHotkey.value) : '启动后自动选择',
        desc: '显示 / 隐藏桌宠「小伴」。' + (activeHotkey.value
          ? '【本机当前实际生效】若换了电脑或重启后被其它软件占用，会按下面顺序自动换一个可用组合：'
          : '注册成功后这里会显示本机当前实际生效的组合；也可把鼠标移到托盘图标上查看。候选顺序：')
          + hotkeyCandidates + '。',
      },
    ],
  },
  {
    title: '桌宠「小伴」',
    rows: [
      { key: '双击小伴', desc: '空闲时开始语音对话（等同喊一声「小伴」）。' },
      { key: '说话中单击小伴', desc: '停止并取消本轮录音 / 播报；在网页或导航模式下单击则退出该模式。' },
      { key: '按住左键拖动', desc: '把小伴移到桌面任意位置。' },
    ],
  },
  {
    title: '文字输入与对话框',
    rows: [
      { key: 'Enter', desc: '仅在对应输入框聚焦时：智能助手输入框发送消息；搜索框执行搜索；航班号框查询航班状态。' },
      { key: 'Tab / Shift+Tab', desc: '在按钮、输入框和列表之间移动焦点（Windows 标准键盘操作）；安心模式主页的两个大卡片也可用 Tab 选中后按 Enter。' },
    ],
  },
  {
    title: '智能助手页 · 消息回听（需开启「消息可回听」）',
    rows: [
      { key: '← 或 J', desc: '朗读上一条助手消息——没听清可以往回翻。仅在智能助手页、且焦点不在输入框时生效。' },
      { key: '→ 或 K', desc: '朗读下一条助手消息（同上）。' },
      { key: '空格', desc: '停止当前朗读（同上；输入框打字时不会拦截）。' },
      { key: '🔊 重听', desc: '每条助手消息旁的按钮，单独重听这一条；正在朗读的消息会高亮显示。' },
    ],
  },
  {
    title: '「我在哪」语音（需开启「我在哪」语音）',
    rows: [
      { key: 'F1', desc: '开启后播报当前页面；首页会附带今日日程数，大字日程页播报所选日期的安排数。INPUT / TEXTAREA 聚焦时不拦截，以免影响打字。' },
    ],
  },
  {
    title: '桌宠右键菜单（点小伴右键 → 所有项都会说话）',
    rows: [
      { key: '今天有什么安排', desc: '快捷触发"今天日程"问答，等同直接对小伴说。' },
      { key: '截屏（全屏或窗口）', desc: '先弹出选屏器：选「整个屏幕（主屏幕）」、扩展屏或某个窗口，选中后保存 PNG 到 图片\\屏幕截图\\ 并语音说保存位置；Esc 或取消不执行。' },
      { key: '录屏（全屏或窗口）', desc: '先选全屏或某个窗口再开始录屏；停止后视频保存到 视频\\录屏\\ 文件夹。' },
      { key: '读屏（念屏幕上的文字）', desc: '先选全屏或窗口，再把其中的文字完整读一遍（本地 OCR 全文最多 1500 字，超出截断并提示）。' },
      { key: '识屏（看看屏幕上是什么）', desc: '先选全屏或窗口，再用视觉模型（失败时本地场景+OCR 兜底）说出这是什么软件、界面或画面。' },
      { key: '打开微信 / QQ / 浏览器 ...', desc: '激活已打开窗口而不是重复多开；只有没运行时才新开实例。' },
      { key: '隐藏桌宠', desc: '小伴先语音确认"好的，我先躲起来了"再淡出，不会默默消失。' },
      { key: '退出声行', desc: '先道别说"下次再陪你"再退出，不直接杀进程。' },
    ],
  },
])
// 网页阅读器的语音指令（usePageReader 本地拦截，不经大模型；仅在正在朗读网页时有效）
const readerVoiceCmds = [
  { cmd: '继续 / 接着 / 往下 / 下一段 / 再读 / 还有呢 / 后面 / 然后呢', desc: '让 AI 补充更多要点（最多补充 2 次，不是逐页念原文）' },
  { cmd: '再读一遍 / 重读 / 重复 / 再说一遍', desc: '重读最近一次的内容' },
  { cmd: '不念了 / 停止 / 闭嘴 / 别读了 / 停下 / 不用读了', desc: '停止朗读，退出阅读' },
]
// 不依赖键盘的常用语音说法（盲人主要靠说，不必记快捷键）
const petVoiceCmds = [
  { cmd: '小伴（唤醒词）', desc: '喊一声后开始说话；也可双击桌宠直接说' },
  { cmd: '读一下', desc: '复制网址后说「读一下」即可朗读网页；消息里直接带网址也行' },
  { cmd: '读屏 / 把屏幕上的字读一下', desc: '完整朗读所选全屏或窗口上的文字（上限 1500 字，超出会提示）；没说清全屏还是窗口会先追问，再复述确认后才执行；也可右键桌宠选「读屏（念屏幕上的文字）」' },
  { cmd: '识屏 / 看看屏幕上是什么', desc: '识别所选全屏或窗口是什么软件、界面或画面；只说「看看屏幕」时会先追问是读屏还是识屏，确认后才执行；也可右键桌宠选「识屏（看看屏幕上是什么）」' },
  { cmd: '今日简报 / 听今日简报', desc: '立即播报今天的真实日程与简报；也可右键桌宠选择「听今日简报」' },
  { cmd: '查明天去北京的火车 → 改成高铁 → 后天的', desc: '多轮继承目的地、日期、车型；可继续说“晚上的”，说“算了”清空任务' },
  { cmd: '帮我加个会 → 明天下午 → 三点', desc: '只追问缺失的日期或时间，补齐并确认后创建；“第二个改到后天”可指代最近查询结果' },
  { cmd: '音量大一点 / 静音 / 下一首 / 暂停', desc: '控制本机音量和媒体播放，不需要打开系统设置' },
  { cmd: '截屏 / 录屏 / 停止录屏', desc: '先选全屏或某个窗口再执行；截屏 PNG 存入 图片文件夹 的「屏幕截图」子目录，录屏 webm 存入 视频文件夹 的「录屏」子目录；也可用右键桌宠菜单' },
  { cmd: '打开计算器 / 记事本 / 浏览器 / 微信', desc: '打开安全白名单应用；已在运行则激活已有窗口，不重复多开。也支持文件资源管理器；不执行任意命令或路径' },
  { cmd: '确认 / 是的 / 对', desc: '仅确认刚刚展示的新增、修改或删除参数；订票和支付由你在官方/第三方页面自行完成' },
  { cmd: '不用了 / 谢谢 / 结束导航 / 先这样', desc: '结束当前对话或导航，恢复唤醒待命' },
]

const values = [
  '视障与操作不便用户：通过桌宠语音入口、网页朗读、消息回听和「我在哪」减少看屏与键鼠操作；实际独立程度仍取决于麦克风、定位、网络和具体任务。',
  '普通用户：双手被占用时可唤醒查询日程、车次/航班和天气，再按语音确认新增或打开购票、地图页面，减少在多个 App 间重复输入。',
  '把通用 AI 的「最后一公里」补上：结合本机日程、白名单控制、剪贴板网址与桌面宠物，但不夸大为能代替支付、真实购票或任意电脑操作。',
  '现有 Electron、FastAPI、SQLite 与本地语音模块具有技术栈通用性，具备迁移到社区日程辅助、无障碍服务等类似场景的可能；实际部署成本、数据合规、设备兼容性和场景适配仍需另行评估，不代表已有落地案例或已验证的推广效果。',
]

const verification = [
  { title: '本轮已执行的自动化测试与端到端实测全部通过', desc: '截至 2026-12-30 凌晨（v40）实跑：后端全量 1064 passed（82.68 秒，71 个 test_*.py，1 条 pywinauto STA COM 提示 warning，不影响结果），前端 vitest src 41 个文件 / 459 passed（24.77 秒）、连同 electron/pet 共 45 个文件 / 552 passed（21.59 秒），Electron 65/65（10 个文件）；部署版 v40b 端到端实测 15/15 + 6/6 全 PASS（TTS/视觉/LLM 全部 mock，零付费调用：选主屏/选窗口截图各生成有效 PNG、识屏 Esc 取消不调接口、语音识屏先复述确认再执行、模糊指令先追问、读屏先问范围再确认且请求 mode=full、流式气泡 5 段中间态且首段早于全文约 3.2 秒、录屏开始→停止生成有效 webm、所选瞬时窗口已关闭时如实提示重选）。2026-12-18 留档：九组离线专项 PASS、隔离临时库 HTTP 17/17、安装版运行中只读 API 冒烟 17/17、asar 产物一致性 12/12。不同测试集存在包含或重叠，不能相加为“总用例数”；该结论不包括尚未完成的新真人 UAT、多机兼容、噪声分层、长期稳定性和全部第三方在线服务验收。' },
  { title: '1064 项后端全量 pytest 通过', desc: '2026-12-30 凌晨（v40）对当前代码全量复跑，1064 passed、82.68 秒（71 个 test_*.py）；覆盖日程语义、否定语境、确认参数、ASR 安全守卫、模型池、云熔断、离线意图与出行筛选，以及 PDF/Word 朗读（13 条单测 + 6 个真实中文文档实测）、离线神经 TTS（9 条单测：sherpa-onnx VITS 中文模型兜底）、记忆向量召回在 sqlite-vec 扩展缺失时的 numpy 余弦兜底（6 条单测，含真实 BGE 模型语义召回）、控件树找字（12 条单测）、找文件搜索根、会话长期记忆与航班开放数据兜底；本轮新增读屏完整模式 mode=full 与「小伴识屏」/api/vision/recognize-screen 及三层降级的 11 条单测。历史留档（2026-12-17 的 ASR 守卫/路由/智谱 HTTP 定向 41 passed、2026-12-23 的 665 passed）与当前集合重叠，不累加。' },
  { title: '65 项 Electron 测试通过', desc: '2026-12-30 凌晨（v40）复跑 65/65（node --test，逐文件传入 10 个 *.test.cjs）；覆盖后端恢复、会话授权、跨窗口语音所有权、固定动作白名单、路径安全、录屏与选屏器选源优先（新增 2 条）、后端监督等主进程逻辑；本轮 E2E 还抓到并修掉选屏器引用越界变量 DIST 的真 bug，重打包 v40b 后复测全过。' },
  { title: '九组离线专项通过', desc: '停止词/剪贴板、TTS 降级、watchdog、对话/离线路由、火车筛选、电脑控制、简报调度与统计格式 9 组于 2026-12-18 复跑全部 PASS；专项数量不与 pytest 重复相加。' },
  { title: '隔离临时库 HTTP 17/17 + 安装版运行 API 17/17', desc: '2026-12-18 使用临时 SQLite 与 8011 端口验证日程新增、按日期/关键词查询、409 冲突、force 创建、修改、修改冲突、删除、404/422 与统计；随后对桌面安装版 17 项只读接口冒烟通过（健康、日程、简报分析、热点、站点、音色、TTS 合成、LLM 状态、统计、本地路由健康、Agent 工具/会话、航班配置、ASR 状态），未写正式数据。2026-12-17 的 29 项隔离 HTTP 与 3 项站点解析复测作为当日留档。' },
  { title: '35 项隔离界面检查通过', desc: '2026-12-17 留档：通过真实 Vue 页面与隔离 8012 后端验证日程新增、修改、搜索、冲突取消、删除确认与删后核对、安心模式、介绍、助手空会话、行程与设置；测试数据已清理，未发送真实助手消息、未订票支付。' },
  { title: '智谱在线语音通道完成历史样本抽测', desc: '2026-12-17 使用同一批 round4+round5 共 10 条历史麦克风录音直接调用 glm-asr-2512：请求成功 10/10、规范化完全一致 6/10、平均 CER 0.3167、成功请求平均耗时约 0.29 秒。q5“打开微信”经安装版 /api/voice/asr 端到端返回正确文本（约 0.38 秒），未执行应用启动。仍有导航目的地、长句尾部多余文本等错误；这不是新真人 UAT、普遍识别率或平均端到端延迟承诺。' },
  { title: '本地语音对照与已知限制保留在测试报告', desc: '同批 10 条中，本地 small 规范化完全一致 2/10、空或拦截 2/10；Vosk 为 1/10。small 曾把“打开微信”正确解码后又被高 no_speech 规则拦截，智谱通道本次未出现该问题，但不等于本地误杀已修复。round3 四条因音频与参考文本错位不纳入有效样本。真实使用中 #、天 等无效文本曾被发送，v16 已在后端、主窗口和桌宠语音入口拦截纯符号及无意义单字，并保留“确认/对/停”等短指令；不能保证所有错误识别或错误意图都消失。' },
  { title: 'v16d 安装包修复与 API 烟测', desc: 'v16d 修复 ASR native crash、桌宠无 timeout 卡死、购买导航对齐等问题；重打后 2026-12-19 完整烟测 17/18 PASS（唯一失败为新闻热点外部限流 503）；安装包未签名，不等于多机验收或真人 UAT。' },
]

const intentLabels = [
  { key: 'add', label: '新增日程' },
  { key: 'query', label: '查询日程' },
  { key: 'delete', label: '删除日程' },
  { key: 'update', label: '修改日程' },
  { key: 'trip', label: '出行规划' },
]

const metricCards = computed(() => [
  { label: '累计日程', value: stats.value.events?.total ?? 0, unit: '条' },
  { label: '本周一以来（后端）', value: stats.value.events?.this_week ?? 0, unit: '条' },
  { label: '已记录语音请求', value: stats.value.voice?.total ?? 0, unit: '次' },
  { label: '请求处理成功率', value: stats.value.voice?.success_rate ?? 0, unit: '%' },
  { label: '成功请求平均耗时', value: stats.value.voice?.avg_latency_ms ?? 0, unit: 'ms' },
  { label: '车站 / 机场基础节点', value: stats.value.system?.stations ?? 0, unit: '条' },
])

const trend = computed(() => stats.value.voice?.daily || [])
const trendMax = computed(() => Math.max(1, ...trend.value.map((d) => d.count)))

function barHeight(count) {
  return Math.max(count ? 8 : 2, Math.round((count / trendMax.value) * 100))
}

function intentCount(key) {
  const row = (stats.value.voice?.by_intent || []).find((i) => i.intent === key)
  return row ? row.count : 0
}

async function loadStats() {
  loading.value = true
  try {
    const res = await getStatsOverview()
    stats.value = res.data || {}
  } catch (e) {
    // 请求失败时保留已有数据，页面上仍有静态介绍内容
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  loadStats()
  // 读取本机实际生效的全局快捷键（可能因占用回退），让文档显示真实可用的组合
  window.electron?.getActiveHotkey?.().then((r) => {
    if (r && r.ok) activeHotkey.value = r.hotkey || ''
  }).catch(() => {})
})
</script>

<style scoped>
.intro-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding-bottom: 8px;
}

/* hero */
.intro-hero {
  background: linear-gradient(135deg, #1d3c78 0%, #2b6cb0 60%, #3f8ed0 100%);
  color: #fff;
  border-radius: 16px;
  padding: 28px 26px;
  box-shadow: 0 8px 24px rgba(29, 60, 120, 0.18);
}
.hero-badge {
  display: inline-block;
  font-size: 12px;
  letter-spacing: 0.5px;
  padding: 4px 10px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.18);
}
.hero-title {
  margin: 14px 0 6px;
  font-size: 26px;
  line-height: 1.35;
}
.hero-slogan {
  margin: 0 0 14px;
  font-size: 14px;
  opacity: 0.9;
}
.hero-highlight {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 16px;
}
.hero-highlight span {
  font-size: 12.5px;
  padding: 5px 12px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.16);
  border: 1px solid rgba(255, 255, 255, 0.28);
  white-space: nowrap;
}
.hero-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 16px;
}
.hero-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 26px;
  font-size: 13px;
  opacity: 0.95;
}
.hero-meta em {
  font-style: normal;
  opacity: 0.72;
  margin-right: 6px;
}

/* block */
.intro-block {
  background: #fff;
  border-radius: 14px;
  padding: 20px 22px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.05);
}
.intro-block h3 {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 0 0 14px;
  font-size: 17px;
  color: #1d3c78;
}
.intro-block h3 span {
  font-size: 12px;
  color: #2b6cb0;
  background: #eaf2fb;
  border-radius: 6px;
  padding: 2px 7px;
}
.block-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.block-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.block-text,
.block-note {
  margin: 0;
  color: #4a5568;
  font-size: 14px;
  line-height: 1.9;
}
.block-note {
  margin-top: 12px;
  font-size: 13px;
  color: #718096;
}
.block-note code {
  background: #f1f5f9;
  border-radius: 4px;
  padding: 1px 5px;
  color: #2b6cb0;
}

/* pain */
.pain-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
  margin-top: 16px;
}
.pain-card {
  background: #f8fafc;
  border: 1px solid #edf2f7;
  border-radius: 10px;
  padding: 14px;
}
.pain-icon {
  font-size: 20px;
}
.pain-card strong {
  display: block;
  margin: 8px 0 6px;
  font-size: 14px;
  color: #2d3748;
}
.pain-card p {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.7;
  color: #718096;
}
.audience-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
  margin: 12px 0 16px;
}
.audience-card {
  padding: 13px 14px;
  border-left: 3px solid #63b3ed;
  border-radius: 8px;
  background: #f7fafc;
}
.audience-card strong {
  display: block;
  margin-bottom: 6px;
  color: #2c5282;
  font-size: 13.5px;
}
.audience-card p {
  margin: 0;
  color: #4a5568;
  font-size: 12.5px;
  line-height: 1.7;
}

/* arch */
.arch {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.arch-row {
  display: flex;
  gap: 12px;
  align-items: center;
  background: #f8fafc;
  border-radius: 10px;
  padding: 10px 12px;
}
.arch-name {
  flex: 0 0 82px;
  font-size: 13px;
  font-weight: 600;
  color: #2b6cb0;
}
.arch-items {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.arch-items span {
  font-size: 12px;
  color: #4a5568;
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  padding: 4px 9px;
}

/* features */
.feature-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 12px;
}
.feature-card {
  border: 1px solid #edf2f7;
  border-radius: 10px;
  padding: 14px;
  background: #f8fafc;
}
.feature-index {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 7px;
  background: #2b6cb0;
  color: #fff;
  font-size: 12px;
  font-weight: 600;
  margin-bottom: 8px;
}
.feature-card strong {
  display: block;
  font-size: 14px;
  color: #2d3748;
  margin-bottom: 6px;
}
.feature-card p {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.7;
  color: #718096;
}

/* metrics */
.verification-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
  margin-bottom: 16px;
}
.verification-card {
  padding: 14px 16px;
  border: 1px solid #d9e7f5;
  border-radius: 10px;
  background: linear-gradient(145deg, #f4f9ff, #f8fbfd);
}
.verification-card strong {
  color: #1d3c78;
  font-size: 14px;
}
.verification-card p {
  margin: 6px 0 0;
  color: #52647a;
  font-size: 12px;
  line-height: 1.7;
}
.metric-grid {
  display: grid;
  grid-template-columns: repeat(6, 1fr);
  gap: 10px;
}
.metric-card {
  background: #f8fafc;
  border-radius: 10px;
  padding: 14px 10px;
  text-align: center;
}
.metric-value {
  font-size: 22px;
  font-weight: 700;
  color: #1d3c78;
}
.metric-value small {
  font-size: 11px;
  font-weight: 400;
  color: #718096;
  margin-left: 2px;
}
.metric-label {
  margin-top: 4px;
  font-size: 12px;
  color: #718096;
}

/* trend */
.trend-card {
  margin-top: 14px;
  background: #f8fafc;
  border-radius: 10px;
  padding: 14px;
}
.trend-head {
  display: flex;
  justify-content: space-between;
  font-size: 13px;
  color: #4a5568;
}
.trend-head span {
  color: #a0aec0;
  font-size: 12px;
}
.trend-bars {
  display: flex;
  align-items: flex-end;
  gap: 10px;
  height: 120px;
  margin-top: 10px;
}
.trend-col {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  height: 100%;
}
.trend-bar-wrap {
  flex: 1;
  width: 100%;
  display: flex;
  align-items: flex-end;
}
.trend-bar {
  width: 100%;
  border-radius: 5px 5px 2px 2px;
  background: linear-gradient(180deg, #3f8ed0, #2b6cb0);
  min-height: 2px;
  display: flex;
  align-items: flex-start;
  justify-content: center;
  transition: height 0.3s ease;
}
.trend-bar span {
  font-size: 11px;
  color: #fff;
  margin-top: -18px;
}
.trend-date {
  margin-top: 6px;
  font-size: 11px;
  color: #a0aec0;
}

.intent-row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 14px;
}
.intent-item {
  flex: 1 1 130px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: #f8fafc;
  border-radius: 8px;
  padding: 8px 12px;
  font-size: 12.5px;
  color: #718096;
}
.intent-item strong {
  color: #2b6cb0;
}

/* value */
.value-list {
  margin: 0;
  padding-left: 20px;
  color: #4a5568;
  font-size: 14px;
  line-height: 2;
}
.stage-info {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
}
.stage-info span {
  font-size: 12px;
  color: #2b6cb0;
  background: #eaf2fb;
  border-radius: 6px;
  padding: 5px 10px;
}

/* demo */
.demo-steps {
  margin: 0;
  padding-left: 20px;
  color: #4a5568;
  font-size: 14px;
  line-height: 2;
}

/* shortcut / voice command */
.shortcut-groups {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 14px;
  margin-top: 12px;
}
.shortcut-group {
  background: #f8fafc;
  border: 1px solid #edf2f7;
  border-radius: 10px;
  padding: 14px 16px;
  margin-bottom: 14px;
}
.shortcut-group h4 {
  margin: 0 0 10px;
  font-size: 13.5px;
  color: #2b6cb0;
}
.shortcut-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.shortcut-table td {
  padding: 8px 6px;
  border-bottom: 1px dashed #e2e8f0;
  vertical-align: top;
}
.shortcut-table tr:last-child td { border-bottom: none; }
.sc-key {
  width: 28%;
  /* 长语音指令允许换行，避免把说明列挤没 */
}
.sc-role {
  width: 16%;
  color: #1d3c78;
  font-weight: 600;
  white-space: nowrap;
}
.sc-key kbd {
  display: inline-block;
  padding: 2px 8px;
  font-size: 12px;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  color: #1d3c78;
  background: #fff;
  border: 1px solid #cbd5e0;
  border-bottom-width: 2px;
  border-radius: 5px;
}
.sc-desc {
  color: #4a5568;
  line-height: 1.7;
}

@media (max-width: 700px) {
  .pain-grid,
  .audience-grid,
  .feature-grid,
  .shortcut-groups {
    grid-template-columns: 1fr;
  }
  .metric-grid, .verification-grid {
    grid-template-columns: repeat(2, 1fr);
  }
  .hero-title {
    font-size: 21px;
  }
  .arch-row {
    align-items: flex-start;
    flex-direction: column;
    gap: 8px;
  }
}
</style>
