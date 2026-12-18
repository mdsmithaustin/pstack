#!/usr/bin/env node
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { createHash } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { pathToFileURL } from 'node:url'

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
  const root = path.resolve(
    process.env.XDG_CACHE_HOME || path.join(os.homedir(), '.cache'),
    'pstack',
    'workshop',
  )
  const target = path.join(root, hash.digest('hex').slice(0, 24))
  return { source, files, grilling, root, target }
}

function inspectCache({ files, target }) {
  const dir = fs.lstatSync(target, { throwIfNoEntry: false })
  if (!dir) return { status: 'not-prepared' }
  if (!dir.isDirectory()) return { status: 'incomplete', missing: ['cache directory'] }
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
    const stat = fs.statSync(path.join(target, file), { throwIfNoEntry: false })
    return !stat?.isFile() || !stat.size
  })
  return missing.length ? { status: 'incomplete', missing } : { status: 'ready' }
}

function readiness() {
  const plan = buildPlan()
  const npm = (process.env.PATH || '').split(path.delimiter).some((dir) => {
    if (!dir) return false
    const file = path.join(dir, process.platform === 'win32' ? 'npm.cmd' : 'npm')
    try {
      fs.accessSync(file, fs.constants.X_OK)
      return fs.statSync(file).isFile()
    } catch {
      return false
    }
  })
  return { ...inspectCache(plan), cache: plan.target, node: process.version, npm }
}

function checkedCache(files, target) {
  const result = inspectCache({ files, target })
  if (result.status === 'incomplete')
    throw Error(`Workshop cache incomplete at ${target}. Check ${result.missing.join(', ')}.`)
  return result.status === 'ready'
}

function prepare() {
  const { source, files, grilling, root, target } = buildPlan()
  if (!checkedCache(files, target)) {
    fs.mkdirSync(root, { recursive: true })
    const tmp = fs.mkdtempSync(path.join(root, 'build-'))
    try {
      for (const file of files) fs.copyFileSync(path.join(source, file), path.join(tmp, file))
      fs.writeFileSync(path.join(tmp, 'grilling.md'), grilling)
      const opts = { cwd: tmp, stdio: ['ignore', 2, 2] }
      execFileSync('npm', ['ci', '--ignore-scripts', '--prefer-offline', '--no-fund', '--no-audit'], opts)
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
  if (cmd === 'readiness' && !folder) console.log(JSON.stringify(readiness()))
  else if (cmd === 'prepare') console.log(prepare())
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
    const root = prepare()
    const { run } = await import(pathToFileURL(path.join(root, 'session.mjs')))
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
    if (['close', 'pause'].includes(cmd)) await pause(dir)
    const live = listener(dir)
    const supervision = ['signal', 'watch', 'resolve', 'ack'].includes(cmd)
    if (live && cmd !== 'status' && !supervision) {
      if (!opening || arg) throw Error('Pause the listener before taking over this session')
      if (target && Object.keys(target).some((key) => target[key] !== live[key]))
        throw Error('Pause the current listener before switching routes')
    }
    if (opening && target && !live) checkHost(target)
    const result = await run(
      cmd === 'pause' || (live && !supervision) ? 'status' : cmd,
      dir,
      arg,
      figma,
      plan,
    )
    if (cmd === 'signal') {
      if (result.event !== 'waiting') console.log('Workshop · ' + result.event)
      process.exit(0)
    }
    if (target?.watchFigma && !result.figma) throw Error('Link a Figma frame before watching')
    result.listener = live || (opening && target ? await launch(dir, target) : null)
    console.log(JSON.stringify(result))
  } else
    throw Error(
      'Usage: node workshop.mjs readiness | prepare | open DIR [design.json] [--illustrate] [--investigation FILE] [--figma Q1=URL ...] [--watch-figma SECONDS] [--harness NAME --provider NAME --model ID --effort LEVEL] | signal|watch DIR [seconds] | resolve DIR finding.json | ack DIR receipt.json | pause DIR | next DIR [seconds] | preview|reply|revise DIR response.json | sync DIR [frame.json | --figma Q1=URL ...] | refresh DIR captures.json | export DIR DEST | exchange DIR [seconds] | status|reopen|close DIR',
    )
} catch (error) {
  console.error('Workshop: ' + error.message)
  process.exitCode = 1
}
