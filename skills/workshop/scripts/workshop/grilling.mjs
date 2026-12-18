import { currentEntry, describeRecord } from './ideas.mjs'
import { attachScenario, caseFor } from './scenario.mjs'
import { z } from 'zod/v4'
import { defaults } from './experiment.mjs'
import { active, applies, json, ready, replay } from './model.mjs'
import { apply, check } from './patches.mjs'
import { changedCheck, outputsFor } from './compare.mjs'

const text = z.string().trim().min(1)
const name = text.max(100)
const notes = z.array(text.max(600)).max(20).default([])
export const grounding = z.strictObject({
  goal: text.max(1000).optional(),
  caller: z.strictObject({ item: name, playbook: name }).optional(),
  startingPoints: z
    .record(
      z.string().regex(/^Q[1-9]\d*$/),
      z
        .strictObject({
          current: text.max(600).optional(),
          evidence: text.max(600).optional(),
          preserve: text.max(600).optional(),
          hypothesis: text.max(600).optional(),
        })
        .refine((p) => !!(p.current || p.hypothesis)),
    )
    .optional(),
  delegated: notes,
  endpoint: name.optional(),
  facts: notes,
  constraints: notes,
  decisions: notes,
  openQuestions: notes,
  acceptedRevision: name.optional(),
})
const outcome = z.strictObject({ label: name, to: name, event: text.max(200) })
const repair = z.strictObject({
  example: z.int().positive(),
  basedOn: z.array(name).min(1),
  steps: z
    .array(
      z.strictObject({
        actor: name,
        action: name,
        to: name.optional(),
        event: text.max(300).optional(),
      }),
    )
    .min(1),
})
const repairs = z.array(repair).default([])
const review = z.strictObject({ kind: z.literal('review'), summary: text.max(700), repairs })
const verification = z.strictObject({
  kind: z.literal('check'),
  subject: name,
  request: text.max(700),
  fact: z
    .strictObject({ claim: text.max(350), sources: z.array(name).min(1).max(12) })
    .optional()
    .catch(undefined),
  repairs,
})
const question = z.strictObject({
  scenario: z.unknown().optional(),
  situation: text.max(400),
  prompt: text.max(240),
  why: text.max(500),
  resolves: name.optional(),
  dependsOn: z.array(name),
  from: name,
  actor: name,
  action: name,
  options: z.array(outcome).min(2).max(4),
})
const conversational = z.strictObject({
  prompt: text.max(1000),
  recommendation: text.max(1000),
  why: text.max(1000),
  situation: text.max(1000).optional(),
  options: z.array(text.max(1000)).min(1).max(4).optional(),
  resolves: name.optional(),
  dependsOn: z.array(name).default([]),
})
const result = z.discriminatedUnion('kind', [
  review,
  verification,
  z.strictObject({ kind: z.literal('ask'), repairs, questions: z.array(z.union([question, conversational])).min(1) }),
])
const key = (edge) => json([edge.from, edge.actor, edge.action])

function reachable(model, edges) {
  const paths = new Map([[model.start, []]])
  for (const [state, path] of paths) {
    for (const edge of edges) {
      if (edge.from === state && !paths.has(edge.to)) paths.set(edge.to, [...path, edge])
    }
  }
  return paths
}

export function interviewInput(model) {
  const { qs, edges, tasks } = active(model)
  return {
    problem: model.summary,
    open: ready(model).filter(q => !q.picked).map(({ id, prompt }) => ({ id, prompt })),
    observations: model.notebook
      ?.filter((n) => currentEntry(model, n))
      .map((n) => ({ question: n.question, kind: n.record.kind, note: describeRecord(n.record) })),
    picks: qs
      .filter((q) => q.picked)
      .map((q) => ({
        id: q.id,
        question: q.prompt,
        ...(q.other
          ? {
              other: q.other,
              offeredOptions: q.options,
              recommendation: q.recommendation,
              clarifiedBy: qs.find((item) => item.resolves?.id === q.id)?.id,
            }
          : { choice: q.options[q.answer], originalRationale: q.why }),
        ...(q.resolves && { resolves: q.resolves.id }),
        scenario: q.situation,
        reference: q.reference,
      })),
    states: model.start ? [...reachable(model, edges).keys()] : [],
    comparisons: qs
      .filter((q) => q.compare && !q.other)
      .map((q) => {
        const exp = model.experiments.find((e) => e.id === q.compare)
        const inputs = defaults(exp)
        return {
          question: q.id,
          situation: exp.hint,
          inputs,
          ...(exp.scenario && { sample: exp.scenario.samples[inputs.sample].label }),
          selectedOutput: outputsFor(model, q, caseFor(model, q, model.cases[0])?.steps ?? [], inputs)[q.answer],
        }
      }),
    rules: edges,
    tasks,
    unknowns: model.unknowns,
    examples: model.cases.map((c, i) => ({
      example: i + 1,
      title: c.title,
      trace: replay(model, c.steps),
      saved: c.probe,
      check: c.probe && changedCheck(model, c),
    })),
  }
}

