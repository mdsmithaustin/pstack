import { displayRequest, formats, chartExample } from './simulation.mjs'
import { hostPath, editorDisconnected, matchesEditor } from './host.mjs'
import {
  checkOriginal, hasDisplacement, hasOutput, installOutput, preparationId, publicationFiles, publicationVersion, readOutput as read,
  recoverOutputs, recoveryId, ReviewChanged, runtimeFiles, switchPublication, verifyEntry, verifyOutputs, verifyPreparation, verifyPublicationLinks, writeExclusive, writeOwned,
} from './publication.mjs'
import { editorRequest, freshHealth } from './editor-request.mjs'
import { advanceIntent } from './bridge.mjs'
import { illustrations, illustrationTarget, basis as illustrationBasis } from './illustrations.mjs'
import {
  briefDigest,
  findings as focusedFindings,
  recordFinding,
  scopedDecisions,
  potetoReturn,
} from './focused.mjs'
import { subjects, subject } from './subjects.mjs'
import {
  prose,
  nextBrief,
  finalBrief,
  briefEdit,
  replacement,
  invalidate,
  invalidatePolls,
  notebook,
  links as wordingLinks,
  mismatches,
} from './brief.mjs'
import fs from 'node:fs'
import { isDeepStrictEqual } from 'node:util'
import { Readable } from 'node:stream'
import path from 'node:path'
import { bindings, pull, previewFrame } from './figma.mjs'
import { restorationKeys, forwardRestoration } from './recovery.mjs'
import { walkthrough } from './walkthrough.mjs'
import { importScreens, frame, attach, comparisonImages, copySnapshots, captureHashes, prepareSnapshots, publishedCapture, installCapture, pruneSnapshots } from './snapshots.mjs'
import { createServer } from 'node:net'
import { createHash, randomUUID } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { decode } from '@toon-format/toon'
import { z } from 'zod/v4'
import { logIdea, trialStatus } from './ideas.mjs'
import { requestCheck, finding } from './investigation.mjs'
import { grounding, beginReview, continueInterview } from './grilling.mjs'
import { pinExample } from './compare.mjs'
import { check, apply, localChange, customAnswer } from './patches.mjs'
import { moduleStore } from './modules.mjs'
import { markdown, diagram, json, active, choice, ready, clearInactivePicks } from './model.mjs'
import { setTimeout as delay } from 'node:timers/promises'
import { reviewers, pollCommand, stale, challenge, tally } from './polls.mjs'
import { palette } from './palette.mjs'

function roundText(questions) {
  const count = questions.length
  return count === 1
    ? 'Next decision · ' + questions[0].prompt
    : count + ' decisions are ready. Start with ' + questions[0].id + ' or switch to Text to see them together.'
}

const pollAdvice = 'Check the conversation before retrying. A retry cannot recover feedback removed from the queue. Ask the reviewer to resend missing feedback.'
const reopenReply = 'Run reopen DIR only at the operator’s request, then run next DIR.'

function replyAdvice(retry = 'Run next DIR.') {
  return `Active listener? Run pause DIR. Receipt stays pending. Check the conversation before retrying. Missing? ${retry} Already visible? Stay paused to avoid duplicate replies.`
}

const root = import.meta.dirname
const parse = (file) => JSON.parse(read(file))
export function fileMatches(ino, text) {
  return name => (typeof name === 'number' ? fs.fstatSync(name).ino === ino : owns(name, ino)) && read(name) === text
}

export function prepareSave(file, text, temp = file + '.new') {
  const prepared = writeExclusive(temp, text)
  const matches = fileMatches(Number(prepared.identity.ino), text)
  let linked = false
  return {
    discard() {
      if (!fs.lstatSync(temp, { throwIfNoEntry: false })) return
      if (linked) verifyEntry(file, prepared)
      takeFile(temp, claimed => {
        verifyEntry(claimed, prepared)
        if (linked) verifyEntry(file, prepared)
        return true
      })
    },
    matches,
    commit(exclusive, original, beforeLink) {
      if (!matches(temp)) throw new ReviewChanged(temp)
      if (original) installOutput(temp, file, original, prepared, beforeLink)
      else if (exclusive) {
        fs.linkSync(temp, file)
        linked = true
        verifyEntry(file, prepared)
      } else fs.renameSync(temp, file)
    },
  }
}

