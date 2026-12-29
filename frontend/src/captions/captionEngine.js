// 听障实时字幕引擎（纯 JS，无 DOM 依赖，便于单元测试）。
//
// 输入：16kHz / 16bit / 单声道 PCM 片段（Int16Array）；
// 输出：说话中的实时临时字幕（onPending）+ 停顿后的最终字幕行（onLine）。
// 策略：能量阈值分段（自带底噪学习）→ 静音 1.0s 或最长 12s 提交整句；
//       说话过程中每约 0.7s 用当前这一句最近 5s 音频请求 /voice/asr-partial 显示实时字幕。
// 不自动采集音频：是否开始/停止由界面按钮决定。

export const CAPTION_SR = 16000

export const CAPTION_DEFAULTS = {
  silentMs: 1000,
  minSpeechMs: 300,
  maxSegmentMs: 12000,
  partialIntervalMs: 700,
  partialWindowMs: 5000,
  prerollMs: 350,
  ringMs: 8000,
}

/** 过滤纯标点/符号、纯重复拟声词（如纯音乐常被识别成的「嗯嗯嗯…」「啦啦啦…」）。 */
export function cleanCaptionText(text) {
  const raw = String(text || '').trim()
  if (!raw) return ''
  if (!/[\p{L}\p{N}]/u.test(raw)) return ''
  const compact = raw.replace(/[\s，。！？、,.!?~～…]+/g, '')
  if (!compact) return ''
  // 全是「嗯/啊/哦/呃/唔/哼」等语气词且重复 4 次以上（纯音乐/噪声幻觉）
  if (/^[嗯啊哦呃唔哼]{4,}$/.test(compact)) return ''
  // 单个字或两字短单位整段重复 4 次以上（如「啦啦啦啦」「呵呵呵呵呵」），只拦语气/拟声词
  const rep = compact.match(/^(.{1,2})\1{3,}$/u)
  if (rep && /^[嗯啊哦呃唔哼啦哈嘿哟呀嘛]+$/.test(rep[1])) return ''
  // 连续的重复英文词（纯音乐常被识别成「TheThe.」之类）
  if (/^([A-Za-z]{1,10})\1$/i.test(compact)) return ''
  return raw
}

/** Float32 [-1,1] 任意采样率 → 16kHz Int16 PCM（线性插值）。 */
export function floatTo16k(samples, inRate) {
  const n = samples?.length || 0
  if (!n || !(inRate > 0)) return new Int16Array(0)
  const toI16 = (v) => {
    const c = v > 1 ? 1 : (v < -1 ? -1 : v)
    return c < 0 ? Math.round(c * 0x8000) : Math.round(c * 0x7fff)
  }
  if (Math.abs(inRate - CAPTION_SR) < 1) {
    const out = new Int16Array(n)
    for (let i = 0; i < n; i++) out[i] = toI16(samples[i])
    return out
  }
  const ratio = inRate / CAPTION_SR
  const outLen = Math.max(1, Math.floor(n / ratio))
  const out = new Int16Array(outLen)
  for (let i = 0; i < outLen; i++) {
    const src = i * ratio
    const i0 = Math.floor(src)
    const frac = src - i0
    const s0 = samples[i0] || 0
    const s1 = (i0 + 1 < n) ? samples[i0 + 1] : s0
    out[i] = toI16(s0 + (s1 - s0) * frac)
  }
  return out
}

/** 生成 16kHz/16bit/单声道 WAV Blob。 */
export function buildCaptionWavBlob(samples) {
  const n = samples?.length || 0
  const buf = new ArrayBuffer(44 + n * 2)
  const dv = new DataView(buf)
  const ws = (o, s) => { for (let i = 0; i < s.length; i++) dv.setUint8(o + i, s.charCodeAt(i)) }
  ws(0, 'RIFF'); dv.setUint32(4, 36 + n * 2, true); ws(8, 'WAVE')
  ws(12, 'fmt '); dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, 1, true)
  dv.setUint32(24, CAPTION_SR, true); dv.setUint32(28, CAPTION_SR * 2, true)
  dv.setUint16(32, 2, true); dv.setUint16(34, 16, true)
  ws(36, 'data'); dv.setUint32(40, n * 2, true)
  let off = 44
  for (let i = 0; i < n; i++) { dv.setInt16(off, samples[i], true); off += 2 }
  return new Blob([buf], { type: 'audio/wav' })
}

