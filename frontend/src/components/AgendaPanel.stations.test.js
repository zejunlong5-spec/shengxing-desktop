// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, enableAutoUnmount } from '@vue/test-utils'
import { nextTick, reactive } from 'vue'

const mocks = vi.hoisted(() => ({
  resolveStation: vi.fn(),
  listStations: vi.fn(),
  recognizeTripVoice: vi.fn(),
  runTrainQuery: vi.fn(),
  searchFlights: vi.fn(),
  fetchTrainCities: vi.fn(),
  fetchStationsForCity: vi.fn(),
  fetchAirportCountries: vi.fn(),
  fetchAirportCities: vi.fn(),
  fetchAirportsForCity: vi.fn(),
  setTrainStations: vi.fn(),
  setTrainCities: vi.fn(),
  setAirportFromCity: vi.fn(),
  clearTripVoiceRequest: vi.fn(),
  warning: vi.fn(),
  success: vi.fn(),
  error: vi.fn(),
  info: vi.fn(),
  openAirlineBooking: vi.fn(),
  openCtripWindow: vi.fn(),
  writeClipboard: vi.fn(),
  windowOpen: vi.fn(),
}))

const state = reactive({
  agendaVisible: true,
  trainCountries: [],
  trainCitiesByCountry: {},
  trainQueryResults: null,
  trainQueryLoading: false,
  flightLoading: false,
  flightQueried: false,
  flightResults: [],
  flightError: '',
  flightWarning: '',
  flightDate: '',
  flightStatus: null,
  flightStatusLoading: false,
  flightStatusQueried: false,
  airportCountries: [],
  airportCitiesByCountry: {},
  agendaReport: null,
  briefingLoading: false,
  weatherDays: [],
  tripVoiceRequest: null,
  runAgenda: vi.fn(),
  fetchTrainCountries: vi.fn(),
  fetchTrainCities: mocks.fetchTrainCities,
  fetchStationsForCity: mocks.fetchStationsForCity,
  fetchAirportCountries: mocks.fetchAirportCountries,
  fetchAirportCities: mocks.fetchAirportCities,
  fetchAirportsForCity: mocks.fetchAirportsForCity,
  runTrainQuery: mocks.runTrainQuery,
  searchFlights: mocks.searchFlights,
  setTrainStations: mocks.setTrainStations,
  setTrainCities: mocks.setTrainCities,
  setAirportFromCity: mocks.setAirportFromCity,
  homeCity: '',
  trainFromCity: '',
  airportFromCity: '',
  clearTripVoiceRequest: mocks.clearTripVoiceRequest,
  closeAgenda: vi.fn(),
})

vi.mock('@/stores/calendar', () => ({
  useCalendarStore: () => state,
}))

vi.mock('@/api', () => ({
  resolveStation: mocks.resolveStation,
  listStations: mocks.listStations,
  recognizeTripVoice: mocks.recognizeTripVoice,
}))

vi.mock('@/composables/useSpeech', () => ({
  useSpeech: () => ({ speak: vi.fn() }),
}))

vi.mock('element-plus', () => ({
  ElMessage: {
    warning: mocks.warning,
    success: mocks.success,
    error: mocks.error,
    info: mocks.info,
  },
}))

import AgendaPanel from './AgendaPanel.vue'

enableAutoUnmount(afterEach)

function station(city, name, code, country = '中国') {
  return { city, station_name: name, station_code: code, country }
}

function envelope(result) {
  return { status: 'success', message: 'success', data: result }
}

function resolved(selected, status = 'station') {
  return envelope({ status, selected, candidates: [selected] })
}

async function mountPanel() {
  const wrapper = mount(AgendaPanel, {
    global: {
      stubs: {
        LetterSelect: true,
        'el-drawer': {
          template: '<div><slot name="header" /><slot /></div>',
        },
        'el-button': {
          props: {
            type: { type: String, default: '' },
            plain: { type: Boolean, default: false },
          },
          template: '<button :data-type="type" :data-plain="String(plain)"><slot /></button>',
        },
        'el-date-picker': true,
        'el-input': true,
        'el-select': true,
        'el-option': true,
        'el-radio-group': true,
        'el-radio-button': true,
        'el-alert': true,
        'el-empty': true,
        'el-tag': true,
      },
      directives: { loading: () => {} },
    },
  })
  await nextTick()
  return wrapper
}

