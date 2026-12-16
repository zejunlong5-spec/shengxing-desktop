<template>
  <Teleport to="body">
    <Transition name="stats-screen-fade">
      <section
        v-if="modelValue"
        class="stats-screen"
        role="dialog"
        aria-modal="true"
        aria-labelledby="stats-dashboard-title"
      >
        <div class="stats-atmosphere" aria-hidden="true"></div>

        <div class="stats-content">
          <header class="stats-header">
            <div class="title-group">
              <div class="eyebrow"><span class="eyebrow-line"></span>声行 · 本机运行实时监测</div>
              <h2 id="stats-dashboard-title">实时成果数据大屏</h2>
            </div>

            <div class="header-controls">
              <div class="live-state" :class="{ error: Boolean(error), loading }">
                <span class="live-dot"></span>
                <span>{{ loading && !hasLoaded ? '首次同步中' : error ? '连接异常' : loading ? '正在刷新' : '已获取本机数据' }}</span>
              </div>
              <div class="update-time">
                <span>数据时间</span>
                <strong>{{ displayGeneratedAt }}</strong>
                <small>每 10 秒自动更新 · 页面隐藏时暂停</small>
              </div>
              <button
                type="button"
                class="control-button refresh-button"
                :disabled="loading"
                aria-label="手动刷新统计数据"
                @click="loadStats(true)"
              >
                <svg viewBox="0 0 24 24" aria-hidden="true" :class="{ spinning: loading }">
                  <path d="M20 11a8.1 8.1 0 0 0-15.5-2M4 4v5h5M4 13a8.1 8.1 0 0 0 15.5 2M20 20v-5h-5" />
                </svg>
                <span>{{ loading ? '刷新中' : '刷新' }}</span>
              </button>
              <button
                ref="closeButton"
                type="button"
                class="control-button close-button"
                aria-label="关闭实时数据大屏"
                @click="closeDashboard"
              >
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="m6 6 12 12M18 6 6 18" />
                </svg>
                <span>关闭</span>
                <kbd>Esc</kbd>
              </button>
            </div>
          </header>

          <div v-if="error" class="error-banner" role="alert">
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M12 8v5M12 16.5v.5M10.3 3.9 2.6 17.2A2 2 0 0 0 4.3 20h15.4a2 2 0 0 0 1.7-2.8L13.7 3.9a2 2 0 0 0-3.4 0Z" />
            </svg>
            <div class="error-copy">
              <strong>统计数据同步失败</strong>
              <span>{{ error }}</span>
              <small v-if="hasLoaded">当前保留最近一次成功数据，大屏其他功能仍可查看。</small>
            </div>
            <button type="button" @click="loadStats(true)">重新连接</button>
          </div>

          <main class="stats-body">
            <section class="kpi-grid" aria-label="核心成果指标">
              <article
                v-for="(kpi, index) in kpis"
                :key="kpi.label"
                class="kpi-card"
                :class="`kpi-${index + 1}`"
              >
                <div class="kpi-topline">
                  <span class="kpi-label">{{ kpi.label }}</span>
                  <span class="kpi-index">{{ String(index + 1).padStart(2, '0') }}</span>
                </div>
                <div class="kpi-value">
                  <strong>{{ kpi.value }}</strong><span>{{ kpi.unit }}</span>
                </div>
                <div class="kpi-note" :title="kpi.note">{{ kpi.note }}</div>
              </article>
            </section>

            <section class="analytics-grid">
              <article class="panel trend-panel">
                <header class="panel-header">
                  <div>
                    <span class="panel-kicker">趋势监测</span>
                    <h3>近 7 天成功记录的语音请求</h3>
                  </div>
                  <div class="panel-stats">
                    <span>成功记录总量 <strong>{{ formatInteger(trend.total) }}</strong> 次</span>
                    <span>单日峰值 <strong>{{ formatInteger(trend.max) }}</strong> 次</span>
                  </div>
                </header>

                <div v-if="trend.items.length" class="trend-content">
                  <div class="trend-chart" role="img" :aria-label="trendAriaLabel">
                    <div class="chart-grid-lines" aria-hidden="true"><i></i><i></i><i></i><i></i></div>
                    <div
                      v-for="(item, index) in trend.items"
                      :key="`${item.date || 'unknown'}-${index}`"
                      class="trend-column"
                      :class="{ latest: index === trend.items.length - 1 }"
                      :title="`${item.date || '日期未知'}：${item.count} 次成功请求`"
                    >
                      <span class="trend-count">{{ formatInteger(item.count) }}</span>
                      <div class="trend-track">
                        <div
                          class="trend-bar"
                          :class="{ zero: item.count === 0 }"
                          :style="{ height: `${item.height}%` }"
                        ></div>
                      </div>
                      <span class="trend-date">{{ item.date || '日期未知' }}</span>
                    </div>
                  </div>
                  <p v-if="trend.items.length < 7" class="chart-note">
                    接口仅返回 {{ trend.items.length }} 个日期，按真实记录展示，不补造历史数据。
                  </p>
                </div>
                <div v-else class="empty-state">
                  <svg viewBox="0 0 120 56" aria-hidden="true">
                    <path class="empty-axis" d="M8 46h104M8 30h104M8 14h104" />
                    <path class="empty-line" d="M10 43h18l12-2 14 2 16-1 12 1h28" />
                  </svg>
                  <strong>暂无趋势数据</strong>
                  <span>产生成功语音请求后，这里会展示真实的每日变化。</span>
                </div>
              </article>

              <article class="panel intent-panel">
                <header class="panel-header">
                  <div>
                    <span class="panel-kicker">语义分布</span>
                    <h3>意图分布</h3>
                  </div>
                  <span class="panel-badge">成功请求</span>
                </header>

                <div v-if="intentBars.length" class="intent-content">
                  <div class="intent-list">
                    <div v-for="item in intentBars" :key="item.intent" class="intent-row">
                      <div class="intent-meta">
                        <span :title="item.label">{{ item.label }}</span>
                        <strong>{{ formatInteger(item.count) }} <small>次</small></strong>
                      </div>
                      <div class="intent-track" aria-hidden="true">
                        <div class="intent-fill" :style="{ width: `${item.width}%` }"></div>
                      </div>
                      <span class="intent-percent">{{ formatPercent(item.percent) }}</span>
                    </div>
                  </div>
                  <p v-if="hiddenIntentCount > 0" class="chart-note">
                    另有 {{ hiddenIntentCount }} 类未在前列展示。
                  </p>
                </div>
                <div v-else class="empty-state">
                  <svg viewBox="0 0 120 56" aria-hidden="true">
                    <path class="empty-axis" d="M14 16h92M14 28h66M14 40h80" />
                    <circle class="empty-dot" cx="14" cy="16" r="3"></circle>
                    <circle class="empty-dot" cx="14" cy="28" r="3"></circle>
                    <circle class="empty-dot" cx="14" cy="40" r="3"></circle>
                  </svg>
                  <strong>暂无意图数据</strong>
                  <span>语音识别成功后，将按真实意图汇总。</span>
                </div>
              </article>
            </section>

            <section class="secondary-grid">
              <article class="panel method-panel">
                <header class="panel-header compact">
                  <div>
                    <span class="panel-kicker">解析链路</span>
                    <h3>LLM / 规则路径</h3>
                  </div>
                  <div class="method-total">
                    <strong>{{ formatInteger(method.total) }}</strong><span>次已标记</span>
                  </div>
                </header>

                <div class="method-stack" aria-hidden="true">
                  <div class="method-llm" :style="{ width: `${method.llmPercent}%` }"></div>
                  <div class="method-rule" :style="{ width: `${method.rulePercent}%` }"></div>
                </div>
                <div class="method-legend">
                  <div class="method-item llm">
                    <span class="legend-dot"></span>
                    <span>LLM 智能解析</span>
                    <strong>{{ formatInteger(method.llm) }}</strong>
                    <small>{{ formatPercent(method.llmPercent) }}</small>
                  </div>
                  <div class="method-item rule">
                    <span class="legend-dot"></span>
                    <span>规则引擎兜底</span>
                    <strong>{{ formatInteger(method.rule) }}</strong>
                    <small>{{ formatPercent(method.rulePercent) }}</small>
                  </div>
                </div>
              </article>

              <article class="panel system-panel">
                <header class="panel-header compact">
                  <div>
                    <span class="panel-kicker">服务健康</span>
                    <h3>系统状态</h3>
                  </div>
                  <span class="system-local">本机运行</span>
                </header>

                <div class="system-grid">
                  <div class="system-item">
                    <span>持续运行</span>
                    <strong :title="formatUptime(stats.system.uptime_seconds)">{{ formatUptime(stats.system.uptime_seconds) }}</strong>
                  </div>
                  <div class="system-item">
                    <span>语音识别</span>
                    <strong class="status-value">
                      <i :class="stats.system.asr_configured ? 'online' : 'offline'"></i>
                      {{ asrBackendLabel(stats.system.asr_backend) }}
                    </strong>
                    <small>{{ stats.system.asr_configured ? '检测到模型/配置，未做麦克风探活' : '未检测到可用模型或配置' }}</small>
                  </div>
                  <div class="system-item">
                    <span>大模型解析</span>
                    <strong class="status-value">
                      <i :class="stats.system.llm_configured ? 'online' : 'offline'"></i>
                      {{ stats.system.llm_configured ? '已配置' : '未配置' }}
                    </strong>
                    <small>{{ stats.system.llm_configured ? '仅检测到凭据，未验证实际调用' : '未检测到凭据，可尝试规则路径' }}</small>
                  </div>
                  <div class="system-item">
                    <span>本地数据库</span>
                    <strong>{{ formatDatabaseSize(stats.system.db_size_kb) }}</strong>
                    <small>{{ formatInteger(stats.system.stations) }} 条车站/机场基础节点</small>
                  </div>
                </div>
              </article>
            </section>
          </main>

          <footer class="stats-footer">
            <span>本机已记录样本；成功率/耗时/趋势非 ASR 准确率或端到端任务成功率 · <code>/api/stats/overview</code></span>
            <span class="footer-shortcut"><kbd>Esc</kbd> 退出全屏</span>
          </footer>
        </div>
      </section>
    </Transition>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { getStatsOverview } from '@/api'
