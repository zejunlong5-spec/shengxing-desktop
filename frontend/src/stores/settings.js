// stores/settings.js —— 无障碍 / 适老化设置的单一数据源。
// 两个模式只是「预设」：标准模式（默认）、安心模式（老人+视障，便捷项全开）。
// 每个便捷项都是独立开关，用户可在任意模式下单独开启/关闭，改完即持久化到 localStorage。
import { defineStore } from 'pinia'
import { normalizeNewsTimes, normalizeNewsPlayed } from '../pet/newsScheduler'

const STORAGE_KEY = 'sx_settings_v1'
export const SPEECH_VOLUME_MIN = 0
export const SPEECH_VOLUME_MAX = 100

// 朗读语速档位（视障用户普遍用 1.5–2 倍；这里给 0.75–2.0 六档，够用且不会失控）
export const SPEECH_RATE_OPTIONS = ['-25%', '+0%', '+25%', '+50%', '+75%', '+100%']
export const SPEECH_RATE_LABELS = {
  '-25%': '0.75 倍（更慢）',
  '+0%': '1.0 倍（正常）',
  '+25%': '1.25 倍',
  '+50%': '1.5 倍',
  '+75%': '1.75 倍',
  '+100%': '2.0 倍（视障常用）',
}
/** 只接受预设档位；其余（含旧存档缺失）回落正常速度。 */
export function normalizeSpeechRate(value, fallback = '+0%') {
  return SPEECH_RATE_OPTIONS.includes(value) ? value : fallback
}

/** 只接受 0–100 的有限数字；旧配置缺失或损坏时保持 100%。 */
export function normalizeSpeechVolume(value, fallback = 100) {
  if (typeof value !== 'number' && typeof value !== 'string') return fallback
  if (typeof value === 'string' && value.trim() === '') return fallback
  const n = Number(value)
  if (!Number.isFinite(n)) return fallback
  return Math.min(SPEECH_VOLUME_MAX, Math.max(SPEECH_VOLUME_MIN, Math.round(n)))
}

/** 播放器 / WebAudio / SpeechSynthesis 使用的 0–1 音量。 */
export function speechVolumeScale(value) {
  return normalizeSpeechVolume(value) / 100
}

// 默认值 = 标准模式：只保留全局基础项（确认闸门、听觉反馈）
const DEFAULTS = {
  mode: 'standard',          // 'standard' | 'care'
  ttsHumanize: false,        // TTS 人话化朗读（07:38 → 七点三十八分）
  msgReplay: false,          // 消息重播 / 跳读 / 暂停 + 快捷键
  contextVoice: false,       // 「我在哪」上下文语音
  confirmGate: true,         // 危险操作确认闸门（全局默认开）
  auditoryFeedback: true,    // 操作听觉反馈（全局默认开）
  speechVolume: 80,          // 默认可听见（80%）；老存档已保存的音量不受影响
  speechRate: '+0%',         // 朗读语速档位，见 SPEECH_RATE_OPTIONS；独立于模式预设
  onboarded: false,          // 是否完成首启模式选择+三步引导（老存档视为已完成，见 load）
  minimalHome: false,        // 极简主页（两大入口）
  quickActions: false,       // 常用需求大按钮
  errorSuggestions: false,   // 出错给可点的下一步
  reminderRepeat: false,     // 提醒应答才停 + 重复提醒
  // 每日简报是独立项，不随标准/安心模式预设切换；默认关闭主动定时。
  briefingEnabled: false,
  briefingTime: '08:30',
  briefingLastAutoDate: null, // 最近一次自动播报日期 YYYY-MM-DD，用于跨天去重
  // 每日时事热点独立于模式预设与日程简报；两个时间档分别去重。
  newsEnabled: false,
  newsTimes: ['08:00', '18:00'],
  // 例如 { '2026-12-11': ['08:00'] }；仅保留最近数天，避免无限增长。
  newsPlayed: {},
}

// 安心模式预设：所有便捷项打开
const CARE_PRESET = {
  ttsHumanize: true,
  msgReplay: true,
  contextVoice: true,
  confirmGate: true,
  auditoryFeedback: true,
  minimalHome: true,
  quickActions: true,
  errorSuggestions: true,
  reminderRepeat: true,
}
// 标准模式预设：只留全局基础项
const STANDARD_PRESET = {
  ttsHumanize: false,
  msgReplay: false,
  contextVoice: false,
  confirmGate: true,
  auditoryFeedback: true,
  minimalHome: false,
  quickActions: false,
  errorSuggestions: false,
  reminderRepeat: false,
}

