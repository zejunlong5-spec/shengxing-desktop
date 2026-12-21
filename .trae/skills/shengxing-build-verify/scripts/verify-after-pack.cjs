'use strict'

/*
 * electron-builder afterPack gate.
 * Fails the build when app.asar contains stale/different renderer files or
 * lacks the layout/chat regression fixes. Set SX_SKIP_FRONTEND_VERIFY=1 only
 * for an explicitly intentional legacy/debug build.
 */

const path = require('path')
const { spawnSync } = require('child_process')

module.exports = async function verifyAfterPack(context) {
  if (process.env.SX_SKIP_FRONTEND_VERIFY === '1') {
    console.warn('[frontend-verify] skipped because SX_SKIP_FRONTEND_VERIFY=1')
    return
  }

  const projectDir = context.packager.info.projectDir
  const asar = path.join(context.appOutDir, 'resources', 'app.asar')
  const verifier = path.join(__dirname, 'verify-frontend-artifacts.cjs')
  const asarModule = path.join(projectDir, 'node_modules', '@electron', 'asar')
  const args = [
    verifier,
    '--asar', asar,
    '--source-frontend', projectDir,
    '--require-fresh-dist',
    '--asar-module', asarModule,
  ]

  console.log('[frontend-verify] checking packed renderer:', asar)
  const result = spawnSync(process.execPath, args, {
    cwd: projectDir,
    encoding: 'utf8',
    env: process.env,
  })
  if (result.stdout) process.stdout.write(result.stdout)
  if (result.stderr) process.stderr.write(result.stderr)

  if (result.error) {
    throw new Error(`[frontend-verify] failed to start verifier: ${result.error.message}`)
  }
  if (result.status !== 0) {
    throw new Error('[frontend-verify] packaged renderer verification failed; refusing to finish the build. Rebuild frontend with vite before packaging.')
  }
  console.log('[frontend-verify] PASS')
  const { verifyPackagedRuntime } = require('./verify-packaged-runtime.cjs')
  verifyPackagedRuntime(context.appOutDir)
}
