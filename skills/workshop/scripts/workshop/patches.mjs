import { z } from 'zod/v4'
import { active, validate, answers, replay, json, ready, reopen } from './model.mjs'
import { compileExperiment, defaults } from './experiment.mjs'
import { notebook } from './ideas.mjs'
import { scenario, validateScenario } from './scenario.mjs'
import { variants } from './compare.mjs'
const obj = z.strictObject,
  list = z.array,
  s = z.string().max(1000),
  num = z.number(),
  name = s.min(1).max(100)
const formula = obj({ name, expression: s })
export const sourceText = name.refine((v) => !!v.trim() && !/[\r\n<>]/.test(v))
export const facts = list(
  s
    .trim()
    .min(1)
    .max(240)
    .regex(/^[^\x00-\x1f<>]+$/),
).max(12)
const sha256 = z.string().regex(/^[a-f0-9]{64}$/)
const reference = obj({
  snapshot: obj({
    sha256,
    evidence: sha256.optional(),
    observedAt: z.iso.datetime({ offset: true }),
    facts,
    previous: obj({ revision: sourceText, sha256, evidence: sha256.optional() }).optional(),
  }).optional(),
  label: sourceText,
  revision: sourceText,
  url: z
    .url({ protocol: /^https$/ })
    .max(2000)
    .refine((value) => {
      if (!URL.canParse(value) || /[\s<>]/.test(value)) return false
      const url = new URL(value)
      return !url.username && !url.password
    })
    .optional(),
})
const pose = obj({ actor: name, action: name })
const experiment = obj({
  scenario: scenario.extend({ question: name, example: name, outcomes: list(name).min(2).max(4) }).optional(),
  id: name,
  title: name,
  hint: s,
  vars: list(obj({ name, value: num })),
  formulas: list(formula),
  draw: list(s),
  sliders: list(
    obj({ variable: name, label: name, readout: name.optional(), min: num, max: num, step: num }),
  ),
  buttons: list(obj({ label: name, enabled: s, changes: list(formula) })),
  output: s,
})
const actor = z.string().trim().min(1).max(18)
const sequence = obj({
  title: name,
  reason: s,
  calls: list(
    obj({
      from: actor,
      to: actor,
      name: z.string().min(1).max(28),
      reply: name.max(28).optional(),
      after: z.int().min(0),
      ms: z.int().min(1).max(10000),
      async: z.boolean(),
      required: z.boolean(),
      scope: name,
      grant: z.enum(['scoped', 'broad', 'none']),
      via: z.enum(['contract', 'storage']),
    }),
  )
    .min(2)
    .max(12),
})
const delivery = obj({
  policy: z.enum(['wait', 'queue']),
  fault: z.enum(['ok', 'missing', 'once', 'timeout']),
  parcels: z.int().min(1).max(4),
  recipients: z.int().min(1).max(4),
  parallel: z.boolean(),
  required: z.boolean(),
  retries: z.int().min(0).max(3),
  recovery: z.enum(['review', 'cancel']),
  actors: list(actor)
    .length(4)
    .refine((xs) => new Set(xs).size === 4),
  steps: list(
    obj({
      name: z.string().trim().min(1).max(24),
      reply: z.string().trim().min(1).max(18),
      ms: z.int().min(1).max(10000),
    }),
  ).length(4),
})
export const customAnswer = z.string().trim().min(1).max(800)
const customParent = obj({ id: name, other: customAnswer })
const option = s.trim().min(1)
const decision = obj({
  id: name,
  prompt: s.min(1),
  section: z.string().min(1).max(3000).optional(),
  recommendation: s.trim().min(1).optional(),
  options: list(option).optional(),
  answer: z.int().optional(),
  picked: z.boolean().optional(),
  other: customAnswer.optional(),
  resolves: customParent.optional(),
  requiresOther: list(customParent).min(1).optional(),
  reference: reference.optional(),
  compare: name.optional(),
  situation: s.optional(),
  why: s,
  when: z.string().default(''),
}).transform((q) => {
  if (q.recommendation) {
    q.options ??= [q.recommendation]
    q.answer ??= q.options.indexOf(q.recommendation)
  }
  return q
})

