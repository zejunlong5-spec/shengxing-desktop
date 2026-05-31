import { useCalendarStore } from '@/stores/calendar'
import { ElMessage } from 'element-plus'
import { useSpeech } from '@/composables/useSpeech'

/**
 * 语音结果处理流水线（Day3 统一管道版）。
 *
 * 入口：handleStructuredResult(data)
 *   data 为 POST /api/voice/recognize 返回的完整结构化结果：
 *   { text, confidence, intent, action, params, candidates, speech, ... }
 *
 * 后端已完成：ASR → NLP → 事件模糊匹配。
 * 前端只需按 action 字段展示对应 UI。
 */
export function useVoicePipeline() {
  const store = useCalendarStore()
  const { speak } = useSpeech()

  /**
   * 主入口：接收统一格式的结构化结果，按 action 分发。
   */
  function handleStructuredResult(data) {
    if (!data) return

    const { action, params, candidates, speech } = data

    switch (action) {
      // ── 添加：打开预填创建表单 ────────────────────────
      case 'prefill_create':
        handlePrefillCreate(params, speech)
        break

      // ── 查询：跳转日历 + 展示事件 ──────────────────────
      case 'show_date':
        handleShowDate(params, speech)
        break

      // ── 单条删除确认：打开编辑弹窗（含删除按钮）───────
      case 'confirm_delete':
        handleConfirmDelete(params, candidates, speech)
        break

      // ── 多条删除消歧：toast 列表 + 跳转日期 ──────────
      case 'disambiguate_delete':
        handleDisambiguateDelete(params, candidates, speech)
        break

      // ── 批量删除确认：逐个弹窗 ──────────────────────────
      case 'batch_confirm_delete':
        handleBatchConfirmDelete(candidates, speech)
        break

      // ── 单条修改确认：打开编辑弹窗预填新值 ────────────
      case 'confirm_update':
        handleConfirmUpdate(params, candidates, speech)
        break

      // ── 多条修改消歧：toast 列表 + 跳转日期 ──────────
      case 'disambiguate_update':
        handleDisambiguateUpdate(params, candidates, speech)
        break

      // ── 批量修改确认：逐个弹窗 ──────────────────────────
      case 'batch_confirm_update':
        handleBatchConfirmUpdate(candidates, speech)
        break

      // ── 行程安排：自动打开行程面板 + 预填起止站 + 自动查车次 ──
      case 'plan_trip':
        handlePlanTrip(params, speech)
        break

      // ── 缺行程信息：打开面板让用户手动补全 ──────────────
      case 'need_trip_info':
        handleNeedTripInfo(params, speech)
        break

      // ── 缺时间 / 未找到 ───────────────────────────────
      case 'need_time':
        ElMessage.warning(speech || '请说明具体日期')
        break

      case 'not_found':
        ElMessage.warning(speech || '没有找到匹配的事件')
        break

      default:
        ElMessage.warning('无法识别您的意图，请换种说法')
    }
  }

  // ── prefill_create：打开预填创建表单 ──────────────────
  function handlePrefillCreate(params, speech) {
    if (!params || !params.date) {
      ElMessage.warning('没有识别到具体日期，请说得更清楚')
      return
    }
    store.openVoiceForm({
      title: params.title || '',
      event_date: params.date,
      event_time: params.time || '09:00',
      description: params.description || '',
      category: 'default',
      reminder: true,
    })
    if (speech) ElMessage.info(speech)
  }

  // ── show_date：跳转日历 + 加载事件 ────────────────────
  async function handleShowDate(params, speech) {
    const targetDate = params?.start_date
    if (!targetDate) {
      if (params?.keyword) {
        store.enterSearchMode(params.keyword)
        if (speech) ElMessage.info(speech)
        return
      }
      ElMessage.warning('没有识别到查询日期')
      return
    }

    const [y, m] = targetDate.split('-')
    store.viewYear = parseInt(y)
    store.viewMonth = parseInt(m)
    store.selectedDate = targetDate
    await store.fetchMonthEvents()
    await store.fetchDayEvents(targetDate)

    if (speech) ElMessage.info(speech)

    // [Day3] 浏览器播报反馈，期间切到 speaking 态
    store.setVoiceState('speaking')
    speak(speech || `已跳转到${targetDate}`)
    setTimeout(() => store.setVoiceState('idle'), 300)
  }

  // ── confirm_delete：打开编辑弹窗（含删除按钮）────────
  function handleConfirmDelete(params, candidates, speech) {
    const event = (candidates && candidates[0]) || null
    if (!event) {
      ElMessage.warning('没有找到匹配的事件')
      return
    }
    store.selectedDate = event.event_date || params?.date
    store.openEditForm(event)
    ElMessage.info(speech || '请确认事件信息后点击「删除」按钮')
  }

  // ── disambiguate_delete：多条候选 ──────────────────────
  function handleDisambiguateDelete(params, candidates, speech) {
    if (!candidates || candidates.length === 0) {
      ElMessage.warning('没有找到匹配的事件')
      return
    }

    const listText = candidates
      .map((e, i) => `${i + 1}. ${e.event_time || ''} ${e.title}`)
      .join('\n')

    ElMessage.warning({
      message: speech + '\n' + listText,
      duration: 6000,
    })

    // 跳转到该日期，用户点击事件 → 编辑弹窗 → 删除
    const date = params?.date
    if (date) {
      store.selectedDate = date
      store.fetchDayEvents(date)
      const [y, m] = date.split('-')
      store.viewYear = parseInt(y)
      store.viewMonth = parseInt(m)
      store.fetchMonthEvents()
    }
  }

  // ── confirm_update：打开编辑弹窗预填新值 ──────────────
  function handleConfirmUpdate(params, candidates, speech) {
    const event = (candidates && candidates[0]) || null
    if (!event) {
      ElMessage.warning('没有找到匹配的事件')
      return
    }

    const newFields = {}
    if (params?.new_date) newFields.event_date = params.new_date
    if (params?.new_time) newFields.event_time = params.new_time
    if (params?.new_title) newFields.title = params.new_title

    store.selectedDate = event.event_date
    store.openVoiceUpdateForm(event, newFields)
    ElMessage.info(speech || '请确认修改内容后保存')
  }

  // ── batch_confirm_delete：逐个弹窗确认删除 ──────────
  function handleBatchConfirmDelete(candidates, speech) {
    if (!candidates || candidates.length === 0) {
      ElMessage.warning('没有找到匹配的事件')
      return
    }
    store.startBatchConfirm(candidates, 'delete')
    if (speech) ElMessage.info(speech)
  }

  // ── batch_confirm_update：逐个弹窗确认修改 ────────────
  function handleBatchConfirmUpdate(candidates, speech) {
    if (!candidates || candidates.length === 0) {
      ElMessage.warning('没有找到匹配的事件')
      return
    }
    store.startBatchConfirm(candidates, 'update')
    if (speech) ElMessage.info(speech)
  }

  // ── disambiguate_update：多条候选 ──────────────────────
  function handleDisambiguateUpdate(params, candidates, speech) {
    if (!candidates || candidates.length === 0) {
      ElMessage.warning('没有找到匹配的事件')
      return
    }

    const listText = candidates
      .map((e, i) => {
        const time = e.event_time || ''
        const title = e.title || ''
        const nd = e.new_date ? ` → ${e.new_date}` : ''
        const nt = e.new_time ? ` ${e.new_time}` : ''
        return `${i + 1}. ${time} ${title}${nd}${nt}`
      })
      .join('\n')

    ElMessage.warning({
      message: speech + '\n' + listText,
      duration: 6000,
    })

    const date = params?.search_date || params?.date
    if (date) {
      store.selectedDate = date
      store.fetchDayEvents(date)
      const [y, m] = date.split('-')
      store.viewYear = parseInt(y)
      store.viewMonth = parseInt(m)
      store.fetchMonthEvents()
    }
  }

  // ── plan_trip：预填车次查询参数 + 打开行程面板 + 自动查车次 ──
  async function handlePlanTrip(params, speech) {
    if (!params) return

    // 预填起止站和城市
    if (params.from_station || params.to_station) {
      store.setTrainStations(
        params.from_station || '',
        params.to_station || ''
      )
    }
    if (params.from_city || params.to_city) {
      store.setTrainCities(
        params.from_city || '',
        params.to_city || ''
      )
    }

    // 打开行程安排面板
    store.openAgenda()

    // 多天日期范围：优先取 dates 数组，其次取单日 date
    const dList = (params.dates && params.dates.length) ? params.dates : (params.date ? [params.date] : [])

    // 有完整参数（起止站+日期）→ 自动触发车次查询
    if (params.from_station && params.to_station && dList.length) {
      // 延迟一点等面板打开
      setTimeout(async () => {
        try {
          await store.runTrainQuery({
            from_station: params.from_station,
            to_station: params.to_station,
            start_date: dList[0],
            end_date: dList[dList.length - 1],
          })
        } catch {
          // 查询失败不阻塞，用户可手动查
        }
      }, 500)
    }

    if (speech) ElMessage.info(speech)
  }

  // ── need_trip_info：部分参数预填 + 打开面板让用户补全 ──
  function handleNeedTripInfo(params, speech) {
    if (params) {
      // 有多少填多少
      if (params.from_station || params.to_station) {
        store.setTrainStations(
          params.from_station || '',
          params.to_station || ''
        )
      }
      if (params.from_city || params.to_city) {
        store.setTrainCities(
          params.from_city || '',
          params.to_city || ''
        )
      }
    }

    // 打开行程面板让用户手动补全
    store.openAgenda()

    ElMessage.warning(speech || '请补充出发地、目的地和日期信息')
  }

  return { handleStructuredResult }
}
