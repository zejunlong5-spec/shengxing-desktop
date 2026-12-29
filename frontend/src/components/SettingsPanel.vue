<template>
  <el-dialog
    :model-value="modelValue"
    @update:model-value="onDialogVisibility"
    title="显示与无障碍设置"
    width="560px"
    :close-on-click-modal="false"
    append-to-body
  >
    <div class="mode-row">
      <div
        class="mode-card"
        :class="{ active: settings.mode === 'standard' }"
        role="button" tabindex="0" :aria-pressed="settings.mode === 'standard'" aria-label="标准模式：完整月历和全部功能"
        @click="chooseMode('standard')" @keyup.enter="chooseMode('standard')" @keyup.space.prevent="chooseMode('standard')"
      >
        <div class="mode-name">标准模式</div>
        <div class="mode-desc">普通用户默认，界面与功能完整呈现。</div>
      </div>
      <div
        class="mode-card care"
        :class="{ active: settings.mode === 'care' }"
        role="button" tabindex="0" :aria-pressed="settings.mode === 'care'" aria-label="安心模式：大字、极简、全程语音反馈"
        @click="chooseMode('care')" @keyup.enter="chooseMode('care')" @keyup.space.prevent="chooseMode('care')"
      >
        <div class="mode-name">安心模式</div>
        <div class="mode-desc">适合老人与视障朋友：大字、极简、全程语音反馈。</div>
      </div>
    </div>

    <div class="voice-mode-tip">🎤 也可以直接对小伴说：「切换到安心模式」或「切换到标准模式」。</div>

    <div class="divider">以下选项可单独微调（切换模式会重置为对应预设）</div>

    <div class="toggle-list">
      <div v-for="key in TOGGLE_KEYS" :key="key" class="toggle-row">
        <div class="toggle-info">
          <div class="toggle-title">{{ SETTING_LABELS[key].title }}</div>
          <div class="toggle-desc">{{ SETTING_LABELS[key].desc }}</div>
        </div>
        <el-switch :model-value="settings[key]" @change="() => flip(key)" />
      </div>
    </div>

    <div v-if="settings.isCare" class="speech-volume-row">
      <div class="toggle-info">
        <div class="toggle-title">朗读音量</div>
        <div class="toggle-desc">只调整人声朗读，不影响提示音和 Windows 总音量；切换模式时保留。使用 NVDA 时由 NVDA 自身音量控制。</div>
      </div>
      <div class="volume-control">
        <el-slider
          :model-value="settings.speechVolume"
          :min="0"
          :max="100"
          :step="1"
          :show-tooltip="false"
          aria-label="朗读音量"
          @input="changeSpeechVolume"
        />
        <span class="volume-value" aria-live="polite">
          {{ settings.speechVolume }}%<template v-if="settings.speechVolume === 0">（静音）</template>
        </span>
        <el-button size="small" :disabled="settings.speechVolume === 0" @click="previewSpeechVolume(settings.speechVolume)">
          试听
        </el-button>
      </div>
    </div>

    <div v-if="settings.isCare" class="speech-volume-row">
      <div class="toggle-info">
        <div class="toggle-title">朗读语速</div>
        <div class="toggle-desc">视障用户常听 1.5–2 倍，熟练后更快更省时；听不清可用 0.75 倍。切换模式时保留。</div>
      </div>
      <div class="volume-control">
        <el-slider
          :model-value="rateIndex"
          :min="0"
          :max="5"
          :step="1"
          :show-tooltip="false"
          aria-label="朗读语速"
          @input="changeSpeechRate"
        />
        <span class="volume-value" aria-live="polite">{{ rateLabel }}</span>
        <el-button size="small" @click="previewSpeechRate">试听</el-button>
      </div>
    </div>

    <div class="divider">常用城市（日程简报与出行）</div>
    <div class="speech-volume-row">
      <div class="toggle-info">
        <div class="toggle-title">我的城市</div>
        <div class="toggle-desc">用于每日简报、12306 订票计划和出门提醒的出发地；火车票、机票查询的出发城市也会同步。不设置会按「北京」计算。</div>
      </div>
      <div class="volume-control">
        <el-input
          :model-value="homeCity"
          size="small"
          maxlength="20"
          placeholder="如 武汉"
          aria-label="我的城市"
          style="width:130px"
          @update:model-value="onHomeCityInput"
          @change="saveHomeCity"
        />
      </div>
    </div>

    <div class="divider">每日简报（独立于模式预设）</div>
    <div class="toggle-row">
      <div class="toggle-info">
        <div class="toggle-title">主动播报今日简报</div>
        <div class="toggle-desc">开启后，桌宠在设定时间播报一次当日日程；正在录音、阅读或导航时自动延后。仅桌宠常驻时生效，默认关闭。</div>
      </div>
      <div class="briefing-controls">
        <el-time-picker
          :model-value="settings.briefingTime"
          format="HH:mm"
          value-format="HH:mm"
          :clearable="false"
          size="small"
          placeholder="时间"
          aria-label="每日简报时间"
          @update:model-value="changeBriefingTime"
        />
        <el-switch :model-value="settings.briefingEnabled" @change="flipBriefing" />
      </div>
    </div>
    <div class="briefing-hint">想立刻收听：右键桌宠 →「听今日简报」，或对小伴说「今日简报」。</div>

    <div class="divider">每日时事热点（联网搜索 + AI 摘要）</div>
    <div class="news-settings">
      <div class="toggle-row">
        <div class="toggle-info">
          <div class="toggle-title">定时播报今日时事热点</div>
          <div class="toggle-desc">每天两档综合要闻，每次最多 5 条；无法与搜索来源核对的内容会被舍弃，因此可能少于 5 条。到点忙碌会延后，120 分钟内空闲时补播；后一档到点后不再补前一档。切换模式保留设置。</div>
        </div>
        <el-switch
          :model-value="settings.newsEnabled"
          aria-label="定时播报时事热点"
          @change="flipNews"
        />
      </div>
      <div class="news-times">
        <label class="news-time-field">
          <span>第一档</span>
          <el-time-picker
            :model-value="settings.newsTimes[0]"
            format="HH:mm"
            value-format="HH:mm"
            :clearable="false"
            size="small"
            placeholder="第一档时间"
            aria-label="时事热点第一档时间"
            @update:model-value="(value) => changeNewsTime(0, value)"
          />
        </label>
        <label class="news-time-field">
          <span>第二档</span>
          <el-time-picker
            :model-value="settings.newsTimes[1]"
            format="HH:mm"
            value-format="HH:mm"
            :clearable="false"
            size="small"
            placeholder="第二档时间"
            aria-label="时事热点第二档时间"
            @update:model-value="(value) => changeNewsTime(1, value)"
          />
        </label>
        <el-button
          type="primary"
          plain
          size="small"
          class="news-preview-button"
          :loading="newsLoading"
          @click="previewNews"
        >
          {{ newsLoading ? '正在搜索整理…' : '立即播报' }}
        </el-button>
      </div>
      <div class="briefing-hint">
        需要联网和智谱搜索服务，每档会进行综合、科技两次检索，可能产生接口费用。仅应用运行时自动播报；完全退出后不运行，重新打开时可在补播窗口内补上。NVDA 朗读时由 NVDA 控制音量。
      </div>
      <div v-if="newsStatus" class="news-status" :class="{ error: newsError }" role="status" aria-live="polite">
        {{ newsStatus }}
      </div>
      <div v-if="newsItems.length" class="news-sources" aria-label="本次新闻来源">
        <div class="news-sources-title">本次新闻来源（点击可打开核对）：</div>
        <ol>
          <li v-for="(item, index) in newsItems" :key="`${item.url}-${index}`">
            <a :href="item.url" target="_blank" rel="noopener noreferrer">
              {{ index + 1 }}. {{ item.title }} — {{ item.source_name || item.media || '查看来源' }}
            </a>
          </li>
        </ol>
      </div>
    </div>

    <template #footer>
      <el-button type="primary" @click="closePanel">完成</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, computed } from 'vue'
