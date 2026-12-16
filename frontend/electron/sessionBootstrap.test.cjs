'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const { parseBackendResponse, observeSessionList, canCreateFirstSession } = require('./sessionBootstrap.cjs')

test('backend response parser rejects HTTP errors, invalid JSON and error envelopes', () => {
  assert.throws(() => parseBackendResponse(503, '{"status":"error"}'), /HTTP 503/)
  assert.throws(() => parseBackendResponse(200, 'not-json'), /invalid JSON/)
  assert.throws(() => parseBackendResponse(200, '{"status":"error","data":null}'), /not success/)
  assert.deepEqual(parseBackendResponse(200, '{"status":"success","data":[]}'), {
    status: 'success', data: [],
  })
})

test('failed or malformed session lists never authorize first-session creation', () => {
  for (const payload of [
    null,
    {},
    { status: 'error', data: [] },
    { status: 'success' },
    { status: 'success', data: null },
    { status: 'success', data: {} },
  ]) {
    const state = { listConfirmed: false, sessions: [] }
    assert.equal(observeSessionList(state, payload), false)
    assert.equal(state.listConfirmed, false)
    assert.equal(canCreateFirstSession(state, null), false)
  }
})

test('a confirmed empty list authorizes exactly the absent-active case', () => {
  const state = { listConfirmed: false, sessions: [] }
  assert.equal(observeSessionList(state, { status: 'success', data: [] }), true)
  assert.equal(canCreateFirstSession(state, null), true)
  assert.equal(canCreateFirstSession(state, 'existing'), false)
})

test('a confirmed nonempty list never authorizes creation', () => {
  const state = { listConfirmed: false, sessions: [] }
  observeSessionList(state, { status: 'success', data: [{ id: 'old' }] })
  assert.equal(canCreateFirstSession(state, null), false)
})