beforeEach(() => {
  vi.clearAllMocks()
  state.agendaReport = null
  localStorage.removeItem('shengxing.cancelledTripKeys.v1')
  localStorage.removeItem('shengxing.manualTripPlans.v1.trains')
  localStorage.removeItem('shengxing.manualTripPlans.v1.flights')
  vi.stubGlobal('open', mocks.windowOpen)
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText: mocks.writeClipboard },
  })
  window.electron = {
    openAirlineBooking: mocks.openAirlineBooking,
    openCtripWindow: mocks.openCtripWindow,
  }
  mocks.openAirlineBooking.mockResolvedValue({ ok: true })
  mocks.writeClipboard.mockResolvedValue(undefined)
  mocks.clearTripVoiceRequest.mockImplementation((requestId) => {
    if (state.tripVoiceRequest?.requestId === requestId) state.tripVoiceRequest = null
  })
  state.trainFromCity = ''
  state.trainToCity = ''
  state.trainFromStation = ''
  state.trainToStation = ''
  state.trainQueryResults = null
  state.flightQueried = false
  state.flightLoading = false
  state.flightError = ''
  state.flightWarning = ''
  state.flightResults = []
  mocks.fetchTrainCities.mockResolvedValue([])
  mocks.fetchAirportCountries.mockResolvedValue([])
  mocks.fetchAirportCities.mockResolvedValue([])
  mocks.fetchStationsForCity.mockImplementation(async (city) => {
    if (city === '南京') return [station('南京', '南京', 'NJH')]
    if (city === '武汉') return [station('武汉', '武汉', 'WHN'), station('武汉', '武汉东', 'LFN')]
    if (city === '苏州') return [station('苏州', '苏州', 'SZH')]
    return []
  })
  mocks.fetchAirportsForCity.mockImplementation(async (city) => {
    if (city === '武汉') return [station('武汉', '武汉天河国际机场', 'WUH')]
    if (city === '成都') {
      return [
        station('成都', '成都双流国际机场', 'CTU'),
        station('成都', '成都天府国际机场', 'TFU'),
      ]
    }
    return []
  })
  mocks.listStations.mockResolvedValue(envelope([
    station('武汉', '武汉天河国际机场', 'WUH'),
    station('上海', '上海虹桥国际机场', 'SHA'),
  ]))
})

describe('AgendaPanel 订票计划取消', () => {
  function trainTrip({ date = '2026-12-14', trainNo = 'V105', to = 'GZG' } = {}) {
    return {
      destination: '赣州',
      outbound: {
        from_station: '贵阳', from_code: 'VAP', to_station: '赣州', to_code: to,
        suggest_depart_date: date,
        trains: [{ train_no: trainNo, depart: '23:31', arrive: '20:41' }],
      },
    }
  }

  it('日期切换产生新报告后不会让已取消的车次复活，重新挂载仍保持取消', async () => {
    state.agendaReport = { booking_plan: { trips: [trainTrip()] } }
    const wrapper = await mountPanel()
    expect(wrapper.vm.trips).toHaveLength(1)

    wrapper.vm.cancelTrip(wrapper.vm.trips[0])
    await nextTick()
    expect(wrapper.vm.trips).toHaveLength(0)
    expect(JSON.parse(localStorage.getItem('shengxing.cancelledTripKeys.v1'))).toHaveLength(1)

    state.agendaReport = {
      booking_plan: { trips: [trainTrip({ date: '2026-12-15' }), trainTrip({ date: '2026-12-16' })] },
    }
    await nextTick()
    // 同一车次的新日期是新的出行计划，不应被 14 号的取消误伤。
    expect(wrapper.vm.trips).toHaveLength(2)

    state.agendaReport = { booking_plan: { trips: [trainTrip()] } }
    await nextTick()
    expect(wrapper.vm.trips).toHaveLength(0)

    wrapper.unmount()
    const reopened = await mountPanel()
    expect(reopened.vm.trips).toHaveLength(0)
  })

  it('重新加入同一车次会恢复显示并移除持久取消标记', async () => {
    state.agendaReport = { booking_plan: { trips: [trainTrip()] } }
    const wrapper = await mountPanel()
    wrapper.vm.cancelTrip(wrapper.vm.trips[0])
    expect(wrapper.vm.trips).toHaveLength(0)

    wrapper.vm.addToPlan(
      { date: '2026-12-14' },
      { train_no: 'V105', from_station: '贵阳', to_station: '赣州', depart_time: '23:31' },
    )
    await nextTick()

    expect(wrapper.vm.trips.some(t => t.source === 'manual')).toBe(true)
    expect(JSON.parse(localStorage.getItem('shengxing.cancelledTripKeys.v1') || '[]')).toEqual([])
  })

  it('手动加入的计划和取消状态在重新挂载后保持一致', async () => {
    const wrapper = await mountPanel()
    wrapper.vm.addToPlan(
      { date: '2026-12-14' },
      { train_no: 'D37', from_station: '贵阳', to_station: '香港', depart_time: '20:35' },
    )
    expect(wrapper.vm.trips).toHaveLength(1)
    wrapper.vm.cancelTrip(wrapper.vm.trips[0])
    expect(wrapper.vm.trips).toHaveLength(0)
    wrapper.unmount()

    const reopened = await mountPanel()
    expect(reopened.vm.manualTrips).toHaveLength(1)
    expect(reopened.vm.trips).toHaveLength(0)
  })
})

