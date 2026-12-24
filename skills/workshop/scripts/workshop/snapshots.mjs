import { subjects } from './subjects.mjs'
import fs from 'node:fs'
import path from 'node:path'
import { createHash } from 'node:crypto'
import { z } from 'zod/v4'
import { check, sourceText, facts } from './patches.mjs'

const field = z.string().max(2000)
const attributes = z.record(z.string().max(256), z.union([field, z.number(), z.boolean(), z.null()]))
const evidence = z.strictObject({
  frame: attributes,
  components: z.record(z.string().max(256), attributes).optional(),
  variables: attributes.optional(),
  interactions: z.array(field).optional(),
})

function encode(details) {
  const sorted = (_, value) => {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return value
    return Object.fromEntries(Object.keys(value).sort().map((k) => [k, value[k]]))
  }
  const bytes = Buffer.from(JSON.stringify(details, sorted, 2) + '\n')
  if (bytes.length > 512 * 1024) throw Error('Use at most 512 KiB of reviewed evidence per frame')
  return bytes
}

const captures = z.array(z.strictObject({
  url: z.string().max(2000),
  png: z.string().regex(/^[\w][\w .-]{0,160}\.png$/i),
  revision: sourceText,
  sha256: z.string().regex(/^[a-f0-9]{64}$/).optional(),
  observedAt: z.iso.datetime({ offset: true }),
  facts: facts.default([]),
  evidence: evidence.optional(),
})).min(1).max(40)

export function frame(link) {
  if (!link || !URL.canParse(link)) return
  const u = new URL(link)
  if (!['https://www.figma.com', 'https://figma.com'].includes(u.origin) || u.username || u.password) return
  const match = /^\/(?:design|file)\/([a-zA-Z0-9]+)(?:\/branch\/([a-zA-Z0-9]+))?(?:\/[^/]*)?\/?$/.exec(u.pathname)
  const nodes = u.searchParams.getAll('node-id')
  if (!match || nodes.length !== 1 || !/^\d+[:-]\d+$/.test(nodes[0])) return
  return 'https://www.figma.com/design/' + (match[2] || match[1]) + '/?node-id=' + nodes[0].replace(':', '-')
}

const digest = (bytes) => createHash('sha256').update(bytes).digest('hex')
function png(file, hash) {
  const info = fs.lstatSync(file)
  if (!info.isFile() || info.size > 8 * 1024 * 1024) throw Error('Expected a regular PNG up to 8 MiB')
  const bytes = fs.readFileSync(file)
  if (bytes.length < 57 || bytes.toString('hex', 0, 16) !== '89504e470d0a1a0a0000000d49484452' ||
      bytes.subarray(-12).toString('hex') !== '0000000049454e44ae426082' ||
      !bytes.readUInt32BE(16) || !bytes.readUInt32BE(20) ||
      bytes.readUInt32BE(16) * bytes.readUInt32BE(20) > 32000000)
    throw Error('Invalid or oversized PNG')
  if (hash && digest(bytes) !== hash) throw Error('Snapshot digest mismatch')
  return bytes
}

function folder(dir, create) {
  const sub = path.join(dir, 'references')
  if (create && !fs.existsSync(sub)) fs.mkdirSync(sub, { mode: 0o700 })
  if (!fs.lstatSync(sub).isDirectory()) throw Error('Expected a local references directory')
  return sub
}

function readEvidence(sub, hash, link) {
  const file = path.join(sub, hash + '.json')
  const info = fs.lstatSync(file)
  if (!info.isFile() || info.size > 512 * 1024) throw Error('Invalid evidence file')
  const bytes = fs.readFileSync(file)
  if (digest(bytes) !== hash) throw Error('Evidence digest mismatch')
  const details = evidence.parse(JSON.parse(bytes))
  verifyNode(details, link)
  return bytes
}

function verifyNode(details, link) {
  const id = new URL(link).searchParams.get('node-id').replace('-', ':')
  if (details.frame.id !== id) throw Error('Evidence belongs to another Figma node')
}

