const test = require('node:test')
const assert = require('node:assert/strict')
const {
  normalizeAirlineBooking,
  buildAirlineFillScript,
  SUPPORTED_AIRLINES,
} = require('./airlineBooking.cjs')

const valid = {
  code: 'CZ6105', from: '贵阳', to: '重庆', fromCode: 'KWE', toCode: 'CKG',
  date: '2026-12-15',
}

test('normalizes only supported airlines and valid query fields', () => {
  const result = normalizeAirlineBooking(valid)
  assert.equal(result.ok, true)
  assert.deepEqual(result.payload, {
    code: 'CZ', from: '贵阳', to: '重庆', fromCode: 'KWE', toCode: 'CKG',
    date: '2026-12-15',
  })
  assert.equal(result.url, SUPPORTED_AIRLINES.CZ.site)

  assert.equal(normalizeAirlineBooking({ ...valid, code: 'MU1234' }).ok, false)
  assert.equal(normalizeAirlineBooking({ ...valid, date: '2026-02-30' }).ok, false)
  assert.equal(normalizeAirlineBooking({ ...valid, fromCode: 'KW' }).ok, false)
  assert.equal(normalizeAirlineBooking({ ...valid, to: '<script>' }).ok, false)
  assert.equal(normalizeAirlineBooking({ ...valid, toCode: 'KWE' }).ok, false)
})

test('fill script targets only CZ origin/destination/date and reports actual values', () => {
  const result = normalizeAirlineBooking(valid)
  const script = buildAirlineFillScript(result.payload)
  assert.match(script, /#fDepCity/)
  assert.match(script, /#fArrCity/)
  assert.match(script, /#fDepDate/)
  assert.match(script, /#city1_code/)
  assert.match(script, /#city2_code/)
  assert.match(script, /flight\.from/)
  assert.doesNotMatch(script, /password|passenger|order|pay|submit\(/i)
  assert.match(script, /return \{[\s\S]*filled/)
})
