// composables/useBackend.js —— 后端探活与可选增强开关（关合并版 + P1 修复）
import { ref } from 'vue'
import { getAllEvents } from '@/api'   // 走 @/api 的 baseURL/拦截器，绕开「相对路径被 SPA 200 骗」

const online = ref(false)   // 全局单例
const checked = ref(false)  // 是否已完成至少一次探活（界面横幅据此避免首帧闪烁）
const retrying = ref(false) // 是否还有自动重试在排队
let probed = false
let probing = null          // 合并并发探活

// 后端可能由 Electron 在后台慢启动（导入重依赖需数秒），窗口不再等待它就绪。
// 探活失败后做有限次自动重试，上线即停；仅在「离线→上线」跳变时通知订阅者，
// 供日历 store 在后端就绪后自动补一次同步。
// 退避重试：2.5s → 5s → 10s → 20s → 30s 封顶，不再每 2.5 秒无限打 /api/events。
// 总时长约 3 分钟，覆盖后端冷启动；仍失败则停，等浏览器 online 事件或下次操作再探。
const RETRY_DELAYS = [2500, 5000, 10000, 20000, 30000, 30000, 30000, 30000]
const RETRY_MAX = RETRY_DELAYS.length
const onlineListeners = new Set()
let retryTimer = null
let retriesLeft = RETRY_MAX   // 启动即允许重试（覆盖后端冷启动）

function setOnline(value) {
  const was = online.value
  online.value = value
  if (was && !value) {
    // 运行中掉线（如后端重启）：重新获得一轮重试额度
    retriesLeft = RETRY_MAX
  }
  if (!was && value) {
    for (const cb of onlineListeners) {
      try { cb() } catch { /* 单个订阅者异常不影响 others */ }
    }
  }
}

function scheduleRetry() {
  if (retryTimer || retriesLeft <= 0) { retrying.value = !!retryTimer; return }
  const delay = RETRY_DELAYS[RETRY_MAX - retriesLeft] ?? 30000
  retriesLeft -= 1
  retrying.value = true
  retryTimer = setTimeout(async () => {
    retryTimer = null
    retrying.value = false
    const ok = await probe()
    if (!ok && retriesLeft > 0) scheduleRetry()
  }, delay)
}

function withTimeout(p, ms) {
  return Promise.race([
    p,
    new Promise((_, reject) => setTimeout(() => reject(new Error('probe timeout')), ms)),
  ])
}

async function probe() {
  if (probing) return probing           // 并发调用复用同一次探活
  probing = (async () => {
    try {
      const res = await withTimeout(getAllEvents(), 2500)   // 经 axios 命中真后端，2.5s 超时
      // 真后端返回数组；若打到 SPA/HTML，data 不是数组 → 判离线
      setOnline(Array.isArray(res?.data))
    } catch {
      setOnline(false)                  // 网络错 / 超时 / 5xx → 离线
    } finally {
      probed = true
      checked.value = true
      probing = null
    }
    if (!online.value) scheduleRetry()
    else {
      retriesLeft = 0
      retrying.value = false
      if (retryTimer) { clearTimeout(retryTimer); retryTimer = null }
    }
    return online.value
  })()
  return probing
}

/** 订阅「后端离线→上线」跳变；返回取消订阅函数。 */
function onOnline(cb) {
  onlineListeners.add(cb)
  return () => onlineListeners.delete(cb)
}

// 浏览器网络状态变化时重探，修复「中途上线但 online 永远 false」。
// 注意：后端在 127.0.0.1 本机，断 Wi-Fi 不等于本地服务离线——offline 事件
// 不能直接置 online=false（会误报横幅、误停本地同步），只能触发一次实测探活。
// online 事件则重置重试额度：重试耗尽后网络恢复，也能重新自愈。
if (typeof window !== 'undefined') {
  window.addEventListener('online', () => { retriesLeft = RETRY_MAX; probe() })
  window.addEventListener('offline', () => { probe() })
}

export function useBackend() {
  return { online, checked, retrying, probe, probed: () => probed, onOnline }
}
