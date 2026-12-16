// 机票官网预订入口。deeplink 只收录经过真实页面验证的航线/日期格式；
// 未收录的航司不能把官网首页描述成“已预填”，由调用方提供复制行程兜底。

export const AIRLINE_SITES = Object.freeze({
  CA: 'https://www.airchina.com.cn', MU: 'https://www.ceair.com',
  CZ: 'https://www.csair.com', HU: 'https://www.hnair.com',
  '3U': 'https://www.sichuanair.com', MF: 'https://www.xiamenair.com',
  ZH: 'https://www.shenzhenair.com', SC: 'https://www.shandongair.com.cn',
  FM: 'https://www.ceair.com', KN: 'https://www.cu-air.com',
  '9C': 'https://www.ch.com', HO: 'https://www.juneyaoair.com',
  GS: 'https://www.tianjin-air.com', JD: 'https://www.jdair.net',
  PN: 'https://www.westair.cn', EU: 'https://www.chengduair.cc',
  G5: 'https://www.chinaexpressair.com', NS: 'https://www.hbhk.com.cn',
  KY: 'https://www.airkunming.com', TV: 'https://www.tibetairlines.com.cn',
  GJ: 'https://www.loongair.cn', QW: 'https://www.qdairlines.com',
  BK: 'https://www.okair.net', DZ: 'https://www.donghaiair.com',
  Y8: 'https://www.yzr.com.cn', GX: 'https://www.gxairlines.com',
  SQ: 'https://www.singaporeair.com', CX: 'https://www.cathaypacific.com',
  JL: 'https://www.jal.co.jp', NH: 'https://www.ana.co.jp',
  KE: 'https://www.koreanair.com', OZ: 'https://www.flyasiana.com',
  TG: 'https://www.thaiairways.com', MH: 'https://www.malaysiaairlines.com',
  UA: 'https://www.united.com', AA: 'https://www.aa.com',
  DL: 'https://www.delta.com', LH: 'https://www.lufthansa.com',
  AF: 'https://www.airfrance.com', BA: 'https://www.britishairways.com',
  EK: 'https://www.emirates.com', QR: 'https://www.qatarairways.com',
})

export function airlineCode(flightno) {
  return String(flightno || '').slice(0, 2).toUpperCase()
}

export function airlineSite(flightno) {
  return AIRLINE_SITES[airlineCode(flightno)] || ''
}

function validDate(value) {
  return /^\d{4}-\d{2}-\d{2}$/.test(String(value || ''))
}

function airportCodes(f) {
  return {
    from: String(f?.from_code || '').toUpperCase(),
    to: String(f?.to_code || '').toUpperCase(),
  }
}

/**
 * 已验证的官方 GET 深链。返回空串表示没有可靠的预填深链，不能猜参数。
 * CA/MU/3U/9C 验证于 2026-12-07；HU/MF 的 KWE→CKG 2026-12-15 验证于 2026-12-14。
 */
export function flightBookUrl(f, date) {
  if (!f) return ''
  const { from, to } = airportCodes(f)
  const dt = String(date || f.date || '')
  const code = airlineCode(f.flightno)
  if (!validDate(dt) || !/^[A-Z0-9]{3}$/.test(from) || !/^[A-Z0-9]{3}$/.test(to)) return ''

  // 多机场城市 → 城市码；单机场城市 IATA 即城市码（国航/东航用 IATA 机场码，川航/春秋用城市码）
  const cityOf = (ap) => {
    if (ap === 'PEK' || ap === 'PKX') return { py: 'bjs', cd: 'BJS' }
    if (ap === 'SHA' || ap === 'PVG') return { py: 'sha', cd: 'SHA' }
    if (ap === 'CTU' || ap === 'TFU') return { py: 'ctu', cd: 'CTU' }
    return { py: ap.toLowerCase(), cd: ap }
  }
  if (code === 'CA') return `https://www.airchina.com.cn/flight/oneway/${from}-${to}/${dt}`
  // 上航 FM 已并入东航，可在东航官网订票
  if (code === 'MU' || code === 'FM') {
    return `https://www.ceair.com/zh/cny/shopping/oneway/${from}-${to}/${dt}`
  }
  if (code === '3U') {
    const a = cityOf(from), b = cityOf(to)
    return `https://flights.sichuanair.com/3uair/ibe/ticket/${a.py}-${b.py}.html`
  }
  if (code === '9C') {
    const a = cityOf(from), b = cityOf(to)
    return `https://flights.ch.com/${a.cd}-${b.cd}.html?FDate=${dt}&ANum=1&CNum=0&SType=0&MType=0&IfRet=false`
  }
  if (code === 'HU') {
    const params = new URLSearchParams({
      PT: 'F', SC: 'A', ICS: 'F', TA: '1', TC: '0', TI: '0', TS: '0', FLC: '1',
      ORI: from, DES: to, ORIT: 'C', DEST: 'C', DD1: dt, DD2: '',
    })
    return `https://new.hnair.com/hainanair/ibe/deeplink/ancillary.do?${params}`
  }
  if (code === 'MF') {
    const params = new URLSearchParams({
      tripType: 'OW',
      'orgCodeArr[0]': from,
      'dstCodeArr[0]': to,
      'orgDateArr[0]': dt,
      dstDate: '',
      adtNum: '1', chdNum: '0', infNum: '0', mode: 'Money',
    })
    return `https://www.xiamenair.com/zh-cn/nticket.html?${params}`
  }
  return ''
}

