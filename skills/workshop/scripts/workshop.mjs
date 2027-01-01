#!/usr/bin/env node
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { createHash } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { gunzipSync } from 'node:zlib'
import { pathToFileURL } from 'node:url'

process.umask(0o077)

const releases = {
  'darwin-arm64': {
    url: 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-macos-arm64-3c3cbe215/pstack-workshop-darwin-arm64.tar.gz',
    digest: 'b6b8ad062520bb38eea93ea238a68ca8bea0b1c28c858f101a153a5d71717180',
  },
  'linux-x64': {
    url: 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-linux-x64-3c3cbe215/pstack-workshop-linux-x64.tar.gz',
    digest: '92e323def135d36e77cabe17061fb63a6932de265a0a73be0a11475a79c9ac47',
  },
  'linux-arm64': {
    url: 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-linux-arm64-ad4a35999/pstack-workshop-linux-arm64.tar.gz',
    digest: '749ddef0f5ae9b11940401b11d8c337661da6c0b0661e2bbeb5baa3ec95c2c65',
  },
}
const source = {
  url: 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-source-3c3cbe215/pstack-builds-3c3cbe215.tar.gz',
  revision: '3c3cbe2150e0b247cc015bebbf9b8db6b5479dd6',
  digest: '41228b2a5571403af8c9ac412ea1c0b612fd4218007357de0fa54fef881b3b75',
}
const methodPath = path.join(import.meta.dirname, '../references/grilling.md')

const folders = (process.env.PATH || '').split(path.delimiter).filter(path.isAbsolute)

function executable(name) {
  const filename = process.platform === 'win32' ? name + (name === 'npm' ? '.cmd' : '.exe') : name
  for (const folder of folders) {
    const file = path.join(folder, filename)
    try {
      fs.accessSync(file, fs.constants.X_OK)
      if (fs.statSync(file).isFile()) return file
    } catch (error) {
      if (!['ENOENT', 'EACCES', 'ENOTDIR'].includes(error.code)) throw error
    }
  }
}

const envKeys = [
  'HOME', 'USER', 'LANG', 'LC_ALL', 'TMPDIR', 'TEMP', 'TMP', 'SystemRoot', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA',
  'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME', 'XDG_STATE_HOME',
  'HTTPS_PROXY', 'HTTP_PROXY', 'NO_PROXY', 'https_proxy', 'http_proxy', 'no_proxy',
  'NODE_EXTRA_CA_CERTS', 'SSL_CERT_FILE', 'SSL_CERT_DIR',
]

function hostEnv(...keys) {
  const env = { PATH: folders.join(path.delimiter) }
  for (const key of [...envKeys, ...keys]) {
    if (process.env[key] !== undefined) env[key] = process.env[key]
  }
  return env
}

function buildPlan(archive) {
  fs.accessSync(methodPath, fs.constants.R_OK)
  const base = process.env.XDG_CACHE_HOME || path.join(os.homedir(), '.cache')
  if (!path.isAbsolute(base)) throw Error('Use an absolute path for XDG_CACHE_HOME.')
  const root = path.join(base, 'pstack', 'workshop')
  const platform = process.platform + '-' + process.arch
  const release = process.version === 'v26.13.1' && releases[platform]
  if (archive && !release)
    throw Error('This Workshop release requires native Node 26.13.1 on Apple silicon, Linux x64 or Linux ARM64.')
  const key = release ? 'prebuilt-' + release.digest : `source-${platform}-${process.versions.modules}-${source.digest}`
  return { root, release, target: path.join(root, key) }
}

function cacheStat(file) {
  const stat = fs.lstatSync(file, { throwIfNoEntry: false })
  if (!stat) return
  if (stat.isSymbolicLink() || (process.getuid && (stat.uid !== process.getuid() || (stat.mode & 0o022))))
    throw Error(`Use a private cache. Check ownership, permissions and symlinks at ${file}.`)
  return stat
}

