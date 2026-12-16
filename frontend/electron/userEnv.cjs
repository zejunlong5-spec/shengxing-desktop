'use strict'

const fs = require('fs')
const path = require('path')

function resolveBackendDir({ packaged, resourcesPath, projectRoot, env } = {}) {
  const explicit = String((env && env.VOICE_CALENDAR_BACKEND_DIR) || '').trim()
  if (explicit) return path.resolve(explicit)
  if (packaged && resourcesPath) return path.join(resourcesPath, 'calendar_backend')
  return path.join(projectRoot, 'calendar_backend')
}

function resolveBackendDbPath(env, userDataDir) {
  const explicit = String((env && env.DB_PATH) || '').trim()
  if (explicit) return path.resolve(explicit)
  return path.join(userDataDir, 'calendar.db')
}

function resolveBackendPort(env) {
  const raw = String((env && env.VOICE_CALENDAR_BACKEND_PORT) || '').trim()
  if (!raw) return 8000
  const port = Number(raw)
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error(`VOICE_CALENDAR_BACKEND_PORT 非法: ${raw}；必须是 1-65535 的整数`)
  }
  return port
}

function parseDotEnv(text) {
  const values = {}
  for (const rawLine of String(text || '').split(/\r?\n/)) {
    const line = rawLine.trim()
    if (!line || line.startsWith('#')) continue
    const match = line.match(/^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/)
    if (!match) continue
    let value = match[2].trim()
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
      value = value.slice(1, -1)
    } else {
      value = value.replace(/\s+#.*$/, '').trim()
    }
    values[match[1]] = value
  }
  return values
}

function loadUserBackendEnv(env, envPath, onLoad) {
  let text
  try { text = fs.readFileSync(envPath, 'utf8') } catch (_) { return env }
  const values = parseDotEnv(text)
  for (const [key, value] of Object.entries(values)) {
    if (env[key] !== undefined && env[key] !== '') continue
    env[key] = value
  }
  if (typeof onLoad === 'function') onLoad(envPath, Object.keys(values))
  return env
}

module.exports = { parseDotEnv, loadUserBackendEnv, resolveBackendDir, resolveBackendDbPath, resolveBackendPort }
