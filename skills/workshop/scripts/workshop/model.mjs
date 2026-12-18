import { describeRecord, currentEntry } from './ideas.mjs'
import { currentResult, changedCheck } from './compare.mjs'
import { deliveryBrief } from './delivery.mjs'
import { validateExperiments } from './experiment.mjs'
export const json = JSON.stringify
export const revisionLabel = (revision) => revision === 'Figma MCP' ? 'Figma' : revision
export { subjects, subject } from './subjects.mjs'
export const choice = (q) => (q.answer === -1 ? 'Other · ' + q.other : q.options[q.answer])
export function answerDraft(m) {
  return {
    picked: m.questions.filter(q => q.picked).map(q => q.id),
    answers: m.questions.map(q => q.answer),
    other: Object.fromEntries(m.questions.filter(q => q.other).map(q => [q.id, q.other])),
  }
}

export function answers(m) {
  const { qs } = active(m)
  return Object.fromEntries(m.questions.map((q) => [q.id, qs.includes(q) ? q.answer : -1]))
}
export const applies = (when, a) =>
  !when ||
  when.split('&').every((term) => {
    let [k, v] = term.split('=')
    return a[k] === Number(v)
  })
const customParents = (q) => q.resolves ? [...(q.requiresOther || []), q.resolves] : q.requiresOther || []
export function active(m) {
  const a = {},
    qs = []
  for (const q of m.questions)
    if (
      applies(q.when, a) &&
      customParents(q).every(({ id, other }) => qs.some((p) => p.id === id && p.other === other))
    ) {
      a[q.id] = q.answer
      qs.push(q)
    }
  return {
    qs,
    edges: m.edges.filter((e) => applies(e.when, a)),
    tasks: m.tasks.filter((t) => applies(t.when, a)),
  }
}
// Simulation can use proposed defaults. An interview can only rely on explicit answers.
export function ready(m) {
  const settled = {}
  const questions = []
  for (const q of active(m).qs) {
    if (!applies(q.when, settled) || customParents(q).some(({ id }) => settled[id] !== -1)) continue
    questions.push(q)
    if (q.picked) settled[q.id] = q.answer
  }
  return questions
}

export function clearInactivePicks(model) {
  const available = new Set(ready(model))
  for (const q of model.questions) if (!available.has(q)) delete q.picked
}

const numberedParents = (q) => q.when ? q.when.split('&').map((term) => term.split('=')[0]) : []
export function prerequisites(q) {
  return numberedParents(q).concat(customParents(q).map((p) => p.id))
}

// Validation orders prerequisites before their dependents, including custom follow-ups.
export function reopen(model, changed) {
  for (const q of model.questions) {
    if (prerequisites(q).some((id) => changed.has(id))) changed.add(q.id)
    if (changed.has(q.id)) delete q.picked
  }
  return changed
}

