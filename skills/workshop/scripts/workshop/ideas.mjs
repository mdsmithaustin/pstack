import { z } from 'zod/v4'
import { active, ready, replay, json, choice } from './model.mjs'
import { variants, result, experimentComparison, firstDifference, sweep } from './compare.mjs'
import { defaults } from './experiment.mjs'
import { caseFor } from './scenario.mjs'

const line = z.string().trim().min(1).max(800)
const count = z.int().min(1).max(10000)
const note = z.strictObject({ kind: z.enum(['perspective', 'alternative']), text: line })
const prediction = z.strictObject({
  kind: z.literal('prediction'),
  option: line,
  situation: z.string().max(2200),
  expected: line,
  actual: z.string().max(2200),
})
const mixRow = z.strictObject({ situation: z.string().max(2200), outcome: z.string().max(2200) })
const remix = z.strictObject({
  kind: z.literal('remix'),
  input: line,
  rows: z.array(mixRow).min(1).max(12),
  proposal: mixRow.optional(),
  reason: z.string().max(280),
})
const trial = z
  .strictObject({
    kind: z.literal('trial'),
    who: line,
    signal: line,
    threshold: count,
    size: count,
    observations: z.array(z.strictObject({ seen: z.boolean(), detail: line })),
  })
  .refine((t) => t.threshold <= t.size && t.observations.length <= t.size, 'Check trial size and threshold.')
const entry = z.union([note, trial, prediction, remix])
export const notebook = z.array(
  z.strictObject({
    question: z.string(),
    prompt: z.string(),
    basis: z.string(),
    context: z.string(),
    record: entry,
  }),
)

export function trialStatus(t) {
  const hits = t.observations.filter((x) => x.seen).length
  const total = t.observations.length
  return { hits, total, review: hits >= t.threshold, done: total === t.size }
}
export function describeRecord(r) {
  if (r.kind === 'prediction')
    return [r.option, r.situation, 'Expected · ' + r.expected, 'Modeled · ' + r.actual].join('\n')
  if (r.kind === 'remix')
    return [
      r.input,
      ...r.rows.map((row) => row.situation + ' → ' + row.outcome),
      ...(r.proposal ? ['Proposed case · ' + r.proposal.situation + ' → ' + r.proposal.outcome] : []),
      r.reason,
    ]
      .filter(Boolean)
      .join('\n')
  if (r.kind !== 'trial') return r.text
  const { hits, total, review, done } = trialStatus(r)
  return [
    r.who + ' · Watch for “' + r.signal + '”',
    'Revisit if seen in ' + r.threshold + ' of ' + r.size + ' trials.',
    hits +
      ' seen in ' +
      total +
      ' observations · ' +
      (review ? 'Revisit this decision' : done ? 'Threshold not reached' : 'Collecting evidence'),
    ...r.observations.map((o) => (o.seen ? 'Seen' : 'Absent') + ' · ' + o.detail),
  ].join('\n')
}
export function basis(q) {
  return q.picked ? choice(q) : 'No answer yet'
}
function scope(m, q) {
  return json([
    q.situation,
    q.when,
    q.options,
    q.reference,
    q.resolves,
    ...(q.requiresOther || []),
    m.edges.filter((e) => e.when.split('&').some((term) => term.startsWith(q.id + '='))),
    m.experiments.find((e) => e.id === q.compare),
  ])
}
export function currentEntry(m, n) {
  const q = ready(m).find((q) => q.id === n.question)
  return !!q && q.prompt === n.prompt && basis(q) === n.basis && scope(m, q) === n.context
}
export function logIdea(m, command) {
  const q = ready(m).find((x) => x.id === command.question)
  if (!q) throw Error('Revisit an active decision.')
  const notes = [...(m.notebook || [])]
  if (command.observation) {
    const item = notes[command.index]
    if (
      !Number.isInteger(command.index) ||
      item?.question !== q.id ||
      item.record.kind !== 'trial' ||
      !currentEntry(m, item)
    )
      throw Error('Revisit the original field test.')
    const t = item.record
    const record = trial.parse({ ...t, observations: [...t.observations, command.observation] })
    notes[command.index] = { ...item, record }
  } else {
    const record = entry.parse(command.record)
    if (record.kind === 'trial' && record.observations.length)
      throw Error('Start a new test before adding results.')
    const item = { question: q.id, prompt: q.prompt, basis: basis(q), context: scope(m, q), record }
    if (notes.some((n) => json(n) === json(item))) throw Error('This idea is already in the notebook.')
    notes.push(item)
  }
  return { ...m, notebook: notes }
}