describe('AgendaPanel 火车语音统一解析', () => {
  it('优先使用后端代码，按响应信封回填标准站名并查询', async () => {
    mocks.resolveStation.mockImplementation(async (query, type) => {
      expect(type).toBe('train')
      if (query === 'NJH') return resolved(station('南京', '南京', 'NJH'))
      if (query === 'LFN') return resolved(station('武汉', '武汉东', 'LFN'))
      throw new Error(`unexpected query ${query}`)
    })
    const wrapper = await mountPanel()

    await wrapper.vm.handleTripVoiceResult({
      action: 'plan_trip',
      from_station: '南京站',
      to_station: '武汉东',
      from_code: 'NJH',
      to_code: 'LFN',
      date: '2026-12-12',
      dates: ['2026-12-12'],
      speech: '查询车次',
    }, 7)

    expect(mocks.resolveStation).toHaveBeenCalledWith('NJH', 'train', { country: '中国' })
    expect(mocks.resolveStation).toHaveBeenCalledWith('LFN', 'train', { country: '中国' })
    expect(wrapper.vm.fromCity).toBe('南京')
    expect(wrapper.vm.toCity).toBe('武汉')
    expect(wrapper.vm.fromStation).toBe('南京')
    expect(wrapper.vm.toStation).toBe('武汉东')
    expect(wrapper.vm.fromStationCode).toBe('NJH')
    expect(wrapper.vm.toStationCode).toBe('LFN')
    expect(mocks.runTrainQuery).toHaveBeenCalledWith({
      from_station: 'NJH',
      to_station: 'LFN',
      start_date: '2026-12-12',
      end_date: '2026-12-12',
    })
    expect(mocks.clearTripVoiceRequest).toHaveBeenCalledWith(7)
  })

  it('歧义时提示候选且不以空代码查票', async () => {
    const candidates = [
      station('武汉', '武汉', 'WHN'),
      station('武汉', '武汉东', 'LFN'),
    ]
    mocks.resolveStation.mockResolvedValue(envelope({
      status: 'ambiguous', selected: null, candidates,
    }))
    const wrapper = await mountPanel()

    await wrapper.vm.handleTripVoiceResult({
      action: 'plan_trip',
      from_station: '武汉',
      to_station: '成都',
      date: '2026-12-12',
    }, 8)

    expect(mocks.warning).toHaveBeenCalledWith(expect.stringContaining('有多个车站'))
    expect(mocks.runTrainQuery).not.toHaveBeenCalled()
    expect(mocks.clearTripVoiceRequest).toHaveBeenCalledWith(8)
  })

  it('监听 store 全局请求，保留 action 并自动查票', async () => {
    mocks.resolveStation.mockImplementation(async (query) => {
      if (query === 'NJH') return resolved(station('南京', '南京', 'NJH'))
      if (query === 'LFN') return resolved(station('武汉', '武汉东', 'LFN'))
      throw new Error(`unexpected ${query}`)
    })
    const wrapper = await mountPanel()

    state.tripVoiceRequest = {
      requestId: 9,
      action: 'plan_trip',
      speech: '正在查询',
      params: {
        from_code: 'NJH', to_code: 'LFN', date: '2026-12-12', dates: ['2026-12-12'],
      },
    }

    await vi.waitFor(() => expect(mocks.runTrainQuery).toHaveBeenCalledWith({
      from_station: 'NJH', to_station: 'LFN',
      start_date: '2026-12-12', end_date: '2026-12-12',
    }))
    expect(wrapper.vm.toStation).toBe('武汉东')
    expect(mocks.clearTripVoiceRequest).toHaveBeenCalledWith(9)
  })

  it('连续语音时旧的慢响应不能覆盖新目的地', async () => {
    let resolveOldFrom
    const oldFrom = new Promise((resolve) => { resolveOldFrom = resolve })
    mocks.resolveStation.mockImplementation(async (query) => {
      if (query === 'NJH') return oldFrom
      if (query === 'SZH') return resolved(station('苏州', '苏州', 'SZH'))
      if (query === 'LFN') return resolved(station('武汉', '武汉东', 'LFN'))
      throw new Error(`unexpected ${query}`)
    })
    const wrapper = await mountPanel()
    const oldRequest = wrapper.vm.handleTripVoiceResult({
      action: 'plan_trip', from_code: 'NJH', to_code: 'LFN', date: '2026-12-12',
    }, 1)

    await wrapper.vm.handleTripVoiceResult({
      action: 'plan_trip', from_code: 'SZH', to_code: 'LFN', date: '2026-12-13',
    }, 2)
    resolveOldFrom(resolved(station('南京', '南京', 'NJH')))
    await oldRequest
    await nextTick()

    expect(wrapper.vm.fromStation).toBe('苏州')
    expect(wrapper.vm.fromStationCode).toBe('SZH')
    expect(mocks.runTrainQuery).toHaveBeenCalledTimes(1)
    expect(mocks.runTrainQuery).toHaveBeenCalledWith(expect.objectContaining({
      from_station: 'SZH', start_date: '2026-12-13',
    }))
  })
})

