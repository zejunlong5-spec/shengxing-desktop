// composables/useBackend.js —— 后端探活与可选增强开关（关合并版 + P1 修复）
import { ref } from 'vue'
import { getAllEvents } from '@/api'   // 走 @/api 的 baseURL/拦截器，绕开「相对路径被 SPA 200 骗」

const online = ref(false)   // 全局单例
let probed = false
let probing = null          // 合并并发探活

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
      online.value = Array.isArray(res?.data)
    } catch {
      online.value = false              // 网络错 / 超时 / 5xx → 离线
    } finally {
      probed = true
      probing = null
    }
    return online.value
  })()
  return probing
}

// 浏览器网络状态变化时重探，修复「中途上线但 online 永远 false」
if (typeof window !== 'undefined') {
  window.addEventListener('online', () => { probe() })
  window.addEventListener('offline', () => { online.value = false })
}

export function useBackend() {
  return { online, probe, probed: () => probed }
}
