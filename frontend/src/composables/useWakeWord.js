// composables/useWakeWord.js
// 语音唤醒：进入首页后持续监听唤醒词「小伴」，命中后回调 onWake。
// 引擎：Sherpa-ONNX KWS（纯前端 WASM，在 Web Worker 内运行，不卡主线程，不占后端）。
// 模型：sherpa-onnx-kws-zipformer-zh-en-3M (2025-12, int8, 中英文)，preload pack 放在 public/kws-models/（构建后到 dist/kws-models/）。
// 与旧 wenetspeech 模型共用同一套 phone+ppinyin 分词，故「小伴」tokens (x iǎo b àn / x iǎo b ān) 无需重生成。
// 设计要点：唤醒期间独占麦克风，命中/停止时必须彻底释放，避免影响后续对话录音。

import { ref } from 'vue'
import { createKeywordSpotter } from '@sherpaw/kws'
import { getUserMediaWithPreferredMic, resolveMicDeviceId } from '@/utils/micDevice'

// 唤醒词 → ppinyin tokens（用官方 sherpa-onnx-cli text2token 生成，已校验在模型 tokens.txt 词表内）
const KWS_KEYWORDS = {
  '小伴': [
    { tokens: ['x', 'iǎo', 'b', 'àn'] },  // 小伴 / 小半（同音）
    { tokens: ['x', 'iǎo', 'b', 'ān'] },  // 小班（近音容错）
    // 用户常喊全名「小小伴」；作为同一唤醒词的多发音候选，无需修改设置。
    { tokens: ['x', 'iǎo', 'x', 'iǎo', 'b', 'àn'] },
    { tokens: ['x', 'iǎo', 'x', 'iǎo', 'b', 'ān'] },
  ],
}

// 播报/持续对话期间只接受明确停止命令；正常唤醒模式忽略这一组。
const STOP_KEYWORD_LABEL = '__stop__'
const STOP_KEYWORDS = [
  { tokens: ['t', 'íng'] },
  { tokens: ['t', 'íng', 'zh', 'ǐ'] },
  { tokens: ['t', 'íng', 'x', 'ià'] },
  { tokens: ['t', 'uì', 'ch', 'ū'] },
  { tokens: ['b', 'ié', 'sh', 'uō', 'l', 'e'] },
  { tokens: ['b', 'ié', 't', 'īng', 'l', 'e'] },
]

// vite base 为 './'，dev 时 BASE_URL='/'，build 后为 './'；模型在 dist/kws-models/，相对 index.html 解析
const BASE = import.meta.env.BASE_URL || './'
const MODEL_DATA_URL = `${BASE}kws-models/preload.data`
const MODEL_META_URL = `${BASE}kws-models/preload.js.metadata`

