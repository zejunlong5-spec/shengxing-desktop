'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { parseDotEnv, loadUserBackendEnv, resolveBackendDir, resolveBackendDbPath, resolveBackendPort } = require('./userEnv.cjs')

test('backend dir follows development, packaged resources and explicit override', () => {
  assert.equal(resolveBackendDir({
    packaged: false, resourcesPath: '/Program Files/声行/resources', projectRoot: '/src', env: {},
  }), path.join('/src', 'calendar_backend'))
  assert.equal(resolveBackendDir({
    packaged: true, resourcesPath: '/Program Files/声行/resources', projectRoot: '/src/frontend', env: {},
  }), path.join('/Program Files/声行/resources', 'calendar_backend'))
  assert.equal(resolveBackendDir({
    packaged: true, resourcesPath: '/Program Files/声行/resources', projectRoot: '/src/frontend',
    env: { VOICE_CALENDAR_BACKEND_DIR: '/custom/backend' },
  }), path.resolve('/custom/backend'))
})

test('parseDotEnv handles comments, export, quotes and blank lines', () => {
  const values = parseDotEnv([
    '# comment',
    'ZHIPU_API_KEY=abc123',
    'export AMAP_KEY="map-key"',
    "QUOTED='single value'",
    'FLIGHT=value # trailing comment',
    'EMPTY=',
    'INVALID LINE ignored',
  ].join('\n'))
  assert.deepEqual(values, {
    ZHIPU_API_KEY: 'abc123',
    AMAP_KEY: 'map-key',
    QUOTED: 'single value',
    FLIGHT: 'value',
    EMPTY: '',
  })
})

test('loadUserBackendEnv fills missing values and preserves explicit ones', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sx-user-env-'))
  const file = path.join(dir, '.env')
  fs.writeFileSync(file, 'A=from-file\nB=from-file\nC=from-file\n', 'utf8')
  const env = { A: 'explicit', B: '', C: undefined }
  const loaded = []
  loadUserBackendEnv(env, file, (_p, keys) => loaded.push(keys))
  assert.equal(env.A, 'explicit')
  assert.equal(env.B, 'from-file')
  assert.equal(env.C, 'from-file')
  assert.deepEqual(loaded, [['A', 'B', 'C']])
  fs.rmSync(dir, { recursive: true, force: true })
})

test('missing user env is a no-op', () => {
  const env = { K: 'v' }
  assert.equal(loadUserBackendEnv(env, path.join(os.tmpdir(), 'definitely-missing-sx.env')), env)
  assert.deepEqual(env, { K: 'v' })
})

test('main uses the callback signature and a writable user-data crash log', () => {
  const main = fs.readFileSync(path.join(__dirname, 'main.cjs'), 'utf8')
  assert.match(main, /loadUserBackendEnv\(env,\s*envPath,\s*\(_loadedPath,\s*loadedKeys\)/)
  assert.match(main, /path\.join\(app\.getPath\('userData'\), 'crash\.log'\)/)
  assert.match(main, /resolveBackendDbPath\(env,\s*userDataDir\)/)
  assert.match(main, /resolveBackendDbPath\(env,\s*app\.getPath\('userData'\)\)/)
  assert.match(main, /i \+ 1 < args\.length/)
  const setName = main.indexOf("app.setName('声行')")
  const userDataRead = main.indexOf("app.getPath('userData')")
  assert.ok(setName >= 0 && setName < userDataRead,
    'app.setName must run before the first userData read or Electron caches the English package directory')
  assert.equal(main.indexOf("app.setName('声行')", setName + 1), -1,
    'do not duplicate setName after userData has already been resolved')
  assert.doesNotMatch(main, /D:\\\\timeplay\\\\crash\.log/)
})

test('explicit DB_PATH wins and relative paths become absolute', () => {
  const userData = path.join(os.tmpdir(), 'sx-user-data')
  const explicit = path.join(os.tmpdir(), 'sx-external-db', 'calendar.db')
  assert.equal(resolveBackendDbPath({ DB_PATH: explicit }, userData), explicit)
  assert.equal(resolveBackendDbPath({ DB_PATH: 'relative-test.db' }, userData), path.resolve('relative-test.db'))
  assert.equal(resolveBackendDbPath({ DB_PATH: '   ' }, userData), path.join(userData, 'calendar.db'))
  assert.equal(resolveBackendDbPath({}, userData), path.join(userData, 'calendar.db'))
})

test('backend port override defaults safely and rejects invalid values', () => {
  assert.equal(resolveBackendPort({}), 8000)
  assert.equal(resolveBackendPort({ VOICE_CALENDAR_BACKEND_PORT: '8010' }), 8010)
  for (const raw of ['0', '-1', '65536', '8000abc', '1.5']) {
    assert.throws(() => resolveBackendPort({ VOICE_CALENDAR_BACKEND_PORT: raw }), /非法/)
  }
})

test('user env DB_PATH survives load and is used by the resolver', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sx-db-env-'))
  const file = path.join(dir, '.env')
  const external = path.join(dir, 'external.db')
  fs.writeFileSync(file, `DB_PATH=${external}\n`, 'utf8')
  const env = {}
  loadUserBackendEnv(env, file)
  assert.equal(resolveBackendDbPath(env, path.join(dir, 'profile')), external)
  fs.rmSync(dir, { recursive: true, force: true })
})
