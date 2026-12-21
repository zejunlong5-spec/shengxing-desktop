import { describe, expect, test } from 'vitest'

import { createEnergyVad, ENERGY_VAD_DEFAULTS } from './energyVad.js'

const STEP = 16.7

function seedNoise(vad, rms = 0.010, durationMs = 500, now = 0) {
  let t = now
  for (const end = now + durationMs; t <= end; t += STEP) vad.update(rms, t)
  return t
}

function runFrames(vad, rms, from, durationMs, step = STEP) {
  let result = { over: false }
  let t = from
  const end = from + durationMs
  for (; t <= end; t += step) {
    result = vad.update(rms, t)
    if (result.over) break
  }
  return { result, at: t }
}

function makeRunningVad(floor = 0.010, speechRms = 0.120, speechMs = 2500) {
  const vad = createEnergyVad()
  const t = seedNoise(vad, floor)
  const speech = runFrames(vad, speechRms, t, speechMs)
  expect(speech.result.over).toBe(false)
  return { vad, at: speech.at }
}

describe('energyVad 底噪跟踪', () => {
  test('大声说话期间不把说话能量学成底噪，随后正常停顿可停录', () => {
    const { vad, at } = makeRunningVad(0.010, 0.050, 10000)
    expect(vad.getState().noiseFloor).toBeCloseTo(0.010, 6)

    const paused = runFrames(vad, 0.012, at, 4500)
    expect(paused.result.over).toBe(true)
    expect(paused.result.reason).toBe('静音SILENCE')
    expect(paused.result.silenceDur).toBeGreaterThan(ENERGY_VAD_DEFAULTS.silenceMs)
    expect(paused.result.noiseFloor).toBeLessThan(0.016)
  })

  test('已知高底噪 0.0197、停顿≈0.0354 时能判停，且本次门限不随学习上抬', () => {
    const { vad, at } = makeRunningVad(0.0197, 0.120, 3500)
    const paused = runFrames(vad, 0.0354, at, 4500)

    expect(paused.result.over).toBe(true)
    expect(paused.result.reason).toBe('静音SILENCE')
    expect(paused.result.silenceThr).toBeLessThan(0.045)
    // 学习后的底噪可用于下一次停顿，但不能把这次停顿的门限抬高。
    expect(paused.result.noiseFloor).toBeGreaterThan(0.0197)
    expect(paused.result.silenceThr).toBeLessThanOrEqual(0.0377 + 1e-6)
  })

  test('初始底噪采低且停顿能量超过噪声上限时，不把它学成噪声或误停', () => {
    const { vad, at } = makeRunningVad(0.006, 0.120, 3500)
    const tail = runFrames(vad, 0.0354, at, 12000)

    expect(tail.result.over).toBe(true)
    expect(tail.result.reason).toBe('超时MAX')
    expect(vad.getState().noiseFloor).toBeCloseTo(0.006, 6)
  })

  test('停顿中偶发低能量帧不会让底噪瞬间掉回去', () => {
    const { vad, at } = makeRunningVad(0.0197, 0.120, 3500)
    const pause = runFrames(vad, 0.030, at, 1200)
    const beforeDip = vad.getState().noiseFloor

    vad.update(0.006, pause.at + STEP)
    expect(vad.getState().noiseFloor).toBeGreaterThan(beforeDip - 0.001)
  })

  test('开口前仍会适应环境底噪，但不会把语音候选学成噪声', () => {
    const vad = createEnergyVad()
    const t = seedNoise(vad, 0.010, 500)
    const before = vad.getState().noiseFloor
    const adapted = runFrames(vad, 0.013, t, 1000)
    expect(adapted.result.started).toBe(false)
    expect(vad.getState().noiseFloor).toBeGreaterThan(before)
  })

  test('0.015 左右的波动环境声不应被持续当成用户说话', () => {
    const vad = createEnergyVad()
    vad.start(0)
    vad.update(0, 0)
    seedNoise(vad, 0.0135, 100)
    const ambient = runFrames(vad, 0.0155, 200, 5000)
    expect(ambient.result.started).toBe(false)
    expect(vad.getState().noiseFloor).toBeGreaterThan(0.0135)
  })

  test('唤醒监听的预滚底噪可直接用于首轮门限，不被首帧 0 覆盖', () => {
    const vad = createEnergyVad()
    vad.start(0, 0.0197)
    const first = vad.update(0, 0)
    expect(first.noiseFloor).toBeCloseTo(0.0197, 6)
    expect(first.speakThr).toBeCloseTo(0.0277, 6)
  })

  test('首帧为 0 后，真实环境噪声仍能完成底噪播种而不是被当成开口', () => {
    const vad = createEnergyVad()
    vad.start(0)
    vad.update(0, 0)

    const t = seedNoise(vad, 0.025, 1200, STEP)
    const st = vad.getState()
    expect(st.started).toBe(false)
    expect(st.noiseFloor).toBeGreaterThan(0.020)
    const last = vad.update(0.025, t + STEP)
    expect(last.speakThr).toBeGreaterThan(0.028)
  })
})