export function canContinue(model) {
  return !model.start && ready(model).some(q => q.picked) && ready(model).some(q => !q.picked)
}

export function beginReview(model) {
  if (!model.questions.length || (!canContinue(model) && !active(model).qs.every((q) => q.picked))) return
  const changed = model.cases.filter(
    (c) => c.probe && ['Changed', 'Alternatives changed'].includes(changedCheck(model, c)),
  )
  if (changed.length)
    return {
      kind: 'changed',
      summary:
        'Your answers changed a saved example. Keep the new outcome for this draft or revisit the answer?',
      examples: changed.map((c) => c.title),
    }
  return {
    kind: 'pending',
    summary: 'Answers saved. Checking the next consequence against the brief and earlier decisions…',
  }
}

// A repair can fill gaps in a replay. It cannot replace an existing rule or remove a step.
function restore(model, repairs) {
  if (!repairs.length) return { model }
  const { qs, edges } = active(model)
  const picked = new Map(qs.filter((q) => q.picked && !q.other).map((q) => [q.id, q.answer]))
  const rules = new Map(edges.map((e) => [key(e), e]))
  const changes = [],
    restored = [],
    seen = new Set()
  for (const { example, steps, basedOn } of repairs) {
    const c = model.cases[example - 1]
    if (!c || c.probe || seen.has(c)) throw Error('Choose a distinct unsaved example to restore.')
    seen.add(c)
    if (basedOn.some((id) => !picked.has(id))) throw Error('Cite settled numbered answers for the repair.')
    const when = [...new Set(basedOn)].map((id) => id + '=' + picked.get(id)).join('&')
    const before = replay(model, c.steps)
    let from = model.start,
      i = 0
    const additions = []
    const remaining = [...c.steps]
    const path = []
    const selected = Object.fromEntries(picked)
    for (const { actor, action, to, event } of steps) {
      const original = before[i]?.actor === actor && before[i].action === action ? before[i++] : null
      const command = key({ from, actor, action })
      let rule = rules.get(command)
      if (!rule) {
        if (original && !original.unresolved && !original.allowed)
          throw Error('Do not grant a denied action.')
        if (!to || !event) throw Error('Supply the destination and event for each missing step.')
        rule = { from, actor, action, to, event, when }
        changes.push(['/edges/-', rule])
        rules.set(command, rule)
      }
      if ((to && to !== rule.to) || (event && event !== rule.event))
        throw Error('Keep the exact outcome of an existing rule.')
      if (!original || original.unresolved) additions.push({ actor, action, event: rule.event })
      from = rule.to
      if (original) {
        while (remaining.length && !applies(remaining[0].when, selected)) path.push(remaining.shift())
        path.push(remaining.shift())
      } else path.push({ actor, action, when })
    }
    path.push(...remaining)
    if (i !== before.length || (!before.at(-1).unresolved && from !== before.at(-1).to))
      throw Error('Keep every original action in order and its settled final state.')
    if (!additions.length) throw Error('Omit unchanged examples.')
    changes.push(['/cases/' + (example - 1) + '/steps', path])
    restored.push({ title: c.title, basedOn, additions })
  }
  const next = apply(model, changes)
  for (const [index, c] of model.cases.entries()) {
    const before = replay(model, c.steps)
    const after = replay(next, next.cases[index].steps)
    if (c.probe && (json(before) !== json(after) || changedCheck(next, c) !== changedCheck(model, c)))
      throw Error('A repair would change a saved example.')
    let i = 0
    for (const row of after) {
      const old = before[i]
      if (!old || old.actor !== row.actor || old.action !== row.action) continue
      i++
      if (!old.unresolved && (old.allowed !== row.allowed || old.to !== row.to || old.event !== row.event))
        throw Error('A repair would change a settled outcome.')
    }
  }
  return { model: next, restored }
}

