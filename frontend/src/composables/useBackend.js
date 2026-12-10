// composables/useBackend.js —— 后端探活与可选增强开关（关合并版 + P1 修复）
import { ref } from 'vue'
import { getAllEvents } from '@/api'   // 走 @/api 的 baseURL/拦截器，绕开「相对路径被 SPA 200 骗」

const online = ref(false)   // 全局单例
let probed = false
let probing = null          // 合并并发探活

// 后端可能由 Electron 在后台慢启动（导入重依赖需数秒），窗口不再等待它就绪。
// 探活失败后做有限次自动重试，上线即停；仅在「离线→上线」跳变时通知订阅者，
// 供日历 store 在后端就绪后自动补一次同步。
const RETRY_INTERVAL = 2500
const RETRY_MAX = 30        // 约 75s，覆盖后端冷启动；仍失败则停，避免无限轮询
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
  if (retryTimer || retriesLeft <= 0) return
  retriesLeft -= 1
  retryTimer = setTimeout(async () => {
    retryTimer = null
    const ok = await probe()
    if (!ok && retriesLeft > 0) scheduleRetry()
  }, RETRY_INTERVAL)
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
      probing = null
    }
    if (!online.value) scheduleRetry()
    else {
      retriesLeft = 0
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

// 浏览器网络状态变化时重探，修复「中途上线但 online 永远 false」
if (typeof window !== 'undefined') {
  window.addEventListener('online', () => { probe() })
  window.addEventListener('offline', () => { online.value = false })
}

export function useBackend() {
  return { online, probe, probed: () => probed, onOnline }
}
