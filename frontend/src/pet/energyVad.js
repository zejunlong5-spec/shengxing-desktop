// 桌宠录音的能量 VAD 状态机（无 DOM 依赖，便于 Node 回归）。
//
// 设计要点：
//   1) 所有平滑 / 确认时间都按毫秒计算，避免 requestAnimationFrame 降频
//      后开口确认和底噪学习速度发生变化；
//   2) 语音期不向上学习底噪；只有一次停顿已持续 pauseLearnAfterMs，且
//      能量低于本次停顿的冻结门限时，才缓慢校准底噪；
//   3) 同一次停顿使用开始时冻结的 silenceThr，底噪学习不会反过来抬高
//      本次停顿的门限，避免「轻声续说 → 被学成噪声 → 门限升高 → 误停」；
//   4) voiceRef 是近期语音电平：高能量快速上跟，持续轻声时慢速下调；
//   5) 低信噪比、语音与底噪无法区分时不提前停，由 MAX_MS 兜底。

export const ENERGY_VAD_DEFAULTS = Object.freeze({
  speechConfirmMs: 120,        // 连续高能量约 120ms 确认开口
  startMargin: 0.008,          // 开口阈值 = 底噪 + 0.008，给波动环境噪声留裕量
  minSpeakThreshold: 0.010,

  energyAttackTauMs: 45,
  energyReleaseTauMs: 120,
  startupFloorRiseTauMs: 900,  // 开口前较慢向上适应环境
  floorFallTauMs: 60,          // 开口前遇到更低底噪快速向下捕获
  pauseFloorRiseTauMs: 2500,   // 停顿确认后的慢速上修 / 下修
  pauseFloorFallTauMs: 1200,
  pauseLearnAfterMs: 700,      // 停顿持续 700ms 后才允许学习底噪

  floorMin: 0.006,
  floorMax: 0.06,
  initialFloorLikelySpeech: 0.05, // 首帧能量过高，视为说话而非环境底噪
  highNoiseFloor: 0.015,      // 高于该值时人声/噪声重叠，使用更宽的噪声门限
  lowNoiseSilenceMax: 0.018,  // 低底噪时静音门限绝对上限，保护 0.02 左右的轻声续说
  silenceNoiseMinMargin: 0.018,
  silenceNoiseFactor: 0.8,
  silenceBaseMargin: 0.0025,   // 轻声时防止相对门限低于真实底噪
  silenceBaseFactor: 0.35,
  silenceVoiceRatio: 0.55,     // 低于近期语音电平的 55% 才可能判静音
  minRelativeSilenceThreshold: 0.004,
  asrSilenceMs: 900,           // 文本已稳定时，只需较短的低能量确认
  asrSilenceMax: 0.040,        // ASR 稳定后最多放宽到该门限，避免无限抬阈值
  asrSilenceVoiceRatio: 0.55,
  asrNoiseFloorMax: 0.028,     // 文本稳定期也不能把窗口中的语音大量学成噪声

  voiceAttackTauMs: 120,
  voiceDecayTauMs: 900,
  resumeMargin: 0.003,
  resumeConfirmMs: 240,        // 停顿中持续语音活动才清静音，短噪声峰值不重置

  silenceMs: 2500,
  minVoiceMs: 1000,
  maxMs: 15000,
  maxDeltaMs: 250,             // 卡顿/后台恢复后不把整段间隔用于学习
  recentWindowMs: 5000,        // 停止诊断保留最近 5 秒原始 RMS
})

const NEAR_ZERO_RMS = 0.001

function smoothingAlpha(dt, tauMs) {
  if (dt <= 0) return 0
  if (tauMs <= 0) return 1
  return 1 - Math.exp(-dt / tauMs)
}