export function save(file, text, exclusive = false) {
  const prepared = prepareSave(file, text)
  try {
    prepared.commit(exclusive)
  } finally {
    prepared.discard()
  }
}
const inline = (data) => json(data).replaceAll('<', '\\u003c')
const payloadScript = snapshot => '<script type="application/json" id="payload">' + snapshot + '</script>'
const chartLabel = z.string().trim().min(1).max(45)
const answer = z.strictObject({
  view: z.enum(['Both','Preview','States','Trace','Plain text','Markdown','Code']).optional(),
  chart: z.array(z.strictObject({ from: chartLabel, action: chartLabel, to: chartLabel })).min(1).max(9).optional(),
  key: z.string(),
  changes: z.array(z.tuple([z.string(), z.unknown()])).default([]),
  reply: z.string().trim().min(1).max(1000),
  briefEdit: briefEdit.optional(),
  answers: z.array(z.strictObject({
    id: z.string(),
    quote: customAnswer,
    option: z.string().optional(),
  })).min(1).optional(),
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
async function port(requested = 0) {
  const socket = createServer()
  await new Promise((ok, fail) => socket.once('error', fail).listen(requested, '127.0.0.1', ok))
  const result = socket.address().port
  await new Promise((ok) => socket.close(ok))
  return result
}

function editorStateId(dir) {
  const runtime = dir + '/runtime'
  const folder = fs.existsSync(runtime) ? fs.realpathSync(runtime) : path.join(fs.realpathSync(dir), 'runtime')
  const file = path.join(folder, 'state.json')
  return createHash('sha256').update(file).digest('hex').slice(0, 16)
}

async function portFree(saved) {
  try {
    await port(saved)
    return true
  } catch (error) {
    if (error.code !== 'EADDRINUSE') throw error
    return false
  }
}

export async function checkPort(dir, saved = parse(dir + '/state.json').port, advice = 'Retry this command when the port is free.') {
  if (!Number.isInteger(saved)) throw Error('Invalid Workshop port')
  if (await portFree(saved)) return false
  const owned = await fetch(`http://127.0.0.1:${saved}/health`, {
    redirect: 'error',
    signal: AbortSignal.timeout(2000),
  })
    .then(response => fs.existsSync(dir + '/runtime') && matchesEditor(response, editorStateId(dir)))
    .catch(() => false)
  if (owned) return true
  throw Error(`Port ${saved} is in use. ${advice}`)
}

async function shutdownComplete(dir, saved) {
  const deadline = Date.now() + 2000
  const origin = 'http://127.0.0.1:' + saved
  const stateId = editorStateId(dir)
  async function stopped() {
    if (await portFree(saved)) return true
    const response = await freshHealth(origin).catch(() => null)
    if (!response) return portFree(saved)
    if (await matchesEditor(response, stateId).catch(() => false)) return false
    throw Error(`Port ${saved} is in use. Retry this command when the port is free.`)
  }
  while (Date.now() < deadline) {
    if (await stopped()) return true
    await delay(100)
  }
  return stopped()
}

function answerBasis(m) {
  const questions = m.questions.map(({ why, ...question }) => question)
  const experiments = m.experiments.filter((e) => questions.some((q) => q.compare === e.id))
  return json({ questions, experiments, start: m.start, edges: m.edges, cases: m.cases, tasks: m.tasks })
}
function recordAnswers(model, changes) {
  const next = structuredClone(model)
  const available = new Map(ready(next).map(q => [q.id, q]))
  const ids = []
  for (const change of changes) {
    const q = available.get(change.pick)
    if (!q || ids.includes(q.id)) throw Error('Answer each available question once.')
    if (change.other) {
      q.answer = -1
      q.other = customAnswer.parse(change.other)
    } else {
      if (!q.options[change.answer]) throw Error('Choose an available answer for ' + q.id)
      q.answer = change.answer
      delete q.other
    }
    q.picked = true
    ids.push(q.id)
  }
  clearInactivePicks(next)
  if (ids.some(id => !ready(next).some(q => q.id === id)))
    throw Error('A changed answer closed another question. Review this round again.')
  return check(next)
}

function control(m, p) {
  switch (p.command) {
    case 'answers':
      if (!Array.isArray(p.answers) || p.answers.length !== m.questions.length) throw Error('Missing answers')
      m.questions.forEach((q, i) => {
        q.answer = p.answers[i]
        if (q.answer === -1) q.other = customAnswer.parse(p.other?.[q.id])
        else delete q.other
        if (p.picked?.includes(q.id)) q.picked = true
        else delete q.picked
      })
      clearInactivePicks(m)
      if (ready(m).some((q) => q.other && !q.picked)) throw Error('Choose a result or enter your own answer.')
      if (p.pin) {
        const checked = check(m)
        pinExample(checked, p.pin)
        return check(checked)
      }
      break
    case 'module':
      if (p.module.scenario || m.experiments.some((e) => e.scenario && e.id === p.module.id))
        throw Error('A generated scenario belongs to its decision.')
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

async function editorSession(dir, state) {
  if (!Number.isInteger(state.port)) throw Error('Invalid Workshop port')
  const client = await import('./editor/dist/client.mjs')
  const absolute = await client.canonicalFile(dir + '/site/index.html')
  const origin = 'http://127.0.0.1:' + state.port
  const key = client.sessionKey(absolute)
  if (state.url !== origin + '/session/' + key)
    throw Error('Workshop session changed. Reopen the directory.')
  return { client, origin, absolute, key, dir, port: state.port, stateId: editorStateId(dir) }
}

function siteBytes(dir, name) {
  const file = path.join(dir, 'site', name)
  const entry = fs.lstatSync(file, { throwIfNoEntry: false })
  if (!entry?.isFile()) return
  return fs.readFileSync(file)
}

const generatedFiles = [...runtimeFiles, 'walkthrough.html']

function generatedBytes(dir, state, name) {
  return name === 'walkthrough.html' ? Buffer.from(walkthrough(dir, state)) : fs.readFileSync(root + '/assets/' + name)
}

function hasSiteAssets(dir, state, upgrades) {
  let complete = true
  for (const name of generatedFiles) {
    const bytes = siteBytes(dir, name)
    if (bytes?.equals(generatedBytes(dir, state, name))) continue
    if (!upgrades) return false
    if (bytes) upgrades.set(name, bytes)
    complete = false
  }
  return complete && hasCaptures(dir, state)
}

function hasCaptures(dir, state) {
  for (const sha256 of captureHashes(state)) {
    if (!/^[a-f0-9]{64}$/.test(sha256)) return false
    const bytes = siteBytes(dir, 'references/' + sha256 + '.png')
    if (!bytes || createHash('sha256').update(bytes).digest('hex') !== sha256) return false
  }
  return true
}

function prepareSite(dir, state, install) {
  fs.cpSync(root + '/assets', dir + '/site', {
    recursive: true,
    filter(src, dest) {
      if (!install || fs.statSync(src).isDirectory()) return true
      if (!fs.existsSync(dest)) install(dest, fs.readFileSync(src))
      return false
    },
  })
  if (!install && state.base.returnsLab) palette(dir)
}

function generatedUpgrade(dir, state, guard, name, actual) {
  const bytes = generatedBytes(dir, state, name)
  if (actual.equals(bytes)) return
  const original = path.join(guard, 'originals', 'original-' + name)
  if (!fs.existsSync(original) || !fs.readFileSync(original).equals(actual))
    throw new ReviewChanged(path.join(dir, 'site', name))
  return bytes
}

function checkGenerated(dir, state, guard, install) {
  for (const name of generatedFiles) {
    const dest = path.join(dir, 'site', name)
    const identity = fs.lstatSync(dest, { bigint: true, throwIfNoEntry: false })
    if (!identity?.isFile()) continue
    const actual = fs.readFileSync(dest)
    const bytes = generatedUpgrade(dir, state, guard, name, actual)
    if (bytes) install?.(dest, bytes, { identity, bytes: actual })
  }
}

function siteInstaller(staging) {
  return function install(dest, bytes, original, beforeLink) {
    const temp = path.join(staging, path.basename(dest))
    const prepared = writeExclusive(temp, bytes, 0o600)
    try {
      installOutput(temp, dest, original, prepared, beforeLink)
    } finally {
      discardOutput(temp, prepared.identity, prepared.bytes)
    }
    return prepared.identity
  }
}

function restoreSite(dir, state, guard, restore) {
  const staging = preparePublication(fs.realpathSync(dir))
  const install = siteInstaller(staging)
  try {
    if (!restore) {
      prepareSnapshots(dir, state, dir + '/site').install(install)
      const file = dir + '/site/walkthrough.html'
      if (!fs.existsSync(file)) install(file, walkthrough(dir, state))
    }
    prepareSite(dir, state, install)
    if (guard) checkGenerated(dir, state, guard, install)
    restore?.(install)
  } finally {
    removePreparation(staging)
  }
}

async function checkResumePort(dir, port, wasLive) {
  const live = await checkPort(dir, port)
  if (wasLive && !live) throw Error(`Could not confirm the review on port ${port}. Retry this command.`)
  return live
}

export function sameRevision(state, other) {
  return state.key === other?.key && state.sequence === other?.sequence && state.workspace === other?.workspace
}

export function decodeReview(dir, bytes, { allowMissingModel = false } = {}) {
  const state = JSON.parse(bytes, moduleStore(dir).unpack)
  if (!state?.key || typeof state.key !== 'string' || typeof state.brief !== 'string' ||
      !Number.isSafeInteger(state.n) || !Array.isArray(state.log) || !Array.isArray(state.rounds) ||
      !state.last || typeof state.last !== 'object') throw new ReviewChanged(dir + '/state.json')
  const models = [state.base]
  if (state.draft != null) models.push(state.draft)
  if (state.pending) {
    if (state.pending.model === undefined && !allowMissingModel) throw new ReviewChanged(dir + '/state.json')
    if (state.pending.model !== undefined) models.push(state.pending.model)
  }
  for (const model of models) {
    if (!isDeepStrictEqual(model, check(model))) throw new ReviewChanged(dir + '/state.json')
  }
  return state
}

export function checkPublishedRevision(dir, state, originals) {
  const bytes = name => originals ? originals.get(path.join('site', name))?.bytes : siteBytes(dir, name)
  const page = bytes('index.html')?.toString()
  const payload = page?.match(/<script type="application\/json" id="payload">([^<]+)<\/script>/)?.[1]
  const revisions = []
  for (const data of [bytes('snapshot.json'), payload]) {
    if (!data) continue
    let published
    try {
      published = JSON.parse(data)
    } catch {
      continue
    }
    if (published?.workspace && published.key && Number.isSafeInteger(published.sequence)) revisions.push(published)
  }
  const current = revisions.find(revision => sameRevision(state, revision) && restorationKeys(revision))
  for (const published of revisions) {
    if ((state.workspace && published.workspace !== state.workspace) || !Number.isSafeInteger(state.sequence) ||
        published.sequence > state.sequence) throw new ReviewChanged(dir + '/state.json')
    if (published.sequence === state.sequence && published.key !== state.key) {
      const marker = current && forwardRestoration(published, current)
      if (!marker) throw new ReviewChanged(dir + '/state.json')
      current.restoredRevision = marker
    }
  }
  return current
}

async function canResume(dir, guard, wasLive) {
  const state = parse(dir + '/state.json')
  const file = dir + '/site/index.html'
  if (!await checkResumePort(dir, state.port, wasLive) || state.ended || !state.url || !fs.existsSync(file)) return false
  if (!fs.lstatSync(file).isFile()) return false
  const review = await editorSession(dir, state)
  if (!(await confirmReview(review))?.active) return false
  const snapshot = dir + '/site/snapshot.json'
  if (!fs.lstatSync(snapshot, { throwIfNoEntry: false })?.isFile()) return false
  const data = read(snapshot)
  try {
    if (!sameRevision(state, JSON.parse(data))) return false
  } catch (error) {
    if (error instanceof SyntaxError) return false
    throw error
  }
  const page = siteBytes(dir, 'index.html')
  const html = page?.toString()
  if (!Number.isSafeInteger(state.sequence) || !html?.match(/<html\b[^>]*\sdata-lavish-live-reload-root(?=[\s>])/i) ||
      !html.includes(payloadScript(data)) || !html.endsWith('</body></html>')) return false
  if (!hasSiteAssets(dir, state)) {
    if (!guard) return false
    const saved = decodeReview(dir, read(dir + '/state.json'))
    if (!sameRevision(state, saved)) throw new ReviewChanged(dir + '/state.json')
    restoreSite(dir, saved, guard)
    if (!hasSiteAssets(dir, saved)) throw new ReviewChanged(dir + '/site')
    if (!(await confirmReview(review))?.active)
      throw Error(`Could not confirm the review on port ${state.port}. Retry this command.`)
    if (!siteBytes(dir, 'index.html')?.equals(page) || siteBytes(dir, 'snapshot.json')?.toString() !== data ||
        !hasSiteAssets(dir, saved)) throw new ReviewChanged(dir + '/site')
  }
  return sameRevision(state, parse(dir + '/state.json'))
}

async function confirmReview({ dir, port, origin, key, stateId }) {
  const options = { method: 'POST', headers: { origin } }
  const response = await editorRequest(origin, stateId, origin + '/api/' + key + '/listener', options, 3000)
    .catch(() => null)
  if (response?.status === 409) return null
  const listener = response?.ok && await response.json().catch(() => null)
  if (typeof listener?.active === 'boolean') return listener
  await checkPort(dir, port)
  throw Error(`Could not confirm the review on port ${port}. Retry this command.`)
}

class UnfinishedPublication extends Error {
  constructor(cause) {
    super(`The review was saved. Open the review again to finish publishing. ${cause.message}`, { cause })
  }
}

function retainedEdit(staging, name, version) {
  const file = path.join(staging, version, name)
  const entry = fs.lstatSync(file, { throwIfNoEntry: false })
  if (!entry) return
  if (!entry.isFile()) throw new ReviewChanged(file)
  const reference = path.join(staging, version === 'old' ? 'original' : 'expected', name)
  if (!fs.existsSync(reference) || !fs.readFileSync(file).equals(fs.readFileSync(reference))) return file
}

function releaseInstallation(file, source, identity = fs.lstatSync(file, { bigint: true, throwIfNoEntry: false })) {
  if (!identity) return
  if (!identity.isFile() || !fs.lstatSync(source, { throwIfNoEntry: false })?.isFile()) throw new ReviewChanged(file)
  verifyEntry(file, { identity, bytes: fs.readFileSync(source) })
  fs.unlinkSync(file)
}

function renderOutputs(dir, state, { preview, step = 0, restoredRevision, captures, stage, persist, markdownBrief = finalBrief(state) }) {
  const site = dir + '/site'
  const { key, brief, base, n, log, last, rounds } = state
  const draft = preview || state.draft, m = draft || base
  const label = preview ? 'Live preview' : draft ? 'Proposal on v' + n : 'Draft v' + n
  const data = {
    figma: (state.figma || state.nextFigma) && {
      images: comparisonImages(dir, base, draft, captures),
      changed: subjects(draft)
        .filter(
          (q) =>
            q.reference?.snapshot &&
            json(q.reference) !== json(subjects(base).find((prev) => prev.id === q.id)?.reference),
        )
        .map((q) => q.id),
      checked: state.checked,
      ids: Object.keys(state.nextFigma || state.figma),
      message: state.figmaMessage || 'Linked frames loaded',
      error: state.figmaError,
      previous: draft ? Object.fromEntries(subjects(base).map((q) => [q.id, q.reference])) : {},
      enabled:
        !draft &&
        subjects(base).some((q) => state.figma[q.id] && state.figma[q.id] === frame(q.reference?.url)),
    },
    frameReview: state.frameReview?.id,
    workspace: state.workspace,
    reviewers: state.reviewers,
    polls: state.polls,
    key,
    brief,
    originalBrief: state.originalBrief,
    notes: state.notes || [],
    briefEdit: state.briefEdit,
    finalBrief: markdownBrief,
    acknowledgments: state.returnAcks || [],
    returnReady: state.returnKey === state.key && !draft && !state.pending,
    focused: scopedDecisions(state),
    conflicts: mismatches(state),
    base,
    draft,
    n,
    log,
    last,
    rounds,
    sequence: state.sequence,
    restoredRevision,
    label,
    followUp: state.followUp,
    grill: state.grill,
    context: state.context,
    illustrations: Object.fromEntries(m.questions.flatMap(q => {
      const item = state.illustrations?.[q.id]
      return item && item.basis === illustrationBasis(q, m.title) ? [[q.id, item]] : []
    })),
    streaming: !!preview,
    step,
    changed: preview ? changed(state.draft || base, preview) : state.changed || [],
  }
  const write = stage ?? save
  if (!preview) {
    write(site + '/walkthrough.html', walkthrough(dir, state))
    write(dir + '/brief.md', data.finalBrief)
    if (data.returnReady) write(dir + '/poteto.md', potetoReturn(state, data.finalBrief))
  }
  persist?.(stage)
  if (!preview) {
    write(dir + '/current.json', JSON.stringify(m, null, 2))
    write(
      dir + '/handoff.md',
      markdown(base, 'Draft v' + n, brief, log, state.context, undefined, state.polls),
    )
    if (draft)
      write(
        dir + '/proposal.md',
        markdown(
          draft,
          label,
          state.briefEdit ? replacement(brief, state.briefEdit, draft) : brief,
          log,
          state.context,
          state.followUp,
          state.polls,
        ),
      )
    else if (stage) stage(dir + '/proposal.md')
    else fs.rmSync(dir + '/proposal.md', { force: true })
  }
  const snapshot = inline(data)
  write(site + '/snapshot.json', snapshot)
  write(
    site + '/index.html',
    '<!doctype html><html lang="en" data-lavish-annotate="off" data-lavish-live-reload-root><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PStack Workshop</title><style>' +
      read(root + '/style.css') +
      read(root + '/canvas.css') +
      read(root + '/ideas.css') +
      read(root + '/brief.css') +
      read(root + '/comparison.css') +
      '</style><script type="application/json" data-lavish-revisions>' +
      inline(rounds.slice(-6)) +
      '</script></head><body><div id="app"></div><div id="drawing"><pre class="mermaid">' +
      diagram(m) +
      '</pre></div>' +
      payloadScript(snapshot) +
      '<script src="app.js"></script><script src="mermaid.min.js"></script><script>mermaid.initialize({startOnLoad:false,securityLevel:"strict",theme:"neutral",fontFamily:"-apple-system, sans-serif",flowchart:{htmlLabels:false,curve:"basis",nodeSpacing:25,rankSpacing:35,padding:10}})</script></body></html>',
  )
}

function finishPublication(dir, staging, assets) {
  const hasAssets = verifyPreparation(staging, assets, true)
  verifyPublicationLinks(staging)
  const version = publicationVersion(staging)
  const linked = version === 'new' && fs.lstatSync(path.join(staging, 'current')).isSymbolicLink()
  let outputs
  function matchesSaved(name, bytes, saved) {
    if (!saved) return false
    if (runtimeFiles.includes(path.basename(name)))
      return bytes && generatedBytes(dir, undefined, path.basename(name)).equals(bytes)
    if (!outputs) {
      const state = decodeReview(dir, saved)
      outputs = new Map()
      renderOutputs(dir, state, {
        stage(dest, text) {
          if (text !== undefined) outputs.set(path.relative(dir, dest), Buffer.from(text))
        },
      })
    }
    if (!bytes) return (name === 'poteto.md' || name === 'proposal.md') && !outputs.has(name)
    return outputs.get(name)?.equals(bytes)
  }
  if (version === 'old') verifyOutputs(staging, 'old', true, hasAssets && assets)
  verifyOutputs(staging, 'new', !!version, hasAssets && assets, linked && matchesSaved)
  for (const folder of [dir, path.join(dir, 'site')]) {
    if (folder !== dir && !fs.lstatSync(folder, { throwIfNoEntry: false })) continue
    for (const entry of fs.readdirSync(folder, { withFileTypes: true })) {
      if (!entry.isSymbolicLink()) continue
      const dest = path.join(folder, entry.name)
      const name = path.relative(dir, dest)
      verifyPreparation(staging, assets, true)
      const source = path.join(staging, 'current', name)
      const identity = fs.lstatSync(dest, { bigint: true })
      const target = path.resolve(folder, fs.readlinkSync(dest))
      if (target !== source) {
        if (target.startsWith(staging + path.sep) || (assets && target.startsWith(assets + path.sep)) ||
            fs.lstatSync(path.join(staging, 'old', name), { throwIfNoEntry: false }) ||
            fs.lstatSync(path.join(staging, 'new', name), { throwIfNoEntry: false }))
          throw Error('Review link changed at ' + dest)
        continue
      }
      if (fs.existsSync(source)) {
        const reference = path.join(staging, version === 'new' ? 'expected' : 'original', name)
        if (!fs.lstatSync(reference, { throwIfNoEntry: false })?.isFile()) throw new ReviewChanged(dest)
        installOutput(source, dest, { identity }, {
          identity: fs.lstatSync(source, { bigint: true }), bytes: fs.readFileSync(reference),
        })
      } else installOutput(undefined, dest, { identity })
    }
  }
  if (version || fs.existsSync(path.join(staging, 'original'))) {
    const stat = { throwIfNoEntry: false }
    for (const name of publicationFiles) {
      const dest = path.join(dir, name)
      const original = path.join(staging, 'original', name)
      const expected = path.join(staging, 'expected', name)
      if (!fs.existsSync(original) && !fs.existsSync(expected)) continue
      const source = version === 'new' ? expected : original
      const replacement = fs.lstatSync(source, stat)
      const actual = fs.lstatSync(dest, stat)
      if (!actual && version) {
        for (const retained of ['old', 'new']) {
          const edit = retainedEdit(staging, name, retained)
          if (!edit) continue
          if (retained === 'old' && !fs.lstatSync(original, stat)?.isFile()) throw new ReviewChanged(original)
          fs.renameSync(edit, path.join(dir, path.basename(name) + '.displaced-' + randomUUID()))
        }
      }
      if (actual?.isFile() && replacement?.isFile() && fs.readFileSync(dest).equals(fs.readFileSync(source))) continue
      if (!version) {
        if (replacement) throw new ReviewChanged(dest)
        continue
      }
      if (version === 'old') {
        if (actual) throw new ReviewChanged(dest)
        if (!replacement) continue
      }
      const prior = actual && checkOriginal(staging, name, dest)
      if (replacement?.isFile()) {
        const install = path.join(staging, path.basename(name))
        if (fs.lstatSync(install, stat)?.isFile() && !fs.readFileSync(install).equals(fs.readFileSync(source)))
          fs.renameSync(install, path.join(dir, path.basename(name) + '.displaced-' + randomUUID()))
        else releaseInstallation(install, source)
        fs.copyFileSync(source, install, fs.constants.COPYFILE_EXCL)
        const identity = fs.lstatSync(install, { bigint: true })
        const incoming = { identity, bytes: fs.readFileSync(source) }
        verifyEntry(install, incoming)
        if (!actual) fs.mkdirSync(path.dirname(dest), { recursive: true })
        if (publicationVersion(staging) !== version) throw new ReviewChanged(dest)
        installOutput(install, dest, prior, incoming)
        releaseInstallation(install, source, identity)
      } else if (!replacement && (name === 'poteto.md' || name === 'proposal.md')) {
        if (actual) installOutput(undefined, dest, prior)
      } else throw Error('Missing staged file for ' + dest)
    }
    if (version === 'new') {
      const saved = parse(path.join(dir, 'state.json'))
      const original = path.join(staging, 'original', 'state.json')
      if (!saved.pending && fs.existsSync(original)) clearExchange(dir, original)
      pruneSnapshots(path.join(dir, 'site'), captureHashes(saved))
    }
  }
  removePreparation(staging, assets)
}

function removePreparation(staging, assets) {
  const hasAssets = verifyPreparation(staging, assets, true)
  verifyPublicationLinks(staging)
  verifyOutputs(staging, 'new', false, hasAssets && assets)
  const dir = path.dirname(staging)
  const version = publicationVersion(staging)
  if (fs.existsSync(path.join(staging, 'original'))) {
    for (const name of publicationFiles) {
      const expected = path.join(staging, 'expected', name)
      const edit = retainedEdit(staging, name, 'old')
      if (!edit) continue
      const identity = fs.lstatSync(path.join(dir, name), { bigint: true, throwIfNoEntry: false })
      if (version !== 'new' || !identity?.isFile() || !fs.existsSync(expected)) throw new ReviewChanged(edit)
      verifyEntry(edit, { identity, bytes: fs.readFileSync(expected) })
    }
  }
  verifyPreparation(staging)
  if (!version && !fs.lstatSync(path.join(staging, 'current'), { throwIfNoEntry: false })) {
    checkPreparationContents(staging, staging, hasAssets && assets)
    for (const version of ['old', 'new']) {
      const link = path.join(staging, version, 'assets')
      const identity = fs.lstatSync(link, { bigint: true, throwIfNoEntry: false })
      if (!identity) continue
      verifyPreparation(staging, assets, true)
      verifyPublicationLinks(staging)
      verifyEntry(link, { identity })
      fs.unlinkSync(link)
    }
    for (const name of fs.readdirSync(staging)) {
      if (!publicationFiles.some(file => path.basename(file) === name) && !/^[a-f0-9]{64}\.png$/.test(name)) continue
      fs.renameSync(path.join(staging, name), path.join(dir, name + '.displaced-' + randomUUID()))
    }
    if (hasAssets) removeSiteAssets(staging, staging, assets)
    return checkPreparationContents(staging, staging, undefined, true)
  }
  const cleanup = path.join(dir, '.cleanup-' + randomUUID())
  fs.renameSync(staging, cleanup)
  finishCleanup(cleanup, staging, hasAssets && assets)
}

function discardOutput(file, identity, bytes, reference) {
  const copy = reference && fs.lstatSync(reference, { bigint: true })
  if (copy && (!copy.isFile() || (copy.dev === identity.dev && copy.ino === identity.ino)))
    throw new ReviewChanged(reference)
  verifyEntry(file, { identity, bytes })
  fs.unlinkSync(file)
  if (copy) {
    verifyEntry(reference, { identity: copy, bytes })
    if (fs.lstatSync(file + '.new', { throwIfNoEntry: false })) throw new ReviewChanged(file + '.new')
    fs.unlinkSync(reference)
  }
}

function removeSiteAssets(cleanup, staging, assets) {
  const marker = path.join(cleanup, 'site-owner')
  const identity = fs.lstatSync(marker, { bigint: true })
  const owner = preparationId(assets)
  if (!owner) throw new ReviewChanged(assets)
  verifyPreparation(cleanup, assets, false, staging)
  fs.rmdirSync(assets)
  discardOutput(marker, identity, Buffer.from(owner))
}

function finishCleanup(cleanup, staging, assets) {
  const hasAssets = verifyPreparation(cleanup, assets, true, staging)
  verifyPublicationLinks(cleanup, staging)
  checkPreparationContents(cleanup, staging, hasAssets && assets)
  verifyOutputs(cleanup, 'new', false, hasAssets && assets)
  const stat = { bigint: true, throwIfNoEntry: false }
  const current = path.join(cleanup, 'current')
  const marker = fs.lstatSync(current, stat)
  const source = publicationVersion(cleanup) === 'old' ? 'original' : 'expected'
  for (const name of publicationFiles)
    releaseInstallation(path.join(cleanup, path.basename(name)), path.join(cleanup, source, name))
  if (marker?.isFile()) verifyEntry(current, { identity: marker, bytes: fs.readFileSync(path.join(cleanup, 'expected', 'state.json')) })
  verifyPublicationLinks(cleanup, staging)
  if (marker?.isFile()) fs.rmSync(path.join(cleanup, 'publish'), { force: true })
  if (marker) fs.rmSync(current)
  for (const version of ['old', 'new']) {
    const root = path.join(cleanup, version)
    const site = path.join(root, 'site')
    const folders = [root, site]
    if (hasAssets) folders.push(path.join(assets, version))
    for (const folder of folders) {
      const entry = fs.lstatSync(folder, stat)
      if (!entry || (folder === site && entry.isSymbolicLink())) continue
      if (!entry.isDirectory()) throw new ReviewChanged(folder)
      for (const name of publicationFiles) {
        if ((folder === root) !== (path.dirname(name) === '.')) continue
        const file = path.join(folder, path.basename(name))
        const identity = fs.lstatSync(file, stat)
        if (!identity) continue
        if (!identity.isFile()) throw new ReviewChanged(file)
        const reference = path.join(cleanup, version === 'old' ? 'original' : 'expected', name)
        if (!fs.lstatSync(reference, stat)?.isFile()) throw new ReviewChanged(file)
        let bytes = fs.readFileSync(reference)
        const changed = version === 'old' && !fs.readFileSync(file).equals(bytes)
        if (changed) {
          const actual = fs.lstatSync(path.join(path.dirname(cleanup), name), stat)
          if (actual?.dev !== identity.dev || actual.ino !== identity.ino) throw new ReviewChanged(file)
          bytes = fs.readFileSync(path.join(cleanup, 'expected', name))
        }
        verifyPreparation(cleanup, assets, !hasAssets, staging)
        discardOutput(file, identity, bytes, !changed && reference)
      }
      if (folder !== root) fs.rmdirSync(folder)
    }
    verifyPreparation(cleanup, assets, !hasAssets, staging)
    verifyPublicationLinks(cleanup, staging)
    for (const link of [site, path.join(root, 'assets')]) {
      if (fs.lstatSync(link, stat)?.isSymbolicLink()) fs.unlinkSync(link)
    }
    if (version === 'new' && fs.lstatSync(root, stat)) fs.rmdirSync(root)
  }
  const old = path.join(cleanup, 'old')
  const reservation = path.join(old, 'listener.json')
  const staged = fs.lstatSync(reservation, stat)
  if (staged) {
    const live = path.join(path.dirname(cleanup), 'listener.json')
    const identity = fs.lstatSync(live, stat)
    if (!staged.isFile() || identity?.dev !== staged.dev || identity.ino !== staged.ino) return
    const bytes = fs.readFileSync(reservation)
    try {
      if (JSON.parse(bytes)?.publishing !== path.basename(staging)) return
    } catch (error) {
      if (error instanceof SyntaxError) return
      throw error
    }
    verifyEntry(reservation, { identity, bytes })
    fs.unlinkSync(reservation)
  }
  if (fs.lstatSync(old, stat)) fs.rmdirSync(old)
  if (hasAssets) removeSiteAssets(cleanup, staging, assets)
  checkPreparationContents(cleanup, staging, undefined, true)
}

function claimedFile(name, base) {
  return name.startsWith(base + '.') && recoveryId.test(name.slice(base.length + 1))
}

function checkPreparationContents(cleanup, staging, assets, discard = false) {
  const stat = { throwIfNoEntry: false }
  function inspect(root, names, children = []) {
    const entry = fs.lstatSync(root, stat)
    if (!entry) return
    if (!entry.isDirectory()) throw new ReviewChanged(root)
    const entries = fs.readdirSync(root)
    if (discard) entries.sort((a, b) => Number(b.endsWith('.new')) - Number(a.endsWith('.new')))
    for (const name of entries) {
      if (children.includes(name)) continue
      const file = path.join(root, name)
      const identity = fs.lstatSync(file, { bigint: true })
      if (root === path.join(cleanup, 'old') && identity.isFile() && claimedFile(name, 'listener.json')) {
        verifyPreparation(cleanup, undefined, false, staging)
        fs.renameSync(file, path.join(path.dirname(cleanup), name + '.displaced-' + randomUUID()))
        continue
      }
      if (!names.includes(name) || !identity.isFile()) throw new ReviewChanged(file)
      if (discard) {
        verifyPreparation(cleanup, undefined, false, staging)
        const [version, ...parts] = path.relative(cleanup, file).split(path.sep)
        const backup = version === 'draft' || version === 'originals'
        if (backup) {
          const live = siteBytes(path.dirname(cleanup), name.slice('original-'.length))
          if (live?.equals(fs.readFileSync(file))) {
            discardOutput(file, identity, live)
            continue
          }
        }
        if (backup || version === 'original' || version === 'expected' || name.endsWith('.new')) {
          fs.renameSync(file, path.join(path.dirname(cleanup), version + '-' + name + '.displaced-' + randomUUID()))
        } else {
          const reference = path.join(cleanup, version === 'old' ? 'original' : 'expected', ...parts)
          discardOutput(file, identity, fs.readFileSync(reference), reference)
        }
      }
    }
    if (discard) fs.rmdirSync(root)
  }
  const versions = !discard || cleanup === staging ? ['old', 'new', 'original', 'expected'] : ['original', 'expected']
  for (const version of versions) {
    const root = path.join(cleanup, version)
    const entry = fs.lstatSync(root, stat)
    if (!entry) continue
    if (!entry.isDirectory()) throw new ReviewChanged(root)
    const files = version === 'original' || (['expected', 'new'].includes(version) && cleanup === staging)
      ? publicationFiles.flatMap(name => [name, name + '.new']) : publicationFiles
    const site = path.join(root, 'site')
    const outputs = files.filter(name => name.startsWith('site/')).map(name => path.basename(name))
    const linked = !discard && ['old', 'new'].includes(version)
    if (!linked || !fs.lstatSync(site, stat)?.isSymbolicLink()) inspect(site, outputs)
    if (linked && assets) inspect(path.join(assets, version), outputs)
    const children = linked ? ['site', 'assets'] : ['site']
    if (linked && version === 'old' && cleanup !== staging) children.push('listener.json')
    inspect(root, files.filter(name => path.dirname(name) === '.'), children)
  }
  if (assets) inspect(assets, [], ['old', 'new'])
  for (const folder of ['draft', 'originals']) inspect(path.join(cleanup, folder), generatedFiles.map(name => 'original-' + name))
  inspect(path.join(cleanup, 'assets'), [])
  for (const name of fs.readdirSync(cleanup)) {
    if (name === 'preparing' || name === 'current') continue
    if (!discard && (versions.includes(name) || ['draft', 'originals', 'assets', 'publish'].includes(name) ||
        publicationFiles.some(file => path.basename(file) === name) || (cleanup === staging && /^[a-f0-9]{64}\.png$/.test(name)))) continue
    const file = path.join(cleanup, name)
    const entry = fs.lstatSync(file)
    if (entry.isSymbolicLink()) {
      const target = path.resolve(cleanup, fs.readlinkSync(file))
      const owned = name === 'publish' ? target === path.join(cleanup, 'new') :
        /^link-\d+$/.test(name) && publicationFiles.some(output => target === path.join(staging, 'current', output))
      if (!owned) throw new ReviewChanged(file)
    } else if (!entry.isFile() || (!['site-owner', 'site-owner.new'].includes(name) && !claimedFile(name, 'site-owner.new'))) throw new ReviewChanged(file)
    if (discard) {
      verifyPreparation(cleanup, undefined, false, staging)
      if (entry.isSymbolicLink()) fs.unlinkSync(file)
      else fs.renameSync(file, path.join(path.dirname(cleanup), name + '.displaced-' + randomUUID()))
    }
  }
  if (!discard) return
  verifyPreparation(cleanup, undefined, false, staging)
  if (fs.lstatSync(path.join(cleanup, 'current'), stat)) return
  fs.unlinkSync(path.join(cleanup, 'preparing'))
  fs.rmdirSync(cleanup)
}

function* completedCleanups(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (!entry.isDirectory() || !entry.name.startsWith('.cleanup-') || !recoveryId.test(entry.name.slice('.cleanup-'.length))) continue
    const cleanup = path.join(dir, entry.name)
    const marker = path.join(cleanup, 'preparing')
    if (!fs.lstatSync(marker, { throwIfNoEntry: false })?.isFile()) continue
    const id = read(marker)
    let staging
    try {
      staging = JSON.parse(id)?.[0]
    } catch (error) {
      if (error instanceof SyntaxError) continue
      throw error
    }
    if (typeof staging !== 'string' || path.dirname(staging) !== dir || !/^resume-[a-zA-Z0-9]{6}$/.test(path.basename(staging)) ||
        preparationId(cleanup, staging) !== id) continue
    const assets = fs.lstatSync(path.join(cleanup, 'site-owner'), { throwIfNoEntry: false }) &&
      path.join(dir, 'site', path.basename(staging))
    yield { cleanup, staging, assets }
  }
}

function preparePublication(dir) {
  const staging = fs.mkdtempSync(path.join(dir, 'resume-'))
  const owner = preparationId(staging)
  try {
    writeExclusive(path.join(staging, 'preparing'), owner)
    return staging
  } catch (error) {
    if (owner && preparationId(staging) === owner) {
      try {
        fs.rmdirSync(staging)
      } catch (cleanup) {
        if (!['ENOTEMPTY', 'EEXIST'].includes(cleanup.code)) throw cleanup
      }
    }
    throw error
  }
}

function* interruptedPublications(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (!entry.isDirectory() || !/^resume-[a-zA-Z0-9]{6}$/.test(entry.name)) continue
    const staging = path.join(dir, entry.name)
    const stat = { throwIfNoEntry: false }
    const preparing = path.join(staging, 'preparing')
    const marker = path.join(staging, 'site-owner')
    const owner = fs.lstatSync(marker, stat)
    const current = fs.lstatSync(path.join(staging, 'current'), stat)
    const portable = current?.isFile() && ['old', 'new', 'original', 'expected'].every(version =>
      fs.lstatSync(path.join(staging, version, 'state.json'), stat)?.isFile())
    if (owner || current?.isSymbolicLink() || portable) verifyPreparation(staging)
    else if (!fs.lstatSync(preparing, stat)?.isFile() || read(preparing) !== preparationId(staging)) continue
    const assets = path.join(dir, 'site', entry.name)
    const sites = ['old', 'new'].map(version => fs.lstatSync(path.join(staging, version, 'site'), stat))
    let staged = owner || sites.some(site => site?.isSymbolicLink())
    if (owner?.isFile() && sites.every(site => site?.isDirectory())) {
      const recorded = read(marker)
      const identity = preparationId(assets)
      if (identity?.startsWith(recorded) && recorded !== identity) staged = false
    }
    const guard = fs.lstatSync(path.join(staging, 'originals'), stat)?.isDirectory()
    yield { staging, assets: staged ? assets : undefined, guard, empty: fs.readdirSync(staging).length === 1 }
  }
}

const resumeLock = (lock, pid) => lock + '.resume-' + pid

function owns(file, ino) {
  return fs.lstatSync(file, { throwIfNoEntry: false })?.ino === ino
}

function reclaimSession(lock, ino, pid) {
  const dir = path.dirname(lock)
  const claim = lock + '.reclaim-' + process.pid + '-' + randomUUID()
  fs.linkSync(lock, claim)
  try {
    if (!owns(claim, ino) || Number(read(claim)) !== pid) return
    const claimName = path.basename(claim)
    for (const name of fs.readdirSync(dir)) {
      if (name === claimName) continue
      const match = /^session\.lock\.reclaim-([1-9]\d*)-(.+)$/.exec(name)
      const other = path.join(dir, name)
      if (!match || !recoveryId.test(match[2]) || !owns(other, ino)) continue
      try {
        process.kill(Number(match[1]), 0)
        return
      } catch (error) {
        if (error.code !== 'ESRCH') throw error
        fs.rmSync(other, { force: true })
      }
    }
    if (!owns(lock, ino)) return
    const witnesses = recoverOutputs(dir)
    const owner = resumeLock(lock, pid)
    if (owns(owner, ino)) fs.unlinkSync(owner)
    fs.unlinkSync(lock)
    for (const witness of witnesses) if (owns(witness, ino)) fs.unlinkSync(witness)
  } finally {
    fs.unlinkSync(claim)
  }
}

export function sessionOwner(lock, reclaim = false) {
  try {
    const { ino } = fs.lstatSync(lock)
    const pid = Number(read(lock))
    if (pid === 0 && hasDisplacement(path.dirname(lock))) {
      if (reclaim) reclaimSession(lock, ino, pid)
      return false
    }
    try {
      if (pid) process.kill(pid, 0)
    } catch (error) {
      if (error.code !== 'ESRCH') throw error
      if (reclaim) reclaimSession(lock, ino, pid)
      return false
    }
    return owns(resumeLock(lock, pid), ino) ? 'resume' : 'other'
  } catch (error) {
    if (error.code === 'ENOENT') return false
    throw error
  }
}

const nextFeedback = (dir, state) => dir + '/feedback-' + (state.rounds.length + 1) + '.json'

function feedbackGuard(file) {
  const temp = file + '.new'
  if (fs.lstatSync(temp, { throwIfNoEntry: false })?.isFile()) return path.basename(temp)
  return fs.readdirSync(path.dirname(file), { withFileTypes: true })
    .find(entry => entry.isFile() && claimedFile(entry.name, path.basename(temp)))?.name
}

function retainedFeedback(file) {
  const guard = feedbackGuard(file)
  if (guard)
    return `Pending feedback. Pause any listener with pause DIR. Preserve ${guard} and check the conversation before retrying.`
}

const batchDigest = batch => createHash('sha256').update(json(batch)).digest('hex')

const layoutReason = 'Layout diagnostics stay in the local workshop.'
const focusReason = 'Check the current question and resend.'
const focusDelimiter = '\n\nCanvas focus: '
const workshopButton = (tag, prompt) => tag === 'button' && prompt.startsWith('Workshop / ')

export function splitFocus(prompt) {
  const at = prompt.lastIndexOf(focusDelimiter)
  return at < 0 ? [prompt] : [prompt.slice(0, at), prompt.slice(at + focusDelimiter.length)]
}

const outdatedReason = 'Outdated revision. Review the latest design and send again.'
const separateDecision = 'Send keep or discard separately for a pending proposal.'
const separateActions = new Map([
  ['resume', 'This review has moved on.'],
  ['figma', 'Check Figma separately from other feedback.'],
  ['idea', 'Save the experiment separately after the current check.'],
  ['poll', 'Send a poll action separately.'],
  ['keep', separateDecision],
  ['discard', separateDecision],
])

const proposalReason = 'Updated the proposal.'

function buttonAction(prompt, { key, carryAnswers, frameReview }, mixed) {
  const p = JSON.parse(prompt.split('\n\nContext data:\n')[1])
  if (p.key !== key && !(p.command === 'poll' && ['reply', 'close'].includes(p.action)) &&
      !(p.command === 'answers' && carryAnswers && carryAnswers === p.key))
    throw Error(outdatedReason)
  if (frameReview) throw Error('Finish the Figma review in the brief first.')
  const separate = separateActions.get(p.command)
  if (mixed && separate) throw Error(separate)
  return p
}

function legacyOutcomeModel({ verdict, reason }, tag, prompt, revision, model) {
  const deferred = message => verdict === 'Deferred' && reason === message ? model : undefined
  if (tag === 'layout-warnings') return deferred(layoutReason)
  if (workshopButton(tag, prompt)) {
    try {
      const action = buttonAction(prompt, revision, true)
      const updated = control(structuredClone(model), action)
      if (verdict === 'Proposed' && reason === proposalReason) return updated
    } catch (error) {
      return deferred(error.message.slice(0, 240))
    }
  } else {
    const [, focus] = prompt.split(focusDelimiter)
    try {
      if (focus) JSON.parse(focus)
    } catch {
      return deferred(focusReason)
    }
  }
}

function matchesBatch(batch, revision) {
  const { pending } = revision
  const { feedback, outcomes = [], batchChecksum } = pending
  let model = revision.draft || revision.base
  if (batchChecksum !== undefined && batchDigest(batch) !== batchChecksum) return false
  if (!Array.isArray(batch)) return false
  let reviewed = 0, handled = 0
  for (const { uid, tag, selector, text, attachments, prompt } of batch) {
    if (handled < outcomes.length && uid === outcomes[handled].uid) {
      if (batchChecksum === undefined) {
        model = legacyOutcomeModel(outcomes[handled], tag, prompt, revision, model)
        if (!model) return false
      }
      handled++
      continue
    }
    const item = feedback[reviewed++]
    const [message, focus] = batchChecksum === undefined ? prompt.split(focusDelimiter) : splitFocus(prompt)
    if (!item || message !== item.prompt || focus !== item.focus ||
        !isDeepStrictEqual({ uid, tag, selector, text, attachments }, {
          uid: item.uid, tag: item.tag, selector: item.selector, text: item.text, attachments: item.attachments,
        })) return false
  }
  return reviewed === feedback.length && handled === outcomes.length &&
    (batchChecksum !== undefined || isDeepStrictEqual(model, pending.model))
}

function checkClose(dir, state) {
  const file = nextFeedback(dir, state)
  const retained = retainedFeedback(file)
  if (retained) throw Error(retained)
  if (state.pending || fs.existsSync(file)) throw Error('Pending feedback. Reply before closing.')
}

class ExchangeConflict extends Error {
  constructor(file) {
    super('Exchange conflict. Move the unrelated ' + file + ' aside and retry exchange DIR for the pending feedback.')
  }
}

function installExchange(file, text, replace) {
  let prepared
  try {
    prepared = prepareSave(file, text)
    if (replace) replace(() => prepared.commit(true))
    else prepared.commit(true)
  } catch (error) {
    if (error.code === 'EEXIST') throw new ExchangeConflict(path.basename(prepared ? file : file + '.new'))
    throw error
  } finally {
    prepared?.discard()
  }
}

export function takeFile(file, matches, { install, restoreReplacement } = {}) {
  const claimed = file + '.' + randomUUID()
  fs.renameSync(file, claimed)
  let replaced = false
  try {
    const entry = fs.lstatSync(claimed)
    if (!entry.isFile()) throw new ExchangeConflict(path.basename(file))
    replaced = !matches(claimed)
    if (replaced) throw new ExchangeConflict(path.basename(file))
    install?.()
    if (!owns(claimed, entry.ino) || !matches(claimed)) throw new ExchangeConflict(path.basename(file))
  } catch (error) {
    try {
      fs.linkSync(claimed, file)
      if (!owns(claimed, fs.lstatSync(file).ino)) throw new ExchangeConflict(path.basename(file))
    } catch (restore) {
      throw Error(`Exchange conflict. Preserved ${path.basename(claimed)}. ${restore.message}`, { cause: error })
    }
    fs.unlinkSync(claimed)
    if (replaced && restoreReplacement) return
    throw error
  }
  fs.unlinkSync(claimed)
}

function exchangeText(file) {
  try {
    const entry = fs.lstatSync(file, { throwIfNoEntry: false })
    if (!entry) return
    return entry.isFile() ? read(file) : null
  } catch {
    return null
  }
}

export function matchesPending(packet, pending) {
  return pending?.model !== undefined && packet?.key === pending.key && json(packet.feedback) === json(pending.feedback) &&
    json(packet.design) === json(pending.model)
}

function matchingPacket(text, pending) {
  if (!text) return
  let saved
  try {
    saved = JSON.parse(text)
  } catch {
    return
  }
  if (!matchesPending(saved, pending)) return
  if (Object.keys(saved).some(key => !['key', 'feedback', 'design', 'error'].includes(key))) return
  if ('error' in saved && (typeof saved.error !== 'string' || !saved.error.trim() || saved.error.length > 500)) return
  return saved
}

function clearExchange(dir, original) {
  const request = path.join(dir, 'request.json')
  const pending = path.join(dir, 'pending.json')
  const packet = exchangeText(request)
  const design = exchangeText(pending)
  if (packet === undefined && design === undefined) return
  const accepted = decodeReview(dir, read(original)).pending
  if (!accepted || (packet !== undefined && !matchingPacket(packet, accepted))) return
  const expected = JSON.stringify(accepted.model, null, 2)
  if (design !== undefined && design !== expected) return
  function removeDesign() {
    if (design !== undefined)
      takeFile(pending, file => exchangeText(file) === expected && !fs.lstatSync(request, { throwIfNoEntry: false }))
  }
  if (packet === undefined) removeDesign()
  else takeFile(request, file => exchangeText(file) === packet, { install: removeDesign })
}

function inspectExchange(dir, pending, mode, listener) {
  const file = dir + '/request.json'
  const design = dir + '/pending.json'
  const request = exchangeText(file)
  const packet = matchingPacket(request, pending)
  const contents = exchangeText(design)
  const expected = JSON.stringify(pending.model, null, 2)
  let valid = contents !== undefined && contents === expected
  let conflict
  if (!packet && (request !== undefined || mode === 'wait')) conflict = new ExchangeConflict('request.json')
  else if (!valid) {
    if (contents !== undefined) conflict = new ExchangeConflict('pending.json')
    else if (mode === 'poll') {
      try {
        installExchange(design, expected)
      } catch (error) {
        if (!listener || error instanceof ExchangeConflict) throw error
        throw new PublicationBlocked(error.message, { cause: error })
      }
      valid = true
    } else conflict = Error('Exchange conflict. Missing pending.json. Retry exchange DIR for the pending feedback.')
  }
  if (conflict && mode !== 'status') throw conflict
  return { packet, design: valid ? design : undefined, conflict: conflict?.message }
}

class PublicationBlocked extends Error {}

export function recoverableWrite(error) {
  return ['EACCES', 'EPERM', 'EROFS', 'ENOSPC', 'EDQUOT'].includes(error.code)
}

export async function run(cmd, dir, arg, links, plan, options = {}) {
  const { reuseListener, wasLive } = options
  const stateFile = dir + '/state.json'
  if (!hasOutput(stateFile)) {
    if (options.currentReview) return { event: 'busy' }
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
  if (cmd === 'watch' || cmd === 'signal') {
    const end =
      Date.now() +
      1000 *
        z.coerce
          .number()
          .int()
          .min(1)
          .max(3600)
          .parse(arg || (cmd === 'signal' ? 3600 : 90))
    for (;;) {
      const {
        checkRequest,
        ended,
        pending,
        followUp,
        key,
        returnKey,
        returnDigest,
        n,
        draft,
        returnAcks,
        context,
      } = parse(stateFile)
      if (!pending && !draft && returnKey && returnKey === key && hasOutput(dir + '/poteto.md')) {
        const saved = read(dir + '/brief.md')
        if (returnDigest !== briefDigest(saved) || read(dir + '/poteto.md') !== potetoReturn({ n }, saved))
          throw Error('The saved handoff changed. Return the verified revision again.')
        return {
          event: 'alignment',
          path: dir + '/poteto.md',
          key,
          digest: returnDigest,
          caller: context.caller,
          acknowledgments: returnAcks || [],
          evidence: briefDigest(json(returnAcks || [])),
        }
      }
      if (ended) return { event: 'ended' }
      if (!pending && checkRequest && checkRequest.route !== 'auto') return { event: 'check', checkRequest }
      if (!pending && followUp?.kind === 'review') return { event: followUp.kind }
      if (Date.now() >= end) return { event: 'waiting' }
      await delay(250)
    }
  }
  if (cmd === 'status') return session('status', dir, arg, stateFile)
  const resuming = cmd === 'reopen' || (cmd === 'open' && !arg)
  let liveBeforeClose = cmd === 'close' && wasLive
  async function reusableSession(guard) {
    if (!await canResume(dir, guard, wasLive)) return
    const result = await session('status', dir, arg, stateFile)
    const listener = reuseListener(result)
    if (listener) return { ...result, listener }
  }
  const upgrades = new Map()
  let pendingPublication = false
  let cleanupPending = false
  if (reuseListener) {
    const reviewDir = fs.realpathSync(dir)
    const interrupted = [...interruptedPublications(reviewDir)]
    cleanupPending = !completedCleanups(reviewDir).next().done
    pendingPublication = interrupted.some(item => item.guard) ||
      !hasSiteAssets(dir, parse(stateFile), upgrades) || interrupted.length > 0 || hasDisplacement(dir)
  }
  if (reuseListener && !pendingPublication && !cleanupPending) {
    const result = await reusableSession()
    if (result) return result
  }
  const lock = dir + '/session.lock'
  const owner = resuming && resumeLock(lock, process.pid)
  const listenerCommand = options.listener || cmd === 'listen' || cmd === 'watch-figma'
  // A listener can be inside a five-second editor poll when a finding arrives.
  const deadline =
    Date.now() +
    (reuseListener || options.pauseListener || ['writeBrief', 'illustrate', 'resolve', 'ack', 'reply', 'continuation', 'investigated'].includes(cmd)
      ? 8000
      : 0)
  let fd, pidFile
  const lockBlocked = error => listenerCommand && recoverableWrite(error)
  async function release(acquired) {
    try {
      while (acquired) {
        try {
          if (!owns(lock, Number(pidFile.identity.ino))) break
          const retained = hasDisplacement(dir)
          verifyEntry(lock, pidFile)
          if (retained) {
            fs.ftruncateSync(fd)
            pidFile.bytes = Buffer.alloc(0)
          } else fs.unlinkSync(lock)
          break
        } catch (error) {
          if (!lockBlocked(error)) throw error
          await delay(100)
        }
      }
      if (owner && pidFile) {
        verifyEntry(owner, pidFile)
        fs.unlinkSync(owner)
      }
    } finally {
      pidFile = undefined
      fs.closeSync(fd)
      fd = undefined
    }
  }
  for (let attempt = 0; ; attempt++) {
    try {
      fd = fs.openSync(owner || lock, 'wx')
      pidFile = writeOwned(fd, owner || lock, String(process.pid))
      if (owner) {
        fs.linkSync(owner, lock)
        verifyEntry(lock, pidFile)
      }
      break
    } catch (error) {
      if (fd !== undefined) await release(false)
      if (lockBlocked(error)) return { event: 'busy' }
      if (error.code !== 'EEXIST') throw error
      if (listenerCommand && hasDisplacement(dir)) return { event: 'busy' }
      if (!sessionOwner(lock, true) && attempt < 2) continue
      if (listenerCommand) return { event: 'busy' }
      if (Date.now() >= deadline) {
        if (cmd === 'close' || resuming) await checkPort(dir)
        throw Error('Another workshop command is active')
      }
      await delay(25)
    }
  }
  let closed
  function cleanupFailed(name, error) {
    if (!closed) throw error
    closed.warning = (closed.warning || 'Review closed.') + ` ${name} cleanup pending.`
  }
  try {
    if (listenerCommand && !fs.existsSync(dir + '/site/index.html')) return { event: 'busy' }
    let guard
    if (fs.existsSync(stateFile)) {
      const reviewDir = fs.realpathSync(dir)
      const pending = [...interruptedPublications(reviewDir)]
      const completed = resuming || cmd === 'close' ? [...completedCleanups(reviewDir)] : []
      if (pending.length || pendingPublication || completed.length) {
        if (listenerCommand) return { event: 'busy' }
        if (!resuming && cmd !== 'close') throw Error('Workshop recovery is unfinished. Run open DIR before retrying.')
        const saved = parse(stateFile)
        if (cmd === 'close') {
          if (await checkPort(dir, saved.port)) liveBeforeClose = saved
          else if (wasLive) return await session(cmd, dir, arg, stateFile, links, plan, { liveBeforeClose, disconnected: true })
          checkClose(dir, saved)
        } else await checkResumePort(dir, saved.port, wasLive)
      }
      for (const { cleanup, staging, assets } of completed) finishCleanup(cleanup, staging, assets)
      guard = pending.find(item => item.guard)?.staging
      if (options.pauseListener && pending.length) guard ??= pending.find(item => item.empty)?.staging ?? preparePublication(reviewDir)
      if (!guard && reuseListener) {
        guard = preparePublication(reviewDir)
        const draft = path.join(guard, 'draft')
        fs.mkdirSync(draft, { mode: 0o700 })
        for (const [name, bytes] of upgrades) writeExclusive(path.join(draft, 'original-' + name), bytes)
        fs.renameSync(draft, path.join(guard, 'originals'))
      }
      for (const { staging, assets, guard: generated } of pending) {
        if (staging === guard) continue
        if (generated) checkGenerated(dir, parse(stateFile), staging)
        try {
          finishPublication(reviewDir, staging, assets)
        } catch (error) {
          throw Error(`Workshop publication is unfinished. Resolve the file error and retry this command. ${error.message}`, { cause: error })
        }
      }
    }
    if (options.pauseListener) {
      const saved = parse(stateFile)
      if (await checkPort(dir, saved.port)) liveBeforeClose = saved
    }
    if (cmd !== 'exchange') {
      if (guard && fs.existsSync(path.join(guard, 'originals'))) checkGenerated(dir, parse(stateFile), guard)
      const reused = (pendingPublication || cleanupPending) && await reusableSession(guard)
      const result = reused || await session(cmd, dir, arg, stateFile, links, plan, { ...options, guard, liveBeforeClose, listener: listenerCommand })
      if (cmd === 'close') closed = result
      try {
        if (guard) removePreparation(guard)
      } catch (error) {
        cleanupFailed('Recovery guard', error)
      }
      try {
        if (options.pauseListener) await options.pauseListener()
      } catch (error) {
        cleanupFailed('Listener', error)
      }
      return result
    }
    const request = await session('next', dir, arg, stateFile)
    if (!request.pending || request.warning) return request
    const stem = dir + '/exchange-' + request.key
    const file = dir + '/request.json'
    function readState() {
      const state = decodeReview(dir, read(stateFile))
      checkPublishedRevision(dir, state)
      return state
    }
    const saved = readState()
    const packet = { key: request.key, feedback: request.pending, design: saved.pending?.model }
    function currentPacket({ pending } = readState(), mode = 'wait') {
      if (!matchesPending(packet, pending)) throw new ReviewChanged(stateFile)
      return inspectExchange(dir, pending, mode).packet
    }
    const reply = stem + '.json'
    if (!currentPacket(saved, 'exchange')) {
      if (fs.lstatSync(reply, { throwIfNoEntry: false }) && !fs.readdirSync(dir).some(name =>
        claimedFile(name, 'request.json') && matchingPacket(exchangeText(path.join(dir, name)), saved.pending)))
        throw new ExchangeConflict(path.basename(reply))
      installExchange(file, JSON.stringify(packet, null, 2))
    }
    const deadline = Date.now() + 1000 * Number(arg || 90)
    while (Date.now() < deadline) {
      currentPacket()
      if (!fs.existsSync(reply)) {
        await delay(250)
        continue
      }
      const response = read(reply)
      const result = await session('reply', dir, response, stateFile, links, plan, { currentPacket, exchangeFile: reply })
      if (!result.validation) return result
      const previous = exchangeText(file)
      currentPacket()
      const rejected = stem + '.rejected.json'
      const text = JSON.stringify({ ...packet, error: result.validation }, null, 2)
      installExchange(file, text, commit => {
        function install() {
          currentPacket(readState(), 'exchange')
          if (exchangeText(reply) !== response) throw new ExchangeConflict(path.basename(reply))
          if (exchangeText(rejected) !== response) {
            const archive = fs.existsSync(rejected) ? rejected + '.' + randomUUID() : rejected
            fs.linkSync(reply, archive)
            if (exchangeText(archive) !== response) throw new ExchangeConflict(path.basename(reply))
          }
          commit()
        }
        takeFile(file, claimed => matchingPacket(previous, saved.pending) && exchangeText(claimed) === previous, { install })
      })
      if (exchangeText(reply) === response)
        takeFile(reply, claimed => read(claimed) === response, { restoreReplacement: true })
    }
    return { ...request, event: 'awaiting file reply', error: currentPacket().error }
  } catch (error) {
    if (listenerCommand && (error instanceof PublicationBlocked || error instanceof ReviewChanged || error instanceof ExchangeConflict))
      return { event: 'busy' }
    if (listenerCommand && error instanceof UnfinishedPublication) return { event: 'waiting' }
    if (listenerCommand && error.code === 'ENOENT' && error.path &&
        path.resolve(error.path) === path.resolve(dir, 'site/index.html')) return { event: 'busy' }
    throw error
  } finally {
    try {
      await release(true)
    } catch (error) {
      cleanupFailed('Session lock', error)
    }
    if (closed?.warning) closed.warning += ' Check status DIR before retrying close DIR.'
  }
}

async function session(cmd, dir, arg, stateFile, links, plan, { liveBeforeClose, disconnected, ensureListener, listener, guard, currentPacket, currentReview, exchangeFile } = {}) {
  const site = dir + '/site',
    file = site + '/index.html'
  const existing = hasOutput(stateFile)
  if (!existing && currentReview) return { event: 'busy' }
  const publishing = existing && !['status', 'close', 'export'].includes(cmd)
  const originals = new Map()
  function capture(dest) {
    const fd = fs.openSync(dest, 'r')
    try {
      const identity = fs.fstatSync(fd, { bigint: true })
      if (!identity.isFile()) throw new ReviewChanged(dest)
      const bytes = fs.readFileSync(fd)
      const name = path.basename(dest)
      if (guard && path.dirname(dest) === path.join(dir, 'site') && generatedFiles.includes(name))
        generatedUpgrade(dir, state, guard, name, bytes)
      originals.set(path.relative(dir, dest), { identity, bytes })
      return bytes
    } finally {
      fs.closeSync(fd)
    }
  }
  let state
  if (existing) {
    try {
      const saved = publishing || cmd === 'close' ? capture(stateFile) : read(stateFile)
      if (currentReview && !currentReview(JSON.parse(saved))) return { event: 'busy' }
      state = decodeReview(dir, saved, { allowMissingModel: cmd === 'status' || cmd === 'close' })
    } catch (error) {
      if (currentReview) return { event: 'busy' }
      throw error
    }
    if (listener && state.receipt) return { event: 'busy' }
  } else {
    const { brief, originalBrief, design, context, captures, reviewers: seats, notes, wording, focused, walkthrough: steps } = parse(arg)
    state = {
      brief: prose.parse(brief),
      originalBrief: prose.optional().parse(originalBrief),
      wording: wordingLinks.parse(wording ?? []),
      focused: focusedFindings.parse(focused ?? []),
      notes: notebook.parse(notes ?? []),
      walkthrough: importScreens(steps, path.dirname(arg), dir),
      context: grounding.parse(context || {}),
      reviewers: reviewers.parse(seats),
      investigation: plan,
      polls: [],
      base: check(design ?? { title: 'Working brief' }),
      draft: null,
      key: randomUUID(),
      n: 1,
      port: await port(),
      log: [],
      rounds: [],
      last: {},
      sequence: 0,
    }
    for (const note of state.notes)
      if (!subject(state.base, note.question)) throw Error('Unknown note target.')
    if (links) {
      if (captures || subjects(state.base).some((q) => q.reference?.snapshot))
        throw Error('Open the portable draft first, then use sync to review live links')
      state.figma = bindings(state.base, links)
      state.base = (await pull(state.base, state.figma, dir)).design
      state.checked = new Date().toISOString()
    }
    if (!links) copySnapshots(path.dirname(arg), dir, state.base)
    if (captures !== undefined) state.base = attach(state.base, captures, path.dirname(arg), dir).design
    for (const q of state.base.questions) delete q.picked
  }
  const { pack } = moduleStore(dir)
  let roundCopy
  function installRound(file, text, committed) {
    const temp = file + '.new-' + randomUUID()
    const copy = entry => file + '.original-' + entry.dev + '-' + entry.ino
    const stat = { bigint: true, throwIfNoEntry: false }
    const identity = fs.lstatSync(file, stat)
    let original
    if (identity) {
      if (!identity.isFile() && !identity.isDirectory()) throw new ReviewChanged(file)
      const bytes = fs.readFileSync(file)
      const prior = fs.lstatSync(copy(identity), stat)
      const expected = prior
        ? prior.isFile() && fs.readFileSync(copy(identity))
        : committed && Buffer.from(JSON.stringify(committed, pack, 2))
      if (!expected || !bytes.equals(expected)) throw new ReviewChanged(file)
      original = { identity, bytes, prior }
    }
    save(temp, text)
    const next = fs.lstatSync(temp, { bigint: true })
    const bytes = Buffer.from(text)
    let backup
    try {
      backup = prepareSave(file, text, copy(next))
      verifyEntry(temp, { identity: next, bytes })
      installOutput(temp, file, original, { identity: next, bytes })
      roundCopy = { file, identity: next, bytes, backup }
      if (original?.prior) {
        verifyEntry(copy(identity), { identity: original.prior, bytes: original.bytes })
        fs.unlinkSync(copy(identity))
      }
    } finally {
      if (fs.lstatSync(temp, stat)?.ino === next.ino && fs.readFileSync(temp).equals(bytes)) fs.unlinkSync(temp)
      if (fs.lstatSync(file, stat)?.ino !== next.ino) backup?.discard()
    }
  }
  function saveRound(id, record, replacer = pack, committed) {
    try {
      installRound(dir + '/' + id + '.json', JSON.stringify(record, replacer, 2), committed)
    } catch (error) {
      if (!listener) throw error
      throw new PublicationBlocked(error.message, { cause: error })
    }
  }
  const persist = (write = save) => write(stateFile, JSON.stringify(state, pack, 2))
  async function editor(args, checkingShutdown = false) {
    const env = {
      PATH: hostPath,
      CODEX_HOME: process.env.CODEX_HOME,
      HOME: dir + '/home',
      WORKSHOP_CONNECTOR_HOME: process.env.HOME,
      LAVISH_AXI_HOST: '127.0.0.1',
      LAVISH_AXI_LINK_HOST: '127.0.0.1',
      LAVISH_AXI_STATE_DIR: dir + '/runtime',
      LAVISH_AXI_TELEMETRY: '0',
      LAVISH_AXI_NO_OPEN: '1',
      LAVISH_AXI_PORT: String(state.port),
      LAVISH_AXI_DISCONNECT_GRACE_MS: '3600000',
    }
    const entry = existing ? '/editor-transport.mjs' : '/editor/dist/cli.mjs'
    if (existing) env.WORKSHOP_STATE_ID = editorStateId(dir)
    try {
      const output = execFileSync(process.execPath, [root + entry, ...args], {
        stdio: 'pipe',
        env,
        encoding: 'utf8',
        maxBuffer: 16 * 1024 * 1024,
      })
      return decode(output)
    } catch (error) {
      if (existing && !(checkingShutdown && error.status === editorDisconnected)) await checkPort(dir, state.port)
      if (error.status === editorDisconnected) throw Error(`Editor disconnected on port ${state.port}. Retry this command.`)
      throw error
    }
  }
  const current = () => state.draft || state.base
  function exampleAt(model, focus) {
    if (focus?.revision !== state.key || focus.focus !== 'Interview' || focus.question !== focus.focused) return
    const q = ready(model).find(q => q.id === focus.focused)
    if (!q) return
    const visual = state.illustrations?.[q.id]
    if (visual?.basis === illustrationBasis(q, model.title)) return visual
    const chart = state.rounds.findLast(r => r.chart && r.revision === state.key && r.question === q.id)
    return chart && chartExample(q.id, chart.chart)
  }
  let warning
  const status = (mode = 'status') => {
    const { design, conflict } = state.pending
      ? inspectExchange(dir, state.pending, mode, listener) : { design: dir + '/current.json' }
    return {
      design,
      warning: conflict ? [warning, conflict].filter(Boolean).join(' ') : warning,
      key: state.pending?.key ?? state.key,
      url: state.url,
      version: state.n,
      proposal: !!state.draft,
      figma: state.figma && { checked: state.checked, message: state.figmaMessage, error: state.figmaError },
      spec: dir + '/handoff.md',
      finalBrief: dir + '/brief.md',
      walkthrough: site + '/walkthrough.html',
      acknowledgments:
        state.returnKey === state.key && !state.draft && !state.pending ? state.returnAcks || [] : [],
      potetoReturn:
        state.returnKey === state.key && !state.draft && !state.pending ? dir + '/poteto.md' : undefined,
      pending: state.pending?.feedback,
      ...(cmd === 'listen' && state.pending && {
        packet: { key: state.pending.key, feedback: state.pending.feedback, design: state.pending.model },
      }),
      replyPending: state.receipt ? 'Reply unconfirmed. ' + replyAdvice(state.ended ? 'Review ended. ' + reopenReply : undefined) : undefined,
      followUp: state.receipt && state.followUp
        ? { ...state.followUp, summary: undefined } : state.followUp,
      checkRequest: state.checkRequest,
      investigator: state.investigation?.target,
      grill: state.grill,
      ended: state.ended,
      polls: state.polls?.map((t) => ({
        question: t.card.id,
        closed: !!t.closed,
        stale: !!t.stale,
        responses: t.stale ? [] : tally(t),
      })),
    }
  }
  function prepareOutputs(staging, changes) {
    for (const version of ['old', 'new', 'original', 'expected'])
      fs.mkdirSync(path.join(staging, version, 'site'), { recursive: true })
    function reference(file, bytes) {
      const temp = file + '.new'
      const prepared = writeExclusive(temp, bytes)
      installOutput(temp, file, undefined, prepared)
      discardOutput(temp, prepared.identity, prepared.bytes)
    }
    return function stage(dest, text) {
      const name = path.relative(dir, dest)
      const previous = path.join(staging, 'old', name)
      const next = path.join(staging, 'new', name)
      const original = originals.get(name)
      if (!original && text === undefined) return
      if (text !== undefined) {
        reference(path.join(staging, 'expected', name), text)
        reference(next, text)
      }
      if (original) {
        reference(path.join(staging, 'original', name), original.bytes)
        try {
          fs.linkSync(dest, previous)
        } catch (error) {
          if (error.code === 'ENOENT') throw new ReviewChanged(dest)
          throw error
        }
        const linked = fs.lstatSync(previous, { bigint: true })
        if (linked.dev !== original.identity.dev || linked.ino !== original.identity.ino) throw new ReviewChanged(dest)
      }
      if (changes) changes.push({ dest, name, link: path.join(staging, 'link-' + changes.length) })
    }
  }
  const feedbackFile = nextFeedback(dir, state)
  const polling = cmd === 'next' || cmd === 'listen'
  const originalReview = { ...state }
  let batchChecksum
  function verifyInstallation() {
    verifyFeedback()
    if (exchangeFile && exchangeText(exchangeFile) !== arg) throw new ReviewChanged(exchangeFile)
  }
  function verifyFeedback() {
    const retained = retainedFeedback(feedbackFile)
    if (retained) throw new ReviewChanged(retained)
    const entry = fs.lstatSync(feedbackFile, { throwIfNoEntry: false })
    if (!entry) return
    if (entry.isFile() && (batchChecksum || originalReview.pending)) {
      try {
        const batch = parse(feedbackFile)
        if (batchChecksum ? batchDigest(batch) === batchChecksum : matchesBatch(batch, originalReview)) return
      } catch {}
    }
    throw new ReviewChanged(feedbackFile)
  }
  function pendingFeedback() {
    return retainedFeedback(feedbackFile) ||
      (!originalReview.pending && !batchChecksum && fs.existsSync(feedbackFile) && 'Pending feedback. Run next DIR before retrying.')
  }
  function publish(options) {
    if (!existing) return render()
    let staging, committing = false
    try {
      staging = preparePublication(fs.realpathSync(dir))
      const stage = prepareOutputs(staging)
      if (options?.stateOnly) {
        persist(stage)
        if (state.pending && polling) {
          for (const [name, original] of originals)
            if (name !== 'state.json') stage(path.join(dir, name), original.bytes)
        }
      } else render({ ...options, stage, install: siteInstaller(staging) })
      const next = path.join(staging, 'new', 'state.json')
      committing = true
      fs.linkSync(next, path.join(staging, 'current'))
      const identity = fs.lstatSync(next, { bigint: true })
      const bytes = fs.readFileSync(next)
      if (roundCopy) verifyEntry(roundCopy.file, roundCopy)
      const advancing = !options?.stateOnly && nextFeedback(dir, state) !== feedbackFile
      if (advancing) {
        const pending = pendingFeedback()
        if (pending) throw Error(pending)
      }
      switchPublication(staging, next, advancing || (polling && (state.pending || state.ended)) ? verifyInstallation : undefined)
      originals.set('state.json', { identity, bytes })
    } catch (error) {
      if (error instanceof ReviewChanged) throw error
      try {
        if (staging && publicationVersion(staging) !== 'new') removePreparation(staging)
      } catch (rollback) {
        if (listener && recoverableWrite(rollback)) throw new PublicationBlocked(rollback.message, { cause: rollback })
        throw rollback
      }
      if (listener && (committing || error.syscall))
        throw new PublicationBlocked(error.message, { cause: error })
      throw error
    }
    try {
      if (hasDisplacement(dir)) throw new ReviewChanged(stateFile)
      const repairedCheck = cmd === 'continuation' && state.checkRequest && state.followUp.restored
      if (!repairedCheck) roundCopy?.backup.discard()
      roundCopy = undefined
      if (options?.stateOnly) removePreparation(staging)
      else finishPublication(dir, staging)
    } catch (error) {
      if (!options?.stateOnly) throw new UnfinishedPublication(error)
      warning = options.stateOnly + ' Cleanup pending. Run open DIR to finish cleanup. ' + error.message
    }
  }
  function refreshPolls(review) {
    for (const poll of review.polls || [])
      if (!poll.stale && stale(poll, review.draft || review.base)) poll.stale = true
  }
  function prepareRestoration(review, restoredRevision, buffered) {
    const snapshots = prepareSnapshots(dir, review, site, { buffered })
    const outputs = new Map()
    const original = cmd === 'close' && review === state
    if (original && revisionFiles.every(dest => originals.has(path.relative(dir, dest)))) {
      for (const dest of revisionFiles) outputs.set(dest, originals.get(path.relative(dir, dest)).bytes)
    } else {
      if (original) review = structuredClone(review)
      refreshPolls(review)
      review.workspace ??= randomUUID()
      renderOutputs(dir, review, {
        restoredRevision, captures: snapshots.assets,
        stage(dest, text) {
          if (!dest.startsWith(site + '/')) return
          const retained = original && originals.get(path.relative(dir, dest))
          outputs.set(dest, retained ? retained.bytes : Buffer.from(text))
        },
      })
    }
    return { outputs, snapshots, restoredRevision }
  }
  function render({ preview, step, stage, install } = {}) {
    const { key, base } = state
    const draft = preview || state.draft
    state.sequence = Math.max(Date.now(), state.sequence + 1)
    if (!preview) refreshPolls(state)
    const markdownBrief = finalBrief(state)
    if (
      !preview &&
      state.returnKey &&
      (state.returnKey !== key || state.returnDigest !== briefDigest(markdownBrief))
    ) {
      delete state.returnKey
      delete state.returnDigest
      delete state.returnAcks
      stage(dir + '/poteto.md')
    }
    state.workspace ??= randomUUID()
    prepareSnapshots(dir, { base, draft, walkthrough: state.walkthrough }, site).install(install)
    renderOutputs(dir, state, { preview, step, stage, markdownBrief, persist })
  }
  if (cmd === 'status') return status()
  const resuming = cmd === 'open' || cmd === 'reopen'
  if (resuming) {
    if (existing) await checkPort(dir, state.port)
    if (state.ended && cmd !== 'reopen')
      throw Error('Review ended. Use reopen only at the operator’s request.')
  }
  if (publishing && !resuming && !polling) {
    const pending = pendingFeedback()
    if (pending) {
      if (listener) return { event: 'busy' }
      throw Error(pending)
    }
  }
  if (publishing) {
    for (const name of publicationFiles) {
      if (name === 'state.json' || (!resuming && runtimeFiles.includes(path.basename(name)))) continue
      const dest = path.join(dir, name)
      const entry = fs.lstatSync(dest, { throwIfNoEntry: false })
      if (!entry) continue
      if (!entry.isFile()) throw new ReviewChanged(dest)
      capture(dest)
    }
  }
  const replayFile = site + '/walkthrough.html'
  const revisionFiles = [site + '/snapshot.json', file, replayFile]
  if (cmd === 'close') for (const dest of revisionFiles) {
    if (fs.lstatSync(dest, { throwIfNoEntry: false })?.isFile()) capture(dest)
  }
  const published = existing && checkPublishedRevision(dir, state, cmd === 'export' ? undefined : originals)
  if (currentPacket?.(state) === false) return { event: 'waiting' }
  if (cmd === 'illustrate') {
    if (state.ended || status().key !== arg.key) return status()
    const id = arg.id
    if (id) {
      if (!state.pending?.feedback.every(item => illustrationTarget(item) === id)) return status()
      const scene = illustrations(state.pending.model, arg.raw)[id]
      if (scene) state.illustrations = { ...state.illustrations, [id]: scene }
      const reply = scene ? 'Updated the example for ' + id + '. The choices are unchanged.' :
        'I couldn’t update this example. The question and answers are unchanged.'
      const results = state.pending.feedback.map(({ uid }) => ({
        uid, verdict: scene ? 'Proposed' : 'Deferred', reason: reply,
      }))
      return finish(state.pending.model, reply, [...state.pending.outcomes, ...results])
    }
    if (state.pending) return status()
    const scenes = illustrations(current(), arg.raw)
    if (Object.keys(scenes).length) {
      state.illustrations = { ...state.illustrations, ...scenes }
      publish()
    }
    return status()
  }
  if (cmd === 'ack') {
    const receipt = z
      .strictObject({
        key: z.uuid(),
        digest: z.string().regex(/^[a-f0-9]{64}$/),
        evidence: z
          .string()
          .regex(/^[a-f0-9]{64}$/)
          .optional(),
        role: z.enum(['reviewer', 'alignment', 'caller']),
        by: z.string().trim().min(1).max(100),
        readback: z.string().trim().min(1).max(1200),
        concerns: z.string().trim().max(800).optional(),
      })
      .parse(parse(arg))
    const text = finalBrief(state)
    if (
      state.ended ||
      state.pending ||
      state.draft ||
      state.returnKey !== state.key ||
      receipt.key !== state.key ||
      receipt.digest !== state.returnDigest ||
      briefDigest(text) !== receipt.digest ||
      fs.readFileSync(dir + '/brief.md', 'utf8') !== text ||
      fs.readFileSync(dir + '/poteto.md', 'utf8') !== potetoReturn(state, text)
    )
      throw Error('Stale or altered handoff. Return the current brief first.')
    const acks = (state.returnAcks ??= [])
    if (receipt.role === 'reviewer' && !state.reviewers?.includes(receipt.by))
      throw Error('Unknown workshop reviewer.')
    if (receipt.role === 'alignment' && receipt.by !== 'Alignment')
      throw Error('Expected the Alignment reviewer.')
    if (
      receipt.role === 'caller' &&
      (receipt.by !== state.context.caller?.playbook ||
        !acks.some((a) => !a.superseded && a.role === 'alignment'))
    )
      throw Error('The original caller can acknowledge only after Alignment.')
    const prior = acks.find((a) => !a.superseded && a.role === receipt.role && a.by === receipt.by)
    if (prior) {
      if (json(prior) !== json(receipt))
        throw Error('Already acknowledged. Reopen the question to change the brief.')
      return status()
    }
    if (receipt.role === 'reviewer') {
      for (const prior of acks) if (prior.role !== 'reviewer') prior.superseded = true
    } else if (receipt.evidence !== briefDigest(json(acks))) {
      throw Error('The readbacks changed. Read the latest watch result before acknowledging.')
    }
    acks.push(receipt)
    publish()
    return status()
  }
  async function openEditor() {
    const { session } = await editor([file, ...(cmd === 'reopen' ? ['--reopen'] : [])])
    if (!session?.url || (existing ? session.status !== 'opened' : session.status === 'ended'))
      throw Error('Review ended. Reopen only at the operator’s request.')
    if (existing && state.url && state.url !== session.url)
      throw Error('Workshop session changed. Reopen the directory.')
    state.url = session.url
  }
  if (resuming) {
    if (!existing) {
      prepareSite(dir, state)
      publish()
    } else if (revisionFiles.some(dest => !originals.has(path.relative(dir, dest))) || !hasSiteAssets(dir, state)) {
      const restore = prepareRestoration(state, published?.restoredRevision)
      restoreSite(dir, state, null, install => {
        for (const name of runtimeFiles) {
          const dest = path.join(site, name)
          if (!originals.has(path.relative(dir, dest))) capture(dest)
        }
        restore.snapshots.install(install)
        for (const [dest, bytes] of restore.outputs) {
          const name = path.relative(dir, dest)
          if (!originals.has(name)) originals.set(name, { identity: install(dest, bytes), bytes })
        }
      })
    }
    await openEditor()
    state.ended = false
    if (existing) {
      const review = await editorSession(dir, state)
      if (state.base.returnsLab) palette(dir)
      const reviewDir = fs.realpathSync(dir)
      const staging = preparePublication(reviewDir)
      let assets
      const current = path.join(staging, 'current')
      const changes = []
      async function commit(claimListener, verifyListener) {
        if (claimListener) verifyPreparation(staging, assets)
        const activate = await claimListener?.(staging)
        function checkChanges() {
          verifyPreparation(staging, assets)
          if (assets) {
            verifyOutputs(staging, 'old', true)
            verifyOutputs(staging, 'new', true)
          }
          for (const { dest, link, name } of changes) {
            const original = checkOriginal(staging, name, dest)
            if (assets) installOutput(link, dest, original, {
              identity: fs.lstatSync(link, { bigint: true }), target: path.join(current, name),
            })
          }
        }
        if (assets) checkChanges()
        if (!await confirmReview(review))
          throw Error('Review ended. Reopen only at the operator’s request.')
        if (!hasCaptures(dir, state)) throw new ReviewChanged(site + '/references')
        if (!assets) checkChanges()
        if (activate) await activate()
        else {
          verifyListener?.()
          switchPublication(staging)
        }
      }
      try {
        const stage = prepareOutputs(staging, changes)
        render({ stage, install: siteInstaller(staging) })
        for (const name of runtimeFiles) stage(path.join(site, name), fs.readFileSync(root + '/assets/' + name))
        try {
          fs.symlinkSync('old', current, 'dir')
          fs.symlinkSync('new', path.join(staging, 'publish'), 'dir')
          for (const { name, link } of changes) fs.symlinkSync(path.join(current, name), link)
          const folder = path.join(reviewDir, 'site', path.basename(staging))
          const empty = path.join(staging, 'assets')
          fs.mkdirSync(empty, { mode: 0o700 })
          save(path.join(staging, 'site-owner'), preparationId(empty, folder), true)
          verifyPreparation(staging)
          if (fs.lstatSync(folder, { throwIfNoEntry: false })) throw new ReviewChanged(folder)
          fs.renameSync(empty, folder)
          assets = folder
          for (const version of ['old', 'new'])
            fs.symlinkSync(path.join(assets, version), path.join(staging, version, 'assets'), 'dir')
        } catch (error) {
          if (!['EPERM', 'EACCES', 'ENOSYS', 'ENOTSUP'].includes(error.code) || error.syscall !== 'symlink') throw error
          verifyPublicationLinks(staging)
          if (assets) removeSiteAssets(staging, staging, assets)
          assets = undefined
          for (const name of ['current', 'publish']) fs.rmSync(path.join(staging, name), { force: true })
          fs.linkSync(path.join(staging, 'new', 'state.json'), current)
          fs.linkSync(current, path.join(staging, 'publish'))
        }
        if (assets) for (const version of ['old', 'new']) {
          const site = path.join(staging, version, 'site')
          verifyPreparation(staging, assets)
          fs.renameSync(site, path.join(assets, version))
          fs.renameSync(path.join(staging, version, 'assets'), site)
        }
        const result = status()
        if (ensureListener) result.listener = await ensureListener(result, commit)
        else await commit()
        return result
      } finally {
        try {
          if (hasDisplacement(dir)) {
            if (!assets && publicationVersion(staging) === 'new') throw new ReviewChanged(stateFile)
          } else if (fs.lstatSync(current, { throwIfNoEntry: false })) finishPublication(dir, staging, assets)
        } catch (error) {
          if ((!assets || error instanceof ReviewChanged) && (publicationVersion(staging) === 'new' || !fs.existsSync(staging)))
            throw new UnfinishedPublication(error)
          console.error('Workshop cleanup was interrupted. Open the review again to finish cleanup.', error.message)
        }
      }
    }
    persist()
    return status()
  }
  if (cmd === 'export') {
    if (state.pending || state.draft) throw Error('Resolve pending feedback or proposals before export')
    if (mismatches(state).length) throw Error('Resolve the conflicting brief wording before export.')
    if (!arg) throw Error('Supply a new export directory')
    fs.mkdirSync(arg, { mode: 0o700 })
    try {
      const { brief, base: design, context } = state
      copySnapshots(dir, arg, design, state.walkthrough)
      save(arg + '/walkthrough.html', walkthrough(dir, state))
      save(
        arg + '/design.json',
        JSON.stringify(
          { brief, originalBrief: state.originalBrief, design, context, notes: state.notes, wording: state.wording, focused: state.focused, walkthrough: state.walkthrough },
          null,
          2,
        ),
      )
      save(arg + '/handoff.md', markdown(design, 'Draft v' + state.n, brief, [], context))
      save(arg + '/brief.md', finalBrief(state))
      return { bundle: path.resolve(arg) }
    } catch (error) {
      fs.rmSync(arg, { recursive: true })
      throw error
    }
  }
  if (cmd === 'close') {
    const live = !disconnected && await checkPort(dir, state.port)
    const sameReview = saved => saved && !saved.ended && saved.url === state.url && saved.port === state.port && saved.workspace === state.workspace
    const wasOpen = !state.ended && (live || sameReview(liveBeforeClose))
    let prepared, fallback
    try {
      if (!live && liveBeforeClose) throw Error(`Could not confirm the review on port ${state.port}. Retry this command.`)
      checkClose(dir, state)
      if (wasOpen) {
        fallback = prepareRestoration(state, published?.restoredRevision)
        for (const hash of fallback.snapshots.assets.keys()) publishedCapture(site, hash)
      }
      state.ended = true
      const original = originals.get('state.json')
      verifyEntry(stateFile, original)
      const temporary = stateFile + '.new'
      if (fs.lstatSync(temporary, { throwIfNoEntry: false })) throw new ReviewChanged(temporary)
      prepared = persist((file, text) => prepareSave(file, text, temporary + '-' + randomUUID()))
      try {
        const { server } = await editor(['stop', '--port', String(state.port)], wasOpen)
        const occupied = await checkPort(dir, state.port)
        const alreadyFree = !live && server.status === 'not-running'
        if (occupied || (server.status !== 'stopped' && !alreadyFree))
          throw Error(`Could not confirm editor shutdown on port ${state.port}. Retry this command.`)
        checkClose(dir, state)
        prepared.commit(false, original, verifyInstallation)
        if (!prepared.matches(stateFile)) throw new ReviewChanged(stateFile)
      } finally {
        prepared.discard()
      }
    } catch (error) {
      if (prepared?.matches(stateFile)) {
        warning = 'Review closed. State backup cleanup pending.'
        return status()
      }
      const stopped = wasOpen && await (prepared ? shutdownComplete(dir, state.port) : portFree(state.port))
      if (stopped) {
        const previous = { ...state, ended: false }
        function savedBytes() {
          try { return read(stateFile) } catch { return undefined }
        }
        let visible = published || { key: previous.key, sequence: previous.sequence, workspace: previous.workspace }
        function selectRevision(bytes) {
          state = previous
          try {
            const saved = JSON.parse(bytes)
            if (previous.workspace && sameReview(saved) && Number.isSafeInteger(saved.sequence) &&
                saved.sequence >= previous.sequence && !sameRevision(previous, saved)) {
              const candidate = decodeReview(dir, bytes)
              if (candidate.sequence < visible.sequence) return fallback
              let restoredRevision
              if (sameRevision(visible, candidate)) restoredRevision = visible.restoredRevision
              else if (visible.sequence === candidate.sequence) {
                restoredRevision = forwardRestoration(visible, {
                  ...candidate,
                  restoredRevision: { from: visible.key, to: candidate.key, sequence: candidate.sequence },
                })
                if (!restoredRevision) return fallback
              }
              const recovery = prepareRestoration(candidate, restoredRevision, fallback.snapshots.assets)
              state = candidate
              return recovery
            }
          } catch {}
          return fallback
        }
        let conflict
        function reconcile(select) {
          let selected, recovery
          let latest = savedBytes()
          do {
            selected = latest
            recovery = select(selected)
            const verifySaved = () => {
              if (savedBytes() !== selected) throw new ReviewChanged(stateFile)
            }
            restoreSite(dir, state, null, install => {
              for (const [dest, data] of recovery.outputs) {
                const name = path.relative(dir, dest)
                const original = originals.get(name)
                try {
                  const present = fs.existsSync(dest)
                  if (present) {
                    if (!original) throw new ReviewChanged(dest)
                    verifyEntry(dest, original)
                    if (original.bytes.equals(data)) continue
                    if (dest === replayFile && original.bytes === fallback.outputs.get(dest) &&
                        !original.bytes.equals(generatedBytes(dir, previous, 'walkthrough.html'))) throw new ReviewChanged(dest)
                  }
                  const identity = install(dest, data, present ? original : undefined, verifySaved)
                  originals.set(name, { identity, bytes: data })
                  if (dest !== replayFile && recovery !== fallback) visible = { ...state, restoredRevision: recovery.restoredRevision }
                } catch (error) {
                  conflict ??= error
                }
              }
            })
            latest = savedBytes()
          } while (latest !== selected)
          return recovery
        }
        state = previous
        try {
          fallback ??= prepareRestoration(state, published?.restoredRevision)
          if ([...revisionFiles, ...runtimeFiles.map(name => path.join(site, name))].some(dest => !fs.existsSync(dest)))
            reconcile(() => fallback)
        } finally {
          await openEditor()
        }
        if (!await confirmReview(await editorSession(dir, state)))
          throw Error(`Could not restore the review on port ${state.port}. Retry open DIR.`, { cause: error })
        const recovery = reconcile(selectRevision)
        if (recovery.snapshots.assets.size) restoreSite(dir, state, null, install => {
          for (const [hash, bytes] of recovery.snapshots.assets) {
            try {
              installCapture(site, hash, bytes, install)
            } catch (error) {
              conflict ??= error
            }
          }
        })
        if (conflict) throw conflict
      }
      throw error
    }
    return status()
  }
  async function connection() {
    const { client, origin, absolute, key, stateId } = await editorSession(dir, state)
    async function request(route, options, timeout) {
      try {
        verifyEntry(stateFile, originals.get('state.json'))
      } catch {
        throw new ReviewChanged(stateFile)
      }
      if (currentReview && !currentReview(state)) throw new ReviewChanged(stateFile)
      const replying = options.method === 'POST'
      let response, payload
      try {
        response = await editorRequest(origin, stateId, origin + route, options, timeout)
        payload = await response.json()
      } catch {
        if (listener && !response) return
        payload = null
      }
      if (replying && response?.ok && payload?.status === 'sent') return payload
      if (replying && listener) return
      if (response?.status === 404 || payload?.status === 'missing') {
        const advice = replying ? replyAdvice('Run open DIR to resume, then next DIR.') : 'Run open DIR to resume.'
        throw Error('No active Workshop session for this file. ' + advice)
      }
      if (response?.status === 409 && payload?.code === 'LISTENER_ACTIVE') {
        const label = payload.holder?.label
        const holder = typeof label === 'string' ? ' ' + JSON.stringify(label) : ''
        throw Error(`This review already has an active poll listener${holder}. Wait for it to finish.`)
      }
      if (response?.status === 409 && payload?.status === 'ended')
        throw Error('Review ended. ' + (replying ? replyAdvice(reopenReply) : 'Reopen only at the operator’s request.'))
      if (!replying && response?.ok && payload) return payload
      const advice = replying
        ? replyAdvice() +
          (cmd === 'writeBrief' ? '' : ' Manual polling, revise DIR and browser brief edits can resend it. Use status DIR or read the saved files without editing.')
        : pollAdvice
      const live = await checkPort(dir, state.port, `When the port is free, run open DIR. ${advice}`)
      const resume = live ? '' : ' Run open DIR to resume.'
      throw Error(`Editor request unconfirmed on port ${state.port}.${resume} ${advice}`)
    }
    return { client, request, absolute, key }
  }
  async function receipt() {
    if (!state.receipt || state.ended) return
    const { client, request, key } = await connection()
    const text = await client.readAgentReplyStream(Readable.from([state.receipt]))
    const confirmation = await request('/api/' + key + '/agent-reply', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ text }),
    }, 10000)
    if (!confirmation) return
    const pending = state.receipt
    delete state.receipt
    try {
      publish({ stateOnly: 'Reply confirmation saved.' })
    } catch (error) {
      state.receipt = pending
      if (!listener) throw Error(`Could not save reply confirmation. ${replyAdvice()} ${error.message}`, { cause: error })
    }
  }
  await receipt()
  if (warning && polling) return status()
  if (warning) throw Error(warning + ' This command did not proceed.')
  if (cmd === 'investigated') {
    const t = state.checkRequest
    if (
      state.ended ||
      state.pending ||
      t?.route !== 'auto' ||
      state.key !== arg.key ||
      t.id !== arg.id ||
      t.key !== arg.key
    )
      return status()
    const result = finding(state.investigation, t, arg.result)
    if (result) {
      state.findings ??= []
      state.findings.push(result)
      delete state.checkRequest
      state.key = randomUUID()
      state.followUp = {
        kind: 'pending',
        summary:
          'Claim ' +
          result.verdict +
          ' by ' +
          result.evidence.map((e) => e.label).join(', ') +
          '. Reviewing your answers…',
      }
    } else {
      delete t.route
      delete t.fact
      state.followUp = {
        kind: 'check',
        subject: t.subject,
        summary:
          'The available sources did not settle this. Your answers are saved while the project check is queued.',
      }
    }
    publish()
    return status()
  }
  if (cmd === 'resolve') {
    const item = z
      .strictObject({
        key: z.uuid(),
        id: z.uuid(),
        finding: z.string().trim().min(1).max(600),
        evidence: z.array(z.string().trim().min(1).max(300)).min(1).max(8),
      })
      .parse(parse(arg))
    item.origin = 'lead'
    const prior = state.findings?.find((x) => x.id === item.id)
    if (prior && json(prior) === json(item)) return status()
    if (
      state.ended ||
      state.pending ||
      state.key !== item.key ||
      state.checkRequest?.id !== item.id ||
      state.checkRequest.route === 'auto'
    )
      throw Error('Stale project check')
    state.findings ??= []
    state.findings.push(item)
    delete state.checkRequest
    state.key = randomUUID()
    state.followUp = { kind: 'pending', summary: 'Project check complete. Reviewing the saved answers…' }
    publish()
    return status()
  }
  async function finish(model, reply, outcomes = [], decision, submission) {
    let question
    try {
      question = JSON.parse(state.pending?.feedback[0]?.focus || '{}')?.question
    } catch {}
    const old = current()
    if (!subject(old, question)) question = undefined
    const grillPrompt = state.pending?.feedback.find((x) => x.prompt.startsWith('Focused grill · '))?.prompt
    const scope = /^Focused grill · (.+)\n/.exec(grillPrompt || '')?.[1]
    if (subject(old, scope)) question = scope
    if (decision) {
      for (const round of state.rounds.slice().reverse()) {
        if (round.decision) break
        if (round.picks) round.kept = decision === 'keep'
      }
      if (decision === 'keep' && state.briefEdit) {
        state.originalBrief ??= state.brief
        const { question, after } = state.briefEdit
        const previous = state.brief
        state.brief = replacement(previous, state.briefEdit, state.draft)
        state.wording = (state.wording || []).filter((w) => state.brief.includes(w.passage))
        if (after.trim() && state.editBasis)
          state.wording.push({ question, passage: after, revision: state.n + 1, ...state.editBasis })
        delete state.followUp
        invalidatePolls(state, invalidate(state.draft, previous, state.brief))
      }
      delete state.briefEdit
      delete state.editBasis
    }
    if (decision && state.frameReview) {
      if (decision === 'keep') {
        const { id, url, checked } = state.frameReview
        state.figma = { ...state.figma, [id]: url }
        state.checked = checked
        state.figmaMessage = 'Frame linked'
        delete state.figmaError
      }
      delete state.frameReview
    }
    if (decision === 'keep') {
      state.base = state.draft
      state.n++
    }
    if (decision === 'discard') delete state.grill
    if (decision) {
      if (decision === 'keep' && state.nextFigma) state.figma = state.nextFigma
      delete state.nextFigma
      if (state.figma && state.figmaMessage?.startsWith('Changed'))
        state.figmaMessage = decision === 'keep' ? 'Update kept' : 'Update discarded'
    }
    if (decision) state.draft = null
    else if (state.briefEdit || json(old) !== json(model)) state.draft = model
    const id = 'r' + (state.rounds.length + 1)
    state.changed = changed(old, current())
    for (const name of state.changed) state.last[name] = id
    state.log.push(...outcomes.map((o) => ({ ...o, rev: id })))
    if (submission?.reason)
      state.log.push({ rev: id, uid: 'operator', verdict: 'Reason for choices', reason: submission.reason })
    state.rounds.push({
      id,
      label: 'Update ' + (state.rounds.length + 1),
      timestamp: new Date().toISOString(),
      summary: reply,
      grillPrompt,
      decision,
      briefEdit: state.briefEdit,
      textPicks: submission?.textPicks,
      ...(submission?.display && { display: submission.display }),
      ...(submission?.chart && { chart: submission.chart, revision: state.key }),
      ...(submission?.reason && { reason: submission.reason, picks: submission.picks }),
      question,
    })
    const changedModel = decision || state.briefEdit || json(old) !== json(current())
    if (submission?.idea) {
      state.key = randomUUID()
      delete state.carryAnswers
    } else if (decision === 'keep' && state.checkRequest) {
      state.key = randomUUID()
      state.checkRequest.key = state.key
    } else if (changedModel || submission?.advance || submission?.resume) {
      const before = state.key
      if (changedModel) state.key = randomUUID()
      delete state.checkRequest
      delete state.followUp
      if ((submission?.advance || submission?.resume) && !state.ended) {
        state.followUp = submission.resume
          ? { kind: 'pending', summary: 'Reviewing your saved answers…' }
          : beginReview(model)
        if (
          state.followUp?.kind === 'pending' &&
          state.polls?.some((t) => !t.closed && !t.stale && !stale(t, model))
        )
          state.followUp = {
            kind: 'poll',
            summary: 'Answers saved. Close the open polls to review the next question.',
          }
        if (state.followUp?.kind === 'pending' && cmd !== 'listen')
          state.followUp = {
            kind: 'manual',
            summary: 'Answers saved for the next review.',
          }
      }
      // Only a non-behavioral reply can carry queued choices across one revision.
      state.carryAnswers =
        !decision && state.pending && answerBasis(old) === answerBasis(current()) ? before : undefined
    }
    saveRound(id, { key: state.key, model: current(), reply, outcomes, decision })
    delete state.pending
    if (!state.ended)
      state.receipt = [
        reply,
        ...outcomes
          .filter((o) => o.reason !== reply)
          .map((o) => '#' + o.uid + ' · ' + o.verdict + ' — ' + o.reason),
      ].join('\n')
    publish()
    await receipt()
    if (cmd === 'listen' && state.receipt) return { event: 'busy' }
    return { ...status(), reply }
  }
  function passage(text) {
    if (typeof text !== 'string' || !text.trim() || text.length > 3000 || !state.brief.includes(text))
      throw Error('Choose a passage from the current brief, up to 3000 characters.')
    return text
  }
  async function proposeFrame(input) {
    if (state.ended || state.pending || state.draft || state.checkRequest || state.followUp?.kind === 'pending')
      throw Error('Finish the current review before adding a frame.')
    if (input?.key !== state.key) throw Error('The brief changed. Send the link again.')
    const excerpt = input.passage ? passage(input.passage) : undefined
    const result = await previewFrame(state.base, input.url, dir)
    if (excerpt) result.design.sources.at(-1).passage = excerpt
    state.frameReview = { id: result.id, url: result.url, checked: new Date().toISOString() }
    return result.design
  }
  const frameReply = 'Review the Figma frame beside its passage. Keep it to link the two.'
  if (cmd === 'sync' && arg) return finish(await proposeFrame(parse(arg)), frameReply)
  if (cmd === 'writeBrief') {
    if (state.ended || state.pending || state.checkRequest || state.followUp?.kind === 'pending')
      throw Error('Wait for the current review to finish before saving.')
    if (arg?.key !== state.key) throw Error('The draft changed. Compare your edits with the latest version.')
    if (arg.action === 'frame') {
      await finish(await proposeFrame({ ...arg.frame, key: arg.key }), frameReply)
    } else if (arg.action === 'poteto') {
      if (state.draft || mismatches(state).length)
        throw Error('Resolve the current proposal and wording conflicts before returning.')
      state.returnKey = state.key
      state.returnDigest = briefDigest(finalBrief(state))
      publish()
    } else if (arg.action === 'focus') {
      if (state.draft) throw Error('Review the proposal before recording the result.')
      const finding = recordFinding(state, arg.finding)
      state.n++
      state.key = randomUUID()
      state.rounds.push({
        id: 'r' + (state.rounds.length + 1),
        question: finding.question,
        label: 'Focused grill',
        finding,
        timestamp: new Date().toISOString(),
        summary: (finding.open ? 'Open question · ' : 'Decision · ') + finding.decision,
      })
      state.changed = []
      delete state.carryAnswers
      publish()
    } else if (arg.action === 'keep' || arg.action === 'discard') {
      if (!state.draft) throw Error('No proposal to review.')
      if (state.frameReview && arg.action === 'keep') {
        const source = subject(state.draft, state.frameReview.id)
        source.passage = passage(arg.frame?.passage)
        state.draft = check(state.draft)
      }
      await finish(
        current(),
        arg.action === 'keep' ? 'Kept in draft.' : 'Discarded proposal.',
        [],
        arg.action,
      )
    } else if (arg.action === 'save') {
      const alternatives = arg.alternatives
      if (
        alternatives !== undefined &&
        (!Array.isArray(alternatives) ||
          alternatives.length !== 2 ||
          alternatives.some((text) => text !== null && (typeof text !== 'string' || text.length > 250000)))
      )
        throw Error('Invalid comparison history.')
      let via, sourceSection
      if (arg.via) {
        const link = parse(dir + '/native-spec.json')
        const source = link.proposal?.token === arg.via ? link.proposal : link
        if (source.token !== arg.via || !source.remote || link.uncertain || source.stale)
          throw Error('Spec was checked again. Compare the latest version before saving.')
        via = source.url
        if (arg.section) {
          const { locate, spliceSection } = await import('./sections.mjs')
          const part = locate(state.brief, arg.section)
          const staged = locate(arg.brief, arg.section)
          if (!part || !staged || spliceSection(state.brief, part, staged.text) !== arg.brief)
            throw Error('Only the reviewed section can change. Compare your edits again.')
          sourceSection = part.label
        }
      }
      const previous = state.brief
      const picks = state.base.questions.filter((q) => q.picked).map((q) => [q.id, choice(q)])
      nextBrief(state, arg)
      const id = 'r' + (state.rounds.length + 1)
      saveRound(id, { previous, brief: state.brief, notes: state.notes, picks }, null)
      state.rounds.push({
        id,
        label: 'Brief ' + id,
        timestamp: new Date().toISOString(),
        summary: alternatives
          ? 'Reviewed competing edits.'
          : previous === state.brief
            ? 'Updated sticky notes.'
            : 'Updated brief. Recheck previous answers.',
        via,
        sourceSection,
        ...(via && { sectionId: arg.section || '', revision: state.n }),
        alternatives,
        previousPicks: previous === state.brief ? [] : picks,
      })
      state.key = randomUUID()
      delete state.carryAnswers
      state.changed = []
      publish()
    } else throw Error('Unknown brief action.')
    return { sequence: state.sequence }
  }
  async function sync() {
    if (state.pending || state.draft || state.ended)
      throw Error('Settle the current proposal before checking Figma.')
    const sources = links ? bindings(state.base, links) : state.figma
    if (
      !sources ||
      (!links &&
        Object.entries(sources).some(
          ([id, url]) => frame(subject(state.base, id)?.reference?.url) !== url,
        ))
    )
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
      ? 'Figma changed for ' +
        result.changes.join(', ') +
        '. Compare both versions before keeping this proposal.'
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
    if (changes.length) return { ...(await finish(design, reply)), changes }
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
    return { ...(await finish(design, reply)), changes }
  }
  if (cmd === 'continuation') {
    if (state.ended || state.pending || arg.key !== state.key || state.followUp?.kind !== 'pending')
      return status()
    const old = current()
    try {
      const { model, followUp, request, fact } = continueInterview(old, arg.result)
      state.followUp = followUp
      if (followUp.kind === 'ask') state.grill = { ids: followUp.questions }
      if (model !== old || followUp.kind === 'ask') {
        state.draft = model
        state.key = randomUUID()
        delete state.carryAnswers
        state.changed = changed(old, model)
        for (const name of state.changed) state.last[name] = state.rounds.at(-1).id
      }
      if (request) {
        state.checkRequest = requestCheck(
          state,
          { id: randomUUID(), key: state.key, request, subject: followUp.subject },
          fact,
        )
        if (state.checkRequest.route === 'auto')
          state.followUp = {
            ...followUp,
            kind: 'investigating',
            summary: 'Checking the project evidence. Your answers are saved.',
          }
      }
    } catch (error) {
      if (arg.retry) return { validation: error.message.slice(0, 300) }
      state.followUp = {
        kind: 'retry',
        summary: 'Your answers are saved. We couldn’t finish this round. Try again when you’re ready.',
      }
    }
    for (const t of state.polls || [])
      if (
        ['review', 'ask'].includes(state.followUp.kind) &&
        t.closed &&
        !t.stale &&
        !t.reviewed &&
        challenge(t, old)
      )
        t.reviewed = state.followUp.question || state.followUp.kind
    const round = state.rounds.at(-1)
    const key = state.findings?.at(-1)?.key
    const committed = key && ['investigating', 'check'].includes(round.followUp?.kind)
      ? { source: key, key, followUp: round.followUp, model: old } : undefined
    saveRound(round.id + '-review', { source: arg.key, key: state.key, followUp: state.followUp, model: current() }, pack, committed)
    round.followUp = state.followUp
    const questions = current().questions.filter((q) => state.followUp.questions?.includes(q.id))
    state.receipt = questions.length
      ? roundText(questions)
      : state.followUp.summary
    publish()
    await receipt()
    return status()
  }
  if (polling) {
    if (
      cmd === 'listen' &&
      !state.ended &&
      !state.pending &&
      (state.followUp?.kind === 'pending' || state.checkRequest?.route === 'auto')
    )
      return status()
    if (state.pending) return status('poll')
    if (state.ended) return status()
    const temp = feedbackFile + '.new'
    function unsaved(error, retained) {
      const advice = retained
        ? `Polled feedback retained in ${retained}. Preserve it and any competing file. Check the conversation before retrying.`
        : pollAdvice
      const message = 'Could not save polled feedback. Resolve the file error. ' + advice
      if (listener) return { event: 'unsaved', warning: `Run pause DIR. ${message} ${error.code || ''} ${path.basename(feedbackFile)}` }
      throw Error(message + ' ' + error.message, { cause: error })
    }
    const held = feedbackGuard(feedbackFile)
    if (held || fs.lstatSync(temp, { throwIfNoEntry: false }))
      return unsaved(Error('File exists: ' + (held || temp)), held === path.basename(temp) ? undefined : held)
    let feedback
    if (fs.existsSync(feedbackFile)) feedback = parse(feedbackFile)
    else {
      const seconds = z.coerce
        .number()
        .int()
        .min(1)
        .max(3600)
        .parse(arg || 90)
      const { client, absolute, request } = await connection()
      const query = new URLSearchParams({ file: absolute, timeoutMs: String(seconds * 1000) })
      const response = await request('/api/poll?' + query, {}, seconds * 1000 + 2000)
      if (!response) return { event: 'busy' }
      if (response.code === 'LISTENER_REPLACED') throw Error('Workshop listener replaced')
      const { session, prompts, artifact_failures } = client.createPollOutput({ file: absolute, response })
      if (session.session_ended || session.status === 'ended') state.ended = true
      if (!prompts?.length) {
        if (state.ended) publish({ stateOnly: 'Review end saved.' })
        return { ...status(), event: session.status, artifact_failures }
      }
      const seen = new Set()
      feedback = prompts.map((item, i) => {
        let uid = String(item.uid || 'item-' + i)
        while (seen.has(uid)) uid += '-'
        seen.add(uid)
        return { ...item, uid }
      })
      let guard
      try {
        const text = JSON.stringify(feedback, null, 2)
        guard = writeExclusive(temp, text)
        const batch = prepareSave(feedbackFile, text, temp + '-' + randomUUID())
        try {
          batch.commit(true)
        } finally {
          batch.discard()
        }
        takeFile(temp, claimed => {
          verifyEntry(claimed, guard)
          if (!batch.matches(feedbackFile)) throw new ReviewChanged(feedbackFile)
          if (fs.lstatSync(temp, { throwIfNoEntry: false })) throw new ReviewChanged(temp)
          return true
        })
      } catch (error) {
        return unsaved(error, guard && feedbackGuard(feedbackFile))
      }
    }
    batchChecksum = batchDigest(feedback)
    const reviews = [],
      outcomes = []
    let model = structuredClone(current()),
      decision,
      submission
    for (const { uid, prompt, tag, selector, text, attachments } of feedback) {
      if (tag === 'layout-warnings') {
        outcomes.push({ uid, verdict: 'Deferred', reason: layoutReason })
        continue
      }
      if (workshopButton(tag, prompt)) {
        let verdict = 'Proposed',
          reason = proposalReason
        try {
          const p = buttonAction(prompt, state, feedback.length !== 1)
          const separate = separateActions.get(p.command)
          if (p.command === 'resume') {
            if (!['retry', 'changed'].includes(state.followUp?.kind)) throw Error(separate)
            submission = { resume: true }
            reason = 'Reviewing your saved answers.'
          } else if (p.command === 'figma') {
            let result
            try {
              result = await sync()
            } catch {
              state.figmaError =
                'Could not verify Figma. The last capture is unchanged. Check access and retry.'
              throw Error(state.figmaError)
            }
            if (result.changes.length) model = result.design
            reason = result.reply
            verdict = result.changes.length ? 'Proposed' : 'Explained'
          } else if (p.command === 'idea') {
            if (state.followUp?.kind === 'pending' || state.checkRequest) throw Error(separate)
            model = check(logIdea(model, p))
            const trial = p.observation && model.notebook[p.index].record
            reason =
              trial && trialStatus(trial).review
                ? 'Field test reached its threshold. Revisit ' + p.question + '.'
                : 'Saved to the experiment notebook for ' + p.question + '.'
            submission = { idea: true }
          } else if (p.command === 'poll') {
            const preview = structuredClone(model)
            if (p.action === 'start') {
              const index = preview.questions.findIndex((q) => q.id === p.question)
              for (const value of p.earlier || []) {
                const item = preview.questions.slice(0, index).find((q) => q.id === value.id)
                if (!item) throw Error('Invalid earlier choice')
                item.answer = value.answer
                item.picked = true
                item.other = item.answer === -1 ? customAnswer.parse(value.other) : undefined
              }
            }
            clearInactivePicks(preview)
            const checked = check(preview)
            reason = pollCommand(state, checked, p)
            model = checked
            verdict = 'Poll'
            if (p.action === 'close' && state.followUp?.kind === 'poll')
              submission = { advance: true }
          } else if (['keep', 'discard'].includes(p.command)) {
            if (!state.draft) throw Error(separate)
            decision = p.command
            verdict = decision === 'keep' ? 'Kept' : 'Discarded'
            reason = decision === 'keep' ? 'Saved as the next draft.' : 'Restored the prior draft.'
          } else {
            const updated = control(structuredClone(model), p)
            if (p.command === 'answers' && p.review === true && feedback.length === 1) {
              submission = {
                advance: true,
                reason: z
                  .string()
                  .max(600)
                  .parse(p.reason ?? '')
                  .trim(),
                picks: active(updated)
                  .qs.filter((q) => q.picked)
                  .map((q) => [q.id, choice(q)]),
              }
              reason = 'Answers saved for review.'
            }
            model = updated
          }
        } catch (e) {
          verdict = 'Deferred'
          reason = e.message.slice(0, 240)
        }
        outcomes.push({ uid, verdict, reason })
      } else {
        const [message, focus] = splitFocus(prompt)
        if (feedback.length === 1 && tag === 'message' && !attachments?.length &&
            /^https:\/\/(?:www\.)?figma\.com\/(?:design|file)\/\S+$/i.test(message.trim())) {
          try {
            const context = focus && JSON.parse(focus)
            model = await proposeFrame({
              key: context ? context.revision : state.key,
              passage: context?.passage,
              url: message.trim(),
            })
            outcomes.push({ uid, verdict: 'Proposed', reason: frameReply })
          } catch (e) {
            outcomes.push({ uid, verdict: 'Deferred', reason: e.message.slice(0, 240) })
          }
          continue
        }
        if (state.frameReview) {
          outcomes.push({ uid, verdict: 'Deferred', reason: 'Finish the Figma review in the brief first.' })
          continue
        }
        const lines = message.trim().split(/(?:\n|[,;])\s*(?=Q[1-9]\d*\s*:)/i)
        const batch = lines.length > 1 && /^Q[1-9]\d*\s*:/i.test(lines[0])
        const single = feedback.length === 1 && tag === 'message' && !attachments?.length
        let at
        try {
          at = focus && JSON.parse(focus)
        } catch {
          outcomes.push({ uid, verdict: 'Deferred', reason: focusReason })
          continue
        }
        const view = single && displayRequest(message)
        const visual = view && exampleAt(model, at)
        if (visual?.kind && formats(visual).includes(view)) {
          submission = { display: { id: at.focused, view, tab: at.tab } }
          outcomes.push({ uid, verdict: 'Explained', reason: at.focused + ' · ' + view + '. Your answer stays unchanged.' })
          continue
        }
        const advance = single && advanceIntent.test(message.trim())
        const changes = single ? (batch ? lines : [message]).map(line => localChange(model, line, at?.focused)) : []
        if (advance || (changes.length && changes.every(Boolean))) {
          try {
            if (at && at.revision !== state.key)
              throw Error('The question may have changed. Check the current choices and reply again.')
            if (advance) {
              if (at?.local && !at.draft) throw Error('Your local answers are still in this tab. Use Next round here.')
              const proposed = at?.local
                ? control(structuredClone(model), { ...at.draft, command: 'answers', pin: undefined })
                : model
              if (!beginReview(proposed)) throw Error('Some answers are still open. We can discuss them here.')
              if (state.followUp && state.followUp.kind !== 'ask' && json(proposed) === json(model))
                throw Error('Review is already underway or complete.')
              model = proposed
              submission = { advance: true }
              outcomes.push({ uid, verdict: 'Proposed', reason: 'Reviewing this round.' })
              continue
            }
            const first = changes[0]
            const deferred = changes.find(c => c.defer)
            if (deferred) throw Error(deferred.defer)
            let reply = first?.reply
            if (first?.lookup && !batch) {
              outcomes.push({ uid, verdict: 'Explained', reason: reply })
              continue
            }
            if (first?.pick || batch) {
              model = recordAnswers(model, changes)
              submission = { textPicks: changes.map(c => c.pick) }
              reply = changes.map(c => c.reply).join('\n')
              if (ready(model).every(q => q.picked)) reply += '\nWe can keep exploring or start the next round.'
            } else model = apply(model, first.batch)
            outcomes.push({ uid, verdict: 'Proposed', reason: reply })
            continue
          } catch (e) {
            outcomes.push({ uid, verdict: 'Deferred', reason: e.message.slice(0, 240) })
            continue
          }
        }
        reviews.push({ uid, tag, selector, text, attachments, prompt: message, focus })
      }
    }
    if (!reviews.length)
      return finish(model, outcomes.map((o) => o.reason).join(' '), outcomes, decision, submission)
    state.pending = { key: randomUUID(), model, feedback: reviews, outcomes, batchChecksum }
    publish({ stateOnly: 'Pending feedback saved.' })
    return status('poll')
  }
  if (state.frameReview) throw Error('Finish the Figma review in the brief first.')
  try {
    const value = exchangeFile ? JSON.parse(arg) : typeof arg === 'string' ? parse(arg) : arg
    if (exchangeFile && typeof value === 'string') throw Error('Expected a reply object')
    const response = answer.parse(value)
    if (status().key !== response.key) throw Error('Stale revision')
    const pending = state.pending
    if (cmd === 'revise' ? !!pending : !pending)
      throw Error('Use reply for pending feedback and revise for a new proposal')
    if (
      pending?.feedback.some((x) => x.prompt.startsWith('Focused grill · ')) &&
      (response.changes.length || response.briefEdit)
    )
      throw Error('Focused grill is discussion only. Reply with a question or advice and no edits.')
    if (pending?.feedback.some(illustrationTarget) && (response.changes.length || response.briefEdit))
      throw Error('Example annotations cannot edit the interview or brief.')
    let model = pending ? pending.model : current()
    if (response.chart || response.view) {
      const item = pending?.feedback[0]
      const focus = item?.focus && JSON.parse(item.focus)
      if (cmd !== 'reply' || pending?.feedback.length !== 1 || item.tag !== 'message' ||
          focus?.revision !== state.key || focus.focus !== 'Interview' || focus.question !== focus.focused ||
          !ready(model).some(q => q.id === focus.question) || item.prompt.startsWith('Focused grill · ') ||
          response.changes.length || response.answers || response.outcomes || response.briefEdit)
        throw Error('Show a chart only for a focused question, separately from answers and edits.')
      const visual = exampleAt(model, focus)
      if (visual || response.view) {
        const view = response.view ?? 'States'
        const supported = visual?.kind && formats(visual).includes(view)
        const reply = supported ? focus.question + ' · ' + view + '. Your answer stays unchanged.' :
          'This example has no ' + view + ' view. You can request a different example.'
        return finish(model, reply, [...pending.outcomes, { uid: item.uid, verdict: 'Explained', reason: reply }],
          undefined, supported ? { display: { id: focus.question, view, tab: focus.tab } } : undefined)
      }
      const reply = 'State chart added under ' + focus.question + '. ' + response.reply
      return finish(model, reply, [...pending.outcomes, { uid: item.uid, verdict: 'Explained', reason: reply }],
        undefined, { chart: response.chart })
    }
    if (response.answers) {
      const item = pending?.feedback[0]
      if (cmd !== 'reply' || pending?.feedback.length !== 1 || item.tag !== 'message' ||
          item.attachments?.length || illustrationTarget(item) || item.prompt.startsWith('Focused grill · ') ||
          response.changes.length || response.briefEdit || response.outcomes)
        throw Error('Record answers only from a conversation reply, separately from edits.')
      if (item.focus && JSON.parse(item.focus).revision !== state.key) throw Error('Stale answer')
      const changes = response.answers.map(({ id, quote, option }) => {
        if (!item.prompt.includes(quote)) throw Error('Preserve the participant’s exact words.')
        const q = ready(model).find(q => q.id === id)
        return option ? { pick: id, answer: q?.options.indexOf(option) } : { pick: id, other: quote }
      })
      model = recordAnswers(model, changes)
      const textPicks = changes.map(c => c.pick)
      const summary = ready(model).filter(q => textPicks.includes(q.id))
        .map(q => q.id + ' · ' + (q.other ?? choice(q))).join('\n')
      return finish(model, summary + '\n' + response.reply, [...pending.outcomes,
        { uid: item.uid, verdict: 'Proposed', reason: response.reply }], undefined, { textPicks })
    }
    if (response.changes.length) model = apply(model, response.changes)
    if (state.briefEdit) replacement(state.brief, state.briefEdit, model)
    if (cmd === 'preview') {
      publish({ preview: model, step: response.changes.length })
      return status()
    }
    if (response.briefEdit) {
      if (state.briefEdit) throw Error('Review the current wording proposal before requesting another.')
      const updated = replacement(state.brief, response.briefEdit, model)
      if (
        response.briefEdit.basis &&
        !model.questions
          .find((q) => q.id === response.briefEdit.question)
          ?.options.includes(response.briefEdit.basis)
      )
        throw Error('Use an exact option label for the proposed wording.')
      model = structuredClone(model)
      invalidate(model, state.brief, updated)
    }
    const outcomes =
      response.outcomes ||
      pending?.feedback.map(({ uid }) => ({
        uid,
        reason: response.reply,
        verdict: response.changes.length || response.briefEdit ? 'Proposed' : 'Explained',
      })) ||
      []
    const ids = pending?.feedback.map((r) => r.uid) || []
    if (outcomes.length !== ids.length || ids.some((uid) => !outcomes.some((o) => o.uid === uid)))
      throw Error('Reply once per feedback UID')
    if (response.briefEdit) {
      state.briefEdit = response.briefEdit
      const q = model.questions.find((q) => q.id === response.briefEdit.question)
      if (q) state.editBasis = { basis: response.briefEdit.basis || choice(q), prompt: q.prompt }
    }
    return finish(model, response.reply, [...(pending?.outcomes || []), ...outcomes])
  } catch (error) {
    if (!exchangeFile) throw error
    return { validation: error.message.slice(0, 500) }
  }
}