import {
  normalizeOverview,
  formatInteger,
  formatPercent,
  formatLatency,
  formatUptime,
  formatConfidence,
  formatDatabaseSize,
  asrBackendLabel,
  buildTrend,
  buildIntentBars,
  buildMethodSplit,
} from '@/utils/statsFormat'

const props = defineProps({
  modelValue: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits(['update:modelValue', 'close'])

const REFRESH_INTERVAL = 10000
const EMPTY_STATS = () => normalizeOverview(null)

const stats = ref(EMPTY_STATS())
const loading = ref(false)
const error = ref('')
const hasLoaded = ref(false)
const lastReceivedAt = ref('')
const closeButton = ref(null)

let refreshTimer = null
let requestInFlight = false
let active = false
let disposed = false
let previousBodyOverflow = null
let previousActiveElement = null

const trend = computed(() => buildTrend(stats.value.voice.daily))
const intentBars = computed(() => buildIntentBars(stats.value.voice.by_intent, 7))
const method = computed(() => buildMethodSplit(stats.value.voice.llm_count, stats.value.voice.rule_count))
const hiddenIntentCount = computed(() => Math.max(0, stats.value.voice.by_intent.length - intentBars.value.length))

const displayGeneratedAt = computed(() => {
  if (stats.value.generated_at) return stats.value.generated_at
  if (lastReceivedAt.value) return `本机接收 ${lastReceivedAt.value}`
  return hasLoaded.value ? '接口未提供时间' : '等待首次同步'
})

const trendAriaLabel = computed(() => {
  if (!trend.value.items.length) return '暂无近七天语音请求数据'
  return trend.value.items
    .map((item) => `${item.date || '日期未知'} ${item.count} 次`)
    .join('，')
})

const kpis = computed(() => [
  {
    label: '总日程',
    value: formatInteger(stats.value.events.total),
    unit: '项',
    note: `本周一以来 ${formatInteger(stats.value.events.this_week)}（未排除更远日期）· 本月 ${formatInteger(stats.value.events.this_month)}`,
  },
  {
    label: '今日日程',
    value: formatInteger(stats.value.events.today),
    unit: '项',
    note: stats.value.events.today > 0 ? '今天的行程已纳入日程' : '今天暂无日程安排',
  },
  {
    label: '语音请求',
    value: formatInteger(stats.value.voice.total),
    unit: '次',
    note: `成功 ${formatInteger(stats.value.voice.success)} 次`,
  },
  {
    label: '请求处理成功率',
    value: formatPercent(stats.value.voice.success_rate),
    unit: '',
    note: `已记录请求口径，非 ASR 汉字准确率；成功记录平均置信度 ${formatConfidence(stats.value.voice.avg_confidence)}`,
  },
  {
    label: '成功请求平均耗时',
    value: formatLatency(stats.value.voice.avg_latency_ms),
    unit: '',
    note: '仅统计 success=1 的已记录请求，非全部聊天或端到端任务耗时',
  },
  {
    label: '车站数据',
    value: formatInteger(stats.value.system.stations),
    unit: '条',
    note: `本地数据库 ${formatDatabaseSize(stats.value.system.db_size_kb)}`,
  },
])

function unwrapOverview(response) {
  if (response && typeof response === 'object' && response.status === 'error') {
    throw new Error(response.message || '统计服务返回错误')
  }
  if (response && typeof response === 'object' && Object.prototype.hasOwnProperty.call(response, 'data')) {
    return response.data
  }
  return response
}

function chineseErrorMessage(err) {
  const detail = err?.response?.data?.detail
  const serverMessage = typeof detail === 'string'
    ? detail
    : detail?.message || err?.response?.data?.message
  if (typeof serverMessage === 'string' && /[\u3400-\u9fff]/.test(serverMessage)) {
    return serverMessage
  }

  if (err?.code === 'ECONNABORTED' || /timeout/i.test(err?.message || '')) {
    return '请求超时，请确认本地后端已启动后重试。'
  }
  if (!err?.response) {
    return '无法连接本地统计服务，请确认后端正在运行。'
  }
  const status = Number(err.response.status)
  if (status >= 500) return `统计服务暂时不可用（HTTP ${status}），请稍后重试。`
  return `统计请求未成功（HTTP ${Number.isFinite(status) ? status : '未知'}），请稍后重试。`
}

async function loadStats(manual = false) {
  if (!props.modelValue || requestInFlight || disposed) return
  if (typeof document !== 'undefined' && document.hidden) return

  requestInFlight = true
  loading.value = true
  if (manual) error.value = ''

  try {
    const response = await getStatsOverview()
    if (disposed || !props.modelValue) return
    stats.value = normalizeOverview(unwrapOverview(response))
    hasLoaded.value = true
    error.value = ''
    lastReceivedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  } catch (err) {
    if (!disposed && props.modelValue) {
      error.value = chineseErrorMessage(err)
    }
  } finally {
    requestInFlight = false
    if (!disposed) loading.value = false
  }
}

function stopRefreshTimer() {
  if (refreshTimer !== null) {
    window.clearInterval(refreshTimer)
    refreshTimer = null
  }
}

function startRefreshTimer() {
  stopRefreshTimer()
  refreshTimer = window.setInterval(() => {
    if (!props.modelValue || document.hidden) return
    void loadStats(false)
  }, REFRESH_INTERVAL)
}

function lockBodyScroll() {
  if (previousBodyOverflow !== null || typeof document === 'undefined') return
  previousBodyOverflow = document.body.style.overflow
  document.body.style.overflow = 'hidden'
}

function unlockBodyScroll() {
  if (previousBodyOverflow === null || typeof document === 'undefined') return
  document.body.style.overflow = previousBodyOverflow
  previousBodyOverflow = null
}

function restoreFocus() {
  const target = previousActiveElement
  previousActiveElement = null
  if (target && typeof target.focus === 'function' && target.isConnected) {
    nextTick(() => target.focus())
  }
}

function activate() {
  if (active || disposed) return
  active = true
  if (typeof document !== 'undefined') {
    previousActiveElement = document.activeElement
    lockBodyScroll()
  }
  startRefreshTimer()
  void loadStats(false)
  nextTick(() => closeButton.value?.focus?.())
}

function deactivate() {
  if (!active) return
  active = false
  stopRefreshTimer()
  unlockBodyScroll()
  restoreFocus()
}

function closeDashboard() {
  emit('update:modelValue', false)
  emit('close')
}

function handleKeydown(event) {
  if (event.key !== 'Escape' || !props.modelValue) return
  event.preventDefault()
  closeDashboard()
}

function handleVisibilityChange() {
  if (!props.modelValue || document.hidden) return
  void loadStats(false)
}

watch(
  () => props.modelValue,
  (visible) => {
    if (visible) activate()
    else deactivate()
  },
)

onMounted(() => {
  window.addEventListener('keydown', handleKeydown)
  document.addEventListener('visibilitychange', handleVisibilityChange)
  if (props.modelValue) activate()
})

onUnmounted(() => {
  disposed = true
  window.removeEventListener('keydown', handleKeydown)
  document.removeEventListener('visibilitychange', handleVisibilityChange)
  deactivate()
  stopRefreshTimer()
})

</script>

<style scoped>
.stats-screen {
  --screen-gap: clamp(10px, 1.45vh, 18px);
  --panel-radius: clamp(12px, 0.9vw, 18px);
  --cyan: #42e8f5;
  --blue: #4b8dff;
  --violet: #9a7bff;
  --green: #55e6b2;
  --amber: #ffc66d;
  --text-main: #eaf7ff;
  --text-soft: #9db6cc;
  --text-dim: #66839c;
  position: fixed;
  inset: 0;
  z-index: 3000;
  width: 100vw;
  height: 100vh;
  height: 100dvh;
  overflow: hidden;
  box-sizing: border-box;
  padding: clamp(14px, 2vh, 26px) clamp(18px, 2.2vw, 40px) clamp(10px, 1.4vh, 18px);
  color: var(--text-main);
  font-family: "Microsoft YaHei", "PingFang SC", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  background:
    radial-gradient(circle at 16% -10%, rgba(24, 111, 164, 0.3), transparent 38%),
    radial-gradient(circle at 92% 8%, rgba(64, 67, 168, 0.2), transparent 34%),
    radial-gradient(circle at 50% 110%, rgba(12, 92, 117, 0.18), transparent 42%),
    #030a14;
  font-variant-numeric: tabular-nums;
}

.stats-screen *,
.stats-screen *::before,
.stats-screen *::after {
  box-sizing: border-box;
}

.stats-screen button {
  font: inherit;
}

.stats-screen button:focus-visible {
  outline: 2px solid var(--cyan);
  outline-offset: 3px;
}

.stats-atmosphere {
  position: absolute;
  inset: 0;
  pointer-events: none;
  opacity: 0.22;
  background-image:
    linear-gradient(rgba(80, 174, 215, 0.08) 1px, transparent 1px),
    linear-gradient(90deg, rgba(80, 174, 215, 0.08) 1px, transparent 1px);
  background-size: 56px 56px;
  mask-image: linear-gradient(to bottom, black, transparent 82%);
}

.stats-atmosphere::after {
  content: "";
  position: absolute;
  left: 8%;
  right: 8%;
  top: 0;
  height: 1px;
  background: linear-gradient(90deg, transparent, var(--cyan), transparent);
  box-shadow: 0 0 24px 4px rgba(66, 232, 245, 0.35);
}

.stats-content {
  position: relative;
  z-index: 1;
  width: 100%;
  max-width: 1840px;
  height: 100%;
  min-height: 0;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--screen-gap);
}

.stats-header {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  min-height: 62px;
}

.title-group {
  min-width: 0;
}

.eyebrow {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-bottom: 5px;
  color: #6fd8e8;
  font-size: clamp(10px, 0.75vw, 13px);
  letter-spacing: 0.18em;
}

.eyebrow-line {
  width: 22px;
  height: 2px;
  background: linear-gradient(90deg, var(--cyan), transparent);
}

.title-group h2 {
  margin: 0;
  font-size: clamp(23px, 2vw, 36px);
  line-height: 1.16;
  font-weight: 700;
  letter-spacing: 0.06em;
  background: linear-gradient(100deg, #ffffff 10%, #b9f5ff 52%, #78b9ff 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  text-shadow: 0 0 28px rgba(73, 196, 235, 0.16);
}

.header-controls {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: clamp(10px, 1vw, 18px);
  flex: 0 0 auto;
}

.live-state {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 7px 11px;
  border: 1px solid rgba(85, 230, 178, 0.22);
  border-radius: 999px;
  color: #8fe9cb;
  background: rgba(31, 111, 91, 0.12);
  font-size: clamp(11px, 0.78vw, 13px);
  white-space: nowrap;
}

.live-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--green);
  box-shadow: 0 0 0 4px rgba(85, 230, 178, 0.09), 0 0 12px rgba(85, 230, 178, 0.7);
  animation: stats-pulse 2.2s ease-in-out infinite;
}