import { useSettingsStore, SETTING_LABELS, TOGGLE_KEYS, SPEECH_RATE_OPTIONS, SPEECH_RATE_LABELS } from '@/stores/settings'
import { useCue } from '@/composables/useCue'
import { useSpeech } from '@/composables/useSpeech'
import { getNewsHotspots } from '@/api'
import { useCalendarStore } from '@/stores/calendar'

defineProps({ modelValue: Boolean })
const emit = defineEmits(['update:modelValue'])

const settings = useSettingsStore()
const calendar = useCalendarStore()
const cue = useCue()
const { speak } = useSpeech()

// 常用城市：写 calendar store（localStorage.homeCity），日程简报/订票计划/出门提醒都读它
// 同时同步车次/机票查询的出发城市（calendar.setHomeCity 里一起写）
const homeCity = ref(calendar.homeCity || '')
let homeCityTimer = null
function saveHomeCity() {
  if (homeCityTimer) { clearTimeout(homeCityTimer); homeCityTimer = null }
  // 清空输入（全选重输时的中间态、或误删）不算有效城市：还原当前值，
  // 不能走 setHomeCity('') —— 那会回落北京，把用户刚设好的城市冲掉。
  const v = String(homeCity.value || '').trim()
  if (!v) { homeCity.value = calendar.homeCity; return }
  calendar.setHomeCity(v)
  homeCity.value = calendar.homeCity
  cue?.success?.()
}
// 输入即保存（防抖 400ms）：不用等回车或失焦——用户输入完直接点别处也不会丢
function onHomeCityInput(v) {
  homeCity.value = v
  if (homeCityTimer) clearTimeout(homeCityTimer)
  const trimmed = String(v || '').trim()
  if (!trimmed) return            // 清空正在重输时不立刻回落到「北京」
  homeCityTimer = setTimeout(() => {
    homeCityTimer = null
    calendar.setHomeCity(trimmed)
    homeCity.value = calendar.homeCity
  }, 400)
}