export function useWakeWord() {
  // idle | listening | matched | error
  const state = ref('idle')
  // 当前引擎：'sherpa'
  const engine = ref('')
  const lastText = ref('')   // 最近一次命中 label（调试/状态展示用）

  let _onWake = null
  let _onStop = null
  let _wakeWord = ''
  let _mode = 'wake'         // wake | stop-only
  let _stopped = false
  let _paused = false
  let _lastWakeAt = 0        // 上次命中时间戳，用于冷却防抖
  let _lastStopAt = 0        // 停止词冷却，避免同一段喊声重复取消

  // 抗噪：KWS 置信度门限 + 命中后能量下限确认（只排除麦克风静音/断线的幽灵命中）
  // 置信度门限：0.25 对部分真人发音召回不足（实测 TTS 可命中但真人喊 hits=0），先降到 0.15；
  // 0.15 仍会漏「小伴，明天下午三点提醒我开会」（VITS 女声 1.0 语速带逗号停顿的样本 KWS 得分落在 0.12~0.15，
  // 0.15 连续 2 次 0 命中、0.12 起命中），故再降到 0.10 留出余量。
  // 灵敏度验证：26 条 TTS 样本里 10 条正例（含该句 0.8~1.2 各语速）全命中，
  // 16 条负例（今天天气/小王/小李/小朋友/小心/小编/小兵/小声/伙伴/办法等）在 0.10 甚至 0.06 下均 0 误触。
  const KWS_THRESHOLD = 0.10
  // 软件前置增益：关闭浏览器 AGC 后，真实麦（尤其笔记本阵列麦）原始电平偏低，
  // 模型虽灵敏（peak 0.0187 仍命中），但适度抬升电平让识别更稳、抗噪更好。2x 留足余量不削波。
  const MIC_GAIN = 2.0
  // 命中能量下限：KWS 模型已判别「小伴」声学特征，能量确认仅用于排除麦克风静音/断线/被独占时
  // 模型偶发的幽灵命中。静音 RMS < 0.004，轻声说「小伴」peak 多在 0.011~0.027，取 0.006 留足余量。
  // 历史教训：曾叠加「峰值>1.4×底噪 且 45%帧持续高能量」的二次过滤，把短促/轻声唤醒大量误杀，全天召回率仅 ~15%。
  const VOICE_MIN_RMS = 0.006
  let _energyRing = []       // 最近 3s 的 {t, rms}，用于命中后确认麦克风有有效声音输入

  // 模型实例（懒加载，start 间复用，避免每次切视图都重载 25MB）
  let _spotter = null
  let _spotterReady = null    // Promise：并发 start 时只加载一次
  // 音频采集
  let _audioCtx = null
  let _stream = null
  let _processor = null
  let _source = null
  let _watchdog = null       // 音频自愈看门狗：音频图死掉时自动重启唤醒
  let _restartTimer = null   // 看门狗触发的重启定时器
  let _generation = 0        // pause/start/stop 代次：作废旧的异步麦克风申请
  let _runId = 0             // 每次 _runSherpa 独占，防止两条音频图并存

  async function _ensureSpotter() {
    if (_spotter) return _spotter
    if (_spotterReady) return _spotterReady
    _spotterReady = (async () => {
      console.log('[wake] fetch model start', MODEL_DATA_URL, MODEL_META_URL)
      const [dataRes, metaRes] = await Promise.all([
        fetch(MODEL_DATA_URL),
        fetch(MODEL_META_URL),
      ])
      console.log('[wake] fetch model done data.ok=', dataRes.ok, dataRes.status, 'meta.ok=', metaRes.ok, metaRes.status)
      if (!dataRes.ok || !metaRes.ok) {
        throw new Error(`KWS 模型加载失败 data=${dataRes.status} meta=${metaRes.status}`)
      }
      const metadata = await metaRes.json()
      console.log('[wake] createKeywordSpotter start')
      const wakeMatches = KWS_KEYWORDS[_wakeWord] || KWS_KEYWORDS['小伴']
      _spotter = await createKeywordSpotter({
        model: { data: await dataRes.arrayBuffer(), metadata },
        keywords: [
          {
            label: _wakeWord || '小伴',
            matches: wakeMatches,
            threshold: KWS_THRESHOLD,   // 唤醒置信度门限
          },
          { label: STOP_KEYWORD_LABEL, matches: STOP_KEYWORDS, threshold: 0.2 },
        ],
      })
      console.log('[wake] createKeywordSpotter done OK')
      return _spotter
    })()
    return _spotterReady
  }

  function start(wakeWord, onWake, onStop) {
    _generation++
    _wakeWord = wakeWord || '小伴'
    _onWake = typeof onWake === 'function' ? onWake : null
    _onStop = typeof onStop === 'function' ? onStop : null
    _mode = 'wake'
    _stopped = false
    _paused = false
    lastText.value = ''
    engine.value = 'sherpa'
    state.value = 'listening'
    _runSherpa().catch((err) => {
      console.error('[wake] sherpa run error:', err)
      if (!_stopped && !_paused) state.value = 'error'
    })
  }

  function stop() {
    _generation++
    _runId++
    _stopped = true
    _stopAudio()
    state.value = 'idle'
  }

  // 临时暂停（让麦给日程/对话录音）；resume 恢复
  function pause() {
    if (_paused) return
    _generation++
    _runId++
    _paused = true
    _stopAudio()
    state.value = 'idle'
  }
  function resume(mode = 'wake') {
    const nextMode = mode === 'stop-only' ? 'stop-only' : 'wake'
    if (_stopped) return
    // 同一运行态也要支持 wake ↔ stop-only 切换，不能因未 pause 而忽略。
    const modeChanged = _mode !== nextMode
    if (!_paused && !modeChanged) return
    _generation++
    _paused = false
    _mode = nextMode
    _lastWakeAt = 0
    engine.value = 'sherpa'
    state.value = 'listening'
    _runSherpa().catch((err) => {
      console.error('[wake] resume error:', err)
      if (!_stopped && !_paused) state.value = 'error'
    })
  }

  // 选真实麦克风：Windows 上常被 ToDesk/Nahimic/NVIDIA 等虚拟设备占了默认位，
  // 虚拟麦采不到真人说话（实测 peak 仅 0.02~0.03），导致 KWS 完全检测不到唤醒词。
  async function _pickMicDeviceId() {
    let probe = null
    try {
      // 先请求一次权限，确保 enumerateDevices 返回真实 label（未授权时 label 为空，无法打分）
      try { probe = await navigator.mediaDevices.getUserMedia({ audio: true }) } catch {}
      // 与桌宠/助手页/行程录音共用同一选择并持久化，避免「唤醒用 A 麦、识别用 B 麦」
      const micId = await resolveMicDeviceId(navigator.mediaDevices)
      try {
        const devices = await navigator.mediaDevices.enumerateDevices()
        const inputs = devices.filter((d) => d.kind === 'audioinput')
        console.log('[wake] 麦克风候选:', inputs.map((d) => d.label || '(无标签)').join(' | '))
        const chosen = inputs.find((d) => d.deviceId === micId)
        console.log('[wake] 选中麦克风:', chosen?.label || '(系统默认)')
      } catch { /* 仅诊断日志，不影响录音 */ }
      return micId
    } catch (e) {
      console.warn('[wake] 选择麦克风失败，用默认设备:', e)
      return undefined
    } finally {
      if (probe) probe.getTracks().forEach((t) => t.stop())
    }
  }

  async function _runSherpa() {
    console.log('[wake] _runSherpa enter stopped=', _stopped, 'paused=', _paused)
    if (_stopped || _paused) return
    const generation = _generation
    const runId = ++_runId
    const isCurrent = () => generation === _generation && runId === _runId && !_stopped && !_paused
    if (_restartTimer) { clearTimeout(_restartTimer); _restartTimer = null }
    _stopAudio()   // 拆掉上一轮残留音频图，避免并发重启时泄漏/双图
    const spotter = await _ensureSpotter()
    console.log('[wake] spotter ready')
    if (!isCurrent()) return
    // 清掉上一轮残留的音频缓冲，避免历史片段误触发
    try { spotter.reset() } catch {}

    let stream = null
    try {
      const micId = await _pickMicDeviceId()
      if (!isCurrent()) return
      // 关键：KWS 模型训练在干净原始音频上，必须关闭浏览器的音频处理，
      // 否则 echoCancellation / noiseSuppression / autoGainControl 会把发音特征磨掉，
      // 导致真人喊「小伴」也零命中（实测：喂干净 wav 能命中，开降噪的实时麦流零命中）。
      // 唤醒词依赖原始声学特征，不能开 AEC；停止词只用于打断 TTS，
      // 回声消除可降低扬声器里的“停/退出”被自己的播报再次触发。
      const audioConstraints = _mode === 'stop-only'
        ? { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true }
        : { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false }
      // deviceId 由 getUserMediaWithPreferredMic 统一附加；原始约束里不要预放，
      // 否则失效设备重试时仍会带着旧 exact ID。
      console.log('[wake] getUserMedia start deviceId=', micId ? micId.slice(0, 8) + '…' : '(default)')
      stream = await getUserMediaWithPreferredMic(
        { audio: audioConstraints },
        { deviceId: micId },
      )
      const tr = stream.getAudioTracks()[0]
      console.log('[wake] getUserMedia ok tracks=', stream.getAudioTracks().length, 'label=', tr && tr.label)
    } catch (err) {
      // 过期申请（例如刚 pause 就让麦给录音）的失败不能再触发重启。
      if (!isCurrent()) return
      // 麦克风被拒或不可用
      console.error('[wake] getUserMedia fail:', err && err.name, err && err.message)
      if (err && err.name === 'NotAllowedError') state.value = 'error'
      setTimeout(() => { if (isCurrent()) _runSherpa() }, 1500)
      return
    }
    if (!isCurrent()) {
      try { stream.getTracks().forEach((t) => t.stop()) } catch {}
      return
    }
    _stream = stream

    const audioCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 })
    _audioCtx = audioCtx
    // Electron 已设 autoplayPolicy: no-user-gesture-required；兜底手动 resume
    if (audioCtx.state === 'suspended') {
      try { await audioCtx.resume() } catch {}
    }
    if (!isCurrent()) {
      try { stream.getTracks().forEach((t) => t.stop()) } catch {}
      try { await audioCtx.close() } catch {}
      return
    }
    const source = audioCtx.createMediaStreamSource(stream)
    const processor = audioCtx.createScriptProcessor(4096, 1, 1)
    _source = source
    _processor = processor

    const actualSampleRate = audioCtx.sampleRate
    console.log('[wake] AudioContext sampleRate =', actualSampleRate)
    let processing = false
    let lastFrameAt = Date.now()   // 看门狗用：onaudioprocess 仍在触发 = 音频图还活着
    processor.onaudioprocess = async (e) => {
      lastFrameAt = Date.now()
      if (!isCurrent() || processing) return
      const raw = e.inputBuffer.getChannelData(0)
      // 清洗样本：过滤非有限值（麦克风偶发 NaN/Inf）、钳制到 [-1,1]，
      // 避免 processAudio 校验抛错进而导致 WASM/Worker 崩溃拖垮渲染进程
      const samples = new Float32Array(raw.length)
      let bad = 0
      let sumSq = 0
      const stopMode = _mode === 'stop-only'
      for (let i = 0; i < raw.length; i++) {
        let s = raw[i]
        if (!Number.isFinite(s)) { s = 0; bad++ }
        else if (!stopMode) s *= MIC_GAIN  // 停止模式保留 AEC/AGC 输出电平，不再额外 2x 放大
        s = Math.tanh(s)                   // 软限幅：避免异常峰值破坏 KWS 声学特征
        samples[i] = s
        sumSq += s * s
      }
      const rms = Math.sqrt(sumSq / samples.length)
      _pushEnergy(rms)   // 记录帧能量，供命中后确认人声
      if (bad > 0) console.warn(`[wake] 清洗了 ${bad} 个异常样本`)
      processing = true
      try {
        const hits = await spotter.processAudio(samples, actualSampleRate)
        if (hits && hits.length) {
          const accepted = hits.filter(hit => _mode === 'stop-only'
            ? hit.label === STOP_KEYWORD_LABEL
            : hit.label !== STOP_KEYWORD_LABEL)
          if (accepted.length) {
            console.log('[wake] KWS 返回 hits=', JSON.stringify(accepted), 'mode=', _mode)
            if (isCurrent()) {
              lastText.value = accepted[0].label
              if (_mode === 'stop-only') _onStopHit()
              else _onHit()   // 唤醒词先做人声能量确认，噪音误触不触发录音
            }
          }
        }
      } catch (err) {
        console.error('[wake] processAudio error:', err)
      } finally {
        processing = false
      }
    }
    source.connect(processor)
    // 经静音 GainNode 接到 destination：保持音频图被拉动（ScriptProcessor 只有在图活跃时才触发 onaudioprocess），
    // 但不把麦克风声音外放，避免回声/啸叫反过来被麦克风拾取、干扰 KWS 识别。
    const silentGain = audioCtx.createGain()
    silentGain.gain.value = 0
    processor.connect(silentGain)
    silentGain.connect(audioCtx.destination)

    // 音频自愈看门狗：麦克风被其他应用独占（track.muted）、AudioContext 被挂起、
    // 或音频图静默死亡时，onaudioprocess 会停止 → 唤醒永久失效，必须自动重启。
    // 实测：进高德页面后 Audio Service 曾崩溃，唤醒就此停摆直到重启应用。
    const tr = _stream && _stream.getAudioTracks()[0]
    if (tr) {
      tr.onmute = () => console.warn('[wake] 音频轨 muted（麦克风可能被其他应用独占）')
      tr.onunmute = () => console.log('[wake] 音频轨恢复 unmuted')
    }
    audioCtx.onstatechange = () => {
      if (audioCtx.state === 'suspended' && isCurrent()) {
        console.warn('[wake] AudioContext 被挂起，尝试 resume')
        audioCtx.resume().catch(() => {})
      }
    }
    _watchdog = setInterval(() => {
      if (!isCurrent()) return
      const idle = Date.now() - lastFrameAt
      if (idle > 4000 || audioCtx.state !== 'running') {
        console.warn(`[wake] 看门狗触发重启: idle=${idle}ms ctx=${audioCtx.state} muted=${tr && tr.muted}`)
        clearInterval(_watchdog); _watchdog = null
        _stopAudio()
        _restartTimer = setTimeout(() => {
          _restartTimer = null
          if (isCurrent()) _runSherpa()
        }, 800)
      }
    }, 2000)
  }

  function _stopAudio() {
    if (_watchdog) { clearInterval(_watchdog); _watchdog = null }
    if (_restartTimer) { clearTimeout(_restartTimer); _restartTimer = null }
    if (_processor) {
      try { _processor.onaudioprocess = null; _processor.disconnect() } catch {}
      _processor = null
    }
    if (_source) {
      try { _source.disconnect() } catch {}
      _source = null
    }
    if (_stream) {
      try { _stream.getTracks().forEach((t) => { t.onmute = null; t.onunmute = null; t.stop() }) } catch {}
      _stream = null
    }
    if (_audioCtx) {
      const ctx = _audioCtx
      _audioCtx = null
      try { ctx.onstatechange = null; ctx.close() } catch {}
    }
  }

  function _pushEnergy(rms) {
    const now = Date.now()
    _energyRing.push({ t: now, rms })
    while (_energyRing.length && now - _energyRing[0].t > 3000) _energyRing.shift()   // 保留 3s 用于估算环境底噪
  }
  // 命中前 700ms 之外的能量作为环境底噪（取 30 分位，抗偶发尖峰）
  function _baseline() {
    const cutoff = Date.now() - 700
    const older = _energyRing.filter((e) => e.t < cutoff).map((e) => e.rms)
    if (!older.length) return 0
    older.sort((a, b) => a - b)
    return older[Math.floor(older.length * 0.3)]
  }
  function _recentMax(cutoffMs) {
    const cutoff = Date.now() - cutoffMs
    let m = 0
    for (const e of _energyRing) { if (e.t >= cutoff && e.rms > m) m = e.rms }
    return m
  }
  function _onHit() {
    if (_stopped || _paused) return
    const now = Date.now()
    if (now - _lastWakeAt < 2500) return   // 2.5 秒冷却，防止连续误触发
    const base = _baseline()
    const peak = _recentMax(700)
    // KWS 模型已判别「小伴」声学特征；能量确认只排除麦克风静音/断线时的幽灵命中（peak 极低说明没声音输入）。
    if (peak <= VOICE_MIN_RMS) {
      console.log(`[wake] 命中被过滤（无有效声音）peak=${peak.toFixed(4)} base=${base.toFixed(4)}`)
      try { _spotter && _spotter.reset() } catch {}
      return
    }
    console.log(`[wake] 命中通过 peak=${peak.toFixed(4)} base=${base.toFixed(4)}`)
    _matched(base)
  }

  function _onStopHit() {
    if (_stopped || _paused || _mode !== 'stop-only') return
    const now = Date.now()
    if (now - _lastStopAt < 1500) return
    const peak = _recentMax(700)
    // stop-only 已开启 AEC；扬声器播放时，真人喊声经过回声消除后的 RMS
    // 可能低于唤醒词的能量门限。KWS 命中本身已提供声学置信度，不能再用
    // wake 的原始麦克风峰值门槛把明确的“停/停止”静默丢掉。
    _lastStopAt = now
    console.log(`[wake] 停止词命中 peak=${peak.toFixed(4)}（不再应用 wake 能量门限）`)
    _paused = true
    state.value = 'matched'
    _stopAudio()
    try { _onStop?.() } catch (e) { console.error('[wake] onStop error:', e) }
  }

  // 命中：释放麦克风交给调用方开对话录音，并标记「暂停」（_paused），
  // 调用方结束后调 resume() 即可恢复监听。
  // 【关键】绝不能设 _stopped=true（那是永久停止）或清空 _onWake——
  // 否则命中一次后 resume() 因 _stopped 直接 return、且回调已丢，唤醒永久停摆，
  // 表现为「喊小伴第一次可能有反应，之后再也喊不应」。
  function _matched(noiseBaseline = 0) {
    if (_stopped || _paused) return
    const now = Date.now()
    if (now - _lastWakeAt < 2500) return   // 2.5 秒冷却，防止连续误触发
    _lastWakeAt = now
    _paused = true
    state.value = 'matched'
    _stopAudio()
    if (_onWake) {
      try { _onWake(noiseBaseline) } catch (e) { console.error('[wake] onWake error:', e) }
    }
  }

  return { state, engine, lastText, start, stop, pause, resume, get mode() { return _mode } }
}