export function createEnergyVad(options = {}) {
  const cfg = { ...ENERGY_VAD_DEFAULTS, ...options }
  const state = {
    initialized: false,
    t0: 0,
    lastNow: 0,
    noiseFloor: 0,
    floorSeeded: false,
    energyAvg: 0,
    speechCandidateMs: 0,
    resumeCandidateMs: 0,
    started: false,
    voiced: false,
    voiceStart: 0,
    voiceRef: 0,
    silenceStart: 0,
    pauseThr: 0,
    pauseAsrAssisted: false,
    pauseCount: 0,
    maxSilenceDur: 0,
    asrStable: false,
    recentRaw: [],
  }

  function clampFloor() {
    state.noiseFloor = Math.min(
      Math.max(state.noiseFloor, cfg.floorMin),
      cfg.floorMax,
    )
  }

  function recentRawStats() {
    const values = state.recentRaw.map((e) => e.rms).sort((a, b) => a - b)
    if (!values.length) return { p50: 0, p90: 0, max: 0 }
    const quantile = (q) => values[Math.min(values.length - 1,
      Math.max(0, Math.floor((values.length - 1) * q)))]
    return { p50: quantile(0.5), p90: quantile(0.9), max: values[values.length - 1] }
  }

  function snapshot(now, speakThr, silenceThr, extra = {}) {
    return {
      now,
      energyAvg: state.energyAvg,
      noiseFloor: state.noiseFloor,
      voiceRef: state.voiceRef,
      speakThr,
      silenceThr,
      silenceStart: state.silenceStart,
      silenceDur: state.silenceStart ? Math.max(0, now - state.silenceStart) : 0,
      pauseAsrAssisted: state.pauseAsrAssisted,
      pauseCount: state.pauseCount,
      maxSilenceDur: Math.max(state.maxSilenceDur,
        state.silenceStart ? now - state.silenceStart : 0),
      started: state.started,
      voiced: state.voiced,
      voiceStart: state.voiceStart,
      voiceDur: state.started ? Math.max(0, now - state.voiceStart) : 0,
      ...extra,
    }
  }

  /**
   * 开始一段新录音；now 为毫秒时间戳。
   * initialNoiseFloor 来自唤醒监听中唤醒词之前的低分位 RMS，可选。
   */
  function start(now = Date.now(), initialNoiseFloor = 0) {
    const preRoll = Number.isFinite(initialNoiseFloor)
      ? Math.max(0, initialNoiseFloor)
      : 0
    state.initialized = true
    state.t0 = now
    state.lastNow = now
    state.noiseFloor = preRoll
    state.floorSeeded = preRoll >= NEAR_ZERO_RMS
    state.energyAvg = 0
    state.speechCandidateMs = 0
    state.resumeCandidateMs = 0
    state.started = false
    state.voiced = false
    state.voiceStart = 0
    state.voiceRef = 0
    state.silenceStart = 0
    state.pauseThr = 0
    state.pauseAsrAssisted = false
    state.pauseCount = 0
    state.maxSilenceDur = 0
    state.asrStable = false
    state.recentRaw = []
    return getState()
  }

  /**
   * 喂入一帧 RMS。now 必须单调递增。
   * 返回 { over, reason, ... }；调用方在 over=true 时停止 MediaRecorder。
   */
  function update(rms, now = Date.now()) {
    let dt = 0
    if (!state.initialized) {
      state.initialized = true
      state.t0 = now
      state.lastNow = now
    } else {
      dt = Math.max(0, Math.min(now - state.lastNow, cfg.maxDeltaMs))
      state.lastNow = now
    }

    const safeRms = Number.isFinite(rms) ? Math.max(0, rms) : 0
    state.recentRaw.push({ t: now, rms: safeRms })
    while (state.recentRaw.length > 1
      && now - state.recentRaw[0].t > cfg.recentWindowMs) state.recentRaw.shift()
    if (state.energyAvg === 0) {
      state.energyAvg = safeRms
    } else {
      const tau = safeRms > state.energyAvg
        ? cfg.energyAttackTauMs
        : cfg.energyReleaseTauMs
      state.energyAvg += (safeRms - state.energyAvg) * smoothingAlpha(dt, tau)
    }

    // 第一帧必须先播种底噪，否则高环境噪声会在 noiseFloor=0 时超过
    // minSpeakThreshold，被误当成说话候选。首帧也可能是 0（AudioContext
    // 尚未产出数据），因此用 initialized 标记而不是 noiseFloor===0；
    // 否则 clampFloor 后真实环境噪声永远无法完成首次播种。
    if (!state.floorSeeded && safeRms >= NEAR_ZERO_RMS) {
      state.floorSeeded = true
      state.noiseFloor = safeRms > cfg.initialFloorLikelySpeech
        ? cfg.floorMin
        : safeRms
    }

    let speakThr = Math.max(
      state.noiseFloor + cfg.startMargin,
      cfg.minSpeakThreshold,
    )

    // 开口前：没有语音候选时才适应底噪，避免把开口首帧学成噪声。
    if (!state.started && !(state.energyAvg > speakThr) && safeRms >= NEAR_ZERO_RMS) {
      const tau = safeRms < state.noiseFloor
        ? cfg.floorFallTauMs
        : cfg.startupFloorRiseTauMs
      state.noiseFloor += (safeRms - state.noiseFloor) * smoothingAlpha(dt, tau)
    }
    clampFloor()

    let rawSilenceThr = cfg.lowNoiseSilenceMax
    const refreshThresholds = () => {
      speakThr = Math.max(
        state.noiseFloor + cfg.startMargin,
        cfg.minSpeakThreshold,
      )
      const noiseCeiling = state.noiseFloor + Math.max(
        cfg.silenceNoiseMinMargin,
        state.noiseFloor * cfg.silenceNoiseFactor,
      )
      const baseCeiling = state.noiseFloor + Math.max(
        cfg.silenceBaseMargin,
        state.noiseFloor * cfg.silenceBaseFactor,
      )
      // 轻声时 relative 可能低于底噪，因此用 baseCeiling 托底；高噪声
      // 环境再由 noiseCeiling 封顶，避免门限高到把正常说话当停顿。
      const relativeCeiling = state.voiceRef > 0
        ? Math.max(cfg.minRelativeSilenceThreshold, state.voiceRef * cfg.silenceVoiceRatio)
        : noiseCeiling
      // 低底噪环境要求能量确实接近底噪，避免把 0.02 的轻声续说当成噪声；
      // 已知高底噪环境（如本机 Senary）人声与噪声重叠，才允许使用较宽的
      // noiseCeiling，并由 relativeCeiling 防止门限高过近期语音。
      rawSilenceThr = state.noiseFloor >= cfg.highNoiseFloor
        ? Math.min(noiseCeiling, Math.max(baseCeiling, relativeCeiling))
        : Math.min(cfg.lowNoiseSilenceMax, Math.max(baseCeiling, relativeCeiling))
    }
    refreshThresholds()

    // ASR 文本稳定期间，允许把近期中分位能量作为噪声参考，但只向上
    // 缓慢修正，且幅度受限。仍要求当前帧低于放宽后的 ASR 门限，因此这不是
    // “文本不动就立刻停”，也不会把持续高能量语音直接学成背景噪声。
    if (state.started && state.asrStable && state.voiceRef > 0
      && state.energyAvg < state.voiceRef * cfg.asrSilenceVoiceRatio) {
      const recent = recentRawStats()
      const observedNoise = Math.min(cfg.asrNoiseFloorMax,
        Math.max(state.noiseFloor, recent.p50))
      if (observedNoise > state.noiseFloor) {
        const limited = Math.min(observedNoise, state.noiseFloor + 0.006)
        state.noiseFloor += (limited - state.noiseFloor)
          * smoothingAlpha(dt, cfg.pauseFloorRiseTauMs)
        clampFloor()
        refreshThresholds()
      }
    }

    const wasStarted = state.started
    if (!state.started) {
      if (state.energyAvg > speakThr) {
        state.speechCandidateMs += dt
        if (state.speechCandidateMs >= cfg.speechConfirmMs) {
          state.started = true
          state.voiced = true
          state.voiceStart = now
          state.voiceRef = state.energyAvg
          state.silenceStart = 0
          state.pauseThr = 0
        }
      } else {
        state.speechCandidateMs = 0
      }
    }

    // 同一次停顿沿用开始时的门限。否则底噪学习会使门限在停顿期间
    // 持续上升，形成自我实现的「静音」。
    const justStarted = !wasStarted && state.started
    let decisionThr = state.silenceStart && state.pauseThr > 0
      ? state.pauseThr
      : rawSilenceThr
    if (state.asrStable && state.voiceRef > 0) {
      const asrThr = Math.min(cfg.asrSilenceMax,
        Math.max(decisionThr, state.voiceRef * cfg.asrSilenceVoiceRatio))
      if (state.silenceStart) {
        // 辅助门限属于当前这次停顿；后续请求短暂在途或结果过期时也不
        // 往回缩，避免门限抖动把已累计的静音清零。新文本会重置整个停顿。
        state.pauseThr = Math.max(state.pauseThr, asrThr)
        state.pauseAsrAssisted = true
        decisionThr = state.pauseThr
      } else {
        decisionThr = asrThr
      }
    }
    // 确认开口的第一帧只建立语音参考，不立即累计静音；否则首帧平滑
    // 能量偏低时会凭空开始一次停顿，甚至在持续说话时满足停录时长。
    let isSilence = state.started && !justStarted && state.energyAvg < decisionThr
    // 已进入停顿后，不因单个高能量峰值立刻清零。低底噪用 spkThr+margin
    // 识别续说（冻结的 pauseThr 可能过宽）；高底噪仍用 pauseThr，避免
    // 把本身高于 spkThr 的稳态噪声误当成人声。持续约 240ms 才恢复。
    if (state.silenceStart && !justStarted) {
      const resumeThr = !state.pauseAsrAssisted && state.noiseFloor < cfg.highNoiseFloor
        ? speakThr + cfg.resumeMargin
        : decisionThr
      if (state.energyAvg >= resumeThr) {
        state.resumeCandidateMs += dt
        isSilence = state.resumeCandidateMs < cfg.resumeConfirmMs
      } else {
        state.resumeCandidateMs = 0
        isSilence = true
      }
    } else {
      state.resumeCandidateMs = 0
    }

    if (state.started) {
      if (isSilence) {
        if (!state.silenceStart) {
          state.silenceStart = now
          state.pauseThr = decisionThr
          state.pauseAsrAssisted = state.asrStable
          state.pauseCount += 1
          state.resumeCandidateMs = 0
        }
      } else {
        if (state.silenceStart) {
          state.maxSilenceDur = Math.max(state.maxSilenceDur, now - state.silenceStart)
        }
        state.silenceStart = 0
        state.pauseThr = 0
        state.pauseAsrAssisted = false
        // 只有回到非停顿区才更新近期语音电平；持续轻声会缓慢下调，
        // 之后的停顿门限也随之更合理。
        if (state.energyAvg > speakThr && state.voiceRef > 0) {
          const tau = state.energyAvg > state.voiceRef
            ? cfg.voiceAttackTauMs
            : cfg.voiceDecayTauMs
          state.voiceRef += (state.energyAvg - state.voiceRef)
            * smoothingAlpha(dt, tau)
        }
      }

      const silenceDur = state.silenceStart ? now - state.silenceStart : 0
      if (state.silenceStart && silenceDur >= cfg.pauseLearnAfterMs
        && safeRms >= NEAR_ZERO_RMS) {
        const tau = safeRms < state.noiseFloor
          ? cfg.pauseFloorFallTauMs
          : cfg.pauseFloorRiseTauMs
        state.noiseFloor += (safeRms - state.noiseFloor)
          * smoothingAlpha(dt, tau)
        clampFloor()
      }
    }

    const elapsed = now - state.t0
    if (elapsed > cfg.maxMs) {
      return { over: true, reason: '超时MAX', ...snapshot(now, speakThr, decisionThr) }
    }

    const requiredSilenceMs = state.pauseAsrAssisted
      ? cfg.asrSilenceMs
      : cfg.silenceMs
    const silenceLongEnough = state.silenceStart
      && now - state.silenceStart > requiredSilenceMs
      && state.resumeCandidateMs === 0
    const voiceLongEnough = state.started
      && now - state.voiceStart > cfg.minVoiceMs
    if (state.started && state.voiced && silenceLongEnough && voiceLongEnough) {
      return { over: true, reason: '静音SILENCE', ...snapshot(now, speakThr, decisionThr) }
    }

    return { over: false, reason: '', ...snapshot(now, speakThr, decisionThr) }
  }

  function getState() {
    return { ...state }
  }

  /** 更新 partial 文本稳定性；stable 由调用方根据增长与请求状态计算。 */
  function setAsrStable(stable) {
    state.asrStable = !!stable
    return state.asrStable
  }

  /** 明确的新文本增长：立即取消当前停顿，下一帧可重新建立停顿。 */
  function notifySpeechActivity(now = Date.now()) {
    if (!state.silenceStart) return false
    state.maxSilenceDur = Math.max(state.maxSilenceDur, now - state.silenceStart)
    state.silenceStart = 0
    state.pauseThr = 0
    state.pauseAsrAssisted = false
    state.resumeCandidateMs = 0
    return true
  }

  return {
    start,
    update,
    getState,
    setAsrStable,
    notifySpeechActivity,
    recentRawStats,
    thresholds: () => ({ ...cfg }),
  }
}
