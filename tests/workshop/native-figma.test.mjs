import { test } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { checkSpec, checkFigJam } from '../../skills/workshop/scripts/workshop/figma-content.mjs'
import { destination, exchange, specChange } from '../../skills/workshop/scripts/workshop/native-figma.mjs'
import { canvasCode } from '../../skills/workshop/scripts/workshop/figma-canvas.mjs'

const board = 'https://www.figma.com/board/abcdefghijklmnopqrstuvwxyz'
const file = board.split('/').at(-1)
const input = JSON.parse(fs.readFileSync(import.meta.dirname + '/press.json'))
function fixture(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'native-'))
  t.after(() => fs.rmSync(dir, { force: true, recursive: true }))
  const state = {
    base: structuredClone(input.design),
    notes: structuredClone(input.notes),
    brief: input.brief,
    n: 1,
    key: 'a',
    rounds: [],
  }
  const save = () => fs.writeFileSync(dir + '/state.json', JSON.stringify(state))
  save()
  let count = 0
  const nodes = new Map()
  const node = (type) => {
    const n = { type, id: '1:' + ++count, x: 0, y: 0, width: 240, height: 240 }
    nodes.set(n.id, n)
    return n
  }
  const page = {
    id: '0:1',
    type: 'PAGE',
    children: [],
    findAllWithCriteria: () => [...nodes.values()].filter((n) => n.type === 'SPEC_BLOCK'),
  }
  const figma = {
    editorType: 'figjam',
    currentPage: page,
    getNodeByIdAsync: async (id) => nodes.get(id),
    loadFontAsync: async () => {},
    createText() {
      return Object.assign(node('TEXT'), {
        resize(width, height) {
          Object.assign(this, { width, height })
        },
      })
    },
    createSection() {
      const n = node('SECTION')
      return Object.assign(n, {
        parent: page,
        children: [],
        appendChild(c) {
          this.children.push(c)
        },
        findAllWithCriteria() {
          return this.children.filter((n) => n.type === 'STICKY')
        },
        resize(width, height) {
          Object.assign(this, { width, height })
        },
      })
    },
    createSticky() {
      return Object.assign(node('STICKY'), { text: { fontName: 'Inter' } })
    },
    spec: {
      async createOnCanvasAsync({ content }) {
        const n = node('SPEC_BLOCK')
        Object.assign(n, { parent: page, markdown: content, specBlockType: 'DOCUMENT' })
        return { specNodeId: n.id }
      },
      async getContent({ specNodeId }) {
        return nodes.get(specNodeId)
      },
      async editContent() {
        assert.fail('A shared Spec must never be mutated.')
      },
    },
  }
  const calls = []
  const connect = async () => ({
    close() {},
    async callTool({ name }) {
      assert.equal(name, 'create_session')
      return { structuredContent: { sessionId: 'only-session' } }
    },
    async workshop(key, sessionId, program) {
      assert.equal(key, file)
      assert.equal(sessionId, 'only-session')
      calls.push(program.action)
      const run = new async function () {}.constructor('figma', canvasCode(program))
      return { content: [{ text: JSON.stringify(await run(figma)) }] }
    },
  })
  const run = (action, args = {}, kind = 'spec') =>
    exchange(dir, { action, kind, question: 'Q1', key: state.key, url: board, ...args }, connect)
  return { run, calls, save, state, figma, nodes, dir }
}

test('link scope and injection boundaries', () => {
  for (const url of [
    board.replace('www.figma.com', 'figma.com.invalid'),
    board + '?node-id=x',
    board.replace('https', 'http'),
    board.replace('www', 'user@www'),
  ])
    assert.throws(() => destination(url, 'jam'))
  assert.throws(() => destination(board.replace('board', 'design'), 'jam'))
  assert.equal(destination(board + '?node-id=1-2&t=secret', 'jam').node, '1:2')
})

