'use strict'

// 校验 electron-builder 产物确实包含可独立启动的后端，而不是只复制了源码。
// 只读取包内文件并运行包内 Python 的 import 检查；不读取/打印 .env 内容，不访问网络。
const fs = require('fs')
const os = require('os')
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
  const scanViolations = ({ ignorePycache = false } = {}) => {
    const found = []
    walk(backend, (full, ent) => {
      const rel = path.relative(backend, full)
      const parts = rel.split(path.sep)
      const inRuntime = parts[0] === 'python-runtime'
      if (ent.isDirectory()) {
        // python-runtime/Lib/site-packages 下的第三方包可能自带 tests；
        // 它们不是项目测试或训练数据，发布过滤时已统一排除。
        if (!inRuntime && forbiddenDirs.has(ent.name)) {
          // 自检后重扫时放过 __pycache__：运行包内 Python 的必然副产物，
          // 装到用户机器后程序自己也会生成，不是分发隐患。
          if (!(ignorePycache && ent.name === '__pycache__')) found.push(rel + '/')
        }
        if (inRuntime && ['training', '.venv', '.venv_broken_backup'].includes(ent.name)) {
          found.push(rel + '/')
        }
        return
      }
      const lower = ent.name.toLowerCase()
      if (forbiddenNames.has(ent.name) || /^\.env(?:\.|$)/i.test(ent.name) ||
          /\.(?:db|db-wal|db-shm|sqlite|sqlite3)$/i.test(lower) ||
          /(?:^|[\\/])\.env\./i.test(rel)) {
        found.push(rel)
      }
      if (parts.includes('models') && ent.name.endsWith('.zip')) found.push(rel)
    })
    return found
  }
  const violations = scanViolations()
  if (violations.length) fail(`包内包含不应分发的数据/开发文件: ${violations.slice(0, 12).join(', ')}`)

  const py = path.join(backend, 'python-runtime', 'python.exe')
  if (!fs.existsSync(py)) fail('缺少独立 Python 运行时 python-runtime/python.exe')
  if (pythonCheck) {
    const code = [
      'import fastapi,uvicorn,openai,dotenv,dateparser,borax,hassil',
      'import faster_whisper,vosk,numpy,scipy,PIL,lxml',
      // 「功能不当摆设」闸门：这些模块缺失时功能会静默降级成一句「读不了/找不到」，
      // 部署运行时曾因漏装 docx/fitz/pypdf 导致 PDF/Word 朗读失效（2026-12-29 修复）。
      'import pypdf,docx,pymupdf,pywinauto,rapidocr_onnxruntime,sherpa_onnx',
      // 记忆语义召回依赖 sqlite-vec；打包源曾漏拷 __init__.py/vec0.dll 只剩空目录，
      // 导致安装版语义召回静默失效、只剩字面匹配（2026-12-29 修复）。这里真加载 + 真算一次余弦。
      'import sqlite_vec,sqlite3,struct',
      'c=sqlite3.connect(":memory:");c.enable_load_extension(True);sqlite_vec.load(c);c.enable_load_extension(False);assert abs(c.execute("select vec_distance_cosine(?,?)",(struct.pack("2f",1.0,0.0),struct.pack("2f",1.0,0.0))).fetchone()[0])<1e-6,"sqlite_vec load failed"',
      'import sys',
      "sys.path.insert(0, r'" + backend.replace(/'/g, "''") + "')",
      'import offline_tts;assert offline_tts.model_files_ok(), "offline tts model files missing"',
      'import main',
      'print("PACKAGED_PYTHON_IMPORTS_OK")',
    ].join(';')
    // -B：自检不该往包里写字节码缓存（-I 会忽略 PYTHON* 环境变量，所以不能用
    // PYTHONDONTWRITEBYTECODE，只能用命令行开关）
    const r = spawnSync(py, ['-I', '-B', '-c', code], {
      cwd: backend,
      encoding: 'utf8',
      timeout: 120000,
      windowsHide: true,
      // import main 会顺手初始化 workflow 库；指到临时目录，别在包里留数据文件
      env: {
        ...process.env,
        PYTHONUTF8: '1',
        PYTHONIOENCODING: 'utf-8',
        // 自检不该往包里写任何东西：禁写字节码缓存，workflow 库指到临时目录
        PYTHONDONTWRITEBYTECODE: '1',
        WORKFLOW_DB_PATH: path.join(os.tmpdir(), 'sx-verify-workflows.db'),
      },
    })
    if (r.stdout) process.stdout.write(r.stdout)
    if (r.stderr) process.stderr.write(r.stderr)
    if (r.error) fail(`无法运行包内 Python: ${r.error.message}`)
    if (r.status !== 0) fail(`包内 Python 依赖/后端 import 失败，exit=${r.status}`)
    // 自检后再扫一遍：import 过程中新产生的数据文件同样不许进包
    const after = scanViolations({ ignorePycache: true })
    if (after.length) {
      fail(`包内 Python 自检产生了不应分发的数据/开发文件: ${after.slice(0, 12).join(', ')}`)
    }
  }
  console.log('[runtime-verify] PASS backend, python, offline ASR, 离线TTS(sherpa-onnx 模型齐全), 记忆向量(sqlite-vec 真加载+余弦), PDF/Word 朗读(pypdf/docx/pymupdf), 控件树(pywinauto), OCR(rapidocr), watchdog, koffi, privacy exclusions')
  return true
}

if (require.main === module) {
  const appOutDir = process.argv[2]
  if (!appOutDir) fail('用法: node verify-packaged-runtime.cjs <win-unpacked-dir> [--no-python]')
  verifyPackagedRuntime(path.resolve(appOutDir), { pythonCheck: !process.argv.includes('--no-python') })
}

module.exports = { verifyPackagedRuntime }