describe('energyVad 轻声与连续说话', () => {
  test('一开始就轻声连续说不会被当成静音截断', () => {
    const vad = createEnergyVad()
    const t = seedNoise(vad, 0.006)
    const quiet = runFrames(vad, 0.016, t, 12000)

    expect(quiet.result.over).toBe(false)
    expect(vad.getState().started).toBe(true)
    expect(vad.getState().silenceStart).toBe(0)
  })

  test('大声说之后压低声音继续说 6 秒，不得误判为停顿', () => {
    const { vad, at } = makeRunningVad(0.010, 0.120, 2500)
    const soft = runFrames(vad, 0.030, at, 6000)

    expect(soft.result.over).toBe(false)
    expect(vad.getState().silenceStart).toBe(0)
    expect(vad.getState().voiceRef).toBeLessThan(0.080)
  })

  test('低底噪下大声后降到 0.02 继续说，不得被当成背景噪声', () => {
    for (const floor of [0.006, 0.010]) {
      const { vad, at } = makeRunningVad(floor, 0.120, 2500)
      const soft = runFrames(vad, 0.020, at, 6000)
      expect(soft.result.over, `floor=${floor}`).toBe(false)
      expect(vad.getState().silenceStart, `floor=${floor}`).toBe(0)
    }
  })

  test('停顿中轻声续说会清除静音计时，之后真正安静仍可正常停录', () => {
    const { vad, at } = makeRunningVad(0.006, 0.120, 2500)
    const pause = runFrames(vad, 0.012, at, 1600)
    expect(pause.result.over).toBe(false)
    expect(vad.getState().silenceStart).toBeGreaterThan(0)

    const resume = runFrames(vad, 0.024, pause.at, 3000)
    expect(resume.result.over).toBe(false)
    expect(vad.getState().silenceStart).toBe(0)

    const stopped = runFrames(vad, 0.008, resume.at, 4500)
    expect(stopped.result.over).toBe(true)
    expect(stopped.result.reason).toBe('静音SILENCE')
  })

  test('录音首帧就是大声说话时，不把初始能量误种成高底噪', () => {
    const vad = createEnergyVad()
    vad.start(0)
    const first = vad.update(0.120, 0)
    expect(first.noiseFloor).toBe(0.006)

    let t = STEP
    let result = first
    for (; t < 3000; t += STEP) {
      result = vad.update(0.120, t)
      if (result.over) break
    }
    const soft = runFrames(vad, 0.030, t, 6000)
    expect(result.over).toBe(false)
    expect(soft.result.over).toBe(false)
  })

  test('轻声说话后的正常低能量停顿，应在约 2.5 秒后停录', () => {
    const vad = createEnergyVad()
    const t = seedNoise(vad, 0.006)
    const speech = runFrames(vad, 0.016, t, 2500)
    expect(speech.result.over).toBe(false)

    const pause = runFrames(vad, 0.008, speech.at, 5000)
    expect(pause.result.over).toBe(true)
    expect(pause.result.reason).toBe('静音SILENCE')
    expect(pause.at - speech.at).toBeGreaterThan(2200)
    expect(pause.at - speech.at).toBeLessThan(3400)
  })

  test('停顿中的单个噪声尖峰不会清零已累计的静音时长', () => {
    const { vad, at } = makeRunningVad(0.006, 0.120, 2500)
    const pause = runFrames(vad, 0.008, at, 1200)
    const startBefore = vad.getState().silenceStart
    expect(startBefore).toBeGreaterThan(0)

    const spikeAt = pause.at + STEP
    const spike = vad.update(0.040, spikeAt)
    expect(spike.over).toBe(false)
    expect(vad.getState().silenceStart).toBe(startBefore)

    const continued = vad.update(0.008, spikeAt + STEP)
    expect(continued.silenceStart).toBe(startBefore)
    expect(continued.silenceDur).toBeGreaterThan(pause.result.silenceDur)
  })

  test('短停顿后继续说话会清零静音计时，不误停', () => {
    const { vad, at } = makeRunningVad(0.010, 0.050, 2000)
    const pause = runFrames(vad, 0.012, at, 1200)
    expect(pause.result.over).toBe(false)
    expect(pause.result.silenceStart).toBeGreaterThan(0)

    const resumed = runFrames(vad, 0.050, pause.at, 1500)
    expect(resumed.result.over).toBe(false)
    expect(resumed.result.silenceStart).toBe(0)
  })

  test('23:34 型场景使用唤醒预滚底噪后，不再因 0.018 上限无法进入停顿', () => {
    const vad = createEnergyVad()
    vad.start(0, 0.0117 * 2) // 唤醒 MIC_GAIN=2，录音增益=4
    vad.update(0, 0)
    const speech = runFrames(vad, 0.120, 0, 2500)
    expect(speech.result.over).toBe(false)

    let result = speech.result
    let t = speech.at
    for (let i = 0; i < 300 && !result.over; i += 1) {
      t += STEP
      result = vad.update(i % 2 ? 0.020 : 0.028, t)
    }
    expect(result.over).toBe(true)
    expect(result.reason).toBe('静音SILENCE')
    expect(result.silenceThr).toBeGreaterThan(0.020)
    expect(result.silenceDur).toBeGreaterThan(2200)
  })

  test('预滚高底噪会在环境变安静后回落，不永久阻塞轻声开口', () => {
    const vad = createEnergyVad()
    vad.start(0, 0.0234)
    vad.update(0, 0)
    const quietRoom = runFrames(vad, 0.008, STEP, 1000)
    expect(vad.getState().noiseFloor).toBeLessThan(0.010)

    const quiet = runFrames(vad, 0.018, quietRoom.at, 3000)
    expect(vad.getState().started).toBe(true)
    expect(quiet.result.over).toBe(false)
  })

  test('ASR 文本稳定时，高波动噪声尾部可用更宽门限和 900ms 窗口停录', () => {
    const { vad, at } = makeRunningVad(0.006, 0.120, 2500)
    vad.setAsrStable(true)
    const tail = runFrames(vad, 0.024, at, 8000)

    expect(tail.result.over).toBe(true)
    expect(tail.result.reason).toBe('静音SILENCE')
    expect(tail.result.pauseAsrAssisted).toBe(true)
    expect(tail.result.pauseCount).toBe(1)
    expect(tail.result.silenceThr).toBeLessThanOrEqual(0.040)
    expect(vad.getState().noiseFloor).toBeLessThanOrEqual(0.028)
    expect(tail.result.silenceDur).toBeGreaterThan(850)
    expect(tail.result.silenceDur).toBeLessThan(2500)
  })

  test('partial 明确增长会取消当前停顿，之后重新安静仍可停录', () => {
    const { vad, at } = makeRunningVad(0.006, 0.120, 2500)
    const pause = runFrames(vad, 0.008, at, 1600)
    expect(vad.getState().silenceStart).toBeGreaterThan(0)

    expect(vad.notifySpeechActivity(pause.at + 10)).toBe(true)
    expect(vad.getState().silenceStart).toBe(0)
    expect(vad.getState().maxSilenceDur).toBeGreaterThan(1000)

    const stopped = runFrames(vad, 0.008, pause.at + STEP, 5000)
    expect(stopped.result.over).toBe(true)
    expect(vad.getState().pauseCount).toBeGreaterThanOrEqual(2)
  })

  test('停止诊断保留最近 5 秒 RMS 分位数、停顿次数和最大静音时长', () => {
    const { vad, at } = makeRunningVad(0.006, 0.120, 2500)
    runFrames(vad, 0.008, at, 1200)
    const st = vad.getState()
    expect(st.pauseCount).toBe(1)
    vad.update(0.008, at + 1300)
    const raw = vad.recentRawStats()
    expect(raw.p50).toBeGreaterThan(0)
    expect(raw.p90).toBeGreaterThanOrEqual(raw.p50)
    expect(raw.max).toBeGreaterThanOrEqual(raw.p90)
  })

  test('语音与背景噪声无法区分时不提前停，由 MAX_MS 兜底', () => {
    const { vad, at } = makeRunningVad(0.010, 0.050, 2000)
    const noisyTail = runFrames(vad, 0.030, at, 14000)

    expect(noisyTail.result.over).toBe(true)
    expect(noisyTail.result.reason).toBe('超时MAX')
  })
})

