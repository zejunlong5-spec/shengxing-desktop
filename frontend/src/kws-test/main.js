import { createKeywordSpotter } from '@sherpaw/kws'
import { getUserMediaWithPreferredMic } from '@/utils/micDevice'

const logEl = document.getElementById('log')
const statusEl = document.getElementById('status')

function log(msg, cls = '') {
  const t = new Date().toLocaleTimeString()
  const div = document.createElement('div')
  if (cls) div.className = cls
  div.textContent = `[${t}] ${msg}`
  logEl.prepend(div)
}

async function main() {
  statusEl.textContent = '加载模型中...'
  log('加载 KWS 模型 (preload pack)...')

  const [dataRes, metaRes] = await Promise.all([
    fetch('/kws-models/preload.data'),
    fetch('/kws-models/preload.js.metadata'),
  ])
  if (!dataRes.ok || !metaRes.ok) throw new Error(`模型下载失败 data=${dataRes.status} meta=${metaRes.status}`)

  const metadata = await metaRes.json()
  log(`metadata files: ${metadata.files.map(f => f.filename).join(', ')}`)

  const spotter = await createKeywordSpotter({
    model: {
      data: await dataRes.arrayBuffer(),
      metadata,
    },
    keywords: [{
      label: '小伴',
      matches: [
        { tokens: ['x', 'iǎo', 'b', 'àn'] },
        { tokens: ['x', 'iǎo', 'b', 'ān'] },
      ],
    }],
  })
  window.__spotter = spotter
  statusEl.textContent = 'KWS 就绪，正在请求麦克风...'
  log('KWS 初始化完成 ✓')

  const stream = await getUserMediaWithPreferredMic({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
  })
  const audioContext = new AudioContext({ sampleRate: 16000 })
  const source = audioContext.createMediaStreamSource(stream)
  const processor = audioContext.createScriptProcessor(4096, 1, 1)

  let hitCount = 0
  let lastHitAt = 0
  let testing = false
  processor.onaudioprocess = async (e) => {
    if (testing) return // 播放测试音频时暂停麦克风喂入，避免并发
    const samples = e.inputBuffer.getChannelData(0)
    try {
      const hits = await spotter.processAudio(samples.slice(), 16000)
      for (const hit of hits) {
        const now = Date.now()
        if (now - lastHitAt < 1500) continue // 1.5s 内去重，避免连报
        lastHitAt = now
        hitCount++
        log(`✅ 命中 #${hitCount}  label=${hit.label}  tokens=[${hit.tokens.join(' ')}]  startTime=${hit.startTime.toFixed(2)}s`, 'hit')
      }
    } catch (err) {
      log('processAudio error: ' + err.message, 'err')
    }
  }
  source.connect(processor)
  processor.connect(audioContext.destination)

  statusEl.textContent = '监听中 —— 请喊「小伴」'
  log('麦克风已开启，持续监听中。请对着麦克风喊「小伴」。')

  // 测试音频回放：不依赖真人麦克风，确定性验证「小伴」命中
  const testBtn = document.getElementById('testBtn')
  if (testBtn) {
    testBtn.addEventListener('click', async () => {
      testing = true
      testBtn.disabled = true
      log('▶ 播放测试音频「小伴」(xiaoban.wav)...')
      try {
        const res = await fetch('/kws-models/xiaoban.wav')
        if (!res.ok) throw new Error('fetch xiaoban.wav failed: ' + res.status)
        const audioBuf = await audioContext.decodeAudioData(await res.arrayBuffer())
        const samples = audioBuf.getChannelData(0)
        log(`  音频 ${samples.length} samples @ ${audioBuf.sampleRate}Hz (${(samples.length / audioBuf.sampleRate).toFixed(2)}s)`)
        const hits = await spotter.processAudio(samples.slice(), audioBuf.sampleRate)
        const tailHits = await spotter.processAudio(new Float32Array(audioBuf.sampleRate), audioBuf.sampleRate) // 1s 静音 flush
        const all = [...hits, ...tailHits]
        if (all.length) {
          for (const h of all) log(`✅ 测试音频命中: label=${h.label} tokens=[${h.tokens.join(' ')}]`, 'hit')
        } else {
          log('❌ 测试音频未命中「小伴」', 'err')
        }
      } catch (e) {
        log('测试出错: ' + (e && e.message ? e.message : e), 'err')
      } finally {
        testing = false
        testBtn.disabled = false
      }
    })
  }
}

main().catch(e => {
  statusEl.textContent = '出错了'
  log('ERROR: ' + (e && e.message ? e.message : e), 'err')
  console.error(e)
})
