// @vitest-environment happy-dom
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  requestTripVoice: vi.fn(),
  openAgenda: vi.fn(),
  setTrainStations: vi.fn(),
  setTrainCities: vi.fn(),
  runTrainQuery: vi.fn(),
  info: vi.fn(),
  warning: vi.fn(),
}))

vi.mock('@/stores/calendar', () => ({
  useCalendarStore: () => ({
    requestTripVoice: mocks.requestTripVoice,
    openAgenda: mocks.openAgenda,
    setTrainStations: mocks.setTrainStations,
    setTrainCities: mocks.setTrainCities,
    runTrainQuery: mocks.runTrainQuery,
  }),
}))

vi.mock('element-plus', () => ({
  ElMessage: { info: mocks.info, warning: mocks.warning },
}))

vi.mock('@/composables/useSpeech', () => ({
  useSpeech: () => ({ speak: vi.fn() }),
}))

import { useVoicePipeline } from './useVoicePipeline'

beforeEach(() => vi.clearAllMocks())

describe('useVoicePipeline 行程入口', () => {
  it('plan_trip 只提交统一解析请求，不绕过面板直接查票', () => {
    const { handleStructuredResult } = useVoicePipeline()
    const params = {
      mode: 'train',
      from_station: '南京站',
      to_station: '武汉东',
      from_code: 'NJH',
      to_code: 'LFN',
      dates: ['2026-12-12'],
    }

    handleStructuredResult({ action: 'plan_trip', params, speech: '正在查询' })

    expect(mocks.requestTripVoice).toHaveBeenCalledWith(params, '正在查询', 'plan_trip')
    expect(mocks.runTrainQuery).not.toHaveBeenCalled()
    expect(mocks.setTrainStations).not.toHaveBeenCalled()
  })

  it('need_trip_info 也走同一回填通道，包括机场模式', () => {
    const { handleStructuredResult } = useVoicePipeline()
    const params = { mode: 'airport', to_station: 'TFU', to_code: 'TFU' }

    handleStructuredResult({ action: 'need_trip_info', params, speech: '请补充出发地' })

    expect(mocks.requestTripVoice).toHaveBeenCalledWith(params, '请补充出发地', 'need_trip_info')
    expect(mocks.warning).not.toHaveBeenCalled()
  })
})
