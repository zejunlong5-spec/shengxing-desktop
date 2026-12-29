// 后端接口统一返回 {status, message, data} 包装；少数老接口/第三方直接返回数据。
// 组件里如果按裸数据解析，就会出现「列表永远是空的、搜索永远没结果、状态行不显示」
// 这类假死（2026-12-29 记忆面板就踩过这个坑），所以统一走这两个函数。

/** 取包装里的 data；没有包装就原样返回。 */
export function unwrapEnvelope(body) {
  if (body && typeof body === 'object' && body.data != null) return body.data
  return body
}

/** 记忆检索结果的相关度：优先用余弦相似度，退回旧的 score 字段。 */
export function memoryScore(row) {
  if (!row) return null
  if (row.similarity != null) return row.similarity
  if (row.score != null) return row.score
  return null
}

/** 记忆状态里的向量条数：优先本地语义向量表，退回云端表。 */
export function memoryVectorCount(status) {
  if (!status) return 0
  return status.local_vector_count != null ? status.local_vector_count : (status.vector_count || 0)
}

/** 记忆向量来源的中文说法。 */
export function memoryProviderLabel(status) {
  const p = status && status.vec_provider
  if (p === 'local-bge-small-zh') return '本地语义模型'
  if (p === 'cloud-zhipu-embedding-3') return '云端向量'
  return '仅字面匹配'
}