test('native spec requires a current, one-use preview and detects remote drift before write', async (t) => {
  const { run, state, save, calls, nodes, dir } = fixture(t)
  state.brief = 'One\n\n"; throw Error(123); //'
  save()
  const { preview } = await run('preview')
  assert.deepEqual(calls, [])
  const { link } = await run('write', { token: preview.id })
  assert.equal(link.remote.body, state.brief)
  await assert.rejects(run('write', { token: preview.id }), /expired/)
  const spec = nodes.get(link.remote.id)
  state.brief = 'Two'
  state.n++
  state.key = 'b'
  save()
  spec.markdown += '/remote'
  const drift = await run('preview', { token: link.token })
  assert.ok(drift.drift)
  assert.equal(drift.preview, undefined)
  const again = await run('preview', { token: drift.link.token })
  spec.markdown += '/later'
  await assert.rejects(run('write', { token: again.preview.id }), /Figma changed/)
  assert.match(spec.markdown, /later$/)
  const current = await run('pull')
  const next = await run('preview', { token: current.link.token })
  state.pending = {}
  save()
  await assert.rejects(run('write', { token: next.preview.id }), /agent/)
  delete state.pending
  state.key = 'c'
  save()
  await assert.rejects(run('write', { token: next.preview.id }), /expired/)
  const plan = await run('preview', { token: current.link.token })
  const written = await run('write', { token: plan.preview.id })
  const copy = written.link.proposal
  assert.equal(copy.remote.body, 'Two')
  assert.notEqual(copy.remote.id, spec.id)
  assert.equal(written.link.url, link.url)
  assert.equal(written.link.remote.markdown, spec.markdown)
  await assert.rejects(run('preview', { token: written.link.token }), /already exists/)
  nodes.get(copy.remote.id).markdown += ' · reviewer input'
  const updated = (await run('pull')).link.proposal
  assert.match(updated.remote.body, /reviewer input/)
  assert.notEqual(updated.token, copy.token)
  spec.markdown += ' · owner input'
  assert.equal((await run('pull')).link.proposal.stale, true)
  assert.deepEqual(JSON.parse(fs.readFileSync(dir + '/state.json')), state)
})

test('FigJam append preserves remote variations, removal and unsent objections', async (t) => {
  const { run, figma, nodes, state, save } = fixture(t)
  const jam = (action, token) => run(action, { token }, 'jam')
  const start = await jam('preview')
  const { link } = await jam('write', start.preview.id)
  const section = nodes.get(link.remote.id)
  assert.equal(section.findAllWithCriteria().length, 2)
  assert.equal(section.children[0].characters, start.preview.body.title)
  const card = section.findAllWithCriteria()[0]
  const old = card.text.characters
  card.text.characters = 'What about outages?'
  section.children.pop()
  const fresh = figma.createSticky()
  fresh.text.characters = 'New idea'
  section.appendChild(fresh)
  const read = await jam('pull')
  assert.equal(read.link.base.cards[0].text, old)
  assert.equal(state.notes[0].text, old)
  await assert.rejects(jam('preview', read.link.token), /No new/)
  state.notes.push({ ...state.notes[0], id: 'next', text: 'Third idea' })
  save()
  const plan = await jam('preview', read.link.token)
  assert.equal(plan.preview.body.items.length, 1)
  const more = await jam('write', plan.preview.id)
  assert.equal(more.link.remote.cards.length, 3)
  assert.equal(more.link.base.cards[0].text, old)
  assert.equal(card.text.characters, 'What about outages?')
})

test('unverified creation never retries automatically, disabled Specs never fall back to ordinary layers', async (t) => {
  const { run, figma, calls } = fixture(t)
  delete figma.spec
  const { preview } = await run('preview')
  await assert.rejects(run('write', { token: preview.id }), /disabled/)
  await assert.rejects(run('preview'), /unverified/)
  assert.deepEqual(calls, ['create'])
})