describe('AgendaPanel 机场名称/代码录入', () => {
  it('进入机场页时默认加载出发和到达的首个城市及机场', async () => {
    state.airportCitiesByCountry = { 中国: [{ name: '武汉' }, { name: '成都' }] }
    const wrapper = await mountPanel()

    await wrapper.vm.onTransitModeChange('airport')

    expect(wrapper.vm.fromAirportCity).toBe('武汉')
    expect(wrapper.vm.toAirportCity).toBe('武汉')
    expect(wrapper.vm.fromAirports).toHaveLength(1)
    expect(wrapper.vm.fromAirport).toBe('武汉天河国际机场')
    expect(wrapper.vm.toAirport).toBe('武汉天河国际机场')
    expect(mocks.fetchAirportsForCity).toHaveBeenCalledWith('武汉', '中国')
    state.airportCitiesByCountry = {}
  })

  it('未选城市也能展开机场列表，并按关键词全球搜索', async () => {
    const wrapper = await mountPanel()

    await wrapper.vm.onAirportDropdownVisible(true, true)
    expect(mocks.listStations).toHaveBeenCalledWith({ type: 'airport', country: '中国' })
    expect(wrapper.vm.fromAirportOptions).toHaveLength(2)
    expect(wrapper.vm.fromAirportOptions[0].label).toContain('WUH')

    await wrapper.vm.searchAirports(true, 'WUH')
    expect(mocks.listStations).toHaveBeenLastCalledWith({ type: 'airport', keyword: 'WUH' })
    expect(wrapper.vm.airportSearching.from).toBe(false)
  })

  it('直接输入武汉天河和成都天府时先解析，再以 IATA 查询', async () => {
    mocks.resolveStation.mockImplementation(async (query, type) => {
      expect(type).toBe('airport')
      if (query === '武汉天河机场') return resolved(station('武汉', '武汉天河国际机场', 'WUH'))
      if (query === '成都天府机场') return resolved(station('成都', '成都天府国际机场', 'TFU'))
      throw new Error(`unexpected ${query}`)
    })
    const wrapper = await mountPanel()
    wrapper.vm.transitMode = 'airport'
    wrapper.vm.fromAirport = '武汉天河机场'
    wrapper.vm.toAirport = '成都天府机场'
    wrapper.vm.flightDate = '2026-12-12'

    await wrapper.vm.doFlightQuery()

    expect(mocks.searchFlights).toHaveBeenCalledWith('WUH', 'TFU', '2026-12-12')
    expect(wrapper.vm.fromAirport).toBe('武汉天河国际机场')
    expect(wrapper.vm.toAirport).toBe('成都天府国际机场')
    expect(wrapper.vm.fromAirportCode).toBe('WUH')
    expect(wrapper.vm.toAirportCode).toBe('TFU')
  })

  it('选择出发城市后默认查询全市各站，而不是静默使用第一个站', async () => {
    mocks.fetchStationsForCity.mockImplementation(async (city) => {
      if (city === '北京') {
        return [
          station('北京', '北京北', 'VAP'),
          station('北京', '北京西', 'BXP'),
          station('北京', '北京丰台', 'FTP'),
        ]
      }
      if (city === '赣州') return [station('赣州', '赣州', 'GZG')]
      return []
    })
    const wrapper = await mountPanel()
    wrapper.vm.fromCity = '北京'
    wrapper.vm.toCity = '赣州'
    await wrapper.vm.onFromCityChange('北京')
    await wrapper.vm.onToCityChange('赣州')
    await nextTick()
    expect(wrapper.vm.fromStation).toBe('__all_city_stations__')
    expect(wrapper.vm.toStation).toBe('__all_city_stations__')
    expect(wrapper.vm.fromStationQuery).toBe('北京')
    expect(wrapper.vm.toStationQuery).toBe('赣州')
    expect(wrapper.vm.fromStationCode).toBe('')
  })

  it('同号不同发站的车次使用唯一行键，加入计划保留实际乘降站', async () => {
    const wrapper = await mountPanel()
    const day = { date: '2026-12-14' }
    const west = {
      train_no: 'V105', from_code: 'BXP', to_code: 'GZG', from_no: '01', to_no: '13',
      from_station: '北京西', to_station: '赣州', depart_time: '23:31', arrive_time: '20:41',
      duration: '21:10', arrive_day_offset: 1, deeplink: 'https://example/BXP',
    }
    const fengtai = { ...west, from_code: 'FTP', from_no: '02', from_station: '北京丰台', depart_time: '23:53', duration: '20:48' }
    const westKey = wrapper.vm.trainRowKey(west)
    const fengtaiKey = wrapper.vm.trainRowKey(fengtai)
    expect(westKey).not.toBe(fengtaiKey)
    expect(wrapper.vm.trainArriveText(west)).toBe('20:41 +1日')
    wrapper.vm.fromCity = '北京'
    wrapper.vm.toCity = '赣州'
    wrapper.vm.fromStation = '__all_city_stations__'
    wrapper.vm.toStation = '__all_city_stations__'
    wrapper.vm.addToPlan(day, west)
    wrapper.vm.addToPlan(day, fengtai)
    await nextTick()
    const trips = wrapper.vm.manualTrips
    expect(trips).toHaveLength(2)
    expect(trips[0].outbound.from_station).toBe('北京西')
    expect(trips[0].outbound.from_code).toBe('BXP')
    expect(trips[1].outbound.from_station).toBe('北京丰台')
    expect(trips[1].outbound.from_code).toBe('FTP')
    expect(trips[0].outbound.deeplink).toBe('https://example/BXP')
  })

  it('航班加入计划保留城市和机场，南航按钮通过安全窗口预填三项查询条件', async () => {
    const wrapper = await mountPanel()
    const flight = {
      flightno: 'CZ6105', airline: '南航', from_code: 'KWE', to_code: 'CKG',
      from_city: '贵阳', to_city: '重庆', from_station: '贵阳龙洞堡国际机场',
      to_station: '重庆江北国际机场', depart_time: '07:05', arrive_time: '12:50',
      costtime: '5时45分', stopnum: '1', minprice: '680',
    }

    wrapper.vm.addFlightToPlan('2026-12-15', flight)
    await nextTick()
    const planned = wrapper.vm.visibleManualFlights[0]
    expect(planned.from_city).toBe('贵阳')
    expect(planned.to_city).toBe('重庆')
    expect(planned.from_station).toBe('贵阳龙洞堡国际机场')

    await wrapper.vm.openAirlineBooking(planned, planned.date)
    expect(mocks.openAirlineBooking).toHaveBeenCalledWith({
      code: 'CZ', from: '贵阳', to: '重庆', fromCode: 'KWE', toCode: 'CKG',
      date: '2026-12-15',
    })
    expect(mocks.windowOpen).not.toHaveBeenCalled()
    expect(mocks.success).toHaveBeenCalledWith(expect.stringContaining('已填写出发地、目的地和日期'))
  })

  it('缺少城市名时解析机场代码；HU 走已验证深链而不是 DOM 填表', async () => {
    mocks.resolveStation.mockImplementation(async (query) => resolved(
      station(query === 'KWE' ? '贵阳' : '重庆', query, query),
    ))
    const wrapper = await mountPanel()
    const flight = {
      flightno: 'HU7062', from_code: 'KWE', to_code: 'CKG', date: '2026-12-15',
    }
    await wrapper.vm.openAirlineBooking(flight, flight.date)
    expect(mocks.windowOpen).toHaveBeenCalledTimes(1)
    expect(mocks.windowOpen.mock.calls[0][0]).toContain('new.hnair.com')
    expect(mocks.windowOpen.mock.calls[0][0]).toContain('ORI=KWE')
    expect(mocks.openAirlineBooking).not.toHaveBeenCalled()
  })

  it('未验证预填的航司复制完整行程并打开官网，不声称表单已填', async () => {
    const wrapper = await mountPanel()
    const flight = {
      flightno: 'ZH9432', airline: '深航', from_code: 'KWE', to_code: 'CKG',
      from_city: '贵阳', to_city: '重庆', date: '2026-12-15',
    }
    await wrapper.vm.openAirlineBooking(flight, flight.date)
    expect(mocks.writeClipboard).toHaveBeenCalledWith(expect.stringContaining('贵阳（KWE）→ 重庆（CKG）'))
    expect(mocks.windowOpen).toHaveBeenCalledWith('https://www.shenzhenair.com', '_blank', 'noopener')
    expect(mocks.warning).toHaveBeenCalledWith(expect.stringContaining('官网不会自动填写'))
  })

  it('所有需手动查询的航司统一以携程预填查询为主入口，官网按钮明确标注手动', async () => {
    state.agendaReport = { booking_plan: {} }
    const wrapper = await mountPanel()
    const flight = {
      flightno: 'QW9807', airline: '青岛航', from_code: 'TAO', to_code: 'KHN',
      from_city: '青岛', to_city: '南昌', date: '2026-12-17', depart_time: '20:00',
    }
    wrapper.vm.addFlightToPlan(flight.date, flight)
    await nextTick()

    expect(wrapper.vm.bookingMode(flight)).toBe('manual')
    expect(wrapper.vm.isCtripPrimary(flight)).toBe(true)
    expect(wrapper.vm.airlineButtonText(flight)).toContain('需手动查询')
    expect(wrapper.find('.booking-manual-hint').text()).toContain('暂不支持自动填写')

    const buttons = wrapper.findAll('.leg-actions button')
    const ctripButton = buttons.find(button => button.text().includes('去携程'))
    const airlineButton = buttons.find(button => button.text().includes('需手动查询'))
    const cancelButton = buttons.find(button => button.text().includes('取消计划'))
    expect(ctripButton.attributes('data-type')).toBe('primary')
    expect(ctripButton.attributes('data-plain')).toBe('false')
    expect(airlineButton.attributes('data-type')).toBe('default')
    expect(airlineButton.text()).toContain('复制行程并打开青岛航官网（需手动查询）')
    expect(cancelButton).toBeTruthy()

    await ctripButton.trigger('click')
    expect(mocks.openCtripWindow).toHaveBeenCalledWith({
      from: 'tao', to: 'khn', date: '2026-12-17',
    })
    expect(mocks.windowOpen).not.toHaveBeenCalled()
  })

  it('已验证深链保持官网主按钮；未知航司只显示可用的携程查询入口', async () => {
    state.agendaReport = { booking_plan: {} }
    const wrapper = await mountPanel()
    const known = {
      flightno: 'HU7062', airline: '海航', from_code: 'KWE', to_code: 'CKG',
      from_city: '贵阳', to_city: '重庆', date: '2026-12-17', depart_time: '08:00',
    }
    const unknown = {
      ...known, flightno: 'XX1234', airline: '未知航司', depart_time: '09:00',
    }
    wrapper.vm.addFlightToPlan(known.date, known)
    wrapper.vm.addFlightToPlan(unknown.date, unknown)
    await nextTick()

    const cards = wrapper.findAll('.trip-card')
    const huButtons = cards[0].findAll('.leg-actions button')
    const huCtrip = huButtons.find(button => button.text().includes('去携程'))
    const huAirline = huButtons.find(button => button.text().includes('官网预订'))
    expect(huCtrip.attributes('data-type')).toBe('warning')
    expect(huCtrip.attributes('data-plain')).toBe('true')
    expect(huAirline.attributes('data-type')).toBe('primary')

    const unknownButtons = cards[1].findAll('.leg-actions button')
    expect(unknownButtons.some(button => button.text().includes('去携程'))).toBe(true)
    expect(unknownButtons.some(button => button.text().includes('官网'))).toBe(false)
    expect(wrapper.findAll('.booking-manual-hint')).toHaveLength(0)
  })

  it('浏览器环境的南航也按手动处理，不显示虚假的自动填表能力', async () => {
    const wrapper = await mountPanel()
    const flight = {
      flightno: 'CZ6105', airline: '南航', from_code: 'KWE', to_code: 'CKG',
      from_city: '贵阳', to_city: '重庆', date: '2026-12-15',
    }
    delete window.electron
    expect(wrapper.vm.hasElectronAirlineForm()).toBe(false)
    expect(wrapper.vm.bookingMode(flight)).toBe('manual')
    expect(wrapper.vm.isCtripPrimary(flight)).toBe(true)
  })

  it('查看全市出发会切回全市查询并保留下拉选择，不调用未定义函数', async () => {
    const wrapper = await mountPanel()
    wrapper.vm.fromCity = '北京'
    wrapper.vm.toCity = '赣州'
    wrapper.vm.fromStation = '北京北'
    wrapper.vm.toStation = '赣州'
    wrapper.vm.trainDate = '2026-12-14'
    mocks.runTrainQuery.mockResolvedValueOnce({})

    await wrapper.vm.queryAllCityStations('from')

    expect(wrapper.vm.fromStation).toBe('__all_city_stations__')
    expect(mocks.setTrainStations).toHaveBeenCalledWith('__all_city_stations__', '赣州')
    expect(mocks.runTrainQuery).toHaveBeenCalledWith({
      from_station: '北京', to_station: '赣州',
      start_date: '2026-12-14', end_date: '2026-12-14',
    })
  })

  it('城市有多个机场时要求明确选择，不默认选第一个', async () => {
    const candidates = [
      station('成都', '成都双流国际机场', 'CTU'),
      station('成都', '成都天府国际机场', 'TFU'),
    ]
    mocks.resolveStation.mockImplementation(async (query) => {
      if (query === '成都') {
        return envelope({ status: 'city', selected: candidates[0], candidates })
      }
      return resolved(station('武汉', '武汉天河国际机场', 'WUH'))
    })
    const wrapper = await mountPanel()
    wrapper.vm.fromAirport = '武汉'
    wrapper.vm.toAirport = '成都'

    await wrapper.vm.doFlightQuery()

    expect(mocks.warning).toHaveBeenCalledWith(expect.stringContaining('有多个机场'))
    expect(mocks.searchFlights).not.toHaveBeenCalled()
  })
})