/** Int16 PCM 均方根振幅（0~32768）。 */
export function rms16(samples) {
  const n = samples?.length || 0
  if (!n) return 0
  let sum = 0
  for (let i = 0; i < n; i++) { const v = samples[i]; sum += v * v }
  return Math.sqrt(sum / n)
}

function _concatChunks(chunks) {
  let total = 0
  for (const c of chunks) total += c.length
  const out = new Int16Array(total)
  let off = 0
  for (const c of chunks) { out.set(c, off); off += c.length }
  return out
}

function _tailSamples(chunks, maxSamples) {
  if (maxSamples <= 0) return new Int16Array(0)
  const all = _concatChunks(chunks)
  return all.length <= maxSamples ? all : all.slice(all.length - maxSamples)
}

function _trimChunks(chunks, state, maxSamples) {
  while (state.len > maxSamples && chunks.length) {
    const first = chunks[0]
    const over = state.len - maxSamples
    if (first.length <= over) { chunks.shift(); state.len -= first.length }
    else { chunks[0] = first.slice(over); state.len -= over; break }
  }
}

/**
 * 创建字幕引擎。
 * @param {object} opts
 * @param {(samples: Int16Array) => Promise<string>} opts.postAsr 整句识别
 * @param {(samples: Int16Array) => Promise<string>} [opts.postPartial] 实时临时字幕
 */
