<template>
  <div class="intro-page">
    <!-- ── 作品信息 ─────────────────────────────────────────── -->
    <section class="intro-hero">
      <div class="hero-badge">{{ p.competition }} · {{ p.stage }}</div>
      <h2 class="hero-title">{{ p.name }}</h2>
      <p class="hero-slogan">{{ p.slogan }}</p>
      <div class="hero-highlight">
        <span>🪟 桌面宠物「小伴」常驻桌面</span>
        <span>🎙️ 喊一声即唤醒 · 离线可用</span>
        <span>📰 复制网址说「读一下」· 网页读给你听</span>
        <span>♿ 全语音闭环 · 视障可独立使用</span>
      </div>
      <div class="hero-tags">
        <el-tag effect="dark" type="primary">{{ p.category }}</el-tag>
        <el-tag effect="plain">{{ p.field }}</el-tag>
        <el-tag effect="plain" type="success">已可现场演示</el-tag>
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
        地图、购票平台之间反复切换。现有通用 AI 助手大多只是「信息员」——问一句答一句，能查到票、
        给个链接，却不会把下单、导航、记日程这一整串事替你做完整，更没法让看不见的用户独立使用。
        作品以「语音一句话」为入口，把查票、订票引导、天气、地图导航与日程管理串成一条确定性闭环；
        桌面宠物「小伴」常驻屏幕、不挡操作，喊一声即唤醒，一句话直接把事办成。
      </p>
      <div class="pain-grid">
        <div class="pain-card" v-for="item in pains" :key="item.title">
          <div class="pain-icon">{{ item.icon }}</div>
          <strong>{{ item.title }}</strong>
          <p>{{ item.desc }}</p>
        </div>
      </div>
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
        桌面端基于 Electron，桌面宠物「小伴」是一个透明置顶、鼠标穿透的常驻小窗，可拖动、有表情、带右键菜单；
        唤醒词「小伴」在前端用 WASM 离线运行（Sherpa-ONNX KWS），断网也能喊；
        语音识别采用本地 Vosk 离线模型（可切阿里云），回复用 edge-tts 语音播报，语义解析采用 LLM 主路径并以规则引擎兜底；
        音频链路带看门狗自愈，被其他应用抢占麦克风或音频服务崩溃后能自动恢复，保证断网或异常时仍可完成基础操作。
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

    <!-- ── 04 成果量化 ──────────────────────────────────────── -->
    <section class="intro-block">
      <div class="block-head">
        <h3><span>04</span>实时成果数据</h3>
        <div class="block-actions">
          <el-button size="small" type="primary" @click="statsVisible = true">打开实时大屏</el-button>
          <el-button size="small" :loading="loading" @click="loadStats">刷新数据</el-button>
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
          <strong>近 7 天语音请求</strong>
          <span>单位：次</span>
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
        数据来源：本机 <code>/api/stats/overview</code> 实时统计；语音指标在每次识别请求时写入本地数据库，
        不使用预设或虚构数据。当前数据库大小 {{ stats.system?.db_size_kb || 0 }} KB，
        覆盖 {{ stats.system?.stations || 0 }} 条车站数据。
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
        <span>部署方式：本地一键启动 / Docker</span>
        <span>下一步计划：应用内步行语音导航（持续定位 + 拐点提醒）</span>
      </div>
    </section>

    <!-- ── 现场演示路线 ─────────────────────────────────────── -->
    <section class="intro-block">
      <h3><span>06</span>现场演示路线（约 3 分钟）</h3>
      <ol class="demo-steps">
        <li><strong>唤醒小伴：</strong>直接喊「小伴」，桌面宠物切到聆听态并语音应答，展示无需开 App、无需动手的离线唤醒。</li>
        <li><strong>语音查票：</strong>说“明天从武汉到北京的高铁”，展示 12306 实时车次、票价与余票。</li>
        <li><strong>一句话出行：</strong>说“明天去上海”，展示查票、天气、定位与日程一并处理，并打开高德导航。</li>
        <li><strong>找地方并跳转：</strong>说“带我去最近的地铁站”，展示就近 POI 搜索与导航页面自动打开。</li>
        <li><strong>无障碍阅读：</strong>复制一个网址，听到桌宠提醒后说“读一下”，展示网页要点朗读；再说“读一下屏幕”展示视觉读屏。</li>
        <li><strong>适老与回听：</strong>打开安心模式，展示大字/极简主页；在智能助手页用「🔊 重听」或 ←/J、→/K 翻听消息，按 F1 问“我在哪”。</li>
        <li><strong>数据说话：</strong>停留在本页，展示实时统计与近 7 天趋势。</li>
      </ol>
    </section>

    <!-- ── 07 常用快捷键与语音指令 ─────────────────────────────── -->
    <section class="intro-block">
      <h3><span>07</span>常用快捷键与语音指令</h3>
      <p class="block-text">
        声行以语音为主、键盘为辅。这里把本作品里所有快捷键，以及朗读网页时的语音指令集中列出来，
        老人或新用户记不住时，可以随时翻到本页对照。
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
      <p class="block-text voice-boundary">
        离线边界：未配置云端 Key，或云端首轮失败且尚未执行工具时，可查询本地日程；新增日程需补齐日期、具体时间和事项并确认。实时天气、查票、导航、网页摘要、电脑控制与开放域闲聊不属于该离线日程兜底。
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

