import fs from 'node:fs'
import path from 'node:path'
import { bindings, pull } from './figma.mjs'
import { frame, attach, comparisonImages, copySnapshots, publishSnapshots } from './snapshots.mjs'
import { createServer } from 'node:net'
import { randomUUID } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { decode } from '@toon-format/toon'
import { z } from 'zod/v4'
import { pinExample } from './compare.mjs'
import { check, apply, localChange } from './patches.mjs'
import { moduleStore } from './modules.mjs'
import { markdown, diagram, json } from './model.mjs'
import { setTimeout as delay } from 'node:timers/promises'
import { palette } from './palette.mjs'

const root = import.meta.dirname
const read = (file) => fs.readFileSync(file, 'utf8')
const parse = (file) => JSON.parse(read(file))
const save = (file, text) => {
  fs.writeFileSync(file + '.new', text, { flag: 'w' })
  fs.renameSync(file + '.new', file)
}
const inline = (data) => json(data).replaceAll('<', '\\u003c')
const answer = z.strictObject({
  key: z.string(),
  changes: z.array(z.tuple([z.string(), z.unknown()])).default([]),
  reply: z.string().trim().min(1).max(1000),
  outcomes: z
    .array(
      z.strictObject({
        uid: z.string(),
        reason: z.string().trim().min(1).max(500),
        verdict: z.enum(['Proposed', 'Explained', 'Clarify', 'Deferred', 'Declined']),
      }),
    )
    .optional(),
})
function changed(a, b) {
  const diff = (...fields) => fields.some((k) => json(a[k]) !== json(b[k]))
  const ids = []
  if (diff('questions', 'edges', 'tasks')) ids.push('interview')
  if (diff('questions', 'edges', 'start', 'cases')) ids.push('replay', 'map', 'records', 'permissions')
  if (diff('tasks', 'unknowns', 'questions')) ids.push('work')
  if (diff('architecture', 'guarantee')) ids.push('arch')
  if (diff('delivery')) ids.push('delivery')
  for (const e of b.experiments)
    if (json(e) !== json(a.experiments.find((v) => v.id === e.id))) ids.push(e.id.toLowerCase())
  return ids
}
async function port() {
  const socket = createServer()
  await new Promise((ok, fail) => socket.once('error', fail).listen(0, '127.0.0.1', ok))
  const result = socket.address().port
  await new Promise((ok) => socket.close(ok))
  return result
}

function answerBasis(m) {
  const questions = m.questions.map(({ why, ...question }) => question)
  const experiments = m.experiments.filter((e) => questions.some((q) => q.compare === e.id))
  return json({ questions, experiments, start: m.start, edges: m.edges, cases: m.cases, tasks: m.tasks })
}
function control(m, p) {
  switch (p.command) {
    case 'answers':
      if (!Array.isArray(p.answers) || p.answers.length !== m.questions.length) throw Error('Missing answers')
      m.questions.forEach((q, i) => {
        q.answer = p.answers[i]
        if (p.picked?.includes(q.id)) q.picked = true
        else delete q.picked
      })
      if (p.pin) {
        const checked = check(m)
        pinExample(checked, p.pin)
        return check(checked)
      }
      break
    case 'module':
      m.experiments = m.experiments.filter((e) => e.id !== p.module.id).concat(p.module)
      break
    case 'architecture':
      m.architecture = p.shapes
      m.guarantee = p.guarantee
      break
    case 'delivery':
      m.delivery = p.delivery
      break
    default:
      throw Error('Unknown command')
  }
  return check(m)
}