describe('查询失败与部分结果的可见语义', () => {
  it('火车失败日显示尚未确认，成功空结果才显示无直达车次', async () => {
    state.trainQueryResults = {
      method: 'live',
      query_status: 'partial_failure',
      hint: '部分日期查询失败',
      days: [
        { date: '2026-12-13', trains: [], query_error: 'network' },
        { date: '2026-12-14', trains: [], query_error: 'no_trains' },
      ],
    }
    const wrapper = await mountPanel()
    expect(wrapper.vm.trainQueryWarning).toContain('部分日期查询失败')
    expect(wrapper.vm.trainEmptyText({ query_error: 'network' })).toContain('尚未确认')
    expect(wrapper.vm.trainEmptyText({ query_error: 'no_trains' })).toContain('未查询到直达车次')
  })

  it('航班部分失败时警告与已成功航班同时可见', async () => {
    state.flightQueried = true
    state.flightLoading = false
    state.flightError = ''
    state.flightWarning = '部分机场航线查询失败，以下仅覆盖成功返回的组合'
    state.flightResults = [{
      flightno: 'MU2503', from_code: 'WUH', to_code: 'SHA',
      depart_time: '07:55', arrive_time: '09:40', costtime: '1小时45分',
    }]
    const wrapper = await mountPanel()
    wrapper.vm.transitMode = 'airport'
    wrapper.vm.airportSubMode = 'flight'
    await nextTick()
    const text = wrapper.text()
    const alerts = wrapper.findAll('el-alert-stub').map(a => a.attributes('title'))
    expect(alerts.some(title => title && title.includes('部分机场航线查询失败'))).toBe(true)
    expect(text).toContain('MU2503')
    expect(wrapper.find('.flight-error').exists()).toBe(false)
  })
})

