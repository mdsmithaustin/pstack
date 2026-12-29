import { strict as assert } from 'node:assert'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
const launcher = path.resolve(import.meta.dirname, '../../skills/workshop/scripts/workshop.mjs')
const cache = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop readiness-'))
const inspect = (env) =>
  JSON.parse(execFileSync(process.execPath, [launcher, 'readiness'], { env, encoding: 'utf8' }))
try {
  const env = { ...process.env, XDG_CACHE_HOME: cache, PATH: '' }
  const cold = inspect(env)
  assert.equal(cold.status, 'not-prepared')
  assert.equal(cold.npm, false)
  assert.deepEqual(fs.readdirSync(cache), [])
  assert.equal(path.dirname(cold.cache), path.join(cache, 'pstack', 'workshop'))
  if (path.basename(cold.cache).startsWith('prebuilt-')) {
    const offline = '--import=data:text/javascript,globalThis.fetch=async()=>new%20Response(null,{status:503})'
    assert.throws(() => execFileSync(process.execPath, [offline, launcher, 'prepare'], { env, stdio: 'pipe' }), /503/)
    assert.deepEqual(fs.readdirSync(cache), [])
  } else {
    assert.throws(() => execFileSync(process.execPath, [launcher, 'prepare'], { env, stdio: 'pipe' }), /npm/)
    assert.deepEqual(fs.readdirSync(path.dirname(cold.cache)), [])
  }
  fs.mkdirSync(cold.cache, { recursive: true })
  const partial = inspect(env)
  assert.equal(partial.status, 'incomplete')
  assert.ok(partial.missing.includes('assets/app.js'))
  assert.ok(partial.missing.includes('editor/dist/cli.mjs'))
  assert.throws(() => execFileSync(process.execPath, [launcher, 'prepare'], { env, stdio: 'pipe' }), /incomplete/)
  assert.deepEqual(fs.readdirSync(cold.cache), [])
} finally {
  fs.rmSync(cache, { recursive: true })
}
const ambient = inspect(process.env)
if (path.basename(ambient.cache).startsWith('prebuilt-'))
  assert.equal(ambient.status, 'ready',
    'Run workshop.mjs prepare --prebuilt ARCHIVE under a temporary absolute XDG_CACHE_HOME and rerun with it.')
const root = execFileSync(process.execPath, [launcher, 'prepare'], { encoding: 'utf8' }).trim()
const offline = { ...process.env, PATH: '' }
const warm = inspect(offline)
assert.equal(warm.status, 'ready')
assert.equal(warm.npm, false)
assert.equal(warm.cache, root)
assert.equal(execFileSync(process.execPath, [launcher, 'prepare'], { env: offline, encoding: 'utf8' }).trim(), root)
console.log('Read-only Workshop inspection, incomplete cache refusal and offline reuse passed.')
const { route: parseRoute, command } = await import(root + '/responder.mjs')
assert.throws(() => parseRoute(['--harness', 'shell']))
assert.throws(() => parseRoute(['--harness', 'fx', '--model', 'example']), /provider/)
assert.throws(() => parseRoute(['--harness', 'codex', '--model', '--help']))
assert.throws(() => parseRoute(['--harness', 'codex', '--provider', 'claude']), /direct provider/)
for (const harness of ['codex', 'claude-code', 'fx', 'pi', 'hermes', 'grok']) {
  const [bin, args] = command({ harness, provider: 'test', model: 'model-name', effort: 'high' })
  assert.equal(bin, harness === 'claude-code' ? 'claude' : harness)
  assert.equal(args[args.indexOf('--model') + 1], 'model-name')
  assert.ok(args.some((s) => s.includes('high')))
  assert.equal(args.includes('--provider'), ['fx', 'hermes', 'pi'].includes(harness))
  if (harness === 'hermes') assert.deepEqual(args.slice(-2), ['--query-file', '-'])
  if (harness === 'grok') assert.equal(args.at(-1), '-p')
}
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

