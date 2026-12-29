import { describe, it, expect } from 'vitest'
import {
  CAPTION_SR,
  floatTo16k,
  buildCaptionWavBlob,
  rms16,
  createCaptionEngine,
  cleanCaptionText,
} from './captionEngine.js'

const flush = () => new Promise((r) => setTimeout(r, 0))

function tone(ms, amp = 0.3) {
  const n = Math.round(CAPTION_SR * ms / 1000)
  const out = new Int16Array(n)
  for (let i = 0; i < n; i++) {
    out[i] = Math.round(Math.sin(2 * Math.PI * 220 * i / CAPTION_SR) * 32767 * amp)
  }
  return out
}
function silence(ms) { return new Int16Array(Math.round(CAPTION_SR * ms / 1000)) }
function pushChunks(engine, samples, chunkMs = 80) {
  const step = Math.round(CAPTION_SR * chunkMs / 1000)
  for (let i = 0; i < samples.length; i += step) engine.push(samples.slice(i, i + step))
}

describe('captionEngine 音频工具', () => {
  it('floatTo16k 把 48k 采样降为 16k 并限幅到 int16', () => {
    const f = new Float32Array(4800)
    for (let i = 0; i < f.length; i++) f[i] = Math.sin(2 * Math.PI * 300 * i / 48000) * 2
    const pcm = floatTo16k(f, 48000)
    expect(pcm).toBeInstanceOf(Int16Array)
    expect(pcm.length).toBe(1600)
    for (const v of pcm) { expect(v).toBeGreaterThanOrEqual(-32768); expect(v).toBeLessThanOrEqual(32767) }
    expect(rms16(pcm)).toBeGreaterThan(5000)
  })

  it('16k 输入原样拷贝并生成标准 WAV 头', async () => {
    const src = new Int16Array([100, -100, 32767, -32768])
    const same = floatTo16k(Float32Array.from([0.5, -0.5]), 16000)
    expect(Array.from(same)).toEqual([16384, -16384])
    const blob = buildCaptionWavBlob(src)
    expect(blob.type).toBe('audio/wav')
    expect(blob.size).toBe(44 + src.length * 2)
    const buf = await blob.arrayBuffer()
    const dv = new DataView(buf)
    const head = String.fromCharCode(...new Uint8Array(buf, 0, 4))
    expect(head).toBe('RIFF')
    expect(String.fromCharCode(...new Uint8Array(buf, 8, 4))).toBe('WAVE')
    expect(dv.getUint32(24, true)).toBe(16000)
    expect(dv.getUint16(34, true)).toBe(16)
    expect(dv.getUint32(40, true)).toBe(src.length * 2)
  })
})