function load() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return { ...DEFAULTS }
    const parsed = JSON.parse(raw)
    return {
      ...DEFAULTS,
      ...parsed,
      // 老存档没有 onboarded 字段：已经在用的人不该被首启引导打扰，视为已完成。
      // 只有全新安装（无存档）或明确存了 onboarded:false 时才弹首启选择。
      onboarded: parsed.onboarded === undefined ? true : parsed.onboarded === true,
      speechVolume: normalizeSpeechVolume(parsed.speechVolume),
      speechRate: normalizeSpeechRate(parsed.speechRate),
      newsEnabled: parsed.newsEnabled === true,
      newsTimes: normalizeNewsTimes(parsed.newsTimes),
      newsPlayed: normalizeNewsPlayed(parsed.newsPlayed),
    }
  } catch {
    return { ...DEFAULTS }
  }
}

// 设置项的中文标签（设置面板展示用）
export const SETTING_LABELS = {
  ttsHumanize: { title: '人话化朗读', desc: '把时间、日期、金额、车次念成自然口语（如「07:38」念成「七点三十八分」）' },
  msgReplay: { title: '消息可回听', desc: '每条消息能单独重听，快捷键切换上一条/下一条，朗读可暂停' },
  contextVoice: { title: '「我在哪」语音', desc: '切换页面时语音播报当前位置和状态，按 F1 随时询问' },
  confirmGate: { title: '日程写入二次确认', desc: '新增、修改或删除日程前，必须确认刚刚展示的具体内容；购票和支付由你在官方或第三方页面自行完成' },
  auditoryFeedback: { title: '操作提示音', desc: '只控制点击、切换、出错和收到回复时的提示音，不关闭聊天正文朗读；页面位置播报另由「我在哪」语音控制' },
  minimalHome: { title: '极简主页', desc: '首页只留「和小伴说话」「我的日程」两个大入口' },
  quickActions: { title: '常用需求大按钮', desc: '对话页底部提供查日程、查票、天气、导航、提醒、读屏等大字按钮' },
  errorSuggestions: { title: '出错给建议', desc: '没查到或出错时，给出可直接点击的下一步建议' },
  reminderRepeat: { title: '提醒重复播报', desc: '日程提醒需应答才停，没听见会每隔几分钟再响' },
}

export const TOGGLE_KEYS = Object.keys(SETTING_LABELS)