export async function run(cmd, dir, arg, links) {
  const stateFile = dir + '/state.json'
  if (!fs.existsSync(stateFile)) {
    if (cmd !== 'open' || !arg) throw Error('Open a new workshop with a design file first')
    fs.mkdirSync(dir, { recursive: true })
    if (fs.readdirSync(dir).length) throw Error('Use a new, empty workshop directory')
  } else if (cmd === 'open' && arg) throw Error('Existing workshop. Resume with open DIR or use revise.')
  if (cmd === 'exchange')
    z.coerce
      .number()
      .int()
      .min(1)
      .max(3600)
      .parse(arg || 90)
  if (cmd === 'status') return session(cmd, dir, arg, stateFile)
  const lock = dir + '/session.lock'
  if (fs.existsSync(lock)) {
    const pid = Number(read(lock))
    try {
      process.kill(pid, 0)
      throw Error('Another workshop command is active')
    } catch (e) {
      if (e.code !== 'ESRCH') throw e
    }
    fs.unlinkSync(lock)
  }
  fs.writeFileSync(lock, String(process.pid), { flag: 'wx' })
  try {
    if (cmd !== 'exchange') return await session(cmd, dir, arg, stateFile, links)
    const request = await session('next', dir, arg, stateFile)
    if (!request.pending) return request
    const stem = dir + '/exchange-' + request.key
    const packet = { key: request.key, feedback: request.pending, design: parse(request.design) }
    const file = dir + '/request.json'
    if (!fs.existsSync(file)) save(file, JSON.stringify(packet, null, 2))
    const deadline = Date.now() + 1000 * Number(arg || 90)
    while (Date.now() < deadline) {
      if (!fs.existsSync(stem + '.json')) {
        await delay(250)
        continue
      }
      try {
        return await session('reply', dir, stem + '.json', stateFile)
      } catch (error) {
        // A receipt can fail after the proposal has been saved. Never reapply it.
        if (parse(stateFile).pending?.key !== request.key) throw error
        fs.renameSync(stem + '.json', stem + '.rejected.json')
        save(file, JSON.stringify({ ...packet, error: error.message.slice(0, 500) }, null, 2))
      }
    }
    return { ...request, event: 'awaiting file reply', error: parse(file).error }
  } finally {
    fs.unlinkSync(lock)
  }
}