const pains = [
  { icon: '⌨️', title: '记录成本高', desc: '打开 App、选日期、填表单，临时想法常常来不及记录。' },
  { icon: '🔀', title: '一件事要在多个 App 里拼', desc: '查票、看天气、排日程、找路，每个环节换一个 App，全靠自己串联收尾。' },
  { icon: '🤖', title: '通用 AI 只是「信息员」', desc: '问一句答一句，能查到票、给张卡片，但下单、导航、记日程还得你自己一步步点，事没替你做完整。' },
]

const archLayers = [
  { name: '桌宠层', items: ['Electron 透明置顶窗口', '鼠标穿透 / 拖动 / 右键菜单', '多表情动画', '托盘 + 全局快捷键'] },
  { name: '语音层', items: ['Sherpa-ONNX 唤醒词「小伴」（前端 WASM 离线）', 'faster-whisper / Vosk 离线 ASR（可切阿里云，失败自动回退）', 'edge-tts 语音播报 + TTS 并行预取', '音频看门狗自愈'] },
  { name: '交互层', items: ['Vue 3', 'Element Plus', 'Pinia', 'IndexedDB 本地缓存', 'Electron 桌面端'] },
  { name: '语义层', items: ['LLM 意图解析', '规则引擎兜底', '模糊事件匹配', '出行领域编排'] },
  { name: '业务服务层', items: ['FastAPI', '日程 CRUD', '冲突检测', 'SSE 主动提醒', '12306 / 天气 / 地铁 / 高德导航'] },
  { name: '数据层', items: ['SQLite（WAL）', '本地优先双写同步', '运行指标埋点'] },
]

