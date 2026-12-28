#!/usr/bin/env node
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { createHash } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { gunzipSync } from 'node:zlib'
import { executable, hostEnv } from './workshop/host.mjs'
import { pathToFileURL } from 'node:url'

process.umask(0o077)

const releases = {
  'darwin-arm64': {
    key: '85a567f9fa12b876945516d1',
    url: 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-macos-arm64-f031207a2/pstack-workshop-darwin-arm64.tar.gz',
    digest: '998d3ecdf765a96a827eea347281b393c8c961abcbbb672cb77b53c6d454bfc6',
  },
  'linux-x64': {
    key: 'ccc8245086de533e0e218ff7',
    url: 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-linux-x64-7166bb68b/pstack-workshop-linux-x64.tar.gz',
    digest: '6a6b8899a7934cdbe0993592f4de3269583d7b036a6808f9670a70dd59fafdd5',
    lavish: '0.1.100',
  },
}
const retained = 'https://github.com/mdsmithaustin/pstack-builds/releases/download/'

function buildPlan(archive) {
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
  const key = hash.digest('hex').slice(0, 24)
  const modules = files.filter((file) => file.endsWith('.mjs'))
  const release = process.version === 'v26.13.1' ? releases[process.platform + '-' + process.arch] : undefined
  if (release?.key === key) {
    const required = [
      ...modules.filter((file) => file !== 'build.mjs'),
      ...files.filter((file) => file.endsWith('.css')),
      'node_modules/@toon-format/toon/package.json',
      'node_modules/jsep/package.json',
      'node_modules/zod/package.json',
    ]
    return { root, release, target: path.join(root, 'prebuilt-' + release.digest), required }
  }
  if (archive || release) {
    const lavish = JSON.parse(fs.readFileSync(path.join(source, 'package.json'))).dependencies['lavish-axi']
    let developer = lavish.startsWith('file:')
    if (!developer && release?.lavish) {
      const locked = JSON.parse(fs.readFileSync(path.join(source, 'package-lock.json'))).packages['node_modules/lavish-axi']
      developer = locked.resolved.startsWith(retained) || (lavish !== release.lavish && lavish === locked.version)
    }
    if (archive || !developer)
      throw Error('This Workshop release requires the matching skill and native Node 26.13.1 on Apple silicon or Linux x64.')
  }
  return { source, files, grilling, root, required: modules, target: path.join(root, key) }
}

function cacheStat(file) {
  const stat = fs.lstatSync(file, { throwIfNoEntry: false })
  if (!stat) return
  if (stat.isSymbolicLink() || (process.getuid && (stat.uid !== process.getuid() || (stat.mode & 0o022))))
    throw Error(`Use a private cache. Check ownership, permissions and symlinks at ${file}.`)
  return stat
}

function inspectCache({ required, target }) {
  const root = path.dirname(target)
  const suite = path.dirname(root)
  for (const dir of [path.dirname(suite), suite, root, target]) {
    const stat = cacheStat(dir)
    if (!stat) return { status: 'not-prepared' }
    if (!stat.isDirectory()) throw Error(`Expected a private cache directory at ${dir}.`)
  }
  const missing = [
    ...required,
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
  ].filter((file) => {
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

function checkedCache(plan) {
  const result = inspectCache(plan)
  if (result.status === 'incomplete')
    throw Error(`Workshop cache incomplete at ${plan.target}. Check ${result.missing.join(', ')}.`)
  return result.status === 'ready'
}

function preparedCache() {
  const plan = buildPlan()
  if (!checkedCache(plan)) throw Error('Run workshop.mjs prepare before starting a visual workshop.')
  return plan.target
}

function buildSource({ source, files, grilling }, tmp) {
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
}

async function downloadRelease({ url }) {
  try {
    const response = await fetch(url)
    if (!response.ok) throw Error(`HTTP ${response.status}`)
    return Buffer.from(await response.arrayBuffer())
  } catch (error) {
    throw Error(`Workshop release download failed (${error.message}). Retry or use prepare --prebuilt ARCHIVE.`)
  }
}

async function prepare(archive) {
  const plan = buildPlan(archive)
  const ready = checkedCache(plan)
  if (ready && !archive) return plan.target
  let bytes
  if (plan.release) {
    bytes = archive ? fs.readFileSync(archive) : await downloadRelease(plan.release)
    if (createHash('sha256').update(bytes).digest('hex') !== plan.release.digest)
      throw Error('Workshop archive SHA-256 mismatch. Use prepare --prebuilt ARCHIVE with the pinned release for this platform.')
  }
  if (!ready) populate(plan, bytes)
  return plan.target
}

function populate(plan, bytes) {
  const { root, target } = plan
  fs.mkdirSync(root, { recursive: true })
  const tmp = fs.mkdtempSync(path.join(root, 'build-'))
  try {
    if (bytes) {
      execFileSync('/usr/bin/tar', ['-xf', '-', '--strip-components', '2', 'pstack-workshop/runtime'], {
        cwd: tmp, input: gunzipSync(bytes), env: hostEnv(),
      })
    } else buildSource(plan, tmp)
    if (!checkedCache({ ...plan, target: tmp })) throw Error('Workshop build directory disappeared')
    try {
      fs.renameSync(tmp, target)
    } catch (err) {
      if (!checkedCache(plan)) throw err
    }
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
}

const [cmd, folder, ...args] = process.argv.slice(2)
try {
  if (+process.versions.node.split('.')[0] < 22) throw Error('Workshop needs Node 22 or later')
  if (cmd === 'readiness' && folder === undefined) console.log(JSON.stringify(readiness()))
  else if (cmd === 'prepare' && folder === undefined) console.log(await prepare())
  else if (cmd === 'prepare' && folder === '--prebuilt' && args.length === 1 && args[0]) console.log(await prepare(args[0]))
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
    result.listener = live || (opening && target ? await launch(dir, target, result.investigator) : null)
    console.log(JSON.stringify(result))
  } else
    throw Error(
      'Usage: node workshop.mjs readiness | prepare [--prebuilt ARCHIVE] | open DIR [design.json] [--illustrate] [--investigation FILE] [--figma Q1=URL ...] [--watch-figma SECONDS] [--harness NAME --provider NAME --model ID --effort LEVEL] | signal|watch DIR [seconds] | resolve DIR finding.json | ack DIR receipt.json | pause DIR | next DIR [seconds] | preview|reply|revise DIR response.json | sync DIR [frame.json | --figma Q1=URL ...] | refresh DIR captures.json | export DIR DEST | exchange DIR [seconds] | status|reopen|close DIR',
    )
} catch (error) {
  console.error('Workshop: ' + error.message)
  process.exitCode = 1
}