describe('「我的城市」同步到车次/机票出发城市', () => {
  beforeEach(() => {
    state.homeCity = ''
    state.airportFromCity = ''
    state.airportCitiesByCountry = {}
  })

  it('store.trainFromCity 变了（设置里改了我的城市）→ 车次出发城市跟着变', async () => {
    state.trainCitiesByCountry = { 中国: [{ name: '北京' }, { name: '武汉' }] }
    state.trainFromCity = '北京'
    const wrapper = await mountPanel()
    expect(wrapper.vm.fromCity).toBe('北京')

    state.trainFromCity = '武汉'
    await nextTick()
    await new Promise((r) => setTimeout(r, 0))
    await nextTick()

    expect(wrapper.vm.fromCity).toBe('武汉')
    expect(mocks.setTrainCities).toHaveBeenCalledWith('武汉', expect.anything())
  })

  it('空出发城市时用 homeCity 兜底（默认选第一个的旧行为只在无 homeCity 时生效）', async () => {
    state.trainCitiesByCountry = { 中国: [{ name: '北京' }, { name: '武汉' }] }
    state.trainFromCity = ''
    state.homeCity = '武汉'
    const wrapper = await mountPanel()
    expect(wrapper.vm.fromCity).toBe('武汉')
  })

  it('进入机场页：出发城市优先跟随 homeCity', async () => {
    state.homeCity = '武汉'
    state.airportCitiesByCountry = { 中国: [{ name: '北京' }, { name: '武汉' }] }
    const wrapper = await mountPanel()
    await wrapper.vm.onTransitModeChange('airport')
    expect(wrapper.vm.fromAirportCity).toBe('武汉')
    expect(mocks.fetchAirportsForCity).toHaveBeenCalledWith('武汉', '中国')
  })

  it('homeCity 不在机场城市表里 → 回落列表第一个（不选到无效值）', async () => {
    state.homeCity = '东莞'
    state.airportCitiesByCountry = { 中国: [{ name: '北京' }, { name: '武汉' }] }
    const wrapper = await mountPanel()
    await wrapper.vm.onTransitModeChange('airport')
    expect(wrapper.vm.fromAirportCity).toBe('北京')
  })
})

