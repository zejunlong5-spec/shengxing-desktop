// 工作流列表返回形态兼容：后端可能是数组，也可能是 {workflows|items|list|data:[...]}。
// 其它形态一律当空列表，绝不把对象塞给 el-table（曾导致 Ut is not iterable、列表空白）。
export function normalizeWorkflowList(data) {
  if (Array.isArray(data)) return data
  if (data && typeof data === 'object') {
    for (const key of ['workflows', 'items', 'list', 'data']) {
      if (Array.isArray(data[key])) return data[key]
    }
  }
  return []
}