describe('energyVad 时间基准与异常输入', () => {
  test('60fps 与 20fps 下，大声后轻声续说都不会被误停', () => {
    for (const step of [16.7, 50]) {
      const vad = createEnergyVad()
      const t = seedNoise(vad, 0.010, 500)
      const speech = runFrames(vad, 0.120, t, 2500, step)
      const soft = runFrames(vad, 0.030, speech.at, 6000, step)
      expect(soft.result.over, `step=${step}`).toBe(false)
    }
  })

  test('不同帧率下轻声停顿的判停时间基本一致', () => {
    const stops = []
    for (const step of [16.7, 50]) {
      const vad = createEnergyVad()
      const t = seedNoise(vad, 0.006, 500)
      const speech = runFrames(vad, 0.016, t, 2500, step)
      const pause = runFrames(vad, 0.008, speech.at, 5000, step)
      expect(pause.result.reason).toBe('静音SILENCE')
      stops.push(pause.at - speech.at)
    }
    expect(Math.abs(stops[0] - stops[1])).toBeLessThan(350)
  })

  test('超过最长录音时间一定停止，即使从未确认开口', () => {
    const vad = createEnergyVad({ maxMs: 5000 })
    const t = seedNoise(vad, 0.010)
    const tail = runFrames(vad, 0.010, t, 7000)
    expect(tail.result.over).toBe(true)
    expect(tail.result.reason).toBe('超时MAX')
  })

  test('非法 RMS 按 0 处理，不产生 NaN 阈值', () => {
    const vad = createEnergyVad()
    const t = seedNoise(vad, 0.010)
    const r = vad.update(Number.NaN, t + STEP)
    expect(Number.isFinite(r.silenceThr)).toBe(true)
    expect(Number.isFinite(r.speakThr)).toBe(true)
    expect(r.energyAvg).toBeGreaterThanOrEqual(0)
  })
})