// 南航新旧航班选择深链均实测失败；仅首页三个查询字段可稳定自动填充。
export function supportsAirlineFormFill(flightno) {
  return airlineCode(flightno) === 'CZ'
}

/**
 * 航司官网能做到哪一步。所有未明确验证的航司都归为 manual，
 * 不允许把“打开官网首页”展示成自动查询或已预填。
 * - deeplink：已验证的航线/日期深链；
 * - form：仅南航官网可由 Electron 安全窗口填写三项查询条件；
 * - manual：只能复制行程并打开官网，由用户手动查询；
 * - none：未收录官网，优先使用携程等已带航线日期的入口。
 */
export function airlineBookingMode(flight, date, hasElectron = false) {
  if (!airlineSite(flight?.flightno)) return 'none'
  if (flightBookUrl(flight, date)) return 'deeplink'
  if (hasElectron && supportsAirlineFormFill(flight?.flightno)) return 'form'
  return 'manual'
}

/** 按钮文案必须与实际能力一致，避免让用户以为已经自动填好。 */
export function airlineBookingButtonText(flight, date, hasElectron = false) {
  const airline = flight?.airline || '航司'
  const mode = airlineBookingMode(flight, date, hasElectron)
  if (mode === 'deeplink') return `去 ${airline}官网预订`
  if (mode === 'form') return `填写${airline}官网查询信息`
  if (mode === 'manual') return `复制行程并打开${airline}官网（需手动查询）`
  return `打开${airline}官网`
}

/** 携程是否能生成带航线 + 日期的查询入口。 */
export function hasCtripFlightQuery(flight, date) {
  return Boolean(ctripFlightUrl(flight, date))
}

export function flightRouteText(f, date) {
  if (!f) return ''
  const fromCity = f.from_city || ''
  const toCity = f.to_city || ''
  const fromAirport = f.from_station || f.from_airport || ''
  const toAirport = f.to_station || f.to_airport || ''
  const airportDisplayName = (city, airport) => {
    if (!airport) return city
    if (city && airport !== city && !airport.startsWith(city)) return `${city}${airport}`
    return airport
  }
  const from = airportDisplayName(fromCity, fromAirport) || f.from_code || ''
  const to = airportDisplayName(toCity, toAirport) || f.to_code || ''
  const lines = [
    `航班：${f.flightno || '未知'}${f.airline ? `（${f.airline}）` : ''}`,
    `航线：${from}（${f.from_code || ''}）→ ${to}（${f.to_code || ''}）`,
    `日期：${date || f.date || ''}`,
  ]
  if (f.depart_time || f.arrive_time) lines.push(`时间：${f.depart_time || '--:--'} 起飞，${f.arrive_time || '--:--'} 到达`)
  lines.push('请在航空公司官网核对行程、退改规则、行李额与价格后自行预订；声行未代为下单或支付。')
  return lines.join('\n')
}

// 2026-12-12 实测：带尾缀 0 的旧格式会被重定向到携程首页并显示无关机场。
// 必须与 main.cjs、calendar_backend/routes/flights.py 保持不带 0 的连字符格式。
export function ctripFlightUrl(f, date) {
  if (!f) return ''
  const from = String(f.from_code || '').toLowerCase()
  const to = String(f.to_code || '').toLowerCase()
  const dt = String(date || f.date || '')
  if (!/^[a-z0-9]{3}$/.test(from) || !/^[a-z0-9]{3}$/.test(to) || !validDate(dt)) return ''
  return `https://flights.ctrip.com/online/list/oneway-${from}-${to}?depdate=${dt}&cabin=y_s_c_f&adult=1&child=0&infant=0`
}
