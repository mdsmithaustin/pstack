#!/usr/bin/env node
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { createHash } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { executable, hostEnv } from './workshop/host.mjs'
import { pathToFileURL } from 'node:url'
import { isDeepStrictEqual } from 'node:util'

process.umask(0o077)

function buildPlan() {
  const source = path.join(import.meta.dirname, 'workshop')
  const hash = createHash('sha256').update(process.platform + process.arch + process.versions.modules)
  const grilling = fs.readFileSync(path.join(import.meta.dirname, '../references/grilling.md'))
  hash.update(grilling)
  const files = fs
    .readdirSync(source)
    .filter((f) => /\.(jsx|css|mjs|json|txt)$/.test(f))
    .sort()
  for (const file of files) hash.update(file).update(fs.readFileSync(path.join(source, file)))
  const base = process.env.XDG_CACHE_HOME || path.join(os.homedir(), '.cache')
  if (!path.isAbsolute(base)) throw Error('Use an absolute path for XDG_CACHE_HOME.')
  const root = path.join(base, 'pstack', 'workshop')
  const target = path.join(root, hash.digest('hex').slice(0, 24))
  return { source, files, grilling, root, target }
}

function cacheStat(file) {
  const stat = fs.lstatSync(file, { throwIfNoEntry: false })
  if (!stat) return
  if (stat.isSymbolicLink() || (process.getuid && (stat.uid !== process.getuid() || (stat.mode & 0o022))))
    throw Error(`Use a private cache. Check ownership, permissions and symlinks at ${file}.`)
  return stat
}

function inspectCache({ files, target }) {
  const root = path.dirname(target)
  const suite = path.dirname(root)
  for (const dir of [path.dirname(suite), suite, root, target]) {
    const stat = cacheStat(dir)
    if (!stat) return { status: 'not-prepared' }
    if (!stat.isDirectory()) throw Error(`Expected a private cache directory at ${dir}.`)
  }
  const required = [
    ...files.filter((name) => name.endsWith('.mjs')),
    'grilling.md',
    'assets/app.js',
    'assets/mermaid.min.js',
    'assets/NOTICE.txt',
    'editor/dist/cli.mjs',
    'editor/dist/client.mjs',
    'editor/dist/server.mjs',
    'editor/dist/chrome-client.js',
    'editor/dist/chrome.css',
    'node_modules/@toon-format/toon/dist/index.mjs',
    'node_modules/jsep/dist/jsep.js',
    'node_modules/zod/v4/index.js',
  ]
  const missing = required.filter((file) => {
    const parts = file.split('/')
    const name = parts.pop()
    let dir = target
    for (const part of parts) {
      dir = path.join(dir, part)
      if (!cacheStat(dir)?.isDirectory()) return true
    }
    const stat = cacheStat(path.join(dir, name))
    return !stat?.isFile() || !stat.size
  })
  return missing.length ? { status: 'incomplete', missing } : { status: 'ready' }
}

function readiness() {
  const plan = buildPlan()
  return {
    ...inspectCache(plan), cache: plan.target, node: process.version,
    mise: Boolean(executable('mise')), npm: Boolean(executable('npm')),
  }
}

function checkedCache(files, target) {
  const result = inspectCache({ files, target })
  if (result.status === 'incomplete')
    throw Error(`Workshop cache incomplete at ${target}. Check ${result.missing.join(', ')}.`)
  return result.status === 'ready'
}

function preparedCache() {
  const { files, target } = buildPlan()
  if (!checkedCache(files, target)) throw Error('Run workshop.mjs prepare before starting a visual workshop.')
  return target
}

