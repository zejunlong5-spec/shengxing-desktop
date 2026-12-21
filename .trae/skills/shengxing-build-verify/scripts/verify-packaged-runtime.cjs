'use strict'

// 校验 electron-builder 产物确实包含可独立启动的后端，而不是只复制了源码。
// 只读取包内文件并运行包内 Python 的 import 检查；不读取/打印 .env 内容，不访问网络。
const fs = require('fs')
const path = require('path')
const { spawnSync } = require('child_process')

function fail(message) {
  throw new Error(`[runtime-verify] ${message}`)
}

function walk(root, visit) {
  if (!fs.existsSync(root)) return
  for (const ent of fs.readdirSync(root, { withFileTypes: true })) {
    const full = path.join(root, ent.name)
    if (ent.isDirectory()) {
      visit(full, ent)
      walk(full, visit)
    } else if (ent.isFile()) visit(full, ent)
  }
}

function verifyPackagedRuntime(appOutDir, { pythonCheck = true } = {}) {
  const resources = path.join(appOutDir, 'resources')
  const backend = path.join(resources, 'calendar_backend')
  const required = [
    path.join(backend, 'main.py'),
    path.join(backend, 'agent', 'agent.py'),
    path.join(backend, 'stations_snapshot.json'),
    path.join(backend, 'models', 'vosk-model-small-cn-0.22', 'am', 'final.mdl'),
    path.join(resources, 'watchdog.cjs'),
    path.join(resources, 'koffi', 'win32_x64', 'koffi.node'),
  ]
  for (const file of required) {
    if (!fs.existsSync(file)) fail(`缺少必要文件: ${path.relative(appOutDir, file)}`)
  }

  const forbiddenNames = new Set(['calendar.db', 'calendar.db-wal', 'calendar.db-shm', '.env'])
  const forbiddenDirs = new Set(['.venv', '.venv_broken_backup', 'training', 'tests', '.pytest_cache', '__pycache__', 'test_audio', 'captures'])
  const violations = []
  walk(backend, (full, ent) => {
    const rel = path.relative(backend, full)
    const parts = rel.split(path.sep)
    const inRuntime = parts[0] === 'python-runtime'
    if (ent.isDirectory()) {
      // python-runtime/Lib/site-packages 下的第三方包可能自带 tests；
      // 它们不是项目测试或训练数据，发布过滤时已统一排除。
      if (!inRuntime && forbiddenDirs.has(ent.name)) violations.push(rel + '/')
      if (inRuntime && ['training', '.venv', '.venv_broken_backup'].includes(ent.name)) {
        violations.push(rel + '/')
      }
      return
    }
    const lower = ent.name.toLowerCase()
    if (forbiddenNames.has(ent.name) || /^\.env(?:\.|$)/i.test(ent.name) ||
        /\.(?:db|db-wal|db-shm|sqlite|sqlite3)$/i.test(lower) ||
        /(?:^|[\\/])\.env\./i.test(rel)) {
      violations.push(rel)
    }
    if (parts.includes('models') && ent.name.endsWith('.zip')) violations.push(rel)
  })
  if (violations.length) fail(`包内包含不应分发的数据/开发文件: ${violations.slice(0, 12).join(', ')}`)

  const py = path.join(backend, 'python-runtime', 'python.exe')
  if (!fs.existsSync(py)) fail('缺少独立 Python 运行时 python-runtime/python.exe')
  if (pythonCheck) {
    const code = [
      'import fastapi,uvicorn,openai,dotenv,dateparser,borax,hassil',
      'import faster_whisper,vosk,numpy,scipy,PIL,lxml',
      'import sys',
      "sys.path.insert(0, r'" + backend.replace(/'/g, "''") + "')",
      'import main',
      'print("PACKAGED_PYTHON_IMPORTS_OK")',
    ].join(';')
    const r = spawnSync(py, ['-I', '-c', code], {
      cwd: backend,
      encoding: 'utf8',
      timeout: 120000,
      windowsHide: true,
      env: { ...process.env, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8' },
    })
    if (r.stdout) process.stdout.write(r.stdout)
    if (r.stderr) process.stderr.write(r.stderr)
    if (r.error) fail(`无法运行包内 Python: ${r.error.message}`)
    if (r.status !== 0) fail(`包内 Python 依赖/后端 import 失败，exit=${r.status}`)
  }
  console.log('[runtime-verify] PASS backend, python, offline ASR, watchdog, koffi, privacy exclusions')
  return true
}

if (require.main === module) {
  const appOutDir = process.argv[2]
  if (!appOutDir) fail('用法: node verify-packaged-runtime.cjs <win-unpacked-dir> [--no-python]')
  verifyPackagedRuntime(path.resolve(appOutDir), { pythonCheck: !process.argv.includes('--no-python') })
}

module.exports = { verifyPackagedRuntime }