function inspectCache({ target }) {
  const root = path.dirname(target)
  const suite = path.dirname(root)
  for (const dir of [path.dirname(suite), suite, root, target]) {
    const stat = cacheStat(dir)
    if (!stat) return { status: 'not-prepared' }
    if (!stat.isDirectory()) throw Error(`Expected a private cache directory at ${dir}.`)
  }
  const missing = [
    'bridge.mjs', 'brief.css', 'brief.mjs', 'canvas.css', 'cli.mjs', 'compare.mjs', 'comparison.css',
    'delivery.mjs', 'experiment.mjs', 'fields.mjs', 'figma-canvas.mjs', 'figma-client.mjs',
    'figma-content.mjs', 'figma.mjs', 'focused.mjs', 'grilling.mjs', 'host.mjs', 'ideas.css', 'ideas.mjs',
    'illustrations.mjs', 'investigation.mjs', 'model.mjs', 'modules.mjs', 'native-figma.mjs',
    'palette.mjs', 'patches.mjs', 'player.mjs', 'policy.mjs', 'polls.mjs', 'rebase.mjs', 'reconcile.mjs',
    'recovery.mjs', 'responder.mjs', 'scenario.mjs', 'sections.mjs', 'sequence.mjs', 'session.mjs',
    'simulation.mjs', 'snapshots.mjs', 'style.css', 'subjects.mjs', 'walkthrough.css', 'walkthrough.mjs',
    'node_modules/@toon-format/toon/package.json',
    'node_modules/jsep/package.json',
    'node_modules/zod/package.json',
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

function buildSource(tmp) {
  fs.writeFileSync(path.join(tmp, 'grilling.md'), fs.readFileSync(methodPath))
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

async function download(release) {
  try {
    const response = await fetch((release || source).url)
    if (!response.ok) throw Error(`HTTP ${response.status}`)
    return Buffer.from(await response.arrayBuffer())
  } catch (error) {
    if (!release) throw Error(`Workshop source download failed (${error.message}).`)
    throw Error(`Workshop release download failed (${error.message}). Retry or use prepare --prebuilt ARCHIVE.`)
  }
}

async function prepare(archive) {
  const plan = buildPlan(archive)
  const { root, target, release } = plan
  const ready = checkedCache(plan)
  if (ready && !archive) return target
  const bytes = archive ? fs.readFileSync(archive) : await download(release)
  if (createHash('sha256').update(bytes).digest('hex') !== (release || source).digest)
    throw Error('Workshop archive SHA-256 mismatch.')
  if (ready) return target
  fs.mkdirSync(root, { recursive: true })
  const tmp = fs.mkdtempSync(path.join(root, 'build-'))
  try {
    const tar = process.platform === 'win32' ? executable('tar') : '/usr/bin/tar'
    const folder = release ? 'pstack-workshop/runtime' : `pstack-builds-${source.revision}/workshop/app`
    execFileSync(tar, ['-xf', '-', '--no-same-owner', '--no-same-permissions', '--strip-components', release ? '2' : '3', folder], {
      cwd: tmp, input: gunzipSync(bytes), env: hostEnv(),
    })
    if (!release) buildSource(tmp)
    if (!checkedCache({ ...plan, target: tmp })) throw Error('Workshop build directory disappeared')
    try {
      fs.renameSync(tmp, target)
    } catch (err) {
      if (!checkedCache(plan)) throw err
    }
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
  return target
}

const [cmd, folder, ...args] = process.argv.slice(2)
try {
  const [major, minor] = process.versions.node.split('.').map(Number)
  if (major < 24 || (major === 24 && minor < 11)) throw Error('Workshop needs Node 24.11.0 or later')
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
    const { dispatch } = await import(pathToFileURL(path.join(root, 'cli.mjs')))
    await dispatch(cmd, folder, args, methodPath)
  } else
    throw Error(
      'Usage: node workshop.mjs readiness | prepare [--prebuilt ARCHIVE] | open DIR [design.json] [--illustrate] [--investigation FILE] [--figma Q1=URL ...] [--watch-figma SECONDS] [--harness NAME --provider NAME --model ID --effort LEVEL] | signal|watch DIR [seconds] | resolve DIR finding.json | ack DIR receipt.json | pause DIR | next DIR [seconds] | preview|reply|revise DIR response.json | sync DIR [frame.json | --figma Q1=URL ...] | refresh DIR captures.json | export DIR DEST | exchange DIR [seconds] | status|reopen|close DIR',
    )
} catch (error) {
  console.error('Workshop: ' + error.message)
  process.exitCode = 1
}