export function validate(m) {
  const simulation = !!m.start
  if (simulation !== !!m.cases.length || simulation !== !!m.edges.length)
    throw Error('Replay needs a starting state, rules and a case.')
  if (!simulation && m.views.some((v) => !['Work', 'Interview'].includes(v)))
    throw Error('This view needs a replay case.')
  if (m.experiments?.some((e) => json(e).length > 16000)) throw Error('Experiment size')
  const options = {}
  function check(when) {
    if (when)
      for (const term of when.split('&')) {
        const [key, i] = term.split('=')
        if (!/^Q[1-9]\d*=\d$/.test(term) || !options[key]?.[i]) throw Error('Unknown option ' + term)
      }
  }
  for (const q of m.questions) {
    check(q.when)
    const ids = new Set(numberedParents(q))
    for (const { id } of customParents(q)) {
      if (ids.has(id) || !Object.hasOwn(options, id)) throw Error('Invalid prerequisite for ' + q.id)
      ids.add(id)
    }
    if (
      !/^Q[1-9]\d*$/.test(q.id) ||
      options[q.id] ||
      !q.options ||
      q.options.length < (q.recommendation ? 1 : 2) ||
      (q.recommendation && !q.options.includes(q.recommendation)) ||
      new Set(q.options.map((o) => o.toLowerCase())).size !== q.options.length ||
      q.options.length > 4 ||
      !Number.isInteger(q.answer) ||
      (q.other === undefined ? !q.options[q.answer] : q.answer !== -1)
    )
      throw Error('Invalid choice ' + q.id)
    options[q.id] = q.options
  }
  if (m.questions.length && !ready(m).length) throw Error('The interview needs a reachable question.')
  for (const e of [...m.edges, ...m.tasks]) check(e.when)
  for (const c of m.cases) {
    if (!c.steps.some(step => !step.when)) throw Error('Empty replay')
    for (const step of c.steps) check(step.when)
  }
  if (new Set(m.views).size !== m.views.length ||
      m.views.includes('Interview') !== !!m.questions.length ||
      (simulation && !m.views.includes('Replay')))
    throw Error('Missing or repeated view')
  // Only rules for the same command need comparing. Each condition requires a
  // conjunction of earlier answers, including the prerequisites of those answers.
  const gates = new Map()
  function requirements(when, parents = []) {
    const values = new Map()
    const terms = when ? when.split('&').map((t) => t.split('=')) : []
    for (const { id, other } of parents) terms.push([id, 'other:' + other])
    for (const [id, value] of terms) {
      const prior = gates.get(id)
      if (!prior) return null
      for (const [key, need] of [...prior, [id, value]]) {
        if (values.has(key) && values.get(key) !== need) return null
        values.set(key, need)
      }
    }
    return values
  }
  for (const q of m.questions) gates.set(q.id, requirements(q.when, customParents(q)))
  const byCommand = new Map()
  for (const e of m.edges) {
    const needs = requirements(e.when)
    if (!needs) continue
    if (m.returnsLab && /other tenant|cross[- ]tenant/i.test(e.actor)) throw Error('Tenant boundary')
    const key = json([e.from, e.actor, e.action])
    const prior = byCommand.get(key) || []
    if (prior.some((other) => [...needs].every(([id, value]) => !other.has(id) || other.get(id) === value)))
      throw Error('Conflicting rule ' + key)
    prior.push(needs)
    byCommand.set(key, prior)
  }
  validateExperiments(m, simulation ? replay(m, m.cases[0].steps) : [], answers(m))
  return m
}
export function replay(m, steps) {
  const { edges, qs } = active(m)
  const unresolved = new Set(qs.filter((q) => q.answer === -1).map((q) => q.id))
  const depends = (when) => when.split('&').some((term) => unresolved.has(term.split('=')[0]))
  for (const q of m.questions) if (depends(q.when)) unresolved.add(q.id)
  let unknown = false
  let state = m.start,
    version = 0
  const selected = Object.fromEntries(qs.map(q => [q.id, q.answer]))
  return steps.filter(step => applies(step.when, selected)).map(({ actor, action }) => {
    const from = state,
      rule = !unknown && edges.find((e) => e.from === from && e.actor === actor && e.action === action)
    if (
      !rule &&
      unresolved.size &&
      m.edges.some((e) => e.from === from && e.actor === actor && e.action === action && depends(e.when))
    )
      unknown = true
    if (rule) {
      state = rule.to
      version++
    }
    return {
      from,
      actor,
      action,
      to: state,
      version,
      allowed: !!rule,
      ...(unknown && { unresolved: true }),
      event: rule?.event || '',
      when: rule?.when || '',
    }
  })
}
export function impact(base, m) {
  const old = new Map(base.cases.map((c) => [c.title, json(replay(base, c.steps))]))
  const changed = m.cases
    .filter(
      (c) => old.get(c.title) !== json(replay(m, c.steps)) || (c.probe && changedCheck(m, c) !== 'Matches'),
    )
    .map((c) => c.title)
  const diff = (a, b) => a.filter((x) => !b.some((y) => json(x) === json(y)))
  const before = active(base),
    after = active(m)
  return {
    changed,
    activated: after.qs.filter((q) => !before.qs.some((b) => b.id === q.id)).map((q) => q.prompt),
    deactivated: before.qs.filter((q) => !after.qs.some((a) => a.id === q.id)).map((q) => q.prompt),
    newQuestions: diff(m.unknowns, base.unknowns),
    oldQuestions: diff(base.unknowns, m.unknowns),
    removed: base.cases.filter((c) => !m.cases.some((x) => x.title === c.title)).map((c) => c.title),
    added: diff(after.edges, before.edges),
    lost: diff(before.edges, after.edges),
    work: diff(after.tasks, before.tasks),
    dropped: diff(before.tasks, after.tasks),
  }
}
export function probeSummary(m, c) {
  const value = currentResult(m, c),
    p = c.probe
  const state = changedCheck(m, c)
  return (
    state +
    ' · ' +
    p.question +
    ' · ' +
    p.option +
    (p.experiment ? ' · ' + p.experiment + ' ' + json(p.inputs) : '') +
    ' · Expected ' +
    p.expected +
    (state === 'Changed' ? ' · Now ' + value : '')
  )
}
function evidence(snapshot) {
  if (!snapshot) return ''
  const { sha256, observedAt, facts, previous } = snapshot
  return '\n\n' + [
    'Captured ' + observedAt + ' · SHA-256 ' + sha256,
    ...(previous ? ['Previous · ' + revisionLabel(previous.revision) + ' · SHA-256 ' + previous.sha256] : []),
    ...(snapshot.evidence ? ['[Frame evidence](references/' + snapshot.evidence + '.json)'] : []),
    ...facts.map((fact) => '> ' + fact.replace(/[\\\x60*_[\]]/g, '\\$&')),
    '![Decision reference](references/' + sha256 + '.png)',
  ].join('\n\n')
}