async function session(cmd, dir, arg, stateFile, links) {
  const site = dir + '/site',
    file = site + '/index.html'
  let state
  if (fs.existsSync(stateFile)) {
    state = JSON.parse(read(stateFile), moduleStore(dir).unpack)
    check(state.base)
    if (state.draft) check(state.draft)
  } else {
    const { brief, design, captures } = parse(arg)
    state = {
      brief: z.string().trim().min(1).max(12000).parse(brief),
      base: check(design),
      draft: null,
      key: randomUUID(),
      n: 1,
      port: await port(),
      log: [],
      rounds: [],
      last: {},
      sequence: 0,
    }
    if (links) {
      if (captures || state.base.questions.some(q => q.reference?.snapshot))
        throw Error('Open the portable draft first, then use sync to review live links')
      state.figma = bindings(state.base, links)
      state.base = (await pull(state.base, state.figma, dir)).design
      state.checked = new Date().toISOString()
    }
    if (!links) copySnapshots(path.dirname(arg), dir, state.base)
    if (captures !== undefined) state.base = attach(state.base, captures, path.dirname(arg), dir).design
  }
  if (!fs.existsSync(stateFile)) {
    for (const q of state.base.questions) delete q.picked
  }
  const { pack } = moduleStore(dir)
  const persist = () => save(stateFile, JSON.stringify(state, pack, 2))
  function editor(args, input = '') {
    const env = {
      PATH: process.env.PATH,
      HOME: dir + '/home',
      LAVISH_AXI_HOST: '127.0.0.1',
      LAVISH_AXI_LINK_HOST: '127.0.0.1',
      LAVISH_AXI_STATE_DIR: dir + '/runtime',
      LAVISH_AXI_TELEMETRY: '0',
      LAVISH_AXI_NO_OPEN: '1',
      LAVISH_AXI_PORT: String(state.port),
      LAVISH_AXI_DISCONNECT_GRACE_MS: '3600000',
    }
    const output = execFileSync(process.execPath, [root + '/editor/dist/cli.mjs', ...args], {
      input,
      env,
      encoding: 'utf8',
      maxBuffer: 16 * 1024 * 1024,
    })
    return decode(output)
  }
  const current = () => state.draft || state.base
  const status = () => ({
    key: state.pending?.key ?? state.key,
    url: state.url,
    version: state.n,
    proposal: !!state.draft,
    figma: state.figma && { checked: state.checked, message: state.figmaMessage, error: state.figmaError },
    design: dir + (state.pending ? '/pending.json' : '/current.json'),
    spec: dir + '/handoff.md',
    pending: state.pending?.feedback,
    ended: state.ended,
  })
  function publish(preview, step = 0) {
    const { key, brief, base, n, log, last, rounds } = state
    const draft = preview || state.draft,
      m = draft || base
    const sequence = (state.sequence = Math.max(Date.now(), state.sequence + 1))
    const label = preview ? 'Live preview' : draft ? 'Proposal on v' + n : 'Draft v' + n
    const data = {
      figma: (state.figma || state.nextFigma) && {
        images: comparisonImages(dir, base, draft),
        changed: (draft?.questions || []).filter(q => q.reference?.snapshot &&
          json(q.reference) !== json(base.questions.find(prev => prev.id === q.id)?.reference)).map(q => q.id),
        checked: state.checked,
        ids: Object.keys(state.nextFigma || state.figma),
        message: state.figmaMessage || 'Linked frames loaded',
        error: state.figmaError,
        previous: draft ? Object.fromEntries(base.questions.map(q => [q.id, q.reference])) : {},
        enabled: !draft && base.questions.some(q => state.figma[q.id] && state.figma[q.id] === frame(q.reference?.url)),
      },
      key,
      brief,
      base,
      draft,
      n,
      log,
      last,
      rounds,
      sequence,
      label,
      streaming: !!preview,
      step,
      changed: preview ? changed(current(), preview) : state.changed || [],
    }
    publishSnapshots(dir, site, base, draft)
    persist()
    if (!preview) {
      save(dir + '/current.json', JSON.stringify(m, null, 2))
      save(dir + '/handoff.md', markdown(base, 'Draft v' + n, brief, log))
      if (draft) save(dir + '/proposal.md', markdown(draft, label, brief, log))
      else fs.rmSync(dir + '/proposal.md', { force: true })
    }
    save(site + '/snapshot.json', inline(data))
    save(
      file,
      '<!doctype html><html lang="en" data-lavish-annotate="off"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Alignment Workshop</title><style>' +
        read(root + '/style.css') +
        read(root + '/canvas.css') +
        '</style><script type="application/json" data-lavish-revisions>' +
        inline(rounds.slice(-6)) +
        '</script></head><body><div id="app"></div><div id="drawing"><pre class="mermaid">' +
        diagram(m) +
        '</pre></div><script type="application/json" id="payload">' +
        inline(data) +
        '</script><script src="app.js"></script><script src="mermaid.min.js"></script><script>mermaid.initialize({startOnLoad:false,securityLevel:"strict",theme:"neutral",fontFamily:"-apple-system, sans-serif",flowchart:{htmlLabels:false,curve:"basis",nodeSpacing:25,rankSpacing:35,padding:10}})</script></body></html>',
    )
  }
  if (cmd === 'status') return status()
  if (cmd === 'open' || cmd === 'reopen') {
    if (state.ended && cmd !== 'reopen')
      throw Error('Review ended. Use reopen only at the operator’s request.')
    fs.cpSync(root + '/assets', site, { recursive: true })
    if (state.base.returnsLab) palette(dir)
    publish()
    const { session } = editor([file, ...(cmd === 'reopen' ? ['--reopen'] : [])])
    if (!session?.url || session.status === 'ended')
      throw Error('Review ended. Reopen only at the operator’s request.')
    state.url = session.url
    state.ended = false
    persist()
    return status()
  }
  if (cmd === 'export') {
    if (state.pending || state.draft) throw Error('Resolve pending feedback or proposals before export')
    if (!arg) throw Error('Supply a new export directory')
    fs.mkdirSync(arg, { mode: 0o700 })
    try {
      const { brief, base: design } = state
      copySnapshots(dir, arg, design)
      save(arg + '/design.json', JSON.stringify({ brief, design }, null, 2))
      save(arg + '/handoff.md', markdown(design, 'Draft v' + state.n, brief))
      return { bundle: path.resolve(arg) }
    } catch (error) {
      fs.rmSync(arg, { recursive: true })
      throw error
    }
  }
  if (cmd === 'close') {
    if (state.pending) throw Error('Pending feedback. Reply before closing.')
    editor(['stop', '--port', String(state.port)])
    state.ended = true
    persist()
    return status()
  }
  function receipt() {
    if (!state.receipt || state.ended) return
    editor(['reply', file, '--agent-reply-file', '-'], state.receipt)
    delete state.receipt
    persist()
  }
  receipt()
  function finish(model, reply, outcomes = [], decision) {
    let question
    try {
      question = JSON.parse(state.pending?.feedback[0]?.focus || '{}')?.question
    } catch {}
    if (!/^Q[1-9]\d*$/.test(question)) question = undefined
    const old = current()
    if (decision === 'keep') {
      state.base = state.draft
      state.n++
    }
    if (decision) {
      if (decision === 'keep' && state.nextFigma) state.figma = state.nextFigma
      delete state.nextFigma
      if (state.figma && state.figmaMessage?.startsWith('Changed'))
        state.figmaMessage = decision === 'keep' ? 'Update kept' : 'Update discarded'
    }
    if (decision) state.draft = null
    else if (json(old) !== json(model)) state.draft = model
    const id = 'r' + (state.rounds.length + 1)
    state.changed = changed(old, current())
    for (const name of state.changed) state.last[name] = id
    state.log.push(...outcomes.map((o) => ({ ...o, rev: id })))
    state.rounds.push({
      id,
      label: 'Round ' + (state.rounds.length + 1),
      timestamp: new Date().toISOString(),
      summary: reply,
      question,
    })
    if (decision || json(old) !== json(current())) {
      const before = state.key
      state.key = randomUUID()
      // Only a non-behavioral reply can carry queued choices across one revision.
      state.carryAnswers =
        !decision && state.pending && answerBasis(old) === answerBasis(current()) ? before : undefined
    }
    save(
      dir + '/' + id + '.json',
      JSON.stringify({ key: state.key, model: current(), reply, outcomes, decision }, pack, 2),
    )
    delete state.pending
    if (!state.ended)
      state.receipt = [
        reply,
        ...outcomes
          .filter((o) => o.reason !== reply)
          .map((o) => '#' + o.uid + ' · ' + o.verdict + ' — ' + o.reason),
      ].join('\n')
    publish()
    fs.rmSync(dir + '/pending.json', { force: true })
    fs.rmSync(dir + '/request.json', { force: true })
    receipt()
    return { ...status(), reply }
  }
  async function sync() {
    if (state.pending || state.draft || state.ended) throw Error('Settle the current proposal before checking Figma.')
    const sources = links ? bindings(state.base, links) : state.figma
    if (!sources || !links && Object.entries(sources).some(([id, url]) =>
      frame(state.base.questions.find(q => q.id === id)?.reference?.url) !== url))
      throw Error('Confirm the current frame links with sync DIR --figma Q1=URL.')
    const result = await pull(state.base, sources, dir)
    state.checked = new Date().toISOString()
    delete state.figmaError
    if (links) {
      if (result.changes.length) state.nextFigma = { ...state.figma, ...sources }
      else state.figma = { ...state.figma, ...sources }
    }
    state.figmaMessage = result.changes.length ? 'Changed · ' + result.changes.join(', ') : 'No changes'
    const reply = result.changes.length
      ? 'Figma changed for ' + result.changes.join(', ') + '. Compare both versions before keeping this proposal.'
      : 'Checked Figma. No changes to the linked frames.'
    return { ...result, reply }
  }
  if (cmd === 'sync' || cmd === 'watch-figma') {
    let result
    try {
      result = await sync()
    } catch (error) {
      if (cmd === 'sync') throw error
      state.figmaError = 'Automatic checks paused. Check Figma access and retry.'
      publish()
      return status()
    }
    const { design, changes, reply } = result
    if (changes.length) return { ...finish(design, reply), changes }
    publish()
    return { ...status(), changes, reply }
  }
  if (cmd === 'refresh') {
    if (state.pending || state.draft || state.ended) throw Error('Refresh an open, settled draft')
    const { key, captures } = parse(arg)
    if (key !== state.key) throw Error('Stale revision')
    const { design, changes } = attach(state.base, captures, path.dirname(arg), dir)
    if (!changes.length) return { ...status(), changes }
    const reply = 'Updated Figma evidence for ' + changes.join(', ') + '. Review these choices again.'
    return { ...finish(design, reply), changes }
  }
  if (cmd === 'next') {
    if (state.pending || state.ended) return status()
    const seconds = z.coerce
      .number()
      .int()
      .min(1)
      .max(3600)
      .parse(arg || 90)
    const { session, prompts, artifact_failures } = editor([
      'poll',
      file,
      '--timeout-ms',
      String(seconds * 1000),
    ])
    if (session.session_ended || session.status === 'ended') {
      state.ended = true
      persist()
    }
    if (!prompts?.length) return { ...status(), event: session.status, artifact_failures }
    const seen = new Set()
    const feedback = prompts.map((item, i) => {
      let uid = String(item.uid || 'item-' + i)
      while (seen.has(uid)) uid += '-'
      seen.add(uid)
      return { ...item, uid }
    })
    save(dir + '/feedback-' + (state.rounds.length + 1) + '.json', JSON.stringify(feedback, null, 2))
    const reviews = [],
      outcomes = []
    let model = structuredClone(current()),
      decision
    for (const { uid, prompt, tag, selector, text, attachments } of feedback) {
      if (tag === 'button' && prompt.startsWith('Workshop / ')) {
        let verdict = 'Proposed',
          reason = 'Updated the proposal.'
        try {
          const p = JSON.parse(prompt.split('\n\nContext data:\n')[1])
          if (
            p.key !== state.key &&
            !(p.command === 'answers' && state.carryAnswers && state.carryAnswers === p.key)
          )
            throw Error('Outdated revision. Review the latest design and send again.')
          if (p.command === 'figma') {
            if (feedback.length !== 1) throw Error('Check Figma separately from other feedback.')
            let result
            try {
              result = await sync()
            } catch {
              state.figmaError = 'Could not verify Figma. The last capture is unchanged. Check access and retry.'
              throw Error(state.figmaError)
            }
            model = result.design
            reason = result.reply
            verdict = result.changes.length ? 'Proposed' : 'Explained'
          } else if (['keep', 'discard'].includes(p.command)) {
            if (feedback.length !== 1 || !state.draft)
              throw Error('Send keep or discard separately for a pending proposal.')
            decision = p.command
            verdict = decision === 'keep' ? 'Kept' : 'Discarded'
            reason = decision === 'keep' ? 'Saved as the next draft.' : 'Restored the prior draft.'
          } else model = control(structuredClone(model), p)
        } catch (e) {
          verdict = 'Deferred'
          reason = e.message.slice(0, 240)
        }
        outcomes.push({ uid, verdict, reason })
      } else {
        const [message, focus] = prompt.split('\n\nCanvas focus: ')
        const local = feedback.length === 1 && tag === 'message' && localChange(model, message)
        if (local) {
          try {
            model = apply(model, local.batch)
            if (local.pick) model.questions.find((q) => q.id === local.pick).picked = true
            outcomes.push({ uid, verdict: 'Proposed', reason: local.reply })
            continue
          } catch {}
        }
        reviews.push({ uid, tag, selector, text, attachments, prompt: message, focus })
      }
    }
    if (!reviews.length) return finish(model, outcomes.map((o) => o.reason).join(' '), outcomes, decision)
    state.pending = { key: randomUUID(), model, feedback: reviews, outcomes }
    save(dir + '/pending.json', JSON.stringify(model, null, 2))
    persist()
    return status()
  }
  const response = answer.parse(typeof arg === 'string' ? parse(arg) : arg)
  if (status().key !== response.key) throw Error('Stale revision')
  const pending = state.pending
  if (cmd === 'revise' ? !!pending : !pending)
    throw Error('Use reply for pending feedback and revise for a new proposal')
  let model = pending?.model || current()
  if (response.changes.length) model = apply(model, response.changes)
  if (cmd === 'preview') {
    publish(model, response.changes.length)
    return status()
  }
  const outcomes =
    response.outcomes ||
    pending?.feedback.map(({ uid }) => ({
      uid,
      reason: response.reply,
      verdict: response.changes.length ? 'Proposed' : 'Explained',
    })) ||
    []
  const ids = pending?.feedback.map((r) => r.uid) || []
  if (outcomes.length !== ids.length || ids.some((uid) => !outcomes.some((o) => o.uid === uid)))
    throw Error('Reply once per feedback UID')
  return finish(model, response.reply, [...(pending?.outcomes || []), ...outcomes])
}
