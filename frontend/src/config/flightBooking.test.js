import { describe, expect, it } from 'vitest'
import {
  flightBookUrl,
  flightRouteText,
  supportsAirlineFormFill,
  airlineSite,
  ctripFlightUrl,
  AIRLINE_SITES,
  airlineBookingMode,
  airlineBookingButtonText,
  hasCtripFlightQuery,
} from './flightBooking'

const cz6105 = {
  flightno: 'CZ6105', airline: '南航', from_code: 'KWE', to_code: 'CKG',
  from_city: '贵阳', to_city: '重庆', date: '2026-12-15',
  depart_time: '07:05', arrive_time: '12:50',
}

describe('flight booking deep links', () => {
  it('does not pretend the CZ homepage is a verified prefill deep link', () => {
    expect(flightBookUrl(cz6105, cz6105.date)).toBe('')
    expect(supportsAirlineFormFill('CZ6105')).toBe(true)
    expect(airlineSite('CZ6105')).toBe('https://www.csair.com')
  })

  it('builds the HU official deeplink with actual route and date', () => {
    const url = new URL(flightBookUrl({ ...cz6105, flightno: 'HU7062' }, '2026-12-15'))
    expect(url.hostname).toBe('new.hnair.com')
    expect(url.searchParams.get('ORI')).toBe('KWE')
    expect(url.searchParams.get('DES')).toBe('CKG')
    expect(url.searchParams.get('DD1')).toBe('2026-12-15')
    expect(url.searchParams.get('ORIT')).toBe('C')
    expect(url.searchParams.get('DEST')).toBe('C')
  })

  it('builds the MF official deeplink with array parameter names', () => {
    const url = new URL(flightBookUrl({ ...cz6105, flightno: 'MF8425' }, '2026-12-15'))
    expect(url.hostname).toBe('www.xiamenair.com')
    expect(url.searchParams.get('orgCodeArr[0]')).toBe('KWE')
    expect(url.searchParams.get('dstCodeArr[0]')).toBe('CKG')
    expect(url.searchParams.get('orgDateArr[0]')).toBe('2026-12-15')
    expect(url.searchParams.get('tripType')).toBe('OW')
  })

  it('keeps previously verified CA/MU/3U/9C formats and multi-airport city codes', () => {
    const flight = { flightno: 'CA1234', from_code: 'PEK', to_code: 'SHA' }
    expect(flightBookUrl(flight, '2026-12-15')).toBe('https://www.airchina.com.cn/flight/oneway/PEK-SHA/2026-12-15')
    expect(flightBookUrl({ ...flight, flightno: 'MU1234' }, '2026-12-15'))
      .toContain('/oneway/PEK-SHA/2026-12-15')
    expect(flightBookUrl({ ...flight, flightno: '3U1234' }, '2026-12-15'))
      .toBe('https://flights.sichuanair.com/3uair/ibe/ticket/bjs-sha.html')
    expect(flightBookUrl({ ...flight, flightno: '9C1234' }, '2026-12-15'))
      .toContain('https://flights.ch.com/BJS-SHA.html?FDate=2026-12-15')
  })

  it('rejects missing or malformed route/date instead of opening a bogus query', () => {
    expect(flightBookUrl(cz6105, '2026:12:15')).toBe('')
    expect(flightBookUrl({ ...cz6105, to_code: '' }, '2026-12-15')).toBe('')
    expect(flightBookUrl({ ...cz6105, from_code: 'bad' }, '2026-12-15')).toBe('')
  })

  it('uses the verified Ctrip route format without legacy 0 suffixes and includes the date', () => {
    expect(ctripFlightUrl(cz6105, '2026-12-15'))
      .toBe('https://flights.ctrip.com/online/list/oneway-kwe-ckg?depdate=2026-12-15&cabin=y_s_c_f&adult=1&child=0&infant=0')
  })

  it('classifies every known airline consistently and never labels homepage fallback as prefilled', () => {
    const verified = new Set(['CA', 'MU', 'FM', '3U', '9C', 'HU', 'MF'])
    for (const code of Object.keys(AIRLINE_SITES)) {
      const flight = {
        ...cz6105,
        flightno: `${code}1234`,
        airline: code,
        date: '2026-12-17',
      }
      const mode = airlineBookingMode(flight, flight.date, false)
      if (verified.has(code)) {
        expect(mode, code).toBe('deeplink')
      } else {
        expect(mode, code).toBe('manual')
        expect(airlineBookingButtonText(flight, flight.date, false), code)
          .toContain('需手动查询')
      }
      expect(hasCtripFlightQuery(flight, flight.date), code).toBe(true)
    }
  })

  it('CZ form fill is advertised only in Electron; unknown airlines use Ctrip primary fallback', () => {
    const cz = { ...cz6105, flightno: 'CZ6105' }
    expect(airlineBookingMode(cz, cz.date, true)).toBe('form')
    expect(airlineBookingMode(cz, cz.date, false)).toBe('manual')
    const unknown = { ...cz6105, flightno: 'XX1234' }
    expect(airlineBookingMode(unknown, unknown.date, true)).toBe('none')
    expect(hasCtripFlightQuery(unknown, unknown.date)).toBe(true)
  })

  it('copies readable route, date and flight details without claiming a booking', () => {
    const text = flightRouteText(cz6105, '2026-12-15')
    expect(text).toContain('CZ6105')
    expect(text).toContain('贵阳（KWE）→ 重庆（CKG）')
    expect(text).toContain('2026-12-15')
    expect(text).toContain('07:05 起飞')
    expect(text).toContain('未代为下单或支付')
  })
})
