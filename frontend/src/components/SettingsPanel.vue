<template>
  <el-dialog
    :model-value="modelValue"
    @update:model-value="v => $emit('update:modelValue', v)"
    title="显示与无障碍设置"
    width="560px"
    :close-on-click-modal="false"
    append-to-body
  >
    <div class="mode-row">
      <div
        class="mode-card"
        :class="{ active: settings.mode === 'standard' }"
        @click="chooseMode('standard')"
      >
        <div class="mode-name">标准模式</div>
        <div class="mode-desc">普通用户默认，界面与功能完整呈现。</div>
      </div>
      <div
        class="mode-card care"
        :class="{ active: settings.mode === 'care' }"
        @click="chooseMode('care')"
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

    <template #footer>
      <el-button type="primary" @click="$emit('update:modelValue', false)">完成</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { useSettingsStore, SETTING_LABELS, TOGGLE_KEYS } from '@/stores/settings'
import { useCue } from '@/composables/useCue'

defineProps({ modelValue: Boolean })
defineEmits(['update:modelValue'])

const settings = useSettingsStore()
const cue = useCue()

function chooseMode(mode) {
  if (settings.mode === mode) return
  settings.setMode(mode)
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
@media (max-width: 600px) {
  .toggle-row { flex-wrap: wrap; gap: 10px; }
  .briefing-controls { width: 100%; justify-content: flex-end; }
}
</style>
