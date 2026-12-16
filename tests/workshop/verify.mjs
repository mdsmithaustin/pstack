import { strict as assert } from 'node:assert'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
const launcher = path.resolve(import.meta.dirname, '../../skills/poteto-mode/scripts/workshop.mjs')
const root = execFileSync(process.execPath, [launcher, 'prepare'], { encoding: 'utf8' }).trim()
const { engine, briefs, route, candidates, distinguish, probes } = await import(root + '/policy.mjs')
const { simulate, handoff } = await import(root + '/sequence.mjs')
const { moduleStore } = await import(root + '/modules.mjs')
const { check, apply } = await import(root + '/patches.mjs')
const m = check(JSON.parse(fs.readFileSync(import.meta.dirname + '/orders.json')).design)
for (const [k, [, spec, question]] of Object.entries(briefs)) assert.equal(route(spec, question).id, k)
assert.equal(route('some notes', '').id, 'ask')
assert.equal(route(briefs.flow[1], briefs.sdk[2]).id, 'sdk')
const { quote, policy: p } = engine(m),
  x = { day: 35, item: 0 }
const group = candidates(p, x)
assert.ok(group.some((o) => quote(o, x) === 2))
assert.ok(distinguish(group, quote))
assert.ok(probes(p).length > 0)
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'canvas-'))
try {
  const store = moduleStore(tmp)
  const a = JSON.stringify(m, store.pack)
  const next = apply(m, [['/experiments/0/title', 'Another timing study']])
  const b = JSON.stringify(next, store.pack)
  assert.equal(fs.readdirSync(tmp + '/modules').length, m.experiments.length + 1)
  assert.deepEqual(JSON.parse(a, store.unpack), m)
  assert.deepEqual(JSON.parse(b, store.unpack), next)
  const more = apply(m, [['/experiments/-', { ...m.experiments[0], id: 'IndependentStudy' }]])
  assert(more.experiments.length === 7 && JSON.stringify(more).length > 40000)
} finally {
  fs.rmSync(tmp, { recursive: true })
}
const [a, b] = m.architecture
assert.equal(simulate(a, 2).response, 'Blocked')
assert.equal(simulate(b, 2).response, 'Accepted · pending')
assert.equal(simulate(b, 2).final, 'Incomplete')
const faulty = structuredClone(a)
Object.assign(faulty.calls[2], { required: false, via: 'storage', grant: 'broad' })
assert.equal(simulate(faulty).issues.length, 3)
faulty.calls[2].grant = 'none'
assert.equal(simulate(faulty).rows[2].status, 'denied')
assert.equal(simulate(faulty).rows[3].status, 'skipped')
assert.throws(() => apply(m, [['/architecture/0/calls/1/after', 2]]))
assert(
  handoff({
    shapes: [a, b],
    guarantee: 'confirmed',
    fault: 2,
    question: 'test',
    spec: 'test',
    revision: 1,
  }).includes('1080 ms'),
)
console.log(
  'Four routes, mixed and ambiguous briefs, policy search, independent storage, seventh experiment, sequence failures, invalid dependencies and handoff passed.',
)
const { seedDelivery, deliveryTrace, deliveryBrief } = await import(root + '/delivery.mjs')
const trace = (patch) => deliveryTrace({ ...seedDelivery, ...patch })
assert.equal(trace({}).released, 165)
assert.equal(trace({ parcels: 3 }).released, 365)
assert.equal(trace({ parcels: 3, parallel: true }).released, 165)
assert.equal(trace({ policy: 'queue', fault: 'timeout' }).released, 120)
assert.equal(trace({ fault: 'timeout' }).released, 1120)
assert.equal(trace({ fault: 'once', retries: 1 }).released, 1165)
assert.equal(trace({ fault: 'once', retries: 1 }).unresolved, false)
assert.equal(trace({ fault: 'timeout', required: false }).response, 'Verified · notice unknown')
assert.equal(
  trace({ fault: 'missing' }).events.some((e) => e.to === 3),
  false,
)
assert.ok(trace({ fault: 'timeout', recovery: 'cancel' }).events.some((e) => e.text === 'Cancel notice'))
const withDelivery = check({ ...m, delivery: seedDelivery })
assert.throws(() => apply(withDelivery, [['/delivery/retries', 4]]))
assert.equal(
  apply(withDelivery, [['/delivery/steps/2/reply', 'New receipt']]).delivery.steps[2].reply,
  'New receipt',
)
assert(deliveryBrief(seedDelivery).includes('Orders → Returns'))
let n = 0
for (const policy of ['wait', 'queue'])
  for (const fault of ['ok', 'once', 'timeout', 'missing'])
    for (const parcels of [1, 2, 3, 4])
      for (const recipients of [1, 2, 3, 4])
        for (const parallel of [true, false])
          for (const retries of [0, 1, 2, 3])
            for (const recovery of ['review', 'cancel'])
              for (const required of [true, false]) {
                const r = trace({ policy, fault, parcels, recipients, parallel, retries, recovery, required })
                const open = new Map(),
                  stack = []
                for (const e of r.events) {
                  if (e.type === 'open') stack.push(e.group)
                  if (e.type === 'close') assert.equal(stack.pop(), e.group)
                  if (e.type === 'call') {
                    assert(!open.has(e.id))
                    open.set(e.id, e)
                  }
                  if (['reply', 'timeout'].includes(e.type)) {
                    const req = open.get(e.id)
                    assert(req && req.at <= e.at && req.from === e.to && req.to === e.from)
                    open.delete(e.id)
                    if (e.id === 1) {
                      assert.equal(open.size, 0)
                      assert.equal(e.at, r.released)
                    }
                  }
                }
                assert(!open.size && !stack.length)
                assert(r.finished >= r.released)
                if (policy === 'wait' || fault === 'missing') assert.equal(r.finished, r.released)
                else assert(r.finished > r.released)
                n++
              }
console.log(n, 'delivery traces passed')

const example = JSON.parse(fs.readFileSync(root + '/example.json')).design
const design = check(example)
const format = fs.readFileSync(
  path.resolve(import.meta.dirname, '../../skills/poteto-mode/references/workshop-design.md'),
  'utf8',
)
const experiment = JSON.parse(format.split('```json')[1].split('```')[0])
check({ ...design, experiments: [experiment], focus: experiment.id })
assert.throws(() => apply(design, [['/questions/0/answer', 5]]))
assert.throws(() => apply(design, [['/edges/0/when', 'Q1=1']]))
assert.throws(() => apply(design, [['/edges/0/__proto__', {}]]))
assert.throws(() => apply(design, [['/experiments/-', { ...experiment, output: 'window.alert(1)' }]]))
assert.throws(() => check({ ...design, focus: 'arch' }))
console.log(
  'General design, documented experiment, invalid choices, overlapping rules and unsafe expressions passed.',
)