.live-state.loading .live-dot {
  background: var(--cyan);
}

.live-state.error {
  color: #ffc4c4;
  border-color: rgba(255, 118, 118, 0.3);
  background: rgba(157, 48, 58, 0.14);
}

.live-state.error .live-dot {
  background: #ff7d86;
  box-shadow: 0 0 12px rgba(255, 125, 134, 0.6);
  animation: none;
}

.update-time {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 168px;
  padding-left: clamp(10px, 1vw, 18px);
  border-left: 1px solid rgba(137, 183, 213, 0.16);
}

.update-time > span {
  color: var(--text-dim);
  font-size: 10px;
  letter-spacing: 0.12em;
}

.update-time strong {
  color: #d4e9f7;
  font-size: clamp(12px, 0.85vw, 15px);
  font-weight: 600;
  letter-spacing: 0.03em;
}

.update-time small {
  color: var(--text-dim);
  font-size: clamp(9px, 0.65vw, 11px);
  white-space: nowrap;
}

.control-button {
  height: clamp(36px, 4vh, 44px);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  padding: 0 clamp(10px, 0.9vw, 15px);
  border-radius: 9px;
  border: 1px solid rgba(117, 177, 214, 0.24);
  color: #c8e5f5;
  background: rgba(21, 54, 80, 0.42);
  cursor: pointer;
  transition: border-color 0.2s ease, background 0.2s ease, color 0.2s ease;
  white-space: nowrap;
}

