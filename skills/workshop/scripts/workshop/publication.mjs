import fs from 'node:fs'
import path from 'node:path'
import { randomUUID } from 'node:crypto'

const savedState = staging => path.join(path.dirname(staging), 'state.json')

export function publicationVersion(staging) {
  const current = path.join(staging, 'current')
  try {
    const marker = fs.lstatSync(current, { bigint: true })
    if (marker.isSymbolicLink()) return fs.readlinkSync(current)
    if (!marker.isFile()) return
    const saved = fs.lstatSync(savedState(staging), stat)
    if (!saved) return 'old'
    return marker.dev === saved.dev && marker.ino === saved.ino ? 'new' : 'old'
  } catch (error) {
    if (error.code !== 'ENOENT') throw error
  }
}

export const runtimeFiles = ['app.js', 'mermaid.min.js', 'NOTICE.txt']
export const publicationFiles = ['state.json', 'brief.md', 'poteto.md', 'current.json', 'handoff.md',
  'proposal.md', 'site/walkthrough.html', 'site/snapshot.json', 'site/index.html', ...runtimeFiles.map(name => path.join('site', name))]

export class ReviewChanged extends Error {
  constructor(file) {
    super('Review changed at ' + file + '. Retry this command.')
  }
}

const stat = { bigint: true, throwIfNoEntry: false }
export const recoveryId = /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const roundFile = /^r\d+(?:-review)?\.json$/

export function preparationId(folder, destination = folder) {
  const entry = fs.lstatSync(folder, stat)
  if (entry?.isDirectory()) return JSON.stringify([destination, String(entry.dev), String(entry.ino)])
}

export function verifyPreparation(staging, assets, allowMissing = false, destination = staging) {
  const preparing = path.join(staging, 'preparing')
  if (!fs.lstatSync(preparing, stat)?.isFile() || fs.readFileSync(preparing, 'utf8') !== preparationId(staging, destination))
    throw new ReviewChanged(staging)
  const marker = path.join(staging, 'site-owner')
  if (allowMissing) {
    const folder = path.join(path.dirname(destination), 'site', path.basename(destination))
    const owner = preparationId(path.join(staging, 'assets'), folder) ?? (assets && preparationId(assets))
    if (owner) for (const file of [marker, marker + '.new']) {
      const entry = fs.lstatSync(file, stat)
      if (entry && (!entry.isFile() || !fs.readFileSync(file).equals(Buffer.from(owner).subarray(0, Number(entry.size)))))
        throw new ReviewChanged(file)
    }
  }
  if (!assets) return
  if (allowMissing && !fs.lstatSync(assets, stat)) return false
  if (!fs.lstatSync(marker, stat)?.isFile() || fs.readFileSync(marker, 'utf8') !== preparationId(assets))
    throw new ReviewChanged(assets)
  return true
}

export function verifyPublicationLinks(folder, staging = folder) {
  const current = fs.lstatSync(path.join(folder, 'current'), stat)
  for (const name of ['current', 'publish']) {
    const file = path.join(folder, name)
    const entry = name === 'current' ? current : fs.lstatSync(file, stat)
    if (!entry) continue
    if (current && current.isSymbolicLink() !== entry.isSymbolicLink()) throw new ReviewChanged(file)
    if (entry.isSymbolicLink()) {
      const target = path.resolve(folder, fs.readlinkSync(file))
      if (target !== path.join(folder, 'new') && !(name === 'current' && target === path.join(folder, 'old')))
        throw new ReviewChanged(file)
    } else {
      const identity = fs.lstatSync(path.join(folder, 'new', 'state.json'), stat)
      if (!identity?.isFile()) throw new ReviewChanged(file)
      verifyEntry(file, { identity })
    }
  }
  for (const version of ['old', 'new']) {
    const root = path.join(folder, version)
    const entry = fs.lstatSync(root, stat)
    if (!entry) continue
    if (!entry.isDirectory()) throw new ReviewChanged(root)
    for (const name of ['site', 'assets']) {
      const file = path.join(root, name)
      const link = fs.lstatSync(file, stat)
      if (!link || (name === 'site' && link.isDirectory())) continue
      const target = path.join(path.dirname(staging), 'site', path.basename(staging), version)
      if (!link.isSymbolicLink() || path.resolve(root, fs.readlinkSync(file)) !== target) throw new ReviewChanged(file)
    }
  }
}

export function verifyEntry(file, original) {
  const entry = fs.lstatSync(file, stat)
  if (!entry || entry.dev !== original.identity.dev || entry.ino !== original.identity.ino ||
      (original.target !== undefined && (!entry.isSymbolicLink() || path.resolve(path.dirname(file), fs.readlinkSync(file)) !== original.target)) ||
      (original.bytes && !fs.readFileSync(file).equals(original.bytes))) throw new ReviewChanged(file)
}

