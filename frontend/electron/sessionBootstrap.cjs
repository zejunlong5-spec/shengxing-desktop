'use strict'

function parseBackendResponse(statusCode, body) {
  if (statusCode < 200 || statusCode >= 300) {
    throw new Error(`backend HTTP ${statusCode}`)
  }
  let payload
  try {
    payload = JSON.parse(body)
  } catch {
    throw new Error('backend returned invalid JSON')
  }
  if (!payload || payload.status !== 'success') {
    throw new Error('backend response status is not success')
  }
  return payload
}

/**
 * 会话列表只有至少一次成功返回数组时，才能据此判定“全新空库”并创建会话。
 * 503、网络错误、无效响应都必须保持 listConfirmed=false，防止存储故障时
 * 把“读不到”误当成“没有会话”而反复创建。
 */
function observeSessionList(state, payload) {
  if (!state || !payload || payload.status !== 'success' || !Array.isArray(payload.data)) {
    return false
  }
  state.listConfirmed = true
  state.sessions = payload.data
  return true
}

function canCreateFirstSession(state, activeSessionId) {
  return !!state && state.listConfirmed && !activeSessionId
    && Array.isArray(state.sessions) && state.sessions.length === 0
}

module.exports = { parseBackendResponse, observeSessionList, canCreateFirstSession }