function publishedCapture(site, hash) {
  if (!/^[a-f0-9]{64}$/.test(hash)) throw Error('Invalid snapshot digest')
  const references = path.join(site, 'references')
  if (!fs.lstatSync(references, { throwIfNoEntry: false })) return
  const file = path.join(folder(site), hash + '.png')
  if (fs.lstatSync(file, { throwIfNoEntry: false })) return file
  fs.accessSync(references, fs.constants.W_OK | fs.constants.X_OK)
}

function captureFile(dir, hash, site) {
  return publishedCapture(site, hash) ?? path.join(folder(dir), hash + '.png')
}

function store(dir, assets, records, install) {
  for (const [hash, bytes] of records) {
    const dest = path.join(folder(dir, true), hash + '.json')
    if (!fs.existsSync(dest)) fs.writeFileSync(dest, bytes, { flag: 'wx', mode: 0o600 })
    else if (!fs.lstatSync(dest).isFile() || !bytes.equals(fs.readFileSync(dest)))
      throw Error('Evidence digest mismatch')
  }
  for (const [hash, bytes] of assets) installCapture(dir, hash, bytes, install)
}

export function installCapture(dir, hash, bytes, install) {
  const published = publishedCapture(dir, hash)
  if (published) return png(published, hash)
  const dest = path.join(folder(dir, true), hash + '.png')
  if (install) install(dest, bytes)
  else fs.writeFileSync(dest, bytes, { flag: 'wx', mode: 0o600 })
}

const screen = z.strictObject({
  title: z.string().trim().min(1).max(150),
  caption: z.string().trim().min(1).max(3000),
  png: z.string().regex(/^[a-zA-Z0-9_][a-zA-Z0-9_ .-]{0,150}\.png$/).optional(),
  sha256: z.string().regex(/^[a-f0-9]{64}$/).optional(),
  action: z.string().trim().min(1).max(100).optional(),
  hit: z.tuple([z.number().nonnegative(), z.number().nonnegative(), z.number().positive(), z.number().positive()])
    .refine(([x, y, w, h]) => x + w <= 100 && y + h <= 100).optional(),
}).refine(s => !(s.png && s.sha256) && (!s.hit || (s.action && (s.png || s.sha256))))

export function importScreens(steps, from, to) {
  if (steps === undefined) return
  const assets = new Map()
  const result = z.array(screen).max(40).parse(steps).map(({ png: name, ...step }) => {
    if (!name && !step.sha256) return step
    const file = name ? path.join(from, name) : path.join(folder(from), step.sha256 + '.png')
    const bytes = png(file, step.sha256)
    step.sha256 = digest(bytes)
    assets.set(step.sha256, bytes)
    return step
  })
  store(to, assets, new Map())
  return result
}

export function frameLinks(dir, reference) {
  const hash = reference.snapshot?.evidence
  if (!hash) return []
  const record = JSON.parse(readEvidence(folder(dir), hash, reference.url))
  const targets = new Set()
  for (const line of record.interactions || []) {
    const node = / \| ON_CLICK -> NAVIGATE_TO (\d+):(\d+)$/.exec(line)
    if (node) {
      const target = new URL(frame(reference.url))
      target.searchParams.set('node-id', node[1] + '-' + node[2])
      targets.add(target.href)
    }
  }
  return [...targets]
}

export function captureHashes({ walkthrough, base, draft }, evidence) {
  const hashes = new Set()
  for (const { sha256 } of walkthrough || []) if (sha256) hashes.add(sha256)
  for (const model of [base, draft]) {
    for (const { reference } of subjects(model)) {
      if (!reference?.snapshot) continue
      if (!frame(reference.url)) throw Error('Snapshot requires a Figma frame link')
      const { sha256, evidence: record } = reference.snapshot
      if (record) evidence?.(record, reference.url)
      hashes.add(sha256)
    }
  }
  return hashes
}

