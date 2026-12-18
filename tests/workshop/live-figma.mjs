import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { execFileSync } from 'node:child_process'

const cli = path.resolve(import.meta.dirname, '../../skills/workshop/scripts/workshop.mjs')
const root = execFileSync(process.execPath, [cli, 'prepare'], { encoding: 'utf8' }).trim()
const { pull, bindings } = await import(root + '/figma.mjs')
const { route } = await import(root + '/responder.mjs')
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'figma-intake-'))
const { design } = JSON.parse(fs.readFileSync(import.meta.dirname + '/waitlist.json'))
const url = 'https://www.figma.com/design/ExampleKey/Offer?node-id=1-5&t=temporary'
const link = 'Q1=' + url
const sources = bindings(design, [link, 'Q2=' + url])
const image = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR7kAAAAASUVORK5CYII='
const calls = []
const text = value => ({ content: [{ type: 'text', text: value }] })
const reads = {
  create_session: { structuredContent: { sessionId: 'temporary' } },
  get_metadata: text('<frame id="1:5" name="Offer" width="400" height="500" x="5" y="6" />'),
  get_screenshot: { content: [{ type: 'image', mimeType: 'image/png', data: image }] },
  get_code_connect_map: text(JSON.stringify({ '2:1': { source: 'https://example.com/code?secret', snippet: 'unsafe' } })),
  get_variable_defs: text('{"color":"#ffffff"}'),
  get_interaction_context: text('Scope 1:5 "Offer"\n\nInteractions (0/0):\n- none'),
}
let closed = 0
const connect = async () => ({
  tools: Object.fromEntries(Object.keys(reads).map(k => [k, { inputSchema: { properties: { sessionId: {} } } }])),
  callTool: async ({ name, arguments: args }) => {
    calls.push(name)
    assert.equal(args.fileKey, 'ExampleKey')
    if (name !== 'create_session') {
      assert.equal(args.sessionId, 'temporary')
      assert.equal(args.nodeId, '1:5')
    }
    return reads[name]
  },
  close: () => { closed++ },
})

try {
  assert.deepEqual(route(['--figma', link, 'seed.json']).figma, [link])
  assert.equal(route(['--harness', 'claude-code', '--watch-figma', '120']).target.watchFigma, 120)
  assert.throws(() => route(['--harness', 'claude-code', '--watch-figma', '1']))
  assert.throws(() => bindings(design, ['Q3=' + url]))
  assert.throws(() => bindings(design, [link, link]))
  assert.throws(() => bindings(design, [link.split('?')[0]]))
  assert.throws(() => bindings(design, [link.replace('figma.com', 'figma.com.attacker.example')]))
  const first = await pull(design, sources, dir, connect)
  assert.deepEqual(first.changes, ['Q1', 'Q2'])
  assert.equal(calls.length, 6)
  const ref = first.design.questions[0].reference
  assert.equal(ref.label, 'Offer')
  assert.ok(!ref.url.includes('temporary'))
  const record = fs.readFileSync(path.join(dir, 'references', ref.snapshot.evidence + '.json'), 'utf8')
  assert.doesNotMatch(record, /secret|unsafe|temporary/)
  assert.equal(JSON.parse(record).components['2:1'].componentName, null)
  first.design.questions.forEach(q => { q.picked = true })
  reads.get_metadata.content[0].text = reads.get_metadata.content[0].text.replace('x="5"', 'x="16"')
  const same = await pull(first.design, sources, dir, connect)
  assert.deepEqual(same.changes, [])
  assert.deepEqual(same.design, first.design)
  reads.get_variable_defs = text('{"color":"#000000"}')
  const changed = await pull(first.design, sources, dir, connect)
  assert.deepEqual(changed.changes, ['Q1', 'Q2'])
  assert.ok(changed.design.questions.every(q => !q.picked))
  assert.equal(changed.design.questions[0].reference.snapshot.previous.evidence, ref.snapshot.evidence)
  const brief = { title: 'Design intake', questions: [], sources: [{ id: 'S1', prompt: 'Offer state' }] }
  const source = await pull(brief, bindings(brief, ['S1=' + url]), dir, connect)
  assert.deepEqual(source.changes, ['S1'])
  assert.equal(source.design.sources[0].reference.snapshot.evidence, changed.design.questions[0].reference.snapshot.evidence)
  assert.equal(source.design.questions.length, 0)
  reads.get_interaction_context = text('Scope 1:5 "Offer"\nInteractions (0/3):')
  await assert.rejects(pull(first.design, sources, dir, connect), /Incomplete/)
  delete reads.get_interaction_context
  await assert.rejects(pull(first.design, sources, dir, connect), /previously available/)
  reads.get_screenshot = { isError: true }
  await assert.rejects(pull(first.design, sources, dir, connect), /access/)
  assert.equal(closed, 7)
  assert.deepEqual(fs.readdirSync(dir), ['references'])
  console.log('Figma links, deduplication, evidence changes, missing capabilities and failed reads passed.')
} finally {
  fs.rmSync(dir, { recursive: true, force: true })
}