const features = [
  {
    index: 'A',
    title: '桌面宠物「小伴」：常驻桌面，喊一声就办事',
    desc: '一个透明、置顶、不挡鼠标操作的小窗常驻桌面——能拖动、有表情、带右键菜单。无需打开 App、不用点按钮，喊一声「小伴」立刻唤醒开始聆听，说完自动识别并语音播报结果。唤醒词在前端用 WASM 离线运行，断网也能喊。',
  },
  {
    index: 'B',
    title: '全语音闭环，看不见也能独立完成',
    desc: '从唤醒、说话到结果播报全链路语音，不依赖看屏幕或点击——链接自动打开、日程自动写入、回复自动念出来。开车、做饭、双手被占用时一句话办完；对视障与操作不便用户，从「依赖他人协助」变为「自己就能办妥」。',
  },
  {
    index: 'C',
    title: '不是「问答」，是「代办」',
    desc: '一句「明天去上海出差」，自动连续完成查票、比价、看天气、定位、写入日程并打开导航，全程不必再切 App、再点按钮。通用 AI 一问一答，这串流程得你自己串、自己收尾。',
  },
  {
    index: 'D',
    title: '端侧整合，够得到你电脑里的东西',
    desc: '真实读取本机定位并做坐标纠偏（街道级，而非 IP 猜城市）、读写本地日程、真正在你机器上打开购票与导航页面；云端聊天框式 agent 够不到这些本机能力，看得见却点不到。',
  },
  {
    index: 'E',
    title: '本地优先，断网不断服务、数据不出本机',
    desc: '前端 IndexedDB 与后端 SQLite 双写，断网仍可查看和编辑日程，联网后自动同步；唤醒词与语音识别均可离线运行，定位与日程数据默认不上传云端。',
  },
  {
    index: 'F',
    title: '领域确定性编排，稳定不漏步',
    desc: '出行预置固定闭环，不靠模型每次临场决定下一步，因此不漏步、不断链、响应更稳；音频链路带看门狗，被其他应用抢占麦克风或音频服务崩溃后能自动重启恢复。',
  },
  {
    index: 'G',
    title: '网页朗读：复制网址说「读一下」，整篇读给你听',
    desc: '盲人不用念网址——在浏览器复制网址后，桌宠会主动语音提醒「说读一下即可」；说一声「读一下」，应用内打开页面、用 Readability 提取正文、LLM 提炼要点后逐段朗读，气泡与语音同步播报。阅读中还能说「继续」「再读一遍」「不念了」控制进度。',
  },
  {
    index: 'H',
    title: '安心模式：老人和新用户也能一步步用起来',
    desc: '一键开启大字、极简主页两大入口与常用需求大按钮；消息可逐条重听、可用 ←/→ 或 J/K 翻听，F1 随时问「我在哪」，出错给出可点的下一步，提醒未应答会重复播报。每个无障碍能力也能在设置里单独开关，不必一次性全开。',
  },
]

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
      { key: 'Esc', desc: '关闭右键菜单（右键菜单打开时按；点菜单以外的地方也能关闭）。' },
      { key: '鼠标右键', desc: '在小伴头像上打开 / 关闭功能菜单（今日安排、天气、读屏幕、朗读剪贴板网址等）。' },
      { key: '双击小伴', desc: '空闲时开始语音对话（等同喊一声「小伴」）。' },
      { key: '说话中单击小伴', desc: '停止并取消本轮录音 / 播报；在网页或导航模式下单击则退出该模式。' },
      { key: '按住左键拖动', desc: '把小伴移到桌面任意位置。' },
    ],
  },
  {
    title: '文字输入与对话框',
    rows: [
      { key: 'Enter', desc: '仅在对应输入框聚焦时：智能助手输入框发送消息；搜索框执行搜索；航班号框查询航班状态。' },
      { key: 'Esc', desc: '搜索框聚焦时关闭 / 清空搜索；部分弹窗（如识别确认）按 Esc 关闭。' },
      { key: 'Tab / Shift+Tab', desc: '在按钮、输入框和列表之间移动焦点（Windows 标准键盘操作）；安心模式主页的两个大卡片也可用 Tab 选中后按 Enter。' },
    ],
  },
  {
    title: '智能助手页 · 消息回听（需开启「消息可回听」）',
    rows: [
      { key: '← 或 J', desc: '朗读上一条助手消息——没听清可以往回翻。仅在智能助手页、且焦点不在输入框时生效。' },
      { key: '→ 或 K', desc: '朗读下一条助手消息（同上）。' },
      { key: 'Esc 或 空格', desc: '停止当前朗读（同上；输入框打字时不会拦截）。' },
      { key: '🔊 重听', desc: '每条助手消息旁的按钮，单独重听这一条；正在朗读的消息会高亮显示。' },
    ],
  },
  {
    title: '「我在哪」语音（需开启「我在哪」语音）',
    rows: [
      { key: 'F1', desc: '语音播报当前在哪个页面、今天有几条日程。焦点在输入框时不触发，以免影响打字。' },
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
  { cmd: '读一下屏幕 / 读取屏幕', desc: '截取当前屏幕并读出关键信息' },
  { cmd: '今日简报 / 听今日简报', desc: '立即播报今天的真实日程与简报；也可右键桌宠选择「听今日简报」' },
  { cmd: '查明天去北京的火车 → 改成高铁 → 后天的', desc: '多轮继承目的地、日期、车型；可继续说“晚上的”，说“算了”清空任务' },
  { cmd: '帮我加个会 → 明天下午 → 三点', desc: '只追问缺失的日期或时间，补齐并确认后创建；“第二个改到后天”可指代最近查询结果' },
  { cmd: '确认 / 是的 / 对', desc: '危险操作（如删除、订票）确认闸门的口头确认' },
  { cmd: '不用了 / 谢谢 / 结束导航 / 先这样', desc: '结束当前对话或导航，恢复唤醒待命' },
]

const values = [
  '视障与操作不便用户：全语音闭环 + 结果自动播报与入库，从「依赖他人协助」变为「独立完成查票、排程、导航」。',
  '普通用户：开车、做饭、双手被占用时，喊一声「小伴」把「查票—比价—订票页—日程—导航」整串办完，而不只是查个信息。',
  '把通用 AI 的「最后一公里」补上：从「能聊、能搜」推进到「能把整件事替你办成」。',
  '技术栈通用、部署成本低，可迁移到企业会务、社区养老、无障碍服务等场景。',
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
  { label: '本周日程', value: stats.value.events?.this_week ?? 0, unit: '条' },
  { label: '语音请求', value: stats.value.voice?.total ?? 0, unit: '次' },
  { label: '识别成功率', value: stats.value.voice?.success_rate ?? 0, unit: '%' },
  { label: '平均响应耗时', value: stats.value.voice?.avg_latency_ms ?? 0, unit: 'ms' },
  { label: '车站数据', value: stats.value.system?.stations ?? 0, unit: '条' },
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
  width: 38%;
  /* 长语音指令允许换行，避免把说明列挤没 */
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
  .feature-grid,
  .shortcut-groups {
    grid-template-columns: 1fr;
  }
  .metric-grid {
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
