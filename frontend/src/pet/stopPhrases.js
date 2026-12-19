// 录音结束短语：必须出现在转写文本末尾，避免「我说完了演讲」这类内容误触发。
// 想加新短语直接往 STOP_PHRASES 里追加即可（自动取最长命中）。
// 注意：这里的条目会从最终送给 LLM 的文本中剥离，不要加入「我吃完了」等
// 可能是正常日程/对话内容的误听近似词；近似词只用于提前停录（见 SIGNAL_CORES）。
export const STOP_PHRASES = [
  // “我输完了”是日志中反复出现的“我说完了”误听，仅在句尾作为控制短语清理。
  '我说完了', '我输完了', '我说完了呀', '我输完了呀', '说完了', '我讲完了', '讲完了',
  '就这些', '就这些吧', '没别的了', '没有别的了',
  '好了就这样', '就这样吧', '就这样', '可以了就这些',
]

// Vosk 中间识别常把「我说完了」听成「我是晚了 / 我是说了 / 我吃完了 / 不吃完了」。
// 这些近似结果只作为“可以停止录音”的信号，不从最终文本里剥离。
const SIGNAL_CORES = [
  { text: '我说完了', distance: 3 },
  { text: '我讲完了', distance: 2 },
  // “我是完了 / 我是晚样 / 我说话呀”等为本机真实误听。仅用于提前停录，
  // 不会作为最终文本清洗规则，避免误伤正常句子。
  { text: '我是完了', distance: 1, canonical: '我说完了' },
  { text: '我是晚了', distance: 1, canonical: '我说完了' },
  { text: '我输完了', distance: 1, canonical: '我说完了' },
  { text: '说完了', distance: 1 },
  { text: '讲完了', distance: 1 },
  { text: '我好了', distance: 1 },
  { text: '就这些', distance: 1 },
  { text: '就这样', distance: 1 },
]

export const STOP_REPEAT_MS = 1000    // 两次命中至少间隔这么久，防止单次识别抖动立即停
export const STOP_GRACE_MS = 1800     // 只命中一次且之后无新增内容时的宽限
export const STOP_SILENCE_MS = 500    // 命中后能量停顿超过该值可直接停

export function normTail(s) {
  return String(s || '').replace(/[\s，。！？、﹑,.!?~～…]+$/u, '')
}

// 有明确语义的单字语音回答/控制词，不能按“无效单字”误杀。
const VALID_SINGLE_CHAR_VOICE_COMMANDS = new Set([
  '对', '是', '嗯', '好', '行', '不', '否', '停', '删', '改',
  '开', '关', '查', '读', '去', '听', '确认',
])

// 语音专用：纯符号，或剥掉末尾“我说完了”后只剩无意义单个汉字时，
// 不允许作为用户消息进入 Agent。手动键盘输入不调用此函数。
export function isInvalidVoiceCommandText(text) {
  let value = String(text || '').trim()
  if (!value) return false
  value = stripTrailingStopPhrase(value)
  // 不能用 JS 的 \W：它只保留 ASCII 字母数字，会把中文全部删掉。
  const norm = value.replace(/[\s\p{P}\p{S}_]+/gu, '')
  if (!norm) return true
  return norm.length === 1
    && /[\u4e00-\u9fff]/u.test(norm)
    && !VALID_SINGLE_CHAR_VOICE_COMMANDS.has(norm)
}

// 明确的“停止/退出持续对话”命令。只接受短句，避免“不要停止播放音乐”被误判。
export function isExitControlText(text) {
  const value = normTail(text).replace(/[\s，。！？、﹑,.!?~～…]/gu, '')
  return /^(?:停|停止|停下|停一下|别说了|别再说了|别听了|闭嘴|安静|退出|退下|结束对话|退出对话|不聊了)(?:吧|啊|呀)?$/u.test(value)
}

