// 航司官网查询表单预填。只允许白名单官网和三个查询字段，不接触乘客、订单或支付信息。
const SUPPORTED_AIRLINES = Object.freeze({
  CZ: Object.freeze({
    site: 'https://www.csair.com/cn/index.shtml',
    host: 'www.csair.com',
    name: '中国南方航空',
  }),
})

function cleanText(value, maxLength = 40) {
  const text = String(value == null ? '' : value).trim()
  if (!text || text.length > maxLength || /[\u0000-\u001f\u007f<>]/.test(text)) return ''
  return text
}

function validDate(value) {
  const date = String(value || '')
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return false
  const parsed = new Date(`${date}T00:00:00Z`)
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === date
}

function normalizeAirlineBooking(input = {}) {
  const code = String(input.code || '').trim().slice(0, 2).toUpperCase()
  const airline = SUPPORTED_AIRLINES[code]
  if (!airline) return { ok: false, error: 'unsupported airline' }

  const from = cleanText(input.from)
  const to = cleanText(input.to)
  const fromCode = String(input.fromCode || '').trim().toUpperCase()
  const toCode = String(input.toCode || '').trim().toUpperCase()
  const date = String(input.date || '').trim()
  if (!from || !to || !/^[A-Z0-9]{3}$/.test(fromCode) || !/^[A-Z0-9]{3}$/.test(toCode)
      || !validDate(date)) {
    return { ok: false, error: 'invalid flight search fields' }
  }
  if (from === to || fromCode === toCode) return { ok: false, error: 'same origin and destination' }

  return {
    ok: true,
    payload: { code, from, to, fromCode, toCode, date },
    url: airline.site,
  }
}

function buildAirlineFillScript(payload) {
  const data = JSON.stringify(payload)
  return `(async () => {
    const flight = ${data};
    const sleep = (ms) => new Promise(resolve => setTimeout(resolve, ms));
    const deadline = Date.now() + 15000;
    const waitFor = async (selector) => {
      while (Date.now() < deadline) {
        const element = document.querySelector(selector);
        if (element) return element;
        await sleep(120);
      }
      return null;
    };
    const setNativeValue = (element, value) => {
      if (!element) return false;
      const prototype = element.tagName === 'INPUT' ? HTMLInputElement.prototype : HTMLElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(prototype, 'value')?.set;
      if (!setter) return false;
      element.focus();
      setter.call(element, value);
      element.dispatchEvent(new Event('input', { bubbles: true }));
      element.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    };

    const fromInput = await waitFor('#fDepCity');
    const toInput = await waitFor('#fArrCity');
    const dateInput = await waitFor('#fDepDate');
    if (!fromInput || !toInput || !dateInput) {
      return { filled: false, reason: 'booking form not found', url: location.href };
    }

    setNativeValue(fromInput, flight.from);
    setNativeValue(toInput, flight.to);
    setNativeValue(dateInput, flight.date);

    // 首页点击“立即查询”时还会从城市名重新解析代码；同步隐藏域可让表单状态完整，
    // 即使用户只核对后直接按回车，也不会因自动填充而缺少城市代码。
    const fromCode = document.querySelector('#city1_code');
    const toCode = document.querySelector('#city2_code');
    if (fromCode) fromCode.value = flight.fromCode;
    if (toCode) toCode.value = flight.toCode;
    fromInput.dispatchEvent(new Event('blur', { bubbles: true }));
    toInput.dispatchEvent(new Event('blur', { bubbles: true }));
    dateInput.dispatchEvent(new Event('change', { bubbles: true }));
    await sleep(250);

    const filled = fromInput.value === flight.from
      && toInput.value === flight.to
      && dateInput.value === flight.date;
    const searchButton = document.querySelector('.searchFlight');
    if (filled && searchButton) searchButton.focus();
    return {
      filled,
      reason: filled ? '' : 'form value was reset by airline page',
      from: fromInput.value,
      to: toInput.value,
      date: dateInput.value,
      fromCode: fromCode?.value || '',
      toCode: toCode?.value || '',
      url: location.href,
    };
  })()`
}

module.exports = {
  SUPPORTED_AIRLINES,
  normalizeAirlineBooking,
  buildAirlineFillScript,
}