const normalized = (s) => s.toLowerCase().replace(/[^\p{L}\p{N}]/gu, '')
export function continueInterview(model, raw) {
  const parsed = result.safeParse(raw)
  if (!parsed.success) {
    const index = parsed.error.issues[0].path[1]
    throw Error(
      parsed.error.issues[0].path[0] === 'repairs'
        ? 'Invalid repair at ' + parsed.error.issues[0].path.join('/') + '. ' + parsed.error.issues[0].message
        : Number.isInteger(index)
          ? 'Invalid question ' + (index + 1) + ' in the round.'
          : 'Invalid interview response.',
    )
  }
  const { repairs, ...round } = parsed.data
  const open = ready(model).filter(q => !q.picked).map(q => q.id)
  if (open.length && !canContinue(model)) throw Error('Finish the open choices first.')
  const repaired = restore(model, repairs)
  model = repaired.model
  const { restored } = repaired
  if (round.kind === 'check')
    return {
      model,
      request: round.request,
      fact: round.fact,
      followUp: {
        kind: 'check',
        restored,
        subject: round.subject,
        summary:
          'Your answers are saved. A project check is queued. The interview will resume when the result is available.',
      },
    }
  if (round.kind === 'review' && open.length)
    return { model, followUp: { kind: 'ask', question: open[0], questions: open, summary: 'Still open' } }
  if (round.kind === 'review') return { model, followUp: { ...round, restored } }
  const { qs, edges } = active(model)
  const picks = new Map(qs.map((q) => [q.id, q]))
  const paths = reachable(model, edges)
  const prompts = new Set(model.questions.map((q) => normalized(q.prompt)))
  const commands = new Set(edges.map(key))
  // A previously blocked step is part of the example too.
  for (const c of model.cases) for (const step of replay(model, c.steps)) commands.add(key(step))
  const distinct = (values) => new Set(values.map(normalized)).size === values.length
  const next = structuredClone(model)
  const ids = [...open]
  let n = model.questions.length + 1
  const existing = new Set(model.questions.map((q) => q.id))
  for (const [index, r] of round.questions.entries()) {
    const fail = (message) => {
      throw Error('Question ' + (index + 1) + ' in this round: ' + message)
    }
    const prompt = normalized(r.prompt)
    if (!prompt || prompts.has(prompt)) fail('repeated question.')
    if ('recommendation' in r) {
      if (!distinct(r.options ?? [r.recommendation]) || (r.options && !r.options.includes(r.recommendation)))
        fail('include the exact recommendation once and use distinct alternatives.')
    } else if (!distinct(r.options.map((o) => o.label)) || !distinct(r.options.map((o) => o.to + ' ' + o.event)))
      fail('indistinguishable options.')
    const path = r.recommendation ? [] : paths.get(r.from)
    if (!path) fail('starting state is unreachable before this round.')
    const source = r.resolves && picks.get(r.resolves)
    const blocked =
      source?.other &&
      model.cases.some(
        (c) => !c.probe && replay(model, c.steps).some((step) => step.unresolved && key(step) === key(r)),
      ) &&
      model.edges.some(
        (e) => key(e) === key(r) && e.when.split('&').some((term) => term.startsWith(source.id + '=')),
      )
    if (!r.recommendation && commands.has(key(r)) && !blocked) fail('the action already occurs in a rule or example.')
    if (r.resolves && (!source?.picked || !source.other)) fail('unknown custom answer.')
    const depends = new Set(r.dependsOn)
    for (const edge of path)
      if (edge.when) for (const term of edge.when.split('&')) depends.add(term.split('=')[0])
    const conditions = [], requiresOther = []
    for (const id of depends) {
      const parent = picks.get(id)
      if (!parent?.picked) fail('prerequisites must be earlier answers.')
      if (!parent.other) conditions.push(id + '=' + parent.answer)
      else if (parent !== source) requiresOther.push({ id, other: parent.other })
    }
    const gates = {
      when: conditions.join('&'),
      ...(requiresOther.length && { requiresOther }),
      ...(source && { resolves: { id: source.id, other: source.other } }),
    }
    while (existing.has('Q' + n)) n++
    const id = 'Q' + n++
    ids.push(id)
    prompts.add(prompt)
    if (r.recommendation) {
      const { dependsOn, resolves, ...item } = r
      next.questions.push({ ...item, id, ...gates })
      continue
    }
    commands.add(key(r))
    next.questions.push({
      id,
      ...gates,
      prompt: r.prompt,
      why: r.why,
      situation: r.situation,
      answer: 0,
      options: r.options.map((o) => o.label),
    })
    r.options.forEach(({ to, event }, i) =>
      next.edges.push({ from: r.from, actor: r.actor, action: r.action, to, event, when: id + '=' + i }),
    )
    const steps = [...path, r].map(({ actor, action }) => ({ actor, action }))
    next.cases.push({ title: id + ' · ' + r.action.slice(0, 85), steps })
    if (r.scenario) attachScenario(next, next.questions.at(-1), next.cases.at(-1), r.scenario)
  }
  const summary = round.questions.map((q, i) => ids[open.length + i] + ' · ' + q.prompt).join('\n')
  return {
    model: check(next),
    followUp: { kind: 'ask', restored, question: ids[0], questions: ids, summary },
  }
}
