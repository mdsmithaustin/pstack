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

function store(dir, assets, records = new Map()) {
  for (const [hash, bytes] of records) {
    const dest = path.join(folder(dir, true), hash + '.json')
    if (!fs.existsSync(dest)) fs.writeFileSync(dest, bytes, { flag: 'wx', mode: 0o600 })
    else if (!fs.lstatSync(dest).isFile() || !bytes.equals(fs.readFileSync(dest)))
      throw Error('Evidence digest mismatch')
  }
  for (const [hash, bytes] of assets) {
    const dest = path.join(folder(dir, true), hash + '.png')
    if (fs.existsSync(dest)) png(dest, hash)
    else fs.writeFileSync(dest, bytes, { flag: 'wx', mode: 0o600 })
  }
}

function copy(from, to, models, includeRecords) {
  const records = new Map()
  const assets = new Map()
  for (const model of models) {
    for (const { reference } of subjects(model)) {
      if (!reference?.snapshot) continue
      if (!frame(reference.url)) throw Error('Snapshot requires a Figma frame link')
      const { sha256: hash, evidence: record } = reference.snapshot
      if (record && includeRecords) records.set(record, readEvidence(folder(from), record, reference.url))
      if (!assets.has(hash)) assets.set(hash, png(path.join(folder(from), hash + '.png'), hash))
    }
  }
  store(to, assets, records)
  return new Set(assets.keys())
}

export function copySnapshots(from, to, model) {
  copy(from, to, [model], true)
}

export function publishSnapshots(dir, site, ...models) {
  const visible = copy(dir, site, models, false)
  if (!fs.existsSync(path.join(site, 'references'))) return
  const sub = folder(site)
  for (const name of fs.readdirSync(sub)) {
    if (/^[a-f0-9]{64}\.png$/.test(name) && !visible.has(name.slice(0, 64))) fs.unlinkSync(path.join(sub, name))
  }
}

// The sandboxed editor cannot read pixels from URL-backed images. Only inline the
// changed pair while reviewing small captures, without relaxing the iframe sandbox.
export function comparisonImages(dir, base, draft) {
  const images = {}
  let remaining = 2 * 1024 * 1024
  for (const q of subjects(draft)) {
    const before = subjects(base).find(item => item.id === q.id)?.reference?.snapshot?.sha256
    const after = q.reference?.snapshot?.sha256
    if (!before || !after || before === after) continue
    const files = [before, after].filter(hash => !images[hash])
    const pairs = files.map(hash => [hash, path.join(folder(dir), hash + '.png')])
    const size = pairs.reduce((sum, [, file]) => sum + fs.lstatSync(file).size, 0)
    if (size > remaining) continue
    remaining -= size
    for (const [hash, file] of pairs)
      images[hash] = 'data:image/png;base64,' + png(file, hash).toString('base64')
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