function outcome(trace) {
  return trace.length ? result(trace.at(-1)) : 'No active step'
}
export function mentioned(row, actor) {
  const words = (value) =>
    value
      .toLocaleLowerCase()
      .split(/[^\p{L}\p{N}]+/u)
      .filter(Boolean)
      .join(' ')
  const name = words(actor)
  return !!name && [row.event, row.to].some((s) => (' ' + words(s) + ' ').includes(' ' + name + ' '))
}
export function designSpace(m, q) {
  const models = variants(m, q)
  const exp = m.experiments.find((e) => e.id === q.compare)
  const original = caseFor(m, q)
  const examples = m.cases
    .filter((c) => !c.probe)
    .map((c) => {
      const traces = models.map((model) => replay(model, c.steps))
      return {
        title: c.title,
        traces,
        outputs: traces.map(outcome),
        steps: c.steps,
        differs: new Set(traces.map((t) => json(t.map(({ when, ...row }) => row)))).size > 1,
      }
    })
  const changed = examples.filter((c) => c.differs)
  let primary = examples.find((c) => c.title === original?.title) || changed[0]
  if (!primary) {
    const steps = firstDifference(models, q)
    if (steps) {
      const traces = models.map((model) => replay(model, steps))
      primary = { title: steps.at(-1).action, traces, steps, outputs: traces.map(outcome) }
    }
  }
  const paths = primary ? [primary, ...changed.filter((c) => c !== primary)] : []
  const actors = [...new Set(m.edges.map((e) => e.actor))]
  for (const p of paths) {
    const steps = p.traces.flat()
    p.roles = actors
      .filter((a) => steps.some((r) => mentioned(r, a) || r.actor === a))
      .sort((a, b) => Number(steps.some((r) => r.actor === a)) - Number(steps.some((r) => r.actor === b)))
  }
  const samples = []
  if (exp?.sliders.length) {
    const slider = exp.sliders[0],
      inputs = defaults(exp)
    const run = experimentComparison(models, exp, primary?.steps || m.cases[0].steps)
    const { ticks, crossings } = sweep(slider, inputs, run, Math.max(0, q.answer))
    const selected = new Set([
      ticks[0].value,
      inputs[slider.variable],
      ticks.at(-1).value,
      ...crossings.flat(),
    ])
    for (const tick of ticks.filter((t) => ticks.length <= 12 || selected.has(t.value)).slice(0, 12)) {
      if (tick.split === null) continue
      const outputs = run({ ...inputs, [slider.variable]: tick.value }).map((v) => v.output)
      samples.push({ title: tick.label, outputs })
    }
  }
  const rows = samples.length > 1 ? samples : paths.filter((p) => new Set(p.outputs).size > 1).slice(0, 12)
  return {
    models,
    paths,
    actors: primary?.roles || [],
    samples: rows,
    input: samples.length > 1 ? exp.sliders[0].label : 'Situation',
  }
}

function visibleStep({ when, ...step }) {
  return json(step)
}
export function compareFork(m, other) {
  const before = active(m).qs,
    after = active(other).qs
  const hidden = before.filter((q) => !after.some((v) => v.id === q.id))
  const opened = after.filter((q) => !before.some((v) => v.id === q.id))
  const changes = m.cases.flatMap((c) => {
    const a = replay(m, c.steps),
      b = replay(other, c.steps)
    let i = 0
    while (i < a.length && i < b.length && visibleStep(a[i]) === visibleStep(b[i])) i++
    if (i === Math.max(a.length, b.length)) return []
    const at = (t) => (t[i] ? t[i].actor + ' · ' + t[i].action + ' · ' + result(t[i]) : 'Step no longer runs')
    return [{ title: c.title, before: at(a), after: at(b) }]
  })
  return { changes, hidden, opened }
}
export function matches(rows, selection) {
  if (!rows.length) return []
  return rows[0].outputs.flatMap((_, i) =>
    rows.every((r, k) => r.outputs[selection[k]] === r.outputs[i]) ? [i] : [],
  )
}