export function markdown(m, label, brief, history = [], context, followUp, polls = []) {
  const { edges, tasks, qs } = active(m)
  return [
    '# ' + m.title + ' · ' + label,
    'Design exercise only. No approval to implement.',
    brief,
    m.summary,
    ...(context?.goal ? ['Goal · ' + context.goal] : []),
    ...(context?.delegated?.length ? ['Delegated · ' + context.delegated.join(' / ')] : []),
    ...(context?.endpoint ? ['Stop at · ' + context.endpoint] : []),
    ...(context?.acceptedRevision ? ['Prior accepted revision · ' + context.acceptedRevision] : []),
    ...['facts', 'constraints', 'decisions', 'openQuestions'].flatMap((k) =>
      context?.[k]?.length
        ? [
            '## ' +
              {
                facts: 'Established facts',
                constraints: 'Constraints',
                decisions: 'Prior decisions',
                openQuestions: 'Original open questions',
              }[k],
            ...context[k].map((v) => '- ' + v),
          ]
        : [],
    ),
    ...(followUp ? ['## Interview status', followUp.summary] : []),
    ...polls.flatMap((t) => [
      '### ' +
        t.card.id +
        ' · Reviewer input · ' +
        (t.stale ? 'Outdated' : t.closed ? 'Closed' : 'Open') +
        ' · advisory only',
      ...t.slots.map(
        ({ reviewer, response: r }) =>
          '- ' +
          reviewer +
          ' · ' +
          (!r
            ? 'No reply'
            : (r.other || t.card.options[r.vote] || r.vote) + (r.reason ? ' · ' + r.reason : '')),
      ),
    ]),
    ...(m.sources || []).map(({ prompt, reference: ref, passage }) =>
      '### ' + prompt + (prompt === ref.label ? '' : ' · ' + ref.label) + ' · ' + revisionLabel(ref.revision) +
      (ref.url ? ' <' + ref.url + '>' : '') + (passage ? '\n\n' + passage : '') + evidence(ref.snapshot)),
    ...(m.questions.length ? ['## Interview'] : []),
    ...m.questions.map(
      (q) =>
        '### ' +
        q.id +
        ' · ' +
        q.prompt +
        (q.situation ? '\n\n' + q.situation : '') +
        '\n\n' +
        (qs.includes(q) ? (q.picked ? 'Picked for review · ' : 'Proposed · ') + choice(q) : 'Inactive') +
        '. Alternatives include ' +
        q.options.join(' / ') +
        '. ' +
        q.why +
        (q.resolves ? ' Clarifies ' + q.resolves.id + '.' : '') +
        (q.when ? ' Applies when ' + q.when + '.' : '') +
        (q.reference
          ? '\n\nReference · ' +
            q.reference.label +
            ' · ' +
            revisionLabel(q.reference.revision) +
            (q.reference.url ? ' <' + q.reference.url + '>' : '') +
            evidence(q.reference.snapshot)
          : ''),
    ),
    ...(qs.some((q) => q.other)
      ? ['Custom answers are recorded for review. Their effects remain unresolved until modeled.']
      : []),
    ...(m.start ? ['## Rules for the selected answers',
    'Start at ' +
      m.start +
      '. Apply commands in order. An exact match advances the record version by one and emits the listed event. Otherwise deny without a write or event and continue from the same state. Conditions use zero-based option numbers.',
    ...edges.map(edgeText),
    '## Predicted examples · no live service'] : []),
    ...m.cases.map(
      (c) =>
        '### ' +
        c.title +
        (c.probe ? '\n\n' + probeSummary(m, c) : '') +
        '\n\n' +
        replay(m, c.steps)
          .map(
            (e, i) =>
              i +
              1 +
              '. ' +
              e.actor +
              ' / ' +
              e.action +
              ' → ' +
              e.to +
              ' · ' +
              (e.unresolved
                ? 'unresolved'
                : e.allowed
                  ? 'v' + e.version + ' · ' + e.event
                  : 'denied, no write or event'),
          )
          .join('\n'),
    ),
    ...(m.experiments?.length
      ? [
          '## Exploratory interactions',
          'These are what-if models. The rules and predicted examples above govern the design.',
          ...m.experiments.map(
            (e) =>
              '### ' +
              e.title +
              '\n\n' +
              e.hint +
              '\n\n' +
              e.vars.map((v) => v.name + ' = ' + v.value).join(', ') +
              '\n\n' +
              e.formulas.map((f) => f.name + ' = ' + f.expression).join('\n') +
              (e.scenario ? e.scenario.samples.map(r => r.label + ' · ' + r.outcomes.map(i => e.scenario.outcomes[i]).join(' / ')).join('\n') : '\n\nOutput expression · ' + e.output),
          ),
        ]
      : []),
    ...(m.notebook?.length ? [
      '## Experiment notebook',
      'Observations and ideas are provisional. They do not change answers.',
      ...m.notebook.map(n=>[n.question+' · '+n.prompt, (currentEntry(m,n)?'At capture':'Earlier draft')+' · '+n.basis,describeRecord(n.record)].join('\n'))
    ]:[]),
    ...(m.delivery ? [deliveryBrief(m.delivery)] : []),
    ...(m.architecture?.length
      ? [
          '## First reply requirement',
          {
            open: 'Unresolved',
            pending: 'An acknowledgement with work pending is acceptable.',
            confirmed: 'Return the confirmed outcome before releasing the caller.',
          }[m.guarantee] || 'Unresolved',
        ]
      : []),
    ...(m.architecture || []).flatMap((a) => [
      '## Architecture alternative · ' + a.title,
      a.reason,
      ...a.calls.map(
        (c, i) =>
          i +
          1 +
          '. ' +
          c.from +
          ' → ' +
          c.to +
          ' / ' +
          c.name +
          (c.reply && !c.async ? ' → ' + c.reply : '') +
          ' · after ' +
          (c.after || 'start') +
          ' · ' +
          (c.async ? 'async' : 'sync') +
          ' · ' +
          (c.required ? 'required' : 'optional') +
          ' · ' +
          c.ms +
          ' ms · ' +
          c.via +
          ' · ' +
          c.grant +
          ' (' +
          c.scope +
          ')',
      ),
    ]),
    '## Proposed work',
    ...tasks.map((t) => '- ' + t.text + (t.when ? ' (' + t.when + ')' : '')),
    '## Still to verify',
    ...m.unknowns.map((x) => '- ' + x),
    '## Feedback',
    ...history.map((h) => '- ' + h.rev + ' / ' + h.uid + ' · ' + h.verdict + ' · ' + h.reason),
  ].join('\n\n')
}
export function edgeText(e) {
  return (
    e.from +
    ' → ' +
    e.to +
    ' · ' +
    e.actor +
    ' / ' +
    e.action +
    ' · ' +
    e.event +
    (e.when ? ' (' + e.when + ')' : '')
  )
}

export function componentIds(m) {
  const custom = (m.experiments || []).map((e) => e.id)
  return [...custom.slice(0, 1), ...m.views.slice(0, 2), ...custom.slice(1), ...m.views.slice(2)]
}

export function diagram(m) {
  return transitionGraph(m.start, active(m).edges)
}

export function transitionGraph(start, edges, labels = new Map()) {
  const nodes = [...new Set([start, ...edges.flatMap((e) => [e.from, e.to])])]
  const name = (x) =>
    String(x)
      .replace(/[^a-zA-Z0-9 ._-]/g, ' ')
      .slice(0, 45)
  const rows = new Set(
    edges.map((e) => 's' + nodes.indexOf(e.from) + ' -->|"' + name(e.action) + '"| s' + nodes.indexOf(e.to)),
  )
  return ['flowchart TD', ...nodes.map((v, i) => 's' + i + '["' + name(labels.get(v) ?? v) + '"]'), ...rows].join('\n')
}
