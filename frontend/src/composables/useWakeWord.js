// composables/useWakeWord.js
// 语音唤醒：进入首页后持续监听唤醒词「小伴」，命中后回调 onWake。
// 引擎：Sherpa-ONNX KWS（纯前端 WASM，在 Web Worker 内运行，不卡主线程，不占后端）。
// 模型：sherpa-onnx-kws-zipformer-zh-en-3M (2025-12, int8, 中英文)，preload pack 放在 public/kws-models/（构建后到 dist/kws-models/）。
// 与旧 wenetspeech 模型共用同一套 phone+ppinyin 分词，故「小伴」tokens (x iǎo b àn / x iǎo b ān) 无需重生成。
// 设计要点：唤醒期间独占麦克风，命中/停止时必须彻底释放，避免影响后续对话录音。

import { ref } from 'vue'
import { createKeywordSpotter } from '@sherpaw/kws'

// 唤醒词 → ppinyin tokens（用官方 sherpa-onnx-cli text2token 生成，已校验在模型 tokens.txt 词表内）
const KWS_KEYWORDS = {
  '小伴': [
    { tokens: ['x', 'iǎo', 'b', 'àn'] },  // 小伴 / 小半（同音）
    { tokens: ['x', 'iǎo', 'b', 'ān'] },  // 小班（近音容错）
  ],
}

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
  let _wakeWord = ''
  let _stopped = false
  let _paused = false
  let _lastWakeAt = 0        // 上次命中时间戳，用于冷却防抖

  // 抗噪：KWS 置信度门限 + 命中后能量下限确认（只排除麦克风静音/断线的幽灵命中）
  const KWS_THRESHOLD = 0.15   // 置信度门限：0.25 对部分真人发音召回不足（实测 TTS 可命中但真人喊 hits=0），降至 0.15 提高真人召回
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
      _spotter = await createKeywordSpotter({
        model: { data: await dataRes.arrayBuffer(), metadata },
        keywords: [{
          label: _wakeWord || '小伴',
          matches: KWS_KEYWORDS[_wakeWord] || KWS_KEYWORDS['小伴'],
          threshold: KWS_THRESHOLD,   // 唤醒置信度门限
        }],
      })
      console.log('[wake] createKeywordSpotter done OK')
      return _spotter
    })()
    return _spotterReady
  }

  function start(wakeWord, onWake) {
    _wakeWord = wakeWord || '小伴'
    _onWake = typeof onWake === 'function' ? onWake : null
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
    _stopped = true
    _stopAudio()
    state.value = 'idle'
  }

  // 临时暂停（让麦给日程/对话录音）；resume 恢复
  function pause() {
    if (_paused) return
    _paused = true
    _stopAudio()
    state.value = 'idle'
  }
  function resume() {
    if (!_paused || _stopped) return
    _paused = false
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
      // 先请求一次权限，确保 enumerateDevices 返回真实 label（未授权时 label 为空，无法区分虚拟/真实设备）
      try { probe = await navigator.mediaDevices.getUserMedia({ audio: true }) } catch {}
      const devices = await navigator.mediaDevices.enumerateDevices()
      const inputs = devices.filter((d) => d.kind === 'audioinput' && d.deviceId)
      if (!inputs.length) { console.log('[wake] 未枚举到任何音频输入设备'); return undefined }
      const real = inputs.filter((d) => !/ToDesk|Virtual|Nahimic|mirroring|NVIDIA|AMD HD|HDMI/i.test(d.label || ''))
      const chosen = real[0] || inputs[0]
      console.log('[wake] 麦克风候选:', inputs.map((d) => d.label || '(无标签)').join(' | '))
      console.log('[wake] 选中麦克风:', chosen.label || '(默认)', '→', real[0] ? '真实设备' : '无真实麦，回退默认')
      return chosen.deviceId
    } catch (e) {
      console.warn('[wake] enumerateDevices 失败，用默认麦克风:', e)
      return undefined
    } finally {
      if (probe) probe.getTracks().forEach((t) => t.stop())
    }
  }

  async function _runSherpa() {
    console.log('[wake] _runSherpa enter stopped=', _stopped, 'paused=', _paused)
    if (_stopped || _paused) return
    if (_restartTimer) { clearTimeout(_restartTimer); _restartTimer = null }
    _stopAudio()   // 拆掉上一轮残留音频图，避免并发重启时泄漏/双图
    const spotter = await _ensureSpotter()
    console.log('[wake] spotter ready')
    if (_stopped || _paused) return
    // 清掉上一轮残留的音频缓冲，避免历史片段误触发
    try { spotter.reset() } catch {}

    let stream = null
    try {
      const micId = await _pickMicDeviceId()
      // 关键：KWS 模型训练在干净原始音频上，必须关闭浏览器的音频处理，
      // 否则 echoCancellation / noiseSuppression / autoGainControl 会把发音特征磨掉，
      // 导致真人喊「小伴」也零命中（实测：喂干净 wav 能命中，开降噪的实时麦流零命中）。
      const audioConstraints = { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false }
      if (micId) audioConstraints.deviceId = { exact: micId }
      console.log('[wake] getUserMedia start deviceId=', micId ? micId.slice(0, 8) + '…' : '(default)')
      stream = await navigator.mediaDevices.getUserMedia({ audio: audioConstraints })
      const tr = stream.getAudioTracks()[0]
      console.log('[wake] getUserMedia ok tracks=', stream.getAudioTracks().length, 'label=', tr && tr.label)
    } catch (err) {
      // 麦克风被拒或不可用
      console.error('[wake] getUserMedia fail:', err && err.name, err && err.message)
      if (err && err.name === 'NotAllowedError') state.value = 'error'
      if (!_stopped && !_paused) setTimeout(() => _runSherpa(), 1500)
      return
    }
    if (_stopped || _paused) {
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
      if (_stopped || _paused || processing) return
      const raw = e.inputBuffer.getChannelData(0)
      // 清洗样本：过滤非有限值（麦克风偶发 NaN/Inf）、钳制到 [-1,1]，
      // 避免 processAudio 校验抛错进而导致 WASM/Worker 崩溃拖垮渲染进程
      const samples = new Float32Array(raw.length)
      let bad = 0
      let sumSq = 0
      for (let i = 0; i < raw.length; i++) {
        let s = raw[i]
        if (!Number.isFinite(s)) { s = 0; bad++ }
        else s *= MIC_GAIN                 // 软件前置增益：补偿关 AGC 后真实麦的低电平
        s = Math.tanh(s)                   // 软限幅：代替硬钳制，避免大声喊削波成方波破坏「小伴」声学特征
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
          console.log('[wake] KWS 返回 hits=', JSON.stringify(hits))
          if (!_stopped && !_paused) {
            lastText.value = hits[0].label
            _onHit()   // 命中后先做人声能量确认，噪音误触不触发录音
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
      if (audioCtx.state === 'suspended' && !_stopped && !_paused) {
        console.warn('[wake] AudioContext 被挂起，尝试 resume')
        audioCtx.resume().catch(() => {})
      }
    }
    _watchdog = setInterval(() => {
      if (_stopped || _paused) return
      const idle = Date.now() - lastFrameAt
      if (idle > 4000 || audioCtx.state !== 'running') {
        console.warn(`[wake] 看门狗触发重启: idle=${idle}ms ctx=${audioCtx.state} muted=${tr && tr.muted}`)
        clearInterval(_watchdog); _watchdog = null
        _stopAudio()
        if (!_stopped && !_paused) {
          _restartTimer = setTimeout(() => { _restartTimer = null; _runSherpa() }, 800)
        }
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
    _matched()
  }

  // 命中：释放麦克风交给调用方开对话录音，并标记「暂停」（_paused），
  // 调用方结束后调 resume() 即可恢复监听。
  // 【关键】绝不能设 _stopped=true（那是永久停止）或清空 _onWake——
  // 否则命中一次后 resume() 因 _stopped 直接 return、且回调已丢，唤醒永久停摆，
  // 表现为「喊小伴第一次可能有反应，之后再也喊不应」。
  function _matched() {
    if (_stopped || _paused) return
    const now = Date.now()
    if (now - _lastWakeAt < 2500) return   // 2.5 秒冷却，防止连续误触发
    _lastWakeAt = now
    _paused = true
    state.value = 'matched'
    _stopAudio()
    if (_onWake) {
      try { _onWake() } catch (e) { console.error('[wake] onWake error:', e) }
    }
  }

  return { state, engine, lastText, start, stop, pause, resume }
}