function prepare() {
  const { source, files, grilling, root, target } = buildPlan()
  if (!checkedCache(files, target)) {
    fs.mkdirSync(root, { recursive: true })
    const tmp = fs.mkdtempSync(path.join(root, 'build-'))
    try {
      for (const file of files) fs.copyFileSync(path.join(source, file), path.join(tmp, file))
      fs.writeFileSync(path.join(tmp, 'grilling.md'), grilling)
      const opts = { cwd: tmp, stdio: ['ignore', 2, 2], env: hostEnv() }
      const mise = executable('mise')
      const installer = mise || executable('npm')
      if (!installer) throw Error('Preparation needs npm on PATH or available through mise.')
      const args = ['ci', '--ignore-scripts', '--prefer-offline', '--no-fund', '--no-audit']
      if (mise) args.unshift('exec', '--', 'npm')
      execFileSync(installer, args, {
        ...opts,
        env: {
          ...hostEnv('MISE_DATA_DIR', 'MISE_CONFIG_DIR', 'MISE_CACHE_DIR', 'NPM_CONFIG_CACHE', 'npm_config_cache'),
          MISE_AUTO_INSTALL: '0', MISE_EXEC_AUTO_INSTALL: '0',
        },
      })
      execFileSync(process.execPath, ['build.mjs'], opts)
      if (!checkedCache(files, tmp)) throw Error('Workshop build directory disappeared')
      try {
        fs.renameSync(tmp, target)
      } catch (err) {
        if (!checkedCache(files, target)) throw err
      }
    } finally {
      fs.rmSync(tmp, { recursive: true, force: true })
    }
  }
  return target
}
const [cmd, folder, ...args] = process.argv.slice(2)
try {
  if (+process.versions.node.split('.')[0] < 22) throw Error('Workshop needs Node 22 or later')
  if (cmd === 'readiness' && folder === undefined) console.log(JSON.stringify(readiness()))
  else if (cmd === 'prepare' && folder === undefined) console.log(prepare())
  else if (
    folder &&
    [
      'open',
      'reopen',
      'signal',
      'watch',
      'resolve',
      'ack',
      'pause',
      'next',
      'reply',
      'preview',
      'revise',
      'close',
      'status',
      'sync',
      'refresh',
      'export',
      'exchange',
    ].includes(cmd)
  ) {
    const root = preparedCache()
    const { run, checkPort, sessionOwner } = await import(pathToFileURL(path.join(root, 'session.mjs')))
    const { route, listener, launch, pause, checkHost } = await import(
      pathToFileURL(path.join(root, 'responder.mjs'))
    )
    const { arg, target, figma, investigation } = route(args)
    let plan
    if (investigation) {
      if (cmd !== 'open' || !arg || !target)
        throw Error('Use --investigation FILE when starting a new live workshop.')
      const { prepareInvestigation } = await import(pathToFileURL(path.join(root, 'investigation.mjs')))
      plan = prepareInvestigation(JSON.parse(fs.readFileSync(investigation, 'utf8')), target)
      checkHost(plan.target)
    }
    if (figma && !(cmd === 'open' && arg) && cmd !== 'sync')
      throw Error('Use --figma with a new workshop or sync')
    if (cmd === 'sync' && arg && figma) throw Error('Use sync DIR frame.json or sync DIR --figma Q1=URL')
    const dir = path.resolve(folder)
    const opening = cmd === 'open' || cmd === 'reopen'
    if (target && !opening) throw Error('Select the harness when opening the workshop')
    const savedReview = (cmd === 'open' && !arg) || cmd === 'reopen' || cmd === 'close'
    const { hasOutput, readOutput } = await import(pathToFileURL(path.join(root, 'publication.mjs')))
    const saved = savedReview && hasOutput(dir + '/state.json') && JSON.parse(readOutput(dir + '/state.json'))
    const wasLive = saved && await checkPort(dir, saved.port) && saved
    const stopping = cmd === 'pause' || cmd === 'close'
    const currentListener = stopping && listener(dir)
    const closingListener = cmd === 'close' && currentListener
    if (stopping && !currentListener && sessionOwner(dir + '/session.lock') === 'resume') {
      if (cmd === 'close') await checkPort(dir)
      throw Error(`Workshop is resuming. Retry ${cmd} after startup finishes.`)
    }
    if (cmd === 'pause') await pause(dir)
    const supervision = ['signal', 'watch', 'resolve', 'ack'].includes(cmd)
    function checkedListener(result) {
      if (result && target?.watchFigma && !result.figma) throw Error('Link a Figma frame before watching')
      const live = listener(dir)
      if (live && cmd !== 'status' && !supervision) {
        if (!opening || arg) throw Error('Pause the listener before taking over this session')
        if (target && Object.keys(target).some((key) => target[key] !== live[key]))
          throw Error('Pause the current listener before switching routes')
      }
      if (target && !live) checkHost(target)
      return live
    }
    let live = closingListener || checkedListener()
    async function pauseListener() {
      try {
        await pause(dir)
        live = checkedListener()
      } catch (error) {
        live = listener(dir)
        throw error
      }
    }
    function resumeListener(result) {
      const pauseFile = dir + '/pause'
      if (live && fs.statSync(pauseFile, { throwIfNoEntry: false })?.isFile() &&
          fs.readFileSync(pauseFile, 'utf8') === String(live.pid))
        throw Error('Workshop listener paused. Check status before retrying.')
      return checkedListener(result)
    }
    async function ensureListener(result, commit) {
      const current = resumeListener(result)
      if (target && !current) return launch(dir, target, result.investigator, commit)
      await commit?.(undefined, () => {
        if (!isDeepStrictEqual(listener(dir), current) || (current && fs.existsSync(dir + '/pause')))
          throw Error('Workshop listener changed. Check status before retrying.')
      })
      return current
    }
    let result
    if (cmd === 'status' || cmd === 'pause') {
      for (let attempt = 0; ; attempt++) {
        result = await run('status', dir, arg)
        const current = checkedListener()
        if (isDeepStrictEqual(current, live)) break
        if (attempt) throw Error('Workshop listener changed. Retry status.')
        live = current
      }
    } else {
      result = await run(cmd, dir, arg, figma, plan, {
        reuseListener: live && opening && resumeListener, ensureListener, wasLive,
        pauseListener: closingListener && pauseListener,
      })
    }
    if (cmd === 'signal') {
      if (result.event !== 'waiting') console.log('Workshop · ' + result.event)
      process.exit(0)
    }
    if (!opening) result.listener = live
    else if (cmd === 'open' && arg) result.listener = await ensureListener(result)
    console.log(JSON.stringify(result))
  } else
    throw Error(
      'Usage: node workshop.mjs readiness | prepare | open DIR [design.json] [--illustrate] [--investigation FILE] [--figma Q1=URL ...] [--watch-figma SECONDS] [--harness NAME --provider NAME --model ID --effort LEVEL] | signal|watch DIR [seconds] | resolve DIR finding.json | ack DIR receipt.json | pause DIR | next DIR [seconds] | preview|reply|revise DIR response.json | sync DIR [frame.json | --figma Q1=URL ...] | refresh DIR captures.json | export DIR DEST | exchange DIR [seconds] | status|reopen|close DIR',
    )
} catch (error) {
  console.error('Workshop: ' + error.message)
  process.exitCode = 1
}
