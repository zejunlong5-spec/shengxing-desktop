// stores/settings.js —— 无障碍 / 适老化设置的单一数据源。
// 两个模式只是「预设」：标准模式（默认）、安心模式（老人+视障，便捷项全开）。
// 每个便捷项都是独立开关，用户可在任意模式下单独开启/关闭，改完即持久化到 localStorage。
import { defineStore } from 'pinia'

const STORAGE_KEY = 'sx_settings_v1'

// 默认值 = 标准模式：只保留全局基础项（确认闸门、听觉反馈）
const DEFAULTS = {
  mode: 'standard',          // 'standard' | 'care'
  ttsHumanize: false,        // TTS 人话化朗读（07:38 → 七点三十八分）
  msgReplay: false,          // 消息重播 / 跳读 / 暂停 + 快捷键
  contextVoice: false,       // 「我在哪」上下文语音
  confirmGate: true,         // 危险操作确认闸门（全局默认开）
  auditoryFeedback: true,    // 操作听觉反馈（全局默认开）
  minimalHome: false,        // 极简主页（两大入口）
  quickActions: false,       // 常用需求大按钮
  errorSuggestions: false,   // 出错给可点的下一步
  reminderRepeat: false,     // 提醒应答才停 + 重复提醒
  // 每日简报是独立项，不随标准/安心模式预设切换；默认关闭主动定时。
  briefingEnabled: false,
  briefingTime: '08:30',
  briefingLastAutoDate: null, // 最近一次自动播报日期 YYYY-MM-DD，用于跨天去重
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
    return { ...DEFAULTS, ...parsed }
  } catch {
    return { ...DEFAULTS }
  }
}

// 设置项的中文标签（设置面板展示用）
export const SETTING_LABELS = {
  ttsHumanize: { title: '人话化朗读', desc: '把时间、日期、金额、车次念成自然口语（如「07:38」念成「七点三十八分」）' },
  msgReplay: { title: '消息可回听', desc: '每条消息能单独重听，快捷键切换上一条/下一条，朗读可暂停' },
  contextVoice: { title: '「我在哪」语音', desc: '切换页面时语音播报当前位置和状态，按 F1 随时询问' },
  confirmGate: { title: '操作二次确认', desc: '删除、修改日程或订票前，必须语音确认后才执行' },
  auditoryFeedback: { title: '操作声音反馈', desc: '点击、切换、收到回复时有提示音和语音' },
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
          minimalHome: this.minimalHome,
          quickActions: this.quickActions,
          errorSuggestions: this.errorSuggestions,
          reminderRepeat: this.reminderRepeat,
          briefingEnabled: this.briefingEnabled,
          briefingTime: this.briefingTime,
          briefingLastAutoDate: this.briefingLastAutoDate,
        }))
      } catch { /* ignore */ }
    },
    _broadcast() {
      try {
        const plain = JSON.parse(JSON.stringify(this.$state))
        window.electron?.settingsChanged?.(plain)
      } catch { /* 非 Electron 环境或克隆失败 */ }
    },
    /** 切换模式：应用对应预设（会覆盖各独立开关）。 */
    setMode(mode) {
      if (!['standard', 'care'].includes(mode)) return
      this.mode = mode
      const preset = mode === 'care' ? CARE_PRESET : STANDARD_PRESET
      for (const k of TOGGLE_KEYS) this[k] = preset[k]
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
    /** 接收另一个窗口的设置；只落本地，不再次广播，避免 IPC 来回循环。 */
    syncFromRemote(payload) {
      if (!payload || !['standard', 'care'].includes(payload.mode)) return
      this.mode = payload.mode
      for (const k of TOGGLE_KEYS) {
        if (typeof payload[k] === 'boolean') this[k] = payload[k]
      }
      if (typeof payload.briefingEnabled === 'boolean') this.briefingEnabled = payload.briefingEnabled
      if (typeof payload.briefingTime === 'string' && /^([01]\d|2[0-3]):[0-5]\d$/.test(payload.briefingTime)) {
        this.briefingTime = payload.briefingTime
      }
      if (payload.briefingLastAutoDate === null || /^\d{4}-\d{2}-\d{2}$/.test(payload.briefingLastAutoDate || '')) {
        this.briefingLastAutoDate = payload.briefingLastAutoDate
      }
      this._persist()
    },
  },
})