// 主聊天窗“停止当前生成”口令。与退出持续对话分开：这里额外接受“停止生成 /
// 别生成了”等明确指向当前回答的说法，并允许前面带唤醒词或礼貌用语。
// 仍然只接受完整短句，避免“不要停止生成这张图”这类内容被误判。
export function isStopGenerationText(text) {
  let value = normTail(text).replace(/[\s，。！？、﹑,.!?~～…;；:："'“”‘’()（）\[\]【】_-]/gu, '')
  if (!value) return false
  // 允许“小伴请停止 / 请小伴停止生成 / 麻烦你小伴别说了”等组合前缀；
  // 每轮只剥称呼或礼貌词，剥光后必须仍是一个完整控制短句。
  for (let i = 0; i < 4; i++) {
    const next = value.replace(/^(?:小伴|小小伴|小半|小范|小艾|小爱同学?|请|麻烦你|帮我)/u, '')
    if (next === value) break
    value = next
  }
  return /^(?:停|停止|停下|停一下|停止生成|别生成了|不要生成了|停止回答|别回答了|别说了|别再说了|别读了|别念了|闭嘴|安静)(?:吧|啊|呀|了)?$/u.test(value)
}

function levenshtein(a, b) {
  const m = a.length
  const n = b.length
  if (!m) return n
  if (!n) return m
  let prev = Array.from({ length: n + 1 }, (_, i) => i)
  for (let i = 1; i <= m; i++) {
    const cur = [i]
    for (let j = 1; j <= n; j++) {
      cur[j] = Math.min(
        cur[j - 1] + 1,
        prev[j] + 1,
        prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1),
      )
    }
    prev = cur
  }
  return prev[n]
}

// 严格匹配：只返回明确控制短语，供最终文本剥离使用。
export function matchStopPhrase(text) {
  const t = normTail(text)
  if (!t) return null
  let best = null
  for (const p of STOP_PHRASES) {
    if (t.endsWith(p) && (!best || p.length > best.length)) best = p
  }
  return best
}

// 宽松匹配：返回 { phrase, canonical, fuzzy }，仅供录音停止状态机使用。
export function matchStopSignal(text) {
  const t = normTail(text)
  if (!t) return null

  const exact = matchStopPhrase(t)
  if (exact) {
    // “我输完了”只是“我说完了”的实测误听；规范信号保持不变，供状态机复用。
    const canonical = exact === '我输完了' ? '我说完了' : exact
    return { phrase: exact, canonical, fuzzy: false }
  }

  let best = null
  for (const core of SIGNAL_CORES) {
    const candidate = t.slice(-core.text.length)
    if (candidate.length !== core.text.length) continue
    const distance = levenshtein(candidate, core.text)
    if (distance > core.distance) continue
    // 先优先更长的核心短语，再比较编辑距离：
    // 例如「不吃完了」同时近似「我说完了」(distance=2) 与「说完了」(distance=1)，
    // 仍应归一到更完整的「我说完了」，避免日志/状态因短词竞争而漂移。
    if (!best || core.text.length > best.canonical.length ||
        (core.text.length === best.canonical.length && distance < best.distance)) {
      best = { phrase: candidate, canonical: core.canonical || core.text, fuzzy: true, distance }
    }
  }
  return best
}

// 纯状态机：每次 partial 识别结果到达时更新候选。
// 返回 { state, shouldStop, reason, canceled }；state=null 表示没有待确认短语。
export function normalizeGrammarStopText(text) {
  const value = String(text || '').replace(/\s+/g, '')
  if (!value || value === '[unk]') return ''
  // 只允许专用语法里的控制短语；不接受任意自由识别文本。
  return matchStopSignal(value) ? value : ''
}

export function updateStopConfirmation(
  state,
  { text, now, silenceMs = 0, grammarText = '', grammarConfidence = 0 },
) {
  const grammarPhrase = normalizeGrammarStopText(grammarText)
  // 限定语法的逐词平均置信度。0.72 用于滤掉噪声被强词表硬凑成短语的情况；
  // 实测清晰合成「我说完了」逐词置信度为 1.0。
  const grammarSignal = grammarPhrase && Number(grammarConfidence) >= 0.72
    ? { phrase: grammarPhrase, canonical: grammarPhrase, fuzzy: false, grammar: true }
    : null
  const signal = grammarSignal || matchStopSignal(text)
  let next = state ? { ...state } : null
  let canceled = false

  if (signal) {
    if (!next) {
      next = { firstAt: now, hits: 0, maxLen: 0, signal }
    }
    next.hits += 1
    next.signal = signal
    next.grammar = !!(next.grammar || signal.grammar)
    next.lastText = text
    next.maxLen = Math.max(next.maxLen, String(text || '').length)
  } else if (next && text && !next.grammar) {
    const current = String(text)
    const previous = String(next.lastText || '')
    const grew = current.length >= next.maxLen + 2
    const differentNewContent = current.length >= 2 && !previous.includes(current)
    // 自由识别阶段：短语后又说出新内容（如「我说完了演讲」），或窗口变化后出现
    // 与前文不同的新文本 → 取消候选。
    // 语法候选不采用这条取消规则：实测 Vosk 自由识别会把同一段「我说完了」
    // 先后写成「今天妻子说 / 说网络」，若据此取消，专用语法永远停不下来。
    if (grew || differentNewContent) {
      return { state: null, shouldStop: false, reason: '', canceled: true }
    }
  }

  if (!next) return { state: null, shouldStop: false, reason: '', canceled }

  const elapsed = now - next.firstAt
  const noNewContent = next.grammar || !text || String(text).length <= next.maxLen + 1
  let reason = ''
  if (signal && silenceMs >= STOP_SILENCE_MS) reason = 'silence'
  else if (signal && next.hits >= 2 && elapsed >= STOP_REPEAT_MS) reason = 'repeat'
  else if (next.grammar && elapsed >= STOP_GRACE_MS) reason = 'grammar-grace'
  else if (elapsed >= STOP_GRACE_MS && noNewContent) reason = 'grace'

  return {
    state: next,
    shouldStop: !!reason,
    reason,
    canceled,
  }
}

// 唤醒词被 ASR 当成指令重复输入时，不能送给 LLM。
// 只覆盖已知误听变体，避免把「小伴帮我查明天日程」整句判为无效。
const WAKE_WORD_ONLY = new Set([
  '小伴', '小伴儿', '小小伴', '小半', '小版', '小范', '小范范',
  '小贩', '小艾', '小艾小艾', '小爱', '小爱同学', '你好小伴',
])

export function isWakeWordOnly(text) {
  const compact = String(text || '')
    .replace(/[\s，。！？、,.!?~～…﹑;；:："'“”‘’()（）\[\]【】_-]+/gu, '')
    .toLowerCase()
  if (!compact) return false
  if (WAKE_WORD_ONLY.has(compact)) return true
  // 同一唤醒词被标点隔开重复 2 次以上（如实测「小范﹑小范…」）。
  for (const word of WAKE_WORD_ONLY) {
    if (word.length < 2 || !compact.startsWith(word)) continue
    const rest = compact.slice(word.length)
    if (rest && rest.length % word.length === 0 &&
        rest === word.repeat(rest.length / word.length)) return true
  }
  return false
}

// 同一短句连续重复（如噪声/回声造成的「没机会哦，没机会哦」）。
// 仅拦截很短的整句；较长的真实指令即使有重复词也不受影响。
const CONFIRM_WORDS = new Set([
  '对', '对对', '是', '是的', '嗯', '嗯嗯', '好', '好好', '好的',
  '行', '行行', '可以', '没错', '正确', '确认', '不', '不是',
  '没有', '不对', '错了', '否',
])

export function isRepeatedShortUtterance(text) {
  const raw = String(text || '').trim()
  if (!raw || raw.length > 80) return false
  const parts = raw
    .split(/[，。！？、,.!?~～…﹑;；\n]+/u)
    .map(s => s.replace(/[\s"'“”‘’]+/gu, ''))
    .filter(Boolean)
  if (parts.length < 2 || parts.length > 8) return false
  if (parts.some(p => p.length < 2 || p.length > 16)) return false
  const normalized = parts.map(p => p.toLowerCase())
  // 「是的是的」「不是不是」是有效确认/否定，不能当重复幻觉过滤。
  if (normalized.every(p => CONFIRM_WORDS.has(p))) return false
  return normalized.every(p => p === normalized[0])
}

// 低置信度反问：只接受明确肯定；其余（含空识别）一律不执行原指令。
export function isAffirmativeConfirmation(text) {
  const t = String(text || '').trim()
  if (!t || t.length > 10) return false
  if (isNegativeConfirmation(t)) return false
  return /^(对|是的|嗯|没错|就是|正确|可以|行|好|好的|对的|确认|是)$|对的|没错|是的/.test(t)
}

export function isNegativeConfirmation(text) {
  const t = String(text || '').trim()
  if (!t || t.length > 10) return false
  // 不要用单字「错」：否则「没错/不错」会被误判为否定。
  return /不是|不对|错了|说错|弄错|错误|没有|没说|别|否|重说|再说/.test(t)
}

// 剥掉文本末尾的结束短语（控制信号，不是内容）；最多剥 3 层防重复。
// 必须先归一化再切片，否则末尾标点会让长度与匹配位置不一致。
export function stripTrailingStopPhrase(text) {
  let original = String(text || '')
  // Whisper 偶尔在结束短语之后继续生成一段幻觉。明确的“我说完了”已经结束
  // 本轮，若后面是句末标点引导的新内容，只保留它前面的真实指令。
  const boundary = original.search(/(?:我说完了|我输完了|我讲完了)\s*[。！？!?；;]/u)
  if (boundary >= 0) {
    const phraseEnd = original.slice(boundary).search(/[。！？!?；;]/u)
    if (phraseEnd >= 0) original = original.slice(0, boundary + phraseEnd + 1)
  }
  let t = normTail(original)
  let strippedControlPhrase = false
  for (let i = 0; i < 3; i++) {
    const p = matchStopPhrase(t)
    if (!p) break
    strippedControlPhrase = true
    t = normTail(t.slice(0, t.length - p.length))
  }
  // 真实 ASR 样本会把结束语说成「……。好了，我说完了。」。
  // 仅在确实剥掉明确结束短语、且「好了」前已有句末标点时一并清理，
  // 避免误删「我已经准备好了」「这个方案好了」等正常内容。
  if (strippedControlPhrase) {
    t = normTail(t.replace(/([。！？!?；;])\s*好了$/u, '$1'))
  }
  return t.trim()
}