describe('createCaptionEngine 实时字幕分段', () => {
  it('说话时出临时字幕，停顿后提交整句并清空临时字幕', async () => {
    const pending = []
    const lines = []
    const partialCalls = []
    const asrCalls = []
    const engine = createCaptionEngine({
      postAsr: async (samples) => { asrCalls.push(samples.length); return '明天下午三点提醒我开会' },
      postPartial: async (samples) => { partialCalls.push(samples.length); return '明天下午三点' },
      onPending: (t) => pending.push(t),
      onLine: (t) => lines.push(t),
    })
    engine.start()
    pushChunks(engine, tone(1100))
    await flush()
    expect(partialCalls.length).toBeGreaterThanOrEqual(1)
    expect(pending).toContain('明天下午三点')
    expect(asrCalls.length).toBe(0)
    pushChunks(engine, silence(1500))
    await flush()
    expect(asrCalls.length).toBe(1)
    expect(asrCalls[0]).toBeGreaterThan(CAPTION_SR * 1.0)
    expect(lines).toEqual(['明天下午三点提醒我开会'])
    expect(pending[pending.length - 1]).toBe('')
    await engine.stop()
  })

  it('持续低噪不触发说话和识别', async () => {
    let asr = 0
    let partial = 0
    const engine = createCaptionEngine({
      postAsr: async () => { asr++; return 'x' },
      postPartial: async () => { partial++; return 'x' },
    })
    engine.start()
    const noise = new Int16Array(CAPTION_SR * 2)
    for (let i = 0; i < noise.length; i++) noise[i] = (i % 2 ? 1 : -1) * 60
    pushChunks(engine, noise)
    await flush()
    expect(asr).toBe(0)
    expect(partial).toBe(0)
    await engine.stop()
  })

  it('过短的碰响（<450ms）不提交识别', async () => {
    let asr = 0
    const engine = createCaptionEngine({ postAsr: async () => { asr++; return 'x' } })
    engine.start()
    pushChunks(engine, tone(240))
    pushChunks(engine, silence(1600))
    await flush()
    expect(asr).toBe(0)
    await engine.stop()
  })

  it('stop 会冲刷正在说的最后一句；连续两句按顺序回调', async () => {
    const lines = []
    const engine = createCaptionEngine({
      postAsr: async (samples) => {
        if (samples.length > 0 && lines.length === 0 && !engine.getState().speaking) {
          await new Promise((r) => setTimeout(r, 25))
          return '第一句'
        }
        return '第二句'
      },
      onLine: (t) => lines.push(t),
    })
    engine.start()
    pushChunks(engine, tone(700))
    pushChunks(engine, silence(1500))
    pushChunks(engine, tone(700))
    await engine.stop()
    expect(lines).toEqual(['第一句', '第二句'])
    expect(engine.isActive()).toBe(false)
  })

  it('极长连续说话到 12 秒自动切句', async () => {
    let asr = 0
    const engine = createCaptionEngine({ postAsr: async () => { asr++; return '长句' } })
    engine.start()
    for (let i = 0; i < 16; i++) pushChunks(engine, tone(1000))
    await flush()
    expect(asr).toBeGreaterThanOrEqual(1)
    await engine.stop()
  })

  it('过滤纯标点与纯音乐常见的重复语气词', () => {
    expect(cleanCaptionText('。')).toBe('')
    expect(cleanCaptionText('...！？')).toBe('')
    expect(cleanCaptionText('嗯嗯嗯嗯嗯嗯嗯嗯')).toBe('')
    expect(cleanCaptionText('啦啦啦啦啦啦')).toBe('')
    expect(cleanCaptionText('TheThe.')).toBe('')
    expect(cleanCaptionText('好。')).toBe('好。')
    expect(cleanCaptionText('明天下午三点开会。')).toBe('明天下午三点开会。')
    expect(cleanCaptionText('嗯')).toBe('嗯')
  })

  it('噪声/纯音乐识别成纯标点时不输出最终字幕', async () => {
    const lines = []
    let pending = []
    const engine = createCaptionEngine({
      postAsr: async () => '。',
      postPartial: async () => '嗯嗯嗯嗯嗯嗯',
      onLine: (t) => lines.push(t),
      onPending: (t) => pending.push(t),
    })
    engine.start()
    pushChunks(engine, tone(1000))
    await flush()
    pushChunks(engine, silence(1200))
    await flush()
    expect(lines).toEqual([])
    expect(pending).not.toContain('嗯嗯嗯嗯嗯嗯')
    await engine.stop()
  })

  it('临时字幕只用当前句，提交后迟到的旧 partial 不会再显示', async () => {
    let resolvePartial
    let partialCount = 0
    const pending = []
    const engine = createCaptionEngine({
      postAsr: async () => '第二句',
      postPartial: async () => {
        partialCount += 1
        if (partialCount === 1) return new Promise((r) => { resolvePartial = r })
        return '新句子'
      },
      onPending: (t) => pending.push(t),
      onLine: () => {},
    })
    engine.start()
    pushChunks(engine, tone(800))
    await flush()
    expect(typeof resolvePartial).toBe('function')
    pushChunks(engine, silence(1200))
    await flush()
    resolvePartial('旧歌词')
    await flush()
    expect(pending[pending.length - 1]).toBe('')
    expect(pending).not.toContain('旧歌词')
    await engine.stop()
  })

  it('onLevel 会随着声音输入升高，停止后归零', async () => {
    const levels = []
    const engine = createCaptionEngine({
      postAsr: async () => '测试',
      onLevel: (v) => levels.push(v),
    })
    engine.start()
    pushChunks(engine, tone(400, 0.5))
    const peak = Math.max(...levels)
    expect(peak).toBeGreaterThan(0.05)
    await engine.stop()
    expect(levels[levels.length - 1]).toBe(0)
  })
})