describe('机场页到达城市跟随火车到达城市', () => {
  beforeEach(() => {
    state.homeCity = '武汉'
    state.airportFromCity = ''
    state.trainCitiesByCountry = {
      中国: [{ name: '北京' }, { name: '武汉' }, { name: '广州' }, { name: '深圳' }, { name: '惠州' }, { name: '东莞' }],
    }
    // 机场城市表里没有东莞（东莞无民航机场）—— 这正是用户选「东莞」时要在机场页给提示的场景
    state.airportCitiesByCountry = {
      中国: [{ name: '北京' }, { name: '武汉' }, { name: '广州' }, { name: '深圳' }, { name: '惠州' }],
    }
    mocks.fetchAirportsForCity.mockImplementation(async (city) => {
      if (city === '武汉') return [station('武汉', '武汉天河国际机场', 'WUH')]
      if (city === '广州') return [station('广州', '广州白云国际机场', 'CAN')]
      return []
    })
  })

  it('到达城市有机场 → 机场页到达城市/机场自动跟着火车到达城市', async () => {
    state.trainToCity = '广州'
    const wrapper = await mountPanel()
    await wrapper.vm.onTransitModeChange('airport')
    expect(wrapper.vm.toAirportCity).toBe('广州')
    expect(wrapper.vm.toAirport).toBe('广州白云国际机场')
  })

  it('到达城市没有民航机场（东莞）→ 不默认塞首个城市，给出提示与附近机场城市', async () => {
    state.trainToCity = '东莞'
    const wrapper = await mountPanel()
    await wrapper.vm.onTransitModeChange('airport')
    expect(wrapper.vm.toAirportCity).toBe('')
    expect(wrapper.vm.toAirport).toBe('')
    expect(wrapper.vm.toAirportCityHint).toContain('东莞没有民航机场')
    expect(wrapper.vm.toAirportCityHint).toContain('广州')
    expect(wrapper.vm.toAirportCityHint).toContain('深圳')
  })

  it('用户手动选过到达城市后，再切回机场页不覆盖他的选择', async () => {
    state.trainToCity = '广州'
    const wrapper = await mountPanel()
    await wrapper.vm.onTransitModeChange('airport')
    expect(wrapper.vm.toAirportCity).toBe('广州')
    wrapper.vm.toAirportCity = '深圳'                // LetterSelect v-model 先更新
    await wrapper.vm.onToAirportCityChange('深圳')   // 用户手动改
    await wrapper.vm.onTransitModeChange('airport')
    expect(wrapper.vm.toAirportCity).toBe('深圳')
    expect(wrapper.vm.toAirportCityHint).toBe('')
  })
})