test('team or local changes during a Spec write require a fresh read', async (t) => {
  for (const side of ['local', 'remote', 'read-only']) {
    const { run, state, save, nodes, figma } = fixture(t)
    state.brief = 'Old rule'
    save()
    const first = await run('preview')
    const { link } = await run('write', { token: first.preview.id })
    const doc = nodes.get(link.remote.id)
    state.brief = 'New rule'
    state.key = 'new'
    save()
    const { preview } = await run('preview', { token: link.token })
    const apply = figma.spec.createOnCanvasAsync
    figma.spec.createOnCanvasAsync = async (args) => {
      if (side === 'read-only') throw Error('no write permission')
      if (side === 'remote') doc.markdown += '\n\nTeam objection'
      if (side === 'local') {
        state.key = 'changed'
        state.brief = 'Edited in Workshop'
        save()
      }
      return apply(args)
    }
    await assert.rejects(run('write', { token: preview.id }), /Write unverified/)
    assert.equal((await run('status')).link.uncertain, true)
    await assert.rejects(run('write', { token: preview.id }), /expired/)
    const current = await run('pull')
    assert.equal(current.link.uncertain, false)
    if (side === 'remote') {
      assert.equal(current.link.remote.body, 'Old rule\n\nTeam objection')
      assert.equal(current.link.proposal.stale, true)
      assert.equal(current.link.proposal.remote.body, 'New rule')
    }
    if (side === 'local') assert.notEqual(current.link.remote.body, state.brief)
    if (side === 'read-only') assert.equal(current.link.remote.body, 'Old rule')
  }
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

test('native exchange checks local text at preview and again at write', async (t) => {
  for (const [kind, field] of [
    ['spec', 'title'], ['spec', 'brief'], ['jam', 'prompt'], ['jam', 'situation'], ['jam', 'why'], ['jam', 'text'],
  ]) {
    const { state, run, save, calls } = fixture(t)
    const { preview } = await run('preview', {}, kind)
    const question = state.base.questions.find((q) => q.id === 'Q1')
    const owner = [state.base, state, question, state.notes[0]].find((item) => Object.hasOwn(item, field))
    owner[field] = 'file:///tmp/draft'
    save()
    await assert.rejects(run('write', { token: preview.id }, kind), /private paths/, field)
    await assert.rejects(run('preview', {}, kind), /private paths/, field)
    assert.deepEqual(calls, [])
  }
})

test('FigJam checks new notes on append and leaves excluded notes local', async (t) => {
  const { state, run, save, calls } = fixture(t)
  const local = { ...state.notes[0], id: 'local', text: 'file:///tmp/draft', disposition: 'Addressed' }
  state.notes.push(local)
  save()
  const { preview } = await run('preview', {}, 'jam')
  assert.equal(preview.body.items.length, 2)
  const { link } = await run('write', { token: preview.id }, 'jam')
  local.disposition = 'Idea'
  save()
  await assert.rejects(run('preview', { token: link.token }, 'jam'), /FigJam sticky 1/)
  assert.deepEqual(calls, ['create', 'read'])
})

test('a brief can send selected ideas to FigJam before any question exists', async (t) => {
  const { state, run, save, calls } = fixture(t)
  state.base.questions = []
  state.notes.forEach((n, i) => Object.assign(n, { question: 'Brief', shareWithFigJam: i === 1 }))
  save()
  const { preview } = await run('preview', { question: 'Brief' }, 'jam')
  assert.deepEqual(preview.body.items.map((n) => n.text), [state.notes[1].text])
  assert.deepEqual(calls, [])
})

const standalone = board.replace('/board/', '/spec/')

function directEdit(nodes, change = (s) => s) {
  return async ({ specNodeId, edits: [{ pattern, newText }] }) => {
    const doc = nodes.get(specNodeId)
    doc.markdown = change(doc.markdown)
    const match = new RegExp(pattern.slice(1, -1), 'g')
    assert.equal([...doc.markdown.matchAll(match)].length, 1)
    doc.markdown = doc.markdown.replace(match, () => newText)
  }
}

test('standalone Spec updates the linked document and keeps its own title', async (t) => {
  const { run, state, nodes, figma, save } = fixture(t)
  const { specNodeId } = await figma.spec.createOnCanvasAsync({ content: '# Existing\n\nIntro\n\nOld rule\n\nEnd' })
  figma.spec.editContent = directEdit(nodes)
  state.brief = 'Intro\n\nNew rule\n\nEnd'
  save()
  const { link } = await run('pull', { url: standalone })
  const { preview } = await run('preview', { token: link.token })
  assert.equal(preview.direct, true)
  assert.equal(preview.body.change.oldText, 'Old rule')
  assert.equal(preview.body.change.newText, 'New rule')
  const { link: updated } = await run('write', { token: preview.id })
  assert.equal(updated.recovery, link.remote.markdown)
  assert.equal(updated.remote.id, specNodeId)
  assert.equal(updated.remote.markdown, '# Existing\n\n' + state.brief)
  assert.equal(updated.uncertain, false)
  assert.equal(nodes.size, 1)
  await assert.rejects(run('write', { token: preview.id }), /expired/)
})

test('whole-body preview preserves the preimage on a lost standalone receipt', async (t) => {
  const { run, nodes, figma, state } = fixture(t)
  const content = '# Proof\n\nKeep this paragraph'
  const { specNodeId } = await figma.spec.createOnCanvasAsync({ content })
  figma.spec.editContent = async (request) => {
    await directEdit(nodes)(request)
    throw Error('Lost confirmation')
  }
  const { link } = await run('pull', { url: standalone })
  const { preview } = await run('preview', { token: link.token })
  assert.equal(preview.body.change.entire, true)
  await assert.rejects(run('write', { token: preview.id }), /Write unverified/)
  assert.equal(nodes.get(specNodeId).markdown, '# Proof\n\n' + state.brief.trimEnd())
  const { link: pending } = await run('status')
  assert.equal(pending.recovery, content)
  assert.equal(pending.uncertain, true)
  await assert.rejects(run('preview', { token: pending.token }), /Write unverified/)
  const { link: fresh } = await run('pull')
  assert.equal(fresh.recovery, content)
  assert.equal(fresh.remote.body, state.brief.trimEnd())
})

test('standalone Spec guard treats punctuation literally and handles insertions and deletions', () => {
  for (const [before, after] of [
    ['Rule (1) / [2]. **bold**', 'New rule'],
    ['First\n\nLast', 'First\n\nAdd\n\nLast'],
    ['First\n\nLast', 'Last'],
    ['First', 'First\n\nLast'],
    ['First\n\nLast', 'First'],
    ['Same\n\nSame', 'Same\n\nChanged'],
    ['', 'New'],
  ]) {
    const old = '# Title\n\n' + before
    const { pattern, newText } = specChange(old, after)
    const re = new RegExp(pattern.slice(1, -1))
    assert.equal((old + '\n').replace(re, () => newText).trimEnd(), '# Title\n\n' + after)
    assert.equal(re.test('Other\n' + old), false)
    assert.equal(re.test(old + '\nOther'), false)
  }
  assert.throws(() => specChange('# Title\n\n[comment:1] Rule', 'Other'), /comments/)
  assert.throws(() => specChange('# Title\n\nRule', '$&'), /replacement/)
  assert.throws(() => specChange('# Title\n\nRule', 'Rule'), /No changed/)
})

test('standalone Spec guards the target and surrounding paragraphs inside editContent', async (t) => {
  const source = '# Title\n\nBefore\n\nRule\n\nAfter'
  for (const word of ['Title', 'Before', 'Rule', 'After']) {
    const { run, state, nodes, figma, save } = fixture(t)
    const { specNodeId } = await figma.spec.createOnCanvasAsync({ content: source })
    const changed = source.replace(word, 'Teammate')
    figma.spec.editContent = directEdit(nodes, () => changed)
    state.brief = 'Before\n\nProposed\n\nAfter'
    save()
    const { link } = await run('pull', { url: standalone })
    const { preview } = await run('preview', { token: link.token })
    await assert.rejects(run('write', { token: preview.id }), /Write unverified/)
    assert.equal((await run('status')).link.uncertain, true)
    assert.equal(nodes.get(specNodeId).markdown, changed)
    assert.equal((await run('pull')).link.remote.markdown, changed)
  }
})

test('two independent workshops racing on the same original retain all three documents', async (t) => {
  const { run, state, save, nodes, figma, dir } = fixture(t)
  const { preview } = await run('preview')
  const { link } = await run('write', { token: preview.id })
  const other = fs.mkdtempSync(path.join(os.tmpdir(), 'second-workshop-'))
  t.after(() => fs.rmSync(other, { force: true, recursive: true }))
  fs.copyFileSync(dir + '/native-spec.json', other + '/native-spec.json')
  state.brief = 'Reviewer A'
  save()
  fs.writeFileSync(other + '/state.json', JSON.stringify({ ...state, brief: 'Reviewer B' }))
  const second = (action, token) => exchange(other, { action, kind: 'spec', question: 'Q1', key: state.key, token }, async () => ({
    close() {},
    async callTool() { return { structuredContent: { sessionId: 'other' } } },
    async workshop(key, id, program) {
      return { structuredContent: { workshop: (await new async function () {}.constructor('figma', canvasCode(program))(figma)).workshop } }
    },
  }))
  const a = await run('preview', { token: link.token })
  const b = await second('preview', link.token)
  const [first, last] = await Promise.all([run('write', { token: a.preview.id }), second('write', b.preview.id)])
  assert.notEqual(first.link.proposal.url, last.link.proposal.url)
  assert.equal(nodes.get(link.remote.id).markdown, link.remote.markdown)
  assert.equal(first.link.proposal.remote.body, 'Reviewer A')
  assert.equal(last.link.proposal.remote.body, 'Reviewer B')
  state.brief = 'Revision A2'
  save()
  const next = await run('preview', { token: first.link.token })
  const updated = await run('write', { token: next.preview.id })
  assert.equal(updated.link.previous[0].url, first.link.proposal.url)
  assert.equal(nodes.get(first.link.proposal.remote.id).markdown, first.link.proposal.remote.markdown)
})