export function prepareSnapshots(from, review, to, { includeRecords, buffered } = {}) {
  const records = new Map()
  const assets = new Map()
  const collect = (hash, url) => records.set(hash, readEvidence(folder(from), hash, url))
  for (const hash of captureHashes(review, includeRecords ? collect : undefined)) {
    const published = !includeRecords && publishedCapture(to, hash)
    const retained = buffered?.get(hash)
    if (published) assets.set(hash, png(published, hash))
    else if (retained && digest(retained) === hash) assets.set(hash, retained)
    else assets.set(hash, png(path.join(folder(from), hash + '.png'), hash))
  }
  return { assets, install: install => store(to, assets, records, install) }
}

export function copySnapshots(from, to, model, screens) {
  prepareSnapshots(from, { base: model, walkthrough: screens }, to, { includeRecords: true }).install()
}

export function pruneSnapshots(site, visible) {
  if (!fs.existsSync(path.join(site, 'references'))) return
  const sub = folder(site)
  for (const name of fs.readdirSync(sub)) {
    const hash = name.slice(0, 64)
    if (!/^[a-f0-9]{64}\.png$/.test(name) || visible.has(hash)) continue
    const file = path.join(sub, name)
    png(file, hash)
    fs.unlinkSync(file)
  }
}

// The sandboxed editor cannot read pixels from URL-backed images. Only inline the
// changed pair while reviewing small captures, without relaxing the iframe sandbox.
export function comparisonImages(dir, base, draft, assets) {
  const images = {}
  let remaining = 2 * 1024 * 1024
  for (const q of subjects(draft)) {
    const before = subjects(base).find(item => item.id === q.id)?.reference?.snapshot?.sha256
    const after = q.reference?.snapshot?.sha256
    if (!before || !after || before === after) continue
    const files = [before, after].filter(hash => !images[hash])
    const pairs = files.map(hash => [hash, assets?.get(hash) ?? captureFile(dir, hash, path.join(dir, 'site'))])
    const size = pairs.reduce((sum, [, file]) => sum + (Buffer.isBuffer(file) ? file.length : fs.lstatSync(file).size), 0)
    if (size > remaining) continue
    remaining -= size
    for (const [hash, file] of pairs)
      images[hash] = 'data:image/png;base64,' + (Buffer.isBuffer(file) ? file : png(file, hash)).toString('base64')
  }
  return images
}

export function attach(model, input, from, dir) {
  const updated = structuredClone(model)
  const changes = []
  const records = new Map()
  const assets = new Map()
  const seen = new Set()
  for (const { url, png: file, revision, observedAt, facts, sha256: expected, evidence: details } of captures.parse(input)) {
    const key = frame(url)
    const matches = subjects(updated).filter(q => key && frame(q.reference?.url) === key)
    if (!matches.length || seen.has(key)) throw Error('Unmatched or duplicate Figma frame')
    seen.add(key)
    const bytes = png(path.join(from, file), expected)
    const sha256 = digest(bytes)
    let record
    if (details) {
      verifyNode(details, key)
      const data = encode(details)
      record = digest(data)
      records.set(record, data)
    }
    assets.set(sha256, bytes)
    for (const q of matches) {
      const old = q.reference
      const prior = old.snapshot
      if (prior?.sha256 === sha256 && prior.evidence === record && old.revision === revision &&
          JSON.stringify(prior.facts) === JSON.stringify(facts)) continue
      const source = new URL(old.url)
      source.search = new URL(key).search
      source.hash = ''
      q.reference = { label: old.label, url: source.href, revision, snapshot: { sha256, observedAt, facts } }
      if (record) q.reference.snapshot.evidence = record
      if (prior) {
        const previous = { revision: old.revision, sha256: prior.sha256 }
        if (prior.evidence) previous.evidence = prior.evidence
        q.reference.snapshot.previous = previous
      }
      delete q.picked
      changes.push(q.id)
    }
  }
  const design = check(updated)
  store(dir, assets, records)
  return { design, changes }
}
