import { useCalendarStore } from '@/stores/calendar'
import { parseVoiceText } from '@/api'
import { ElMessage, ElMessageBox } from 'element-plus'

/**
 * 语音结果处理流水线。
 *
 * 入口：handleVoiceText(text)
 *   text 为已经过用户确认（或置信度足够高）的识别文本。
 *
 * 输出：完成事件操作 + 刷新 UI
 *
 * 各意图完整流程：
 *
 *   add:
 *     text → parse → 得到 parsed.add = {date, time, title, description}
 *     → 打开预填表单 → 用户确认 → 创建事件
 *
 *   query:
 *     text → parse → 得到 parsed.query = {start_date, end_date, keyword}
 *     → 跳转日历到该日 → 加载事件列表 → toast 提示
 *
 *   delete:
 *     text → parse → 得到 parsed.delete = {date, keyword}
 *     → 搜索匹配事件 → 用户确认 → 删除
 *
 *   update:
 *     text → parse → 得到 parsed.update = {search_date, keyword,
 *                                          new_date, new_time, new_title}
 *     → 搜索原事件 → 打开编辑表单预填新值 → 用户确认 → 更新
 */
export function useVoicePipeline() {
  const store = useCalendarStore()

  /**
   * 主入口：接收已确认的文本，调后端解析后按意图分发。
   */
  async function handleVoiceText(text) {
    if (!text) return

    // 第一步：调后端 LLM 解析（fallback 由后端内部完成）
    let parsed
    try {
      const res = await parseVoiceText(text)
      parsed = res.data
    } catch {
      // 拦截器已弹错误提示
      return
    }

    // method=llm 是主路径，fallback 是降级路径
    if (parsed.method === 'fallback') {
      ElMessage.info('已使用本地解析，建议核对预填信息')
    }

    // 后端识别到的歧义（如"3号"未指定月份）
    if (parsed.ambiguity) {
      ElMessage.warning(parsed.ambiguity)
    }

    // 第二步：按 intent 分发到对应处理器
    switch (parsed.intent) {
      case 'add':
        return handleAdd(parsed.add)
      case 'query':
        return handleQuery(parsed.query)
      case 'delete':
        return handleDelete(parsed.delete)
      case 'update':
        return handleUpdate(parsed.update)
      default:
        ElMessage.warning('无法识别您的意图，请换种说法')
    }
  }

  // ---- 添加事件 ----
  async function handleAdd(add) {
    if (!add || !add.date) {
      ElMessage.warning('没有识别到具体日期，请说得更清楚')
      return
    }

    store.openVoiceForm({
      title: add.title || '',
      event_date: add.date,
      event_time: add.time || '09:00',
      description: add.description || '',
      category: 'default',
      reminder: true,
    })
  }

  // ---- 查询事件 ----
  async function handleQuery(query) {
    if (!query) {
      ElMessage.warning('查询参数解析失败')
      return
    }

    // Day1 query 字段是 start_date / end_date / keyword
    const targetDate = query.start_date
    if (!targetDate) {
      // 关键词查询（无日期）
      if (query.keyword) {
        try {
          const list = await store.searchEvents(query.keyword)
          if (list.length === 0) {
            ElMessage.info(`没有找到包含「${query.keyword}」的事件`)
          } else {
            ElMessage.success(`找到 ${list.length} 个相关事件`)
            const first = list[0]
            store.selectedDate = first.event_date
            const [y, m] = first.event_date.split('-')
            store.viewYear = parseInt(y)
            store.viewMonth = parseInt(m)
            await store.fetchMonthEvents()
            await store.fetchDayEvents(first.event_date)
          }
        } catch {
          // 拦截器已处理
        }
        return
      }
      ElMessage.warning('没有识别到查询条件')
      return
    }

    // 切换到该日并加载
    await store.fetchDayEvents(targetDate)

    // 日历视图也跳过去
    const [y, m] = targetDate.split('-')
    store.viewYear = parseInt(y)
    store.viewMonth = parseInt(m)
    await store.fetchMonthEvents()

    // 反馈
    const count = store.dayEvents.length
    if (count === 0) {
      ElMessage.info('这天没有事件')
    } else {
      const titles = store.dayEvents
        .map((e) => e.event_time + ' ' + e.title)
        .join('、')
      ElMessage.success(`共 ${count} 个事件：${titles}`)
    }
  }

  // ---- 删除事件 ----
  async function handleDelete(del) {
    if (!del || !del.date) {
      ElMessage.warning('没有识别到日期')
      return
    }

    const keyword = del.keyword || ''
    let candidates = []
    try {
      candidates = await store.searchEvents(keyword, del.date)
    } catch {
      return
    }

    if (candidates.length === 0) {
      ElMessage.warning('没有找到匹配的事件')
      return
    }

    if (candidates.length === 1) {
      // 唯一匹配 → 直接确认
      const event = candidates[0]
      try {
        await ElMessageBox.confirm(
          `要删除「${event.event_time} ${event.title}」吗？`,
          '确认删除',
          {
            confirmButtonText: '删除',
            cancelButtonText: '取消',
            type: 'warning',
          },
        )
        await store.deleteEvent(event.id)
        ElMessage.success('已删除')
      } catch {
        // 用户点了取消
      }
      return
    }

    // 多个匹配 → 列出让用户选
    const listText = candidates
      .map((e, i) => `${i + 1}. ${e.event_time} ${e.title}`)
      .join('\n')

    ElMessage.warning({
      message: `找到多个匹配事件，请手动选择删除：\n${listText}`,
      duration: 5000,
    })
    // 同时跳转到该日期，用户可以在列表中手动删除
    store.selectedDate = del.date
    store.fetchDayEvents(del.date)
  }

  // ---- 修改事件 ----
  async function handleUpdate(upd) {
    if (!upd || !upd.search_date) {
      ElMessage.warning('没有识别到要修改的事件日期')
      return
    }

    let candidates = []
    try {
      candidates = await store.searchEvents(upd.keyword || '', upd.search_date)
    } catch {
      return
    }

    if (candidates.length === 0) {
      ElMessage.warning('没有找到匹配的事件')
      return
    }

    if (candidates.length > 1) {
      const listText = candidates
        .map((e, i) => `${i + 1}. ${e.event_time} ${e.title}`)
        .join('\n')
      ElMessage.warning({
        message: `找到多个匹配事件，请在列表中手动编辑：\n${listText}`,
        duration: 5000,
      })
      store.selectedDate = upd.search_date
      store.fetchDayEvents(upd.search_date)
      return
    }

    // 唯一匹配 → 预填到编辑表单
    const event = candidates[0]
    const newFields = {}
    if (upd.new_date) newFields.event_date = upd.new_date
    if (upd.new_time) newFields.event_time = upd.new_time
    if (upd.new_title) newFields.title = upd.new_title

    if (Object.keys(newFields).length === 0) {
      ElMessage.info('没有识别到要修改的内容，已为您打开编辑窗口')
    }

    // 打开编辑表单（预填新值，原事件 id 保留以便 PUT）
    store.openVoiceUpdateForm(event, newFields)
  }

  return { handleVoiceText }
}