export const useSettingsStore = defineStore('settings', {
  state: () => load(),
  getters: {
    isCare: (s) => s.mode === 'care',
  },
  actions: {
    _persist() {
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify({
          mode: this.mode,
          ttsHumanize: this.ttsHumanize,
          msgReplay: this.msgReplay,
          contextVoice: this.contextVoice,
          confirmGate: this.confirmGate,
          auditoryFeedback: this.auditoryFeedback,
          speechVolume: this.speechVolume,
          speechRate: this.speechRate,
          onboarded: this.onboarded,
          minimalHome: this.minimalHome,
          quickActions: this.quickActions,
          errorSuggestions: this.errorSuggestions,
          reminderRepeat: this.reminderRepeat,
          briefingEnabled: this.briefingEnabled,
          briefingTime: this.briefingTime,
          briefingLastAutoDate: this.briefingLastAutoDate,
          newsEnabled: this.newsEnabled,
          newsTimes: [...this.newsTimes],
          newsPlayed: JSON.parse(JSON.stringify(this.newsPlayed || {})),
        }))
      } catch { /* ignore */ }
    },
    _broadcast() {
      try {
        const plain = JSON.parse(JSON.stringify(this.$state))
        window.electron?.settingsChanged?.(plain)
      } catch { /* 非 Electron 环境或克隆失败 */ }
    },
    _notifySpeechVolume() {
      try {
        if (typeof window !== 'undefined' && typeof CustomEvent === 'function') {
          window.dispatchEvent(new CustomEvent('sx-speech-volume', { detail: this.speechVolume }))
        }
      } catch { /* 非浏览器环境 */ }
    },
    /** 切换模式：应用对应预设（会覆盖各独立开关）。 */
    setMode(mode) {
      if (!['standard', 'care'].includes(mode)) return
      this.mode = mode
      const preset = mode === 'care' ? CARE_PRESET : STANDARD_PRESET
      for (const k of TOGGLE_KEYS) this[k] = preset[k]
      // 切到安心模式却听不见是最卡人的一处：音量为 0 时恢复到正常值 80%。
      // 标准模式不擅自改用户主动调的音量。
      if (mode === 'care' && this.speechVolume === 0) {
        this.speechVolume = 80
        this._notifySpeechVolume()
      }
      this._persist()
      this._broadcast()
    },
    /** 首启选择完成（选模式或跳过都只出现一次）；mode 为空表示跳过、保持当前模式。 */
    completeOnboarding(mode) {
      if (['standard', 'care'].includes(mode)) this.setMode(mode)
      this.onboarded = true
      this._persist()
      this._broadcast()
    },
    /** 翻转某个独立开关（mode 本身不能这样改）。 */
    toggle(key) {
      if (!TOGGLE_KEYS.includes(key)) return
      this[key] = !this[key]
      this._persist()
      this._broadcast()
    },
    set(key, val) {
      if (!TOGGLE_KEYS.includes(key)) return
      this[key] = !!val
      this._persist()
      this._broadcast()
    },
    /** 人声音量独立于模式预设，切模式时保留用户选择。 */
    setSpeechVolume(value) {
      const next = normalizeSpeechVolume(value, this.speechVolume)
      if (next === this.speechVolume) return
      this.speechVolume = next
      this._persist()
      this._broadcast()
      this._notifySpeechVolume()
    },
    /** 朗读语速：独立项，切模式时保留；同时写 localStorage.tts_rate 并广播事件。 */
    setSpeechRate(value) {
      const next = normalizeSpeechRate(value, this.speechRate)
      if (next === this.speechRate) return
      this.speechRate = next
      try { localStorage.setItem('tts_rate', next) } catch { /* 非浏览器环境 */ }
      this._persist()
      this._broadcast()
      try {
        if (typeof window !== 'undefined' && typeof CustomEvent === 'function') {
          window.dispatchEvent(new CustomEvent('sx-speech-rate', { detail: next }))
        }
      } catch { /* 非浏览器环境 */ }
    },
    /** 每日简报设置（独立于模式预设）；只接受合法字段，避免损坏 localStorage。 */
    setBriefing(patch = {}) {
      if (typeof patch.enabled === 'boolean') this.briefingEnabled = patch.enabled
      if (typeof patch.time === 'string' && /^([01]\d|2[0-3]):[0-5]\d$/.test(patch.time)) {
        this.briefingTime = patch.time
      }
      if (patch.lastAutoDate === null || /^\d{4}-\d{2}-\d{2}$/.test(patch.lastAutoDate || '')) {
        this.briefingLastAutoDate = patch.lastAutoDate
      }
      this._persist()
      this._broadcast()
    },
    /** 时事热点设置；played 只由桌宠调度器在完整播报后更新。 */
    setNews(patch = {}) {
      if (typeof patch.enabled === 'boolean') this.newsEnabled = patch.enabled
      if (Array.isArray(patch.times)) this.newsTimes = normalizeNewsTimes(patch.times)
      if (patch.played !== undefined) this.newsPlayed = normalizeNewsPlayed(patch.played)
      this._persist()
      this._broadcast()
    },
    /** 接收另一个窗口的设置；只落本地，不再次广播，避免 IPC 来回循环。 */
    syncFromRemote(payload) {
      if (!payload || !['standard', 'care'].includes(payload.mode)) return
      this.mode = payload.mode
      for (const k of TOGGLE_KEYS) {
        if (typeof payload[k] === 'boolean') this[k] = payload[k]
      }
      if (typeof payload.onboarded === 'boolean') this.onboarded = payload.onboarded
      const nextVolume = normalizeSpeechVolume(payload.speechVolume, this.speechVolume)
      const volumeChanged = nextVolume !== this.speechVolume
      this.speechVolume = nextVolume
      if (volumeChanged) this._notifySpeechVolume()
      if (typeof payload.briefingEnabled === 'boolean') this.briefingEnabled = payload.briefingEnabled
      if (typeof payload.briefingTime === 'string' && /^([01]\d|2[0-3]):[0-5]\d$/.test(payload.briefingTime)) {
        this.briefingTime = payload.briefingTime
      }
      if (payload.briefingLastAutoDate === null || /^\d{4}-\d{2}-\d{2}$/.test(payload.briefingLastAutoDate || '')) {
        this.briefingLastAutoDate = payload.briefingLastAutoDate
      }
      if (typeof payload.newsEnabled === 'boolean') this.newsEnabled = payload.newsEnabled
      if (Array.isArray(payload.newsTimes)) this.newsTimes = normalizeNewsTimes(payload.newsTimes)
      if (payload.newsPlayed && typeof payload.newsPlayed === 'object') {
        this.newsPlayed = normalizeNewsPlayed(payload.newsPlayed)
      }
      this._persist()
    },
  },
})