export function writeOwned(fd, file, data) {
  const identity = fs.fstatSync(fd, { bigint: true })
  const bytes = Buffer.from(data)
  let written = 0
  try {
    while (written < bytes.length) {
      const count = fs.writeSync(fd, bytes.subarray(written))
      if (!count) throw Error('Incomplete write')
      written += count
    }
  } catch (error) {
    verifyEntry(file, { identity, bytes: bytes.subarray(0, written) })
    fs.unlinkSync(file)
    throw error
  }
  verifyEntry(file, { identity, bytes })
  return { identity, bytes }
}

export function writeExclusive(file, data, mode) {
  const fd = fs.openSync(file, 'wx', mode)
  try {
    return writeOwned(fd, file, data)
  } finally {
    fs.closeSync(fd)
  }
}

function linkEntry(from, dest) {
  if (fs.lstatSync(from).isSymbolicLink()) fs.symlinkSync(fs.readlinkSync(from), dest)
  else fs.linkSync(from, dest)
}

function* displacements(dir) {
  const lock = fs.lstatSync(path.join(dir, 'session.lock'), stat)
  if (!lock?.isFile() || lock.nlink === 1n) return
  for (const entry of fs.readdirSync(dir)) {
    const match = /^session\.lock\.displaced-([^.]+)\.(\d+)\.(\d+)\.(.+)$/.exec(entry)
    if (!match || !recoveryId.test(match[1])) continue
    const [, id, dev, ino, base] = match
    const name = roundFile.test(base) ? base : publicationFiles.find(file => path.basename(file) === base)
    const owner = path.join(dir, entry)
    const witness = fs.lstatSync(owner, stat)
    if (!name || witness?.dev !== lock.dev || witness.ino !== lock.ino) continue
    const dest = path.join(dir, name)
    const claimed = dest + '.displaced-' + id
    const actual = fs.lstatSync(claimed, stat)
    if (actual && (String(actual.dev) !== dev || String(actual.ino) !== ino)) throw new ReviewChanged(dest)
    yield { dest, claimed: actual && claimed, identity: actual, owner }
  }
}

export function hasDisplacement(dir) {
  return !displacements(dir).next().done
}

export function recoverOutputs(dir) {
  const retained = [...displacements(dir)]
  for (const { dest, claimed, identity } of retained) {
    if (!claimed) continue
    if (!fs.lstatSync(dest, stat)) linkEntry(claimed, dest)
    else if (!identity.isSymbolicLink()) continue
    verifyEntry(claimed, { identity })
    fs.unlinkSync(claimed)
  }
  return retained.map(entry => entry.owner)
}

export function readOutput(file) {
  try {
    return fs.readFileSync(file, 'utf8')
  } catch (error) {
    if (error.code !== 'ENOENT') throw error
    const folder = path.dirname(file)
    const dir = publicationFiles.includes(path.basename(file)) ? folder : path.dirname(folder)
    if (!publicationFiles.includes(path.relative(dir, file))) throw error
    for (const { dest, claimed } of displacements(dir)) {
      if (dest !== path.normalize(file) || !claimed) continue
      try {
        return fs.readFileSync(claimed, 'utf8')
      } catch (moved) {
        if (moved.code !== 'ENOENT') throw moved
      }
    }
    return fs.readFileSync(file, 'utf8')
  }
}

export function hasOutput(file) {
  if (fs.existsSync(file)) return true
  try {
    readOutput(file)
    return true
  } catch (error) {
    if (error.code !== 'ENOENT') throw error
    return false
  }
}

export function installOutput(from, dest, original, incoming, beforeLink) {
  function install() {
    verifyEntry(from, incoming)
    beforeLink?.()
    linkEntry(from, dest)
    try {
      verifyEntry(from, incoming)
      if (incoming.target !== undefined) {
        if (!fs.lstatSync(dest).isSymbolicLink() || path.resolve(path.dirname(dest), fs.readlinkSync(dest)) !== incoming.target) throw new ReviewChanged(dest)
      } else verifyEntry(dest, incoming)
    } catch (error) {
      const entry = fs.lstatSync(dest, stat)
      const source = fs.lstatSync(from, stat)
      if (entry && entry.dev === source?.dev && entry.ino === source.ino) fs.unlinkSync(dest)
      else if (entry && original) fs.renameSync(dest, dest + '.displaced-' + randomUUID())
      throw error
    }
  }
  if (!original) {
    try {
      return install()
    } catch (error) {
      if (error.code === 'EEXIST') throw new ReviewChanged(dest)
      throw error
    }
  }
  const base = path.basename(dest)
  const folder = path.dirname(dest)
  const dir = publicationFiles.includes(base) || roundFile.test(base) ? folder : path.dirname(folder)
  const id = randomUUID()
  const claimed = dest + '.displaced-' + id
  const { dev, ino } = original.identity
  const lock = path.join(dir, 'session.lock')
  const owner = lock + `.displaced-${id}.${dev}.${ino}.${base}`
  const witness = fs.lstatSync(lock, { bigint: true })
  fs.linkSync(lock, owner)
  try {
    fs.renameSync(dest, claimed)
    try {
      verifyEntry(claimed, original)
      if (from) install()
    } catch (error) {
      try {
        const restored = fs.lstatSync(claimed, { bigint: true })
        linkEntry(claimed, dest)
        verifyEntry(claimed, { identity: restored })
        if (!restored.isSymbolicLink()) verifyEntry(dest, { identity: restored })
      } catch {
        throw new ReviewChanged(dest + ' (preserved ' + claimed + ')')
      }
      fs.unlinkSync(claimed)
      if (error instanceof ReviewChanged) throw new ReviewChanged(dest)
      throw error
    }
    verifyEntry(claimed, original)
    fs.unlinkSync(claimed)
  } catch (error) {
    if (error.code === 'EEXIST' || error.code === 'ENOENT') throw new ReviewChanged(dest)
    throw error
  } finally {
    const displaced = fs.lstatSync(claimed, stat)
    if (!displaced || ((displaced.dev !== dev || displaced.ino !== ino) && fs.lstatSync(dest, stat))) {
      verifyEntry(owner, { identity: witness })
      fs.unlinkSync(owner)
    }
  }
}

