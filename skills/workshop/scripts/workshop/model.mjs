import { currentResult, changedCheck } from './compare.mjs'
import { deliveryBrief } from './delivery.mjs'
import { validateExperiments } from './experiment.mjs'
export const json = JSON.stringify
export const revisionLabel = (revision) => revision === 'Figma MCP' ? 'Figma' : revision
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
export function active(m) {
  const a = {},
    qs = []
  for (const q of m.questions)
    if (applies(q.when, a)) {
      a[q.id] = q.answer
      qs.push(q)
    }
  return {
    qs,
    edges: m.edges.filter((e) => applies(e.when, a)),
    tasks: m.tasks.filter((t) => applies(t.when, a)),
  }
}
export function validate(m) {
  if (
    !m.questions.length ||
    m.questions.length > 8 ||
    !m.cases.length ||
    !m.edges.length ||
    m.edges.length > 70 ||
    json({ ...m, experiments: [] }).length > 40000 ||
    m.experiments?.some((e) => json(e).length > 16000)
  )
    throw Error('Design size')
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
    if (
      !/^Q[1-9]\d*$/.test(q.id) ||
      options[q.id] ||
      q.options.length < 2 ||
      q.options.length > 4 ||
      !Number.isInteger(q.answer) ||
      !q.options[q.answer]
    )
      throw Error('Invalid choice ' + q.id)
    options[q.id] = q.options
  }
  for (const e of [...m.edges, ...m.tasks]) check(e.when)
  for (const c of m.cases) if (!c.steps.length) throw Error('Empty replay')
  if (new Set(m.views).size !== m.views.length || !['Interview', 'Replay'].every((v) => m.views.includes(v)))
    throw Error('Missing or repeated view')
  const test = (i, a) => {
    if (i < m.questions.length) {
      const q = m.questions[i]
      if (!applies(q.when, a)) return test(i + 1, a)
      return q.options.forEach((_, j) => test(i + 1, { ...a, [q.id]: j }))
    }
    const keys = new Set()
    for (const e of m.edges)
      if (applies(e.when, a)) {
        const key = json([e.from, e.actor, e.action])
        if (keys.has(key)) throw Error('Conflicting rule ' + key)
        keys.add(key)
        if (m.returnsLab && /other tenant|cross[- ]tenant/i.test(e.actor)) throw Error('Tenant boundary')
      }
  }
  test(0, {})
  validateExperiments(m, replay(m, m.cases[0].steps), answers(m))
  return m
}
export function replay(m, steps) {
  const { edges } = active(m)
  let state = m.start,
    version = 0
  return steps.map(({ actor, action }) => {
    const from = state,
      rule = edges.find((e) => e.from === from && e.actor === actor && e.action === action)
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

export function markdown(m, label, brief, history = []) {
  const { edges, tasks, qs } = active(m)
  return [
    '# ' + m.title + ' · ' + label,
    'Design exercise only. No approval to implement.',
    brief,
    m.summary,
    '## Interview',
    ...m.questions.map(
      (q) =>
        '### ' +
        q.id +
        ' · ' +
        q.prompt +
        '\n\n' +
        (qs.includes(q)
          ? (q.picked ? 'Picked for review · ' : 'Proposed · ') + q.options[q.answer]
          : 'Inactive') +
        '. Alternatives include ' +
        q.options.join(' / ') +
        '. ' +
        q.why +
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
    '## Rules for the selected answers',
    'Start at ' +
      m.start +
      '. Apply commands in order. An exact match advances the record version by one and emits the listed event. Otherwise deny without a write or event and continue from the same state. Conditions use zero-based option numbers.',
    ...edges.map(edgeText),
    '## Predicted examples · no live service',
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
              (e.allowed ? 'v' + e.version + ' · ' + e.event : 'denied, no write or event'),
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
              '\n\nOutput expression · ' +
              e.output,
          ),
        ]
      : []),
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
  const edges = active(m).edges
  const nodes = [...new Set([m.start, ...edges.flatMap((e) => [e.from, e.to])])]
  const name = (x) =>
    String(x)
      .replace(/[^a-zA-Z0-9 ._-]/g, ' ')
      .slice(0, 45)
  const rows = new Set(
    edges.map((e) => 's' + nodes.indexOf(e.from) + ' -->|"' + name(e.action) + '"| s' + nodes.indexOf(e.to)),
  )
  return ['flowchart TD', ...nodes.map((v, i) => 's' + i + '["' + name(v) + '"]'), ...rows].join('\n')
}