.control-button:hover:not(:disabled) {
  border-color: rgba(66, 232, 245, 0.58);
  color: #ffffff;
  background: rgba(30, 91, 123, 0.46);
}

.control-button:disabled {
  opacity: 0.58;
  cursor: wait;
}

.control-button svg {
  width: 17px;
  height: 17px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.control-button .spinning {
  animation: stats-spin 0.9s linear infinite;
}

.close-button kbd {
  margin-left: 2px;
  padding: 2px 5px;
  border: 1px solid rgba(157, 182, 204, 0.22);
  border-radius: 4px;
  color: var(--text-dim);
  background: rgba(3, 10, 20, 0.35);
  font-family: inherit;
  font-size: 10px;
}

.error-banner {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 48px;
  padding: 9px 14px;
  border: 1px solid rgba(255, 126, 126, 0.32);
  border-left: 3px solid #ff777f;
  border-radius: 10px;
  background: rgba(87, 27, 38, 0.46);
  color: #ffd7d7;
}

.error-banner > svg {
  flex: 0 0 auto;
  width: 22px;
  height: 22px;
  fill: none;
  stroke: #ff9299;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.error-copy {
  min-width: 0;
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 12px;
  flex: 1;
}

.error-copy strong {
  font-size: 13px;
  white-space: nowrap;
}

.error-copy span,
.error-copy small {
  font-size: 12px;
  color: #e7b4b8;
}

.error-copy small {
  color: #c7979e;
}

.error-banner > button {
  flex: 0 0 auto;
  padding: 6px 12px;
  border-radius: 6px;
  border: 1px solid rgba(255, 177, 177, 0.35);
  color: #ffe7e7;
  background: rgba(160, 57, 67, 0.38);
  cursor: pointer;
}

.error-banner > button:hover {
  background: rgba(190, 67, 79, 0.52);
}

.stats-body {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: var(--screen-gap);
}

.kpi-grid {
  flex: 0 0 auto;
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: clamp(9px, 0.85vw, 15px);
}

.kpi-card {
  position: relative;
  min-width: 0;
  min-height: clamp(108px, 12.5vh, 138px);
  padding: clamp(12px, 1.35vh, 18px) clamp(13px, 1.05vw, 20px);
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  border: 1px solid rgba(103, 167, 205, 0.18);
  border-radius: var(--panel-radius);
  background:
    linear-gradient(145deg, rgba(20, 51, 77, 0.68), rgba(8, 23, 40, 0.78)),
    #081726;
  box-shadow: inset 0 1px 0 rgba(205, 240, 255, 0.035), 0 10px 30px rgba(0, 0, 0, 0.12);
}

.kpi-card::before {
  content: "";
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 2px;
  background: linear-gradient(to bottom, var(--kpi-color, var(--cyan)), transparent 78%);
  opacity: 0.8;
}

.kpi-card::after {
  content: "";
  position: absolute;
  width: 110px;
  height: 110px;
  right: -52px;
  top: -62px;
  border-radius: 50%;
  background: var(--kpi-color, var(--cyan));
  filter: blur(42px);
  opacity: 0.09;
  pointer-events: none;
}

.kpi-1 { --kpi-color: #42e8f5; }
.kpi-2 { --kpi-color: #55e6b2; }
.kpi-3 { --kpi-color: #4b8dff; }
.kpi-4 { --kpi-color: #9a7bff; }
.kpi-5 { --kpi-color: #ffc66d; }
.kpi-6 { --kpi-color: #58c6e8; }

.kpi-topline {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.kpi-label {
  color: #a9c2d6;
  font-size: clamp(12px, 0.86vw, 15px);
  letter-spacing: 0.06em;
  white-space: nowrap;
}

.kpi-index {
  color: rgba(137, 183, 211, 0.3);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 10px;
}

.kpi-value {
  display: flex;
  align-items: baseline;
  gap: 7px;
  min-width: 0;
  margin: 7px 0 6px;
  white-space: nowrap;
}

.kpi-value strong {
  min-width: 0;
  color: #f2fbff;
  font-family: "DIN Alternate", "Bahnschrift", "Microsoft YaHei", sans-serif;
  font-size: clamp(32px, 2.65vw, 48px);
  line-height: 1;
  font-weight: 700;
  letter-spacing: -0.02em;
  text-shadow: 0 0 22px color-mix(in srgb, var(--kpi-color, var(--cyan)) 24%, transparent);
}

.kpi-value > span {
  color: var(--kpi-color, var(--cyan));
  font-size: clamp(11px, 0.76vw, 13px);
  font-weight: 500;
}

.kpi-note {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-dim);
  font-size: clamp(10px, 0.72vw, 12px);
}

.analytics-grid {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1.65fr) minmax(330px, 1fr);
  gap: var(--screen-gap);
}

.secondary-grid {
  flex: 0 0 clamp(142px, 18.2vh, 184px);
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(330px, 0.9fr) minmax(0, 1.45fr);
  gap: var(--screen-gap);
}

.panel {
  position: relative;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border: 1px solid rgba(103, 167, 205, 0.17);
  border-radius: var(--panel-radius);
  background:
    linear-gradient(155deg, rgba(16, 43, 66, 0.62), rgba(6, 19, 34, 0.82)),
    #071522;
  box-shadow: inset 0 1px 0 rgba(205, 240, 255, 0.03), 0 12px 32px rgba(0, 0, 0, 0.1);
}

.panel::before {
  content: "";
  position: absolute;
  top: 0;
  left: 22px;
  width: 72px;
  height: 1px;
  background: linear-gradient(90deg, var(--cyan), transparent);
  opacity: 0.65;
}

.panel-header {
  flex: 0 0 auto;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: clamp(12px, 1.4vh, 18px) clamp(14px, 1.25vw, 22px) 8px;
}

.panel-header.compact {
  padding-bottom: 6px;
}

.panel-kicker {
  display: block;
  margin-bottom: 3px;
  color: #5e91ad;
  font-size: clamp(9px, 0.64vw, 11px);
  letter-spacing: 0.16em;
}

.panel-header h3 {
  margin: 0;
  color: #dceef9;
  font-size: clamp(14px, 1vw, 18px);
  line-height: 1.3;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.panel-stats {
  display: flex;
  align-items: center;
  gap: clamp(10px, 1.2vw, 22px);
  padding-top: 8px;
  color: var(--text-dim);
  font-size: clamp(10px, 0.7vw, 12px);
  white-space: nowrap;
}

.panel-stats strong {
  margin: 0 3px;
  color: #9fdceb;
  font-size: clamp(12px, 0.85vw, 15px);
}

.panel-badge,
.system-local {
  margin-top: 7px;
  padding: 4px 9px;
  border: 1px solid rgba(88, 198, 232, 0.17);
  border-radius: 999px;
  color: #72a9bf;
  background: rgba(36, 100, 128, 0.1);
  font-size: 10px;
  white-space: nowrap;
}

.trend-content,
.intent-content {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: 0 clamp(14px, 1.25vw, 22px) clamp(10px, 1.1vh, 14px);
}

.trend-chart {
  position: relative;
  flex: 1 1 auto;
  min-height: 130px;
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: minmax(24px, 1fr);
  gap: clamp(7px, 1.1vw, 22px);
  align-items: stretch;
  padding: 18px clamp(4px, 0.6vw, 10px) 0;
}

.chart-grid-lines {
  position: absolute;
  left: 8px;
  right: 8px;
  top: 26px;
  bottom: 31px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  pointer-events: none;
}

.chart-grid-lines i {
  display: block;
  width: 100%;
  border-top: 1px dashed rgba(123, 174, 202, 0.1);
}

.trend-column {
  position: relative;
  z-index: 1;
  min-width: 0;
  min-height: 0;
  display: grid;
  grid-template-rows: 23px minmax(0, 1fr) 25px;
  align-items: center;
}

.trend-count {
  align-self: end;
  padding-bottom: 5px;
  color: #8eb8ca;
  text-align: center;
  font-size: clamp(10px, 0.72vw, 12px);
}

.trend-track {
  position: relative;
  align-self: stretch;
  min-height: 0;
}

.trend-bar {
  position: absolute;
  left: 50%;
  bottom: 0;
  width: min(54px, 68%);
  min-height: 2px;
  transform: translateX(-50%);
  border-radius: 6px 6px 2px 2px;
  background: linear-gradient(to top, rgba(26, 112, 167, 0.6), #38cfe4 72%, #a3f7ff);
  box-shadow: 0 0 18px rgba(66, 232, 245, 0.16);
  transition: height 0.45s ease;
}

.trend-column.latest .trend-bar {
  background: linear-gradient(to top, rgba(42, 126, 139, 0.72), #55e6b2 70%, #c1ffea);
  box-shadow: 0 0 20px rgba(85, 230, 178, 0.2);
}

.trend-bar.zero {
  height: 2px !important;
  background: rgba(100, 151, 177, 0.24);
  box-shadow: none;
}

.trend-date {
  align-self: end;
  padding-top: 7px;
  color: #7696ad;
  text-align: center;
  font-size: clamp(10px, 0.72vw, 12px);
  white-space: nowrap;
}

.chart-note {
  flex: 0 0 auto;
  margin: 4px 0 0;
  color: var(--text-dim);
  font-size: clamp(9px, 0.66vw, 11px);
  line-height: 1.4;
}

.intent-list {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  justify-content: space-around;
  gap: clamp(7px, 1.15vh, 13px);
  padding: 7px 2px 4px;
  scrollbar-width: thin;
  scrollbar-color: rgba(98, 163, 194, 0.3) transparent;
}

.intent-row {
  display: grid;
  grid-template-columns: minmax(100px, 0.9fr) minmax(80px, 1.5fr) 50px;
  align-items: center;
  gap: clamp(8px, 0.8vw, 14px);
  min-height: 25px;
}

.intent-meta {
  min-width: 0;
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.intent-meta > span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #b6ccdc;
  font-size: clamp(11px, 0.78vw, 13px);
}

.intent-meta strong {
  color: #dff5ff;
  font-size: clamp(12px, 0.85vw, 15px);
  white-space: nowrap;
}

.intent-meta small {
  color: var(--text-dim);
  font-size: 9px;
  font-weight: 400;
}

.intent-track {
  height: 7px;
  overflow: hidden;
  border-radius: 999px;
  background: rgba(104, 159, 189, 0.1);
}

.intent-fill {
  height: 100%;
  min-width: 0;
  border-radius: inherit;
  background: linear-gradient(90deg, #327fc5, #46d8e7);
  box-shadow: 0 0 12px rgba(66, 232, 245, 0.2);
  transition: width 0.45s ease;
}

.intent-row:nth-child(3n + 2) .intent-fill {
  background: linear-gradient(90deg, #675bc5, #9a7bff);
}

.intent-row:nth-child(3n) .intent-fill {
  background: linear-gradient(90deg, #278e83, #55e6b2);
}

.intent-percent {
  color: #7598ae;
  text-align: right;
  font-size: clamp(10px, 0.7vw, 12px);
}

.empty-state {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 7px;
  padding: 12px 20px 20px;
  text-align: center;
}

.empty-state svg {
  width: clamp(84px, 7vw, 116px);
  height: auto;
  margin-bottom: 2px;
  fill: none;
  stroke: #31586e;
  stroke-width: 1.4;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.empty-state .empty-axis {
  stroke-dasharray: 3 5;
  opacity: 0.55;
}

.empty-state .empty-line {
  stroke: #3c8ba1;
  stroke-width: 2;
}

.empty-state .empty-dot {
  fill: #3c8ba1;
  stroke: none;
}

.empty-state strong {
  color: #9ab8ca;
  font-size: clamp(12px, 0.85vw, 15px);
  font-weight: 500;
}

.empty-state > span {
  color: var(--text-dim);
  font-size: clamp(10px, 0.7vw, 12px);
  line-height: 1.5;
}

.method-total {
  display: flex;
  align-items: baseline;
  gap: 5px;
  padding-top: 4px;
  white-space: nowrap;
}

.method-total strong {
  color: #dff6ff;
  font-size: clamp(18px, 1.35vw, 25px);
}

.method-total span {
  color: var(--text-dim);
  font-size: 10px;
}

.method-stack {
  flex: 0 0 auto;
  height: 8px;
  margin: 6px clamp(14px, 1.25vw, 22px) 10px;
  display: flex;
  overflow: hidden;
  gap: 3px;
  border-radius: 999px;
  background: rgba(104, 159, 189, 0.1);
}

.method-stack > div {
  height: 100%;
  min-width: 0;
  transition: width 0.45s ease;
}

.method-llm {
  border-radius: 999px 2px 2px 999px;
  background: linear-gradient(90deg, #476de0, #7ea5ff);
}

.method-rule {
  border-radius: 2px 999px 999px 2px;
  background: linear-gradient(90deg, #259c8e, #55e6b2);
}

.method-legend {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  padding: 0 clamp(14px, 1.25vw, 22px) clamp(11px, 1.2vh, 15px);
}

.method-item {
  min-width: 0;
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto auto;
  align-items: center;
  gap: 8px;
  padding: 8px 11px;
  border: 1px solid rgba(112, 165, 195, 0.1);
  border-radius: 8px;
  background: rgba(9, 28, 45, 0.42);
  font-size: clamp(10px, 0.73vw, 12px);
  color: #94afc2;
  white-space: nowrap;
}

.legend-dot {
  width: 7px;
  height: 7px;
  border-radius: 2px;
  background: #7ea5ff;
}

.method-item.rule .legend-dot {
  background: var(--green);
}

.method-item strong {
  color: #e1f3fc;
  font-size: clamp(14px, 1vw, 18px);
}

.method-item small {
  min-width: 38px;
  color: #6f91a8;
  text-align: right;
  font-size: 10px;
}

.system-grid {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: clamp(8px, 0.8vw, 13px);
  padding: 3px clamp(14px, 1.25vw, 22px) clamp(11px, 1.2vh, 15px);
}

.system-item {
  min-width: 0;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 4px;
  padding: 7px 11px;
  border-left: 1px solid rgba(111, 166, 196, 0.14);
}

.system-item:first-child {
  border-left: 0;
  padding-left: 0;
}

.system-item > span {
  color: var(--text-dim);
  font-size: clamp(10px, 0.68vw, 11px);
}

.system-item > strong {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #d6eaf5;
  font-size: clamp(12px, 0.9vw, 16px);
  font-weight: 600;
}

.system-item > small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #63849a;
  font-size: clamp(9px, 0.64vw, 10px);
}

.status-value {
  display: flex;
  align-items: center;
  gap: 7px;
}

.status-value i {
  flex: 0 0 auto;
  width: 7px;
  height: 7px;
  border-radius: 50%;
}

.status-value i.online {
  background: var(--green);
  box-shadow: 0 0 9px rgba(85, 230, 178, 0.55);
}

.status-value i.offline {
  background: var(--amber);
  box-shadow: 0 0 9px rgba(255, 198, 109, 0.35);
}

.stats-footer {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  color: #4f7188;
  font-size: clamp(9px, 0.65vw, 11px);
  letter-spacing: 0.03em;
}

.stats-footer code {
  color: #668ca3;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.footer-shortcut {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}

.stats-footer kbd {
  padding: 1px 5px;
  border: 1px solid rgba(117, 160, 185, 0.18);
  border-radius: 4px;
  font-family: inherit;
}

.stats-screen-fade-enter-active,
.stats-screen-fade-leave-active {
  transition: opacity 0.22s ease;
}

.stats-screen-fade-enter-active .stats-content,
.stats-screen-fade-leave-active .stats-content {
  transition: transform 0.22s ease;
}

.stats-screen-fade-enter-from,
.stats-screen-fade-leave-to {
  opacity: 0;
}

.stats-screen-fade-enter-from .stats-content,
.stats-screen-fade-leave-to .stats-content {
  transform: scale(0.992);
}

@keyframes stats-spin {
  to { transform: rotate(360deg); }
}

@keyframes stats-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.55; }
}

@media (max-width: 1200px) {
  .stats-screen {
    overflow-y: auto;
  }

  .stats-content {
    height: auto;
    min-height: 100%;
  }

  .stats-header {
    align-items: flex-start;
  }

  .live-state,
  .update-time small,
  .close-button span,
  .close-button kbd {
    display: none;
  }

  .stats-body {
    overflow: visible;
  }

  .analytics-grid,
  .secondary-grid {
    grid-template-columns: 1fr;
    flex: none;
  }

  .analytics-grid .panel {
    min-height: 330px;
  }

  .secondary-grid .panel {
    min-height: 160px;
  }
}

@media (max-width: 1100px) {
  .kpi-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 760px) {
  .stats-header {
    flex-direction: column;
    gap: 12px;
  }

  .header-controls {
    width: 100%;
    justify-content: flex-start;
    flex-wrap: wrap;
  }

  .update-time {
    border-left: 0;
    padding-left: 0;
    min-width: 0;
  }

  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .system-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .method-legend {
    grid-template-columns: 1fr;
  }

  .panel-stats {
    flex-direction: column;
    align-items: flex-end;
    gap: 3px;
  }
}

@media (max-height: 780px) and (min-width: 1201px) {
  .stats-screen {
    overflow-y: auto;
  }

  .stats-content {
    height: auto;
    min-height: 100%;
  }

  .stats-body {
    flex: none;
  }

  .kpi-card {
    min-height: 96px;
  }

  .analytics-grid {
    flex: none;
  }

  .analytics-grid .panel {
    min-height: 300px;
  }

  .secondary-grid {
    flex-basis: 142px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .stats-screen *,
  .stats-screen *::before,
  .stats-screen *::after {
    animation-duration: 0.01ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.01ms !important;
  }
}
</style>