function changeSpeechVolume(value) {
  // 拖动和方向键只更新音量并作用于当前朗读，试听由按钮显式触发，避免连续 TTS。
  settings.setSpeechVolume(value)
}
function previewSpeechVolume(value) {
  if (!Number.isFinite(Number(value)) || Number(value) <= 0) return
  settings.setSpeechVolume(value)
  speak('这是朗读音量试听，您可以继续调整。')
}
// 朗读语速：滑块用档位索引，落库是 '+25%' 这类字符串（后端 TTS 直接吃）
const rateIndex = computed(() => {
  const i = SPEECH_RATE_OPTIONS.indexOf(settings.speechRate)
  return i < 0 ? 1 : i
})
const rateLabel = computed(() => SPEECH_RATE_LABELS[settings.speechRate] || SPEECH_RATE_LABELS['+0%'])
function changeSpeechRate(value) {
  const i = Math.min(SPEECH_RATE_OPTIONS.length - 1, Math.max(0, Math.round(Number(value) || 0)))
  settings.setSpeechRate(SPEECH_RATE_OPTIONS[i])
}
function previewSpeechRate() {
  speak(`这是${(SPEECH_RATE_LABELS[settings.speechRate] || '正常速度').replace(/（.*?）/, '')}的试听，语速可以继续调整。`)
}
function onDialogVisibility(visible) {
  emit('update:modelValue', visible)
}
function closePanel() {
  onDialogVisibility(false)
}

function chooseMode(mode) {
  if (settings.mode === mode) return
  settings.setMode(mode)
  if (mode === 'care' && settings.speechVolume === 0) settings.setSpeechVolume(80)
  if (settings.auditoryFeedback) {
    cue.success()
  }
}
function flip(key) {
  settings.toggle(key)
  if (settings.auditoryFeedback) cue.tick()
}
function flipBriefing(enabled) {
  settings.setBriefing({ enabled: !!enabled })
  if (settings.auditoryFeedback) cue.tick()
}
function changeBriefingTime(time) {
  if (time) settings.setBriefing({ time })
}

const newsLoading = ref(false)
const newsStatus = ref('')
const newsError = ref(false)
const newsItems = ref([])
let newsRequestId = 0

function flipNews(enabled) {
  settings.setNews({ enabled: !!enabled })
  if (settings.auditoryFeedback) cue.tick()
}
function changeNewsTime(index, value) {
  if (!value) return
  const times = [...settings.newsTimes]
  times[index] = value
  settings.setNews({ times })
}
async function previewNews() {
  if (newsLoading.value) return
  const requestId = ++newsRequestId
  newsLoading.value = true
  newsError.value = false
  newsStatus.value = '正在联网搜索并整理新闻，通常需要十几秒…'
  newsItems.value = []
  try {
    const response = await getNewsHotspots()
    if (requestId !== newsRequestId) return
    const data = response?.data || {}
    if (!data.text) throw new Error('empty news')
    newsItems.value = Array.isArray(data.items) ? data.items.slice(0, 5) : []
    newsStatus.value = `已整理 ${newsItems.value.length || '几'} 条，正在朗读。新闻由 AI 根据搜索素材摘要，请打开来源核对。`
    await speak(data.text)
  } catch (error) {
    if (requestId !== newsRequestId) return
    newsError.value = true
    newsStatus.value = error?.response?.data?.detail?.message
      || error?.message
      || '时事热点暂时不可用，请检查网络和智谱搜索配置后再试。'
  } finally {
    if (requestId === newsRequestId) newsLoading.value = false
  }
}
</script>

