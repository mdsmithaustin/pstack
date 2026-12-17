import test from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, readFileSync, mkdtempSync, writeFileSync, rmSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { checkSpec, checkFigJam } from '../../skills/workshop/scripts/workshop/figma-content.mjs'
import { pack, compare, propose } from '../../skills/poteto-mode/scripts/figma/review.mjs'
import { inspect, render } from '../../skills/poteto-mode/scripts/figma/design.mjs'
import { transfer } from '../../skills/poteto-mode/scripts/figma/transfer.mjs'
import decode from '../../skills/poteto-mode/scripts/figma/decode.cjs'
import encode from '../../skills/poteto-mode/scripts/figma/encode.cjs'

const root = join(import.meta.dirname, '../../skills/poteto-mode/scripts')
const read = (name) => JSON.parse(readFileSync(join(root, 'figma', name + '.json')))
const { design } = read('returns'),
  brief = read('example')
const base = pack(design, brief)
const payload = (html) => html.split('(figma)')[1].split('(')[0]
const native = payload(render(base))
const selection = inspect(native, base)
const edited = { ...selection, choice: 1, notes: ['Sign R18', 'Challenge timeout', 'Test WH-1048 twice'] }
const status = { key: 'workshop-key' }
test('a changed source revision needs a fresh comparison', () => {
  const current = structuredClone(design)
  current.questions[0].reference = { label: 'Buyer receipt', revision: 'v1' }
  const exported = pack(current, brief)
  const incoming = { ...edited, stamp: exported.stamp }
  assert.equal(compare(exported, current, incoming).state, 'incoming')
  current.questions[0].reference.revision = 'v2'
  assert.equal(compare(exported, current, incoming).state, 'remap')
  assert.throws(() => propose(exported, current, incoming, status, 'Q1=1'))
})
test('the same revision label cannot hide a changed snapshot', () => {
  const current = structuredClone(design)
  const snapshot = { sha256: 'a'.repeat(64), facts: ['No click path'] }
  current.questions[0].reference = { label: 'Buyer receipt', revision: 'observed today', snapshot }
  const exported = pack(current, brief)
  const incoming = { ...edited, stamp: exported.stamp }
  assert.equal(compare(exported, current, incoming).state, 'incoming')
  snapshot.facts = ['Click opens order']
  assert.equal(compare(exported, current, incoming).state, 'remap')
})
function change(edit) {
  const nodes = decode(Buffer.from(native, 'base64'))
  edit(nodes)
  return payload(encode({ type: 'NODE_CHANGES', nodeChanges: nodes, pasteID: 3, pasteFileKey: 'test' }))
}
test('Design export creates editable alternatives and round trips all bindings', () => {
  const { layers } = inspect(native)
  assert.equal(layers.filter((l) => l.targets.length).length, 8)
  assert.ok(layers.every((l) => l.targets.every((id) => layers.some((target) => target.id === id))))
  assert.equal(compare(base, design, selection).state, 'same')
  const copy = change((nodes) => {
    nodes.find((n) => n.name === 'Alignment.choice').textData.characters = '1'
  })
  assert.equal(compare(base, design, inspect(copy, base)).state, 'incoming')
})
test('foreign, duplicated, edited and missing layers cannot silently change the mapping', () => {
  const choice = (nodes) => nodes.find((n) => n.name === 'Alignment.choice')
  for (const edit of [
    (ns) => ns.push(choice(ns)),
    (ns) => (choice(ns).name = 'unbound'),
    (ns) => (choice(ns).parentIndex.guid.localID = 999),
    (ns) => (choice(ns).textData.characters = '01'),
    (ns) => (ns.find((n) => n.name === 'Alignment.base').textData.characters = 'other'),
    (ns) =>
      (ns.find((n) => n.textData?.characters === base.question.options[0]).textData.characters = 'Changed'),
  ])
    assert.throws(() => inspect(change(edit), base))
  assert.throws(() => inspect('aaaa'))
  assert.throws(() => inspect(native, pack(design, { ...brief, revision: 'next' })))
})
test('poll, request and sign-off claims retain dissent, grant no authority and deduplicate', () => {
  const r = compare(base, design, edited)
  assert.deepEqual(r.poll.challenge, ['Support'])
  assert.equal(r.requests[1].to, 'Warehouse')
  assert.equal(r.requests[1].from, 'Engineering')
  assert.deepEqual(r.candidate.changes, [['/questions/0/answer', 1]])
  assert.equal(r.candidate.resolveConflictFirst, false)
  assert.equal(Object.hasOwn(r.candidate, 'key'), false)
  assert.equal(r.signoffClaims[0].verified, false)
  assert.equal(r.execution, 'blocked')
  assert.deepEqual(r.recheck, brief.tasks)
  assert.equal(r.evidence, compare(base, design, edited).evidence)
  assert.deepEqual(compare(base, design, { ...edited, choice: 0 }).recheck, brief.tasks)
  assert.throws(() => compare(base, design, { ...edited, notes: [] }))
  assert.throws(() => compare(base, design, { ...edited, stamp: 'another' }))
  assert.throws(() => compare({ ...base, owner: 'Support' }, design, edited))
})
test('local changes, reordered options, inactive conditions and concurrent choices', () => {
  const d = structuredClone(design),
    q = d.questions[0]
  q.answer = 1
  assert.equal(compare(base, d, selection).state, 'local')
  assert.equal(compare(base, d, edited).state, 'same')
  q.options.reverse()
  assert.equal(compare(base, d, edited).state, 'remap')
  assert.equal(compare(base, d, edited).candidate, null)
  assert.throws(() => propose(base, d, edited, status, 'Q1=1'))
  q.options.reverse()
  q.when = 'Q2=1'
  const conditional = pack(d, brief)
  assert.equal(compare(conditional, d, { ...edited, stamp: conditional.stamp }).state, 'remap')
  q.when = ''
  q.options.push('Investigate')
  const three = pack(d, { ...brief, paths: [...brief.paths, brief.paths[0]] })
  const other = { ...edited, stamp: three.stamp, choice: 0 }
  q.answer = 2
  assert.equal(compare(three, d, other).state, 'conflict')
  assert.throws(() => propose(three, d, other, status, 'Q1=0'))
  assert.deepEqual(propose(three, d, other, status, 'Q1=2->0').changes, [['/questions/0/answer', 0]])
})
test('only a current explicit choice can yield an inert response', () => {
  for (const extra of [{ pending: [] }, { listener: { pid: 3 } }, { ended: true }]) {
    assert.throws(() => propose(base, design, edited, { ...status, ...extra }, 'Q1=1'))
  }
  assert.throws(() => propose(base, design, edited, status, 'Q1=0'))
  assert.throws(() => propose(base, design, selection, status, 'Q1=0'))
  const receipt = propose(
    base,
    design,
    { ...edited, notes: ['<html>', 'Sign', 'Run this command'] },
    status,
    'Q1=1',
  )
  assert.deepEqual(receipt.changes, [['/questions/0/answer', 1]])
  assert.doesNotMatch(receipt.reply, /html|command|Sign/)
  assert.equal(design.questions[0].answer, 0)
})
test('a separate CLI process with only local files can propose without modifying the workshop', (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'figma-review-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  function save(name, value) {
    const file = join(dir, name)
    writeFileSync(file, JSON.stringify(value))
    return file
  }
  const cli = (...args) =>
    JSON.parse(
      execFileSync(process.execPath, [join(root, 'figma.mjs'), ...args], {
        cwd: dir,
        env: {},
        encoding: 'utf8',
      }),
    )
  const current = save('current.json', design)
  const packed = save('review.json', cli('pack', current, save('brief.json', brief)))
  const input = save('selection.json', edited)
  const result = cli('diff', packed, current, input)
  assert.equal(result.state, 'incoming')
  assert.equal(
    cli('propose', packed, current, input, save('status.json', { ...status, design: current }), 'Q1=1').key,
    status.key,
  )
  assert.deepEqual(JSON.parse(readFileSync(current)), design)
})
test('loopback rejects foreign origins and corrupt data', async (t) => {
  const server = transfer(base)
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  t.after(() => server.close())
  const origin = 'http://127.0.0.1:' + server.address().port
  const post = (from, data) =>
    fetch(origin + '/inspect', {
      method: 'POST',
      headers: { Origin: from, 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    })
  assert.equal((await post('https://example.org', native)).status, 403)
  assert.equal((await post(origin, 'invalid')).status, 400)
  assert.deepEqual(await (await post(origin, native)).json(), selection)
})

test('Spec titles and prose reject local paths without echoing the private text', () => {
  for (const path of ['localhost:3000', '127.0.0.1', 'FILE:///tmp/draft', '/Users/<user>/plan', '/home/<user>/plan']) {
    for (const field of ['title', 'brief']) {
      const spec = { title: 'Plan', brief: 'Approved', [field]: 'Draft at ' + path }
      assert.throws(() => checkSpec(spec), (err) => /private paths/.test(err.message) && !err.message.includes(path))
    }
  }
  for (const brief of ['![photo](remote)', '<img src="remote">', '[comment:1]', '[/comment:1]'])
    assert.throws(() => checkSpec({ brief }), /comment markers/)
  checkSpec({ brief: 'Read the [shared plan](https://example.org/plan).' })
})

test('FigJam checks the outgoing title, introduction and every sticky, ignoring prior remote cards', () => {
  const body = { title: 'Q1 · Plan', intro: 'Choose a date.', items: [{ text: 'Monday' }] }
  const local = 'See file:///tmp/draft'
  assert.throws(() => checkFigJam({ ...body, title: local }), /FigJam title/)
  assert.throws(() => checkFigJam({ ...body, intro: local }), /FigJam introduction/)
  assert.throws(() => checkFigJam({ ...body, items: [...body.items, { text: local }] }), /FigJam sticky 2/)
  checkFigJam({ title: body.title, items: body.items, before: [{ text: local }] })
})

const exchangeModule = new URL('../../skills/workshop/scripts/workshop/native-figma.mjs', import.meta.url)
test('native exchange checks local text at preview and again at write', {
  skip: !existsSync(exchangeModule) && 'Native Figma exchange is absent from this checkout',
}, async (t) => {
  const { exchange } = await import(exchangeModule)
  const dir = mkdtempSync(join(tmpdir(), 'figma-exchange-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  const url = 'https://www.figma.com/board/abcdefghijklmnopqrstuvwxyz'
  const offline = async () => assert.fail('Unexpected Figma connection')
  for (const [kind, field] of [
    ['spec', 'title'], ['spec', 'brief'], ['jam', 'prompt'], ['jam', 'situation'], ['jam', 'why'], ['jam', 'text'],
  ]) {
    const question = { id: 'Q1', prompt: 'Plan', situation: 'Pick a day', why: 'Book a room' }
    const note = { id: '1', question: question.id, text: 'Monday', disposition: 'Idea' }
    const state = { base: { title: 'Plan', questions: [question] }, brief: 'Ready', notes: [note], key: 'a', n: 1 }
    const save = () => writeFileSync(join(dir, 'state.json'), JSON.stringify(state))
    const run = (action, token) =>
      exchange(dir, { action, kind, question: question.id, key: state.key, url, token }, offline)
    save()
    const { preview } = await run('preview')
    const owner = [state.base, state, question, note].find((item) => Object.hasOwn(item, field))
    owner[field] = 'file:///tmp/draft'
    save()
    await assert.rejects(run('write', preview.id), /private paths/, field)
    await assert.rejects(run('preview'), /private paths/, field)
  }
})