export function createCaptionEngine(options = {}) {
  const postAsr = options.postAsr
  const postPartial = options.postPartial || (async () => '')
  const onPending = options.onPending || (() => {})
  const onLine = options.onLine || (() => {})
  const onError = options.onError || (() => {})
  const onLevel = options.onLevel || (() => {})
  const cfg = { ...CAPTION_DEFAULTS, ...(options.config || {}) }
  const ms = (v) => Math.round(CAPTION_SR * v / 1000)

  let active = false
  let stopping = false
  let ring = []
  const ringState = { len: 0 }
  let preRoll = []
  const preRollState = { len: 0 }
  let segment = []
  let segmentLen = 0
  let speechLen = 0
  let silentLen = 0
  let speaking = false
  let hasSegment = false
  let noiseFloor = 0
  let sincePartialLen = 0
  let partialInFlight = false
  let partialText = ''
  let lastPartialText = ''
  let seq = 0
  let segId = 0
  let levelSmooth = 0
  let finalChain = Promise.resolve()
  let pendingFinal = 0

  function start() {
    active = true
    stopping = false
    ring = []; ringState.len = 0
    preRoll = []; preRollState.len = 0
    segment = []; segmentLen = 0
    speechLen = 0; silentLen = 0; speaking = false; hasSegment = false
    noiseFloor = 0; sincePartialLen = 0; partialInFlight = false
    partialText = ''; lastPartialText = ''; seq = 0; segId = 0
    levelSmooth = 0
    finalChain = Promise.resolve(); pendingFinal = 0
    onPending('')
    onLevel(0)
  }

  function _clearSegment() {
    segId += 1
    segment = []; segmentLen = 0
    speechLen = 0; silentLen = 0; speaking = false; hasSegment = false
    sincePartialLen = 0; partialText = ''; lastPartialText = ''
  }

  async function _runPartial() {
    if (!active || stopping || partialInFlight) return
    const curLen = _concatChunks(segment).length
    if (curLen < ms(450)) return
    const mySeg = segId
    // 只用当前这一句的音频，不掺上一句的残留（旧实现取环形缓冲最后 6s，会把上一句字幕带进来）
    const samples = _tailSamples(segment, ms(cfg.partialWindowMs))
    partialInFlight = true
    try {
      const text = cleanCaptionText(await postPartial(samples))
      if (!active || stopping || mySeg !== segId || !speaking) return
      if (text && text !== lastPartialText) {
        lastPartialText = text
        partialText = text
        onPending(text)
      }
    } catch { /* 临时字幕失败不影响整句提交 */ }
    finally { partialInFlight = false }
  }

  function _commitSegment() {
    const samples = _concatChunks(segment)
    const durationMs = Math.round(samples.length * 1000 / CAPTION_SR)
    const speechMs = Math.round(speechLen * 1000 / CAPTION_SR)
    const mySeq = ++seq
    _clearSegment()
    if (speechMs < cfg.minSpeechMs || samples.length < ms(250)) {
      if (mySeq === seq && !speaking) onPending('')
      return
    }
    pendingFinal++
    finalChain = finalChain.then(async () => {
      try {
        const text = cleanCaptionText(await postAsr(samples))
        if (active) {
          if (text) onLine(text, { durationMs })
          if (mySeq === seq && !speaking) onPending('')
        }
      } catch (e) {
        if (active) onError(e)
      } finally {
        pendingFinal--
        if (active && pendingFinal === 0 && mySeq === seq && !speaking) onPending('')
      }
    })
  }

  function push(samples) {
    if (!active || stopping || !samples || !samples.length) return
    const chunk = samples instanceof Int16Array ? new Int16Array(samples) : Int16Array.from(samples)
    const n = chunk.length
    const rms = rms16(chunk)
    // 实时收音电平（0~1），界面用它显示「有没有听到声音」
    levelSmooth = levelSmooth * 0.6 + Math.min(1, rms / 3500) * 0.4
    onLevel(Math.min(1, levelSmooth * 1.4))
    if (noiseFloor === 0) noiseFloor = Math.max(20, Math.min(rms, 400))
    const speechThr = Math.max(170, Math.min(900, noiseFloor * 2.8))
    const silenceThr = Math.max(140, speechThr * 0.55)

    let started = false
    if (!speaking) {
      if (rms >= speechThr) {
        speaking = true; hasSegment = true; started = true
      } else {
        noiseFloor = noiseFloor * 0.97 + Math.min(rms, 500) * 0.03
      }
    }
    if (started) {
      if (preRollState.len) segment = preRoll.map((c) => new Int16Array(c))
      segmentLen = preRollState.len
      segment.push(chunk); segmentLen += n
      speechLen = n; silentLen = 0
    } else if (speaking) {
      segment.push(chunk); segmentLen += n
      if (rms < silenceThr) silentLen += n
      else { silentLen = 0; speechLen += n }
    }

    ring.push(chunk); ringState.len += n
    _trimChunks(ring, ringState, ms(cfg.ringMs))
    preRoll.push(chunk); preRollState.len += n
    _trimChunks(preRoll, preRollState, ms(cfg.prerollMs))

    if (!speaking) return
    sincePartialLen += n
    if (!partialInFlight && sincePartialLen >= ms(cfg.partialIntervalMs)) {
      sincePartialLen = 0
      void _runPartial()
    }
    if (silentLen >= ms(cfg.silentMs) || segmentLen >= ms(cfg.maxSegmentMs)) {
      _commitSegment()
    }
  }

  async function stop() {
    if (!active) return
    stopping = true
    if (speaking && hasSegment) _commitSegment()
    else { seq += 1; onPending('') }
    await finalChain
    active = false
    stopping = false
    onPending('')
    onLevel(0)
  }

  return {
    start,
    push,
    stop,
    isActive: () => active,
    getState: () => ({ active, speaking, segmentLen, partialInFlight, pendingFinal, seq }),
  }
}