const schema = obj({
  returnsLab: z.boolean().optional(),
  focus: name.default('Brief'),
  delivery: delivery.nullable().default(null),
  architecture: list(sequence)
    .refine((xs) => [0, 2].includes(xs.length))
    .default([]),
  guarantee: z.enum(['open', 'confirmed', 'pending']).default('open'),
  title: name,
  start: name.optional(),
  summary: s.default(''),
  sources: list(obj({
    id: z.string().regex(/^S[1-9]\d*$/),
    prompt: s.min(1),
    passage: z.string().min(1).max(3000).optional(),
    reference,
  })).max(60).refine((xs) => new Set(xs.map((x) => x.id)).size === xs.length).optional(),
  questions: list(decision).default([]),
  edges: list(pose.extend({ from: name, to: name, event: s, when: z.string() })).default([]),
  cases: list(
    obj({
      title: name,
      steps: list(pose.extend({ when: z.string().optional() })),
      probe: obj({
        question: name,
        option,
        expected: z.string().max(2200),
        options: list(option).max(4),
        outputs: list(z.string().max(2200)).max(4),
        experiment: name.optional(),
        inputs: z.record(z.string(), num).optional(),
      }).optional(),
    }),
  ).default([]),
  tasks: list(obj({ text: s, when: z.string() })).max(40).default([]),
  unknowns: list(s).max(30).default([]),
  views: list(z.enum(['Interview', 'Replay', 'Map', 'Records', 'Permissions', 'Work'])).default([]),
  experiments: list(experiment).default([]),
  notebook: notebook.optional(),
})
export function check(m) {
  const result = schema.safeParse(m)
  if (!result.success) {
    const issue = result.error.issues[0]
    throw Error(issue.path.join('/') + ': ' + issue.message.slice(0, 150))
  }
  m = result.data
  if (!m.start && !m.views.length && m.questions.length) m.views.push('Interview')
  const available = ['Brief', ...m.views, ...m.experiments.map((x) => x.id), 'modules']
  if (m.cases.length) available.push('flow')
  if (m.delivery || m.architecture.length) available.push('arch')
  if (!available.includes(m.focus)) throw Error('Unknown opening view ' + m.focus)
  for (const a of m.architecture)
    a.calls.forEach((r, i) => {
      if (r.after > i || r.from === r.to)
        throw Error('Choose an earlier prerequisite or start (0), and distinct participants')
    })
  const eligibility = m.experiments.find((e) => e.id === 'ReturnEligibility')
  if (
    m.returnsLab &&
    (!m.delivery ||
      !m.architecture.length ||
      !eligibility ||
      !['timeLimit', 'conditionLimit', 'remedy'].every((n) =>
        eligibility.formulas.some((f) => f.name === n),
      ) ||
      m.questions[3]?.id !== 'Q4' ||
      m.questions[3].options.length !== 3)
  )
    throw Error('Preserve the shared eligibility contract and Q4')
  validate(m)
  for (const exp of m.experiments) {
    if (exp.scenario) validateScenario(m, exp)
    const run = compileExperiment(exp, m.questions),
      vars = defaults(exp)
    for (const c of m.cases) run(vars, answers(m), replay(m, c.steps))
  }
  for (const q of m.questions) {
    if (!q.compare) continue
    const exp = m.experiments.find((e) => e.id === q.compare)
    if (!exp) throw Error('Unknown comparison ' + q.compare)
    const run = compileExperiment(exp, m.questions)
    for (const alternative of variants(m, q)) {
      const initial = defaults(exp)
      if (!m.cases.length) run(initial, answers(alternative), [])
      for (const c of m.cases) run(initial, answers(alternative), replay(alternative, c.steps))
    }
  }
  return m
}
const fields = new Set([
  'focus',
  'delivery',
  'architecture',
  'guarantee',
  'title',
  'start',
  'summary',
  'questions',
  'edges',
  'cases',
  'tasks',
  'unknowns',
  'views',
  'experiments',
])
function address(node, key, append) {
  if (Array.isArray(node)) {
    if (append && key === '-') return node.length
    if (!/^(0|[1-9]\d*)$/.test(key) || Number(key) >= node.length) throw Error('Bad array index ' + key)
    return Number(key)
  }
  if (
    !node ||
    typeof node !== 'object' ||
    !Object.hasOwn(node, key) ||
    ['__proto__', 'prototype', 'constructor'].includes(key)
  )
    throw Error('Unknown field ' + key)
  return key
}
export function apply(model, batch) {
  if (!Array.isArray(batch) || !batch.length || batch.length > 80)
    throw Error('Expected a nonempty array of changes')
  const m = structuredClone(model)
  for (const row of batch) {
    if (!Array.isArray(row) || row.length !== 2 || typeof row[0] !== 'string' || !row[0].startsWith('/'))
      throw Error('Expected ["/path",value]')
    const [pointer, value] = row,
      keys = pointer.slice(1).split('/')
    if (pointer === '/sources/-') {
      if (value?.reference?.snapshot) throw Error('Use refresh to attach a snapshot')
      m.sources ??= []
      m.sources.push(structuredClone(value))
      continue
    }
    if (!fields.has(keys[0]) || keys.length > 8) throw Error('Invalid path ' + pointer)
    const last = keys.pop()
    let node = m
    for (const k of keys) node = node[address(node, k, false)]
    const key = node === m && last === 'start' ? last : address(node, last, true)
    if (value === null) {
      if (!Array.isArray(node) || last === '-') throw Error('Only array items may be deleted')
      node.splice(key, 1)
    } else node[key] = structuredClone(value)
  }
  const checked = check(m)
  const visualEdit = json(model.experiments) !== json(checked.experiments) ||
    checked.questions.some((q, i) => q.compare !== model.questions[i]?.compare)
  if (visualEdit) {
    const interview = (source) => json(source.questions.map(q => [
      q.id, q.prompt, q.situation, q.options, q.recommendation, q.why, q.answer, q.other, q.picked, q.when,
    ]))
    if (interview(model) !== interview(checked)) throw Error('A visual edit cannot change Grilling decisions.')
  }
  for (const exp of model.experiments.filter((e) => e.scenario)) {
    const next = checked.experiments.find((e) => e.id === exp.id)
    if (
      model.questions.some((q) => q.compare === exp.id && q.picked) ||
      model.cases.some((c) => c.probe?.experiment === exp.id)
    ) {
      if (json(next?.scenario) !== json(exp.scenario)) throw Error('Preserve reviewed scenarios.')
    }
  }
  const protectedCases = (cases) => json(cases.filter((c) => c.probe))
  if (protectedCases(checked.cases) !== protectedCases(model.cases))
    throw Error('Preserve saved examples and their expected results.')

  const changed = new Set()
  for (const q of checked.questions) {
    const old = model.questions.find((prev) => prev.id === q.id)
    if (old && old.answer >= 0 && old.answer === q.answer && json(old.options) !== json(q.options)) {
      const index = q.options.indexOf(old.options[old.answer])
      if (index >= 0) q.answer = index
    }
    if (q.other !== old?.other || json(q.resolves) !== json(old?.resolves) ||
        json(q.requiresOther) !== json(old?.requiresOther))
      throw Error('Preserve operator answers and their follow-ups.')
    if (q.reference?.snapshot && json(old?.reference) !== json(q.reference))
      throw Error('Use refresh to attach or change a snapshot')
    if (
      old?.other &&
      (old.prompt !== q.prompt ||
        old.when !== q.when ||
        old.situation !== q.situation ||
        json(old.options) !== json(q.options))
    )
      throw Error('Review the custom answer before changing its question.')
    if (
      !old?.picked ||
      old.prompt !== q.prompt ||
      old.section !== q.section ||
      old.situation !== q.situation ||
      json(old.reference) !== json(q.reference) ||
      old.options[old.answer] !== q.options[q.answer] ||
      old.when !== q.when
    )
      changed.add(q.id)
    else q.picked = true
  }
  reopen(checked, changed)
  return checked
}
export function localChange(m, text, focused) {
  const custom = /^\s*(Q[1-9]\d*)\s*:\s*other(?:\s*[:—-]\s*|\s+|$)([\s\S]*)$/i.exec(text)
  if (custom) {
    const id = custom[1].toUpperCase()
    if (!active(m).qs.some((q) => q.id === id)) return { defer: 'Answer an active question.' }
    const other = customAnswer.safeParse(custom[2])
    if (!other.success) return { defer: 'Enter your answer in 1 to 800 characters.' }
    return { pick: id, other: other.data, reply: id + ' · Other saved for review.' }
  }
  const t = text.trim().replace(/[.!]$/, '').trim()
  const yes = /^(?:(Q[1-9]\d*)(?:\s*[:=]\s*|\s+))?yes$/i.exec(t)
  if (yes) {
    const id = yes[1]?.toUpperCase() || focused
    const open = ready(m).filter(q => id ? q.id === id : !q.picked)
    const item = open[0]
    if (open.length !== 1 || !item.recommendation || item.options.some((o) => /^yes$/i.test(o) && o !== item.recommendation))
      return { defer: 'Name one open question and your answer, for example Q2: B.' }
    return {
      pick: item.id,
      answer: item.options.indexOf(item.recommendation),
      reply: item.id + ' now uses “' + item.recommendation + '”.',
    }
  }
  const lookup =
    /^(what did i (?:choose|pick|answer) for|what are the (?:options|choices) for|what is my (?:answer|choice) for) (Q[1-9]\d*)\??$/i.exec(
      t,
    )
  if (lookup) {
    const id = lookup[2].toUpperCase()
    const item = ready(m).find((q) => q.id === id)
    if (!item) return { defer: id + ' is unavailable in the saved choices.' }
    const options = item.options.map((value, i) => String.fromCharCode(65 + i) + '. ' + value).join('\n')
    const status = item.picked
      ? 'You chose “' + (item.other ?? item.options[item.answer]) + '”.'
      : 'No answer saved.'
    return { lookup: true, reply: id + ' · ' + item.prompt + '\n' + status + '\n' + options }
  }
  const q = /^(?:set |change |choose )?(Q\d+)\s*(?:to |[=:] *)?(.+)$/i.exec(t)
  if (q) {
    const index = m.questions.findIndex((a) => a.id === q[1].toUpperCase())
    const item = m.questions[index]
    if (!item || !active(m).qs.includes(item)) {
      if (/^[a-d]$/i.test(q[2].trim()))
        return { defer: 'This question is not active in the saved answers. Send the earlier choices first.' }
      return
    }
    const value = q[2].trim().toLowerCase()
    const answer =
      /^[a-d]$/.test(value) && value.charCodeAt(0) - 97 < item.options.length
        ? value.charCodeAt(0) - 97
        : item.options.findIndex((o) => o.toLowerCase() === value)
    if (answer === -1) {
      if (/^[a-d]$/i.test(value)) return { defer: 'Choose a letter shown for ' + item.id + '.' }
      return
    }
    return {
      pick: item.id,
      answer,
      reply: item.id + ' now uses “' + item.options[answer] + '”.',
    }
  }
  const slider = /^(?:set|change|move) (.+?) (?:to|=) (-?\d+(?:\.\d+)?)\s*(?:days?|s|seconds?)?$/i.exec(t)
  if (!slider) return
  const normalize = (s) =>
    s
      .replace(/\s*\([^()]*\)\s*/g, '')
      .toLowerCase()
      .replace(/[^a-z0-9]/g, '')
  const hits = []
  m.experiments.forEach((exp, i) =>
    exp.sliders.forEach((s) => {
      if (exp.scenario) return
      const n = normalize(slider[1])
      if (!n || ![s.label, s.variable, exp.title + ' ' + s.label].some((x) => normalize(x) === n)) return
      const value = Number(slider[2]),
        v = exp.vars.findIndex((x) => x.name === s.variable)
      if (
        v < 0 ||
        value < s.min ||
        value > s.max ||
        Math.abs(Math.round((value - s.min) / s.step) - (value - s.min) / s.step) > 1e-6
      )
        return
      hits.push({
        batch: [['/experiments/' + i + '/vars/' + v + '/value', value]],
        reply: 'Set ' + s.label + ' to ' + value + '.',
      })
    }),
  )
  if (hits.length === 1) return hits[0]
}
