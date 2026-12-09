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
        <el-button size="small" :loading="loading" @click="loadStats">刷新数据</el-button>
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
        <li><strong>数据说话：</strong>停留在本页，展示实时统计与近 7 天趋势。</li>
      </ol>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { getStatsOverview } from '@/api'
import projectInfo from '@/config/project'

const p = projectInfo
const loading = ref(false)
const stats = ref({ events: {}, voice: {}, system: {} })

const pains = [
  { icon: '⌨️', title: '记录成本高', desc: '打开 App、选日期、填表单，临时想法常常来不及记录。' },
  { icon: '🔀', title: '一件事要在多个 App 里拼', desc: '查票、看天气、排日程、找路，每个环节换一个 App，全靠自己串联收尾。' },
  { icon: '🤖', title: '通用 AI 只是「信息员」', desc: '问一句答一句，能查到票、给张卡片，但下单、导航、记日程还得你自己一步步点，事没替你做完整。' },
]

const archLayers = [
  { name: '桌宠层', items: ['Electron 透明置顶窗口', '鼠标穿透 / 拖动 / 右键菜单', '多表情动画', '托盘 + 全局快捷键'] },
  { name: '语音层', items: ['Sherpa-ONNX 唤醒词「小伴」（前端 WASM 离线）', 'Vosk 离线 ASR（可切阿里云）', 'edge-tts 语音播报', '音频看门狗自愈'] },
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

onMounted(loadStats)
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

@media (max-width: 700px) {
  .pain-grid,
  .feature-grid {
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
