import { test } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { checkSpec, checkFigJam } from '../../skills/workshop/scripts/workshop/figma-content.mjs'
import { destination, exchange, surgical } from '../../skills/workshop/scripts/workshop/native-figma.mjs'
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
        Object.assign(n, { markdown: content, specBlockType: 'DOCUMENT' })
        return { specNodeId: n.id }
      },
      async getContent({ specNodeId }) {
        return nodes.get(specNodeId)
      },
      async editContent({ specNodeId, edits }) {
        const n = nodes.get(specNodeId),
          [{ oldText, newText }] = edits
        n.markdown = n.markdown.replace(oldText, () => newText)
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

test('link scope, exact replacements, anchored threads and injection boundaries', () => {
  for (const url of [
    board.replace('www.figma.com', 'figma.com.invalid'),
    board + '?node-id=x',
    board.replace('https', 'http'),
    board.replace('www', 'user@www'),
  ])
    assert.throws(() => destination(url, 'jam'))
  assert.throws(() => destination(board.replace('board', 'design'), 'jam'))
  assert.equal(destination(board + '?node-id=1-2&t=secret', 'jam').node, '1:2')
  assert.throws(() => surgical('# Title\n\n[comment:id]Old[/comment:id]', 'New'), /comments/)
  assert.deepEqual(surgical('# T\n\nOne\n\nTwo', 'One\n\nThree'), { oldText: 'Two', newText: 'Three' })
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
  assert.equal(written.link.remote.body, 'Two')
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
    const apply = figma.spec.editContent
    figma.spec.editContent = async (args) => {
      if (side === 'read-only') throw Error('no write permission')
      if (side === 'remote') doc.markdown += '\n\nTeam objection'
      if (side === 'local') {
        state.key = 'changed'
        state.brief = 'Edited in Workshop'
        save()
      }
      await apply(args)
    }
    await assert.rejects(run('write', { token: preview.id }), /Write unverified/)
    assert.equal((await run('status')).link.uncertain, true)
    await assert.rejects(run('write', { token: preview.id }), /expired/)
    const current = await run('pull')
    assert.equal(current.link.uncertain, false)
    if (side === 'remote') assert.match(current.link.remote.body, /Team objection/)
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