export function checkOriginal(staging, name, dest, linked = false) {
  const previous = fs.statSync(path.join(staging, 'old', name), stat)
  const entry = fs.lstatSync(dest, stat)
  if (linked && !entry?.isSymbolicLink()) throw new ReviewChanged(dest)
  const actual = linked ? fs.statSync(dest, stat) : entry
  if (actual?.dev !== previous?.dev || actual?.ino !== previous?.ino) throw new ReviewChanged(dest)
  if (!actual) return
  const original = path.join(staging, 'original', name)
  const bytes = fs.readFileSync(original)
  if (!actual.isFile() || !fs.readFileSync(dest).equals(bytes)) throw new ReviewChanged(dest)
  return { identity: actual, bytes }
}

export function verifyOutputs(staging, version, complete = false, assets, matchesSaved) {
  const references = version === 'old' ? 'original' : 'expected'
  let saved
  for (const name of publicationFiles) {
    const file = assets && name.startsWith('site/') && !fs.lstatSync(path.join(staging, version, 'site'), stat)
      ? path.join(assets, version, path.basename(name)) : path.join(staging, version, name)
    const entry = fs.lstatSync(file, stat)
    const reference = path.join(staging, references, name)
    const expected = fs.lstatSync(reference, stat)
    const temporary = file + '.new'
    const partial = fs.lstatSync(temporary, stat)
    if (partial && (complete || (entry && (partial.dev !== entry.dev || partial.ino !== entry.ino)) ||
        !partial.isFile() || !expected?.isFile() ||
        (partial.dev === expected.dev && partial.ino === expected.ino) ||
        !fs.readFileSync(temporary).equals(fs.readFileSync(reference).subarray(0, Number(partial.size)))))
      throw new ReviewChanged(temporary)
    if (matchesSaved && name === 'state.json' && !expected) throw new ReviewChanged(reference)
    if (!entry && (!complete || !expected)) continue
    if ((entry && !entry.isFile()) || (expected && !expected.isFile()) ||
        (entry && expected && entry.dev === expected.dev && entry.ino === expected.ino))
      throw new ReviewChanged(file)
    const bytes = expected && fs.readFileSync(reference)
    if (entry && bytes && fs.readFileSync(file).equals(bytes)) {
      if (name === 'state.json') saved = bytes
      continue
    }
    if (!matchesSaved || !matchesSaved(name, bytes, saved)) throw new ReviewChanged(file)
  }
}

export function switchPublication(staging, from = path.join(staging, 'publish'), beforeLink) {
  const linked = fs.lstatSync(from).isSymbolicLink()
  verifyPreparation(staging, linked && path.join(path.dirname(staging), 'site', path.basename(staging)))
  verifyPublicationLinks(staging)
  let state
  for (const name of publicationFiles) {
    if (!fs.existsSync(path.join(staging, 'original', name)) && !fs.existsSync(path.join(staging, 'expected', name))) continue
    const dest = path.join(path.dirname(staging), name)
    const original = checkOriginal(staging, name, dest, linked)
    if (name === 'state.json') state = original
  }
  verifyOutputs(staging, 'new', true)
  if (linked) return fs.renameSync(from, path.join(staging, 'current'))
  try {
    installOutput(from, savedState(staging), state, {
      identity: fs.lstatSync(path.join(staging, 'new', 'state.json'), { bigint: true }),
      bytes: fs.readFileSync(path.join(staging, 'expected', 'state.json')),
    }, beforeLink)
  } catch (error) {
    if (publicationVersion(staging) === 'new') return
    if (error instanceof ReviewChanged) throw error
    throw Error('Could not publish the Workshop review. Retry this command.', { cause: error })
  }
}