describe('机场下拉：多机场城市直接列出该城市的机场', () => {
  beforeEach(() => {
    state.homeCity = '北京'
    state.airportFromCity = ''
    state.trainToCity = ''
    state.airportCitiesByCountry = { 中国: [{ name: '北京' }, { name: '武汉' }] }
    mocks.fetchAirportsForCity.mockImplementation(async (city) => {
      if (city === '北京') {
        return [station('北京', '北京首都国际机场', 'PEK'), station('北京', '北京大兴国际机场', 'PKX')]
      }
      if (city === '武汉') return [station('武汉', '武汉天河国际机场', 'WUH')]
      return []
    })
  })

  it('城市=北京（两个机场）→ 展开下拉只列首都/大兴，不再甩全国机场大列表；输入关键词仍全球搜', async () => {
    const wrapper = await mountPanel()
    await wrapper.vm.onTransitModeChange('airport')
    expect(wrapper.vm.fromAirportCity).toBe('北京')

    mocks.listStations.mockClear()
    await wrapper.vm.onAirportDropdownVisible(true, true)
    expect(wrapper.vm.fromAirportOptions.map((o) => o.label)).toEqual([
      '北京首都国际机场（PEK）',
      '北京大兴国际机场（PKX）',
    ])
    expect(mocks.listStations).not.toHaveBeenCalled()

    await wrapper.vm.searchAirports(true, '大兴')
    expect(mocks.listStations).toHaveBeenLastCalledWith({ type: 'airport', keyword: '大兴' })
  })

  it('清空关键词再查（remote-method 传空串）→ 回到当前城市的机场，不是全国列表', async () => {
    const wrapper = await mountPanel()
    await wrapper.vm.onTransitModeChange('airport')
    mocks.listStations.mockClear()
    await wrapper.vm.searchAirports(true, '')
    expect(mocks.listStations).not.toHaveBeenCalled()
    expect(wrapper.vm.fromAirportOptions.map((o) => o.value)).toEqual(['北京首都国际机场', '北京大兴国际机场'])
  })
})