const example = JSON.parse(fs.readFileSync(path.join(path.dirname(launcher), 'workshop/example.json'))).design
const design = check(example)
const format = fs.readFileSync(
  path.resolve(import.meta.dirname, '../../skills/workshop/references/workshop-design.md'),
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

const { firstDifference, variants, variant, sweep, experimentComparison, pinExample, currentResult } =
  await import(root + '/compare.mjs')
const { answers, replay, markdown, impact } = await import(root + '/model.mjs')
const { reconcile } = await import(root + '/rebase.mjs')
{
  const reference = { label: 'Invitation button', revision: 'v1', url: 'https://example.org/preview' }
  const source = check({ ...design, questions: [{ ...design.questions[0], reference, picked: true }] })
  const handoff = markdown(source, 'Draft', 'Test')
  assert.match(handoff, /Invitation button · v1 <https:\/\/example.org\/preview>/)
  assert.equal(apply(source, [['/questions/0/why', 'Clarified']]).questions[0].picked, true)
  const revised = apply(source, [['/questions/0/reference/revision', 'v2']])
  assert.equal(revised.questions[0].picked, undefined)
  const other = { ...source.questions[0], id: 'Q2', picked: true }
  const pair = check({ ...source, questions: [...source.questions, other] })
  const changed = apply(pair, [['/questions/0/reference/revision', 'v2']])
  assert.equal(changed.questions[1].picked, true)
  const unsent = variant(source, 'Q1', 1)
  const restored = reconcile({ saved: source, m: unsent, example: 0, widgets: {} }, { draft: revised })
  assert.equal(restored.model.questions[0].answer, 0)
  assert.equal(restored.lost.length, 1)
  for (const url of ['javascript:alert(1)', 'https://user:secret@example.org', 'file:///tmp/test']) {
    assert.throws(() => apply(source, [['/questions/0/reference/url', url]]))
  }
  assert.equal(apply(source, [['/questions/0', design.questions[0]]]).questions[0].picked, undefined)
}
const edge = (from, action, to, when = '', event = '') => ({
  from,
  actor: 'Service',
  action,
  to,
  when,
  event,
})
const model = check({
  ...design,
  start: 'Accepted',
  edges: [
    edge('Accepted', 'Queue', 'Waiting'),
    edge('Waiting', 'Retry', 'Waiting'),
    edge('Waiting', 'Cancel', 'Canceled'),
    edge('Waiting', 'Run', 'Finished', 'Q1=0', 'Published'),
    edge('Waiting', 'Run', 'Finished', 'Q1=1', 'Withheld'),
    edge('Canceled', 'Reinstate', 'Waiting', 'Q1=1'),
  ],
  cases: [{ title: 'Submitted', steps: [{ actor: 'Service', action: 'Queue' }] }],
})
const compare = (m) => firstDifference(variants(m, m.questions[0]))
const witness = compare(model)
assert.deepEqual(
  witness.map((s) => s.action),
  ['Queue', 'Run'],
)
assert.equal(replay(model, witness).at(-1).event, 'Published')
assert.equal(replay(variant(model, 'Q1', 1), witness).at(-1).event, 'Withheld')
const blocked = { ...model, edges: model.edges.filter((e) => e.event !== 'Published') }
assert.equal(replay(blocked, compare(blocked)).at(-1).allowed, false)
assert.equal(compare({ ...model, edges: model.edges.slice(0, 3) }), null)
assert.throws(() => pinExample(model, { question: 'Q1' }))
model.questions[0].picked = true
const detailed = structuredClone(model)
const label = 'Publish the results after the participant confirms the final wording and all outstanding edits have been resolved.'
detailed.questions[0].options[detailed.questions[0].answer] = label
pinExample(detailed, { question: 'Q1' })
const { probe } = check(detailed).cases.at(-1)
assert.equal(probe.option, label)
assert.deepEqual(probe.options, detailed.questions[0].options)
pinExample(model, { question: 'Q1' })
const savedCheck = model.cases.at(-1)
assert.equal(currentResult(model, savedCheck), savedCheck.probe.expected)
assert.match(markdown(variant(model, 'Q1', 1), 'Draft', 'Test'), /Changed · Q1/)
assert.throws(() => pinExample(model, { question: 'Q1' }), /already saved/)
const waitlist = check(JSON.parse(fs.readFileSync(import.meta.dirname + '/waitlist.json')).design)
assert.equal(answers(waitlist).Q2, -1)
const held = structuredClone(variant(waitlist, 'Q1', 1))
assert.equal(answers(held).Q2, 0)
assert.deepEqual(impact(waitlist, held).activated, [held.questions[1].prompt])
const clock = held.experiments[0]
const runClock = experimentComparison(variants(held, held.questions[1]), clock, held.cases[0].steps)
assert.deepEqual(sweep(clock.sliders[0], { minute: -1 }, runClock, 0).crossings, [[-1, 0]])

assert.equal(runClock({ minute: 0 })[0].output, runClock({ minute: 0 })[1].output)
assert.throws(() => apply(held, [['/experiments/0/output', 'Q2 == 1 ? 1 / 0 : 1']]))
assert.throws(() => apply(held, [['/questions/1/compare', 'MissingExperiment']]))
assert.equal(
  apply(held, [['/questions/1', { ...held.questions[1], picked: true }]]).questions[1].picked,
  undefined,
)
held.questions[1].picked = true
pinExample(held, { question: 'Q2', inputs: { minute: -1 }, example: 0 })
assert.equal(currentResult(waitlist, held.cases.at(-1)), null)
assert.equal(apply(held, [['/questions/1/answer', 1]]).questions[1].picked, undefined)
console.log(
  'Shortest unprompted path, permissions, equal states, event changes, gating, boundary discovery and saved examples passed.',
)

const { changedCheck } = await import(root + '/compare.mjs')
assert.throws(() => apply(held, [['/cases/1/probe/expected', 'A different result']]), /Preserve saved/)
assert.throws(() => apply(held, [['/cases/-', held.cases[1]]]), /Preserve saved/)
const trio = structuredClone(model)
trio.questions[0].options.push('Same as the first')
trio.edges.push(edge('Waiting', 'Run', 'Finished', 'Q1=2', 'Published'))
assert.throws(() => pinExample(trio, { question: 'Q1' }), /cannot distinguish/)
trio.edges.push(edge('Canceled', 'Check', 'Closed', 'Q1=0'))
pinExample(trio, { question: 'Q1' })
assert.deepEqual(
  trio.cases.at(-1).steps.map((s) => s.action),
  ['Queue', 'Cancel', 'Check'],
)
const boundary = structuredClone(variant(waitlist, 'Q1', 1))
boundary.questions[1].picked = true
pinExample(boundary, { question: 'Q2', inputs: { minute: -1 }, example: 0 })
pinExample(boundary, {
  question: 'Q2',
  inputs: { minute: -1 },
  example: 0,
  boundary: { variable: 'minute', left: -1 },
})
assert.equal(boundary.cases.length, 3)
const shifted = apply(boundary, [
  ['/experiments/0/formulas/0/expression', 'minute >= 0 ? minute + 5 : Q2 == 1 ? 10 : 60'],
])
assert.equal(changedCheck(shifted, shifted.cases[1]), 'Alternatives changed')
assert.equal(changedCheck(shifted, shifted.cases[2]), 'Matches')
assert.match(markdown(shifted, 'Draft', 'Test'), /Alternatives changed/)
const ticks = sweep(clock.sliders[0], { minute: 0 }, runClock, 0).ticks
assert.deepEqual(
  ticks.slice(11, 13).map((t) => t.label),
  ['4:59', '5:00'],
)
console.log('Protected checks, three-way ties, adjacent samples and changes to unchosen alternatives passed.')