<style scoped>
.mode-row {
  display: flex;
  gap: 14px;
  margin-bottom: 8px;
}
.mode-card {
  flex: 1;
  border: 2px solid #e4e9f0;
  border-radius: 14px;
  padding: 16px 18px;
  cursor: pointer;
  transition: all .15s;
  background: #fff;
}
.mode-card:hover { border-color: #b9c6dc; }
.mode-card.active {
  border-color: #409eff;
  background: #ecf5ff;
  box-shadow: 0 2px 10px rgba(64,158,255,.18);
}
.mode-card.care.active {
  border-color: #e6a23c;
  background: #fdf6ec;
  box-shadow: 0 2px 10px rgba(230,162,60,.2);
}
.mode-name { font-size: 18px; font-weight: 600; margin-bottom: 6px; }
.mode-desc { font-size: 13px; color: #6b7a90; line-height: 1.6; }
.voice-mode-tip {
  margin: 12px 0 4px;
  padding: 10px 14px;
  border-radius: 10px;
  background: #ecf5ff;
  color: #2b6cb0;
  font-size: 14px;
  line-height: 1.6;
}
.divider {
  font-size: 12px;
  color: #9aa4b2;
  margin: 16px 0 10px;
}
.toggle-list { display: flex; flex-direction: column; gap: 4px; }
.speech-volume-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  margin-top: 10px;
  padding: 14px 16px;
  border: 1px solid #f0d9b5;
  border-radius: 12px;
  background: #fffaf2;
}
.volume-control {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 230px;
  flex-shrink: 0;
}
.volume-control .el-slider { flex: 1; min-width: 90px; }
.volume-value {
  min-width: 70px;
  color: #8a5a17;
  font-size: 14px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.toggle-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 4px;
  border-bottom: 1px solid #f0f2f5;
}
.toggle-row:last-child { border-bottom: none; }
.toggle-info { flex: 1; padding-right: 16px; min-width: 0; }
.toggle-title { font-size: 15px; font-weight: 600; color: #303133; }
.toggle-desc { font-size: 12.5px; color: #8a94a6; margin-top: 3px; line-height: 1.5; }
.briefing-controls { display: flex; align-items: center; gap: 10px; flex-shrink: 0; }
.briefing-hint { margin-top: 8px; font-size: 12.5px; color: #8a94a6; line-height: 1.6; }
.news-settings {
  padding: 4px 14px 14px;
  border: 1px solid #e4ebf5;
  border-radius: 12px;
  background: #fbfdff;
}
.news-times { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; margin-top: 12px; }
.news-time-field { display: flex; align-items: center; gap: 8px; color: #526071; font-size: 14px; }
.news-preview-button { margin-left: auto; }
.news-status { margin-top: 10px; color: #2b6cb0; font-size: 13px; line-height: 1.6; }
.news-status.error { color: #c0392b; }
.news-sources { margin-top: 12px; padding-top: 10px; border-top: 1px solid #e4ebf5; font-size: 13px; }
.news-sources-title { color: #526071; margin-bottom: 6px; }
.news-sources ol { margin: 0; padding-left: 22px; }
.news-sources li { margin: 6px 0; line-height: 1.5; overflow-wrap: anywhere; }
.news-sources a { color: #1d5fae; }
:global(body.mode-care .news-time-field),
:global(body.mode-care .news-status),
:global(body.mode-care .news-sources) { font-size: 17px; }
:global(body.mode-care .news-sources-title) { font-size: 18px; }
@media (max-width: 600px) {
  .toggle-row { flex-wrap: wrap; gap: 10px; }
  .speech-volume-row { flex-wrap: wrap; gap: 10px; }
  .volume-control { width: 100%; }
  .briefing-controls { width: 100%; justify-content: flex-end; }
  .news-times { align-items: flex-start; }
  .news-time-field { width: 100%; justify-content: space-between; }
  .news-preview-button { margin-left: 0; width: 100%; }
}
/* 注意：必须把完整选择器放进 :global(...)。
   写成 :global(body.mode-care) .volume-control 时，当前 @vue/compiler-sfc 3.5.35
   会把后半段类名丢弃，编译成 body.mode-care { width: 280px }，导致安心模式整个页面被压成窄条。 */
:global(body.mode-care .volume-value) { font-size: 20px; }
:global(body.mode-care .volume-control) { width: 280px; }
:global(body.mode-care .speech-volume-row) { border-width: 2px; }
</style>
