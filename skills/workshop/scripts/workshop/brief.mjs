import { BRIEF_LIMIT, notebook, target } from './fields.mjs'
export { notebook, sticky } from './fields.mjs'
import { locate } from './sections.mjs'
import { scopedDecisions } from './focused.mjs'
import { z } from 'zod/v4'
import { choice, subject, ready, reopen, replay, probeSummary, revisionLabel } from './model.mjs'
import { changedCheck, result } from './compare.mjs'

const question = z.string().regex(/^Q[1-9]\d*$/)
export const prose = z
  .string()
  .max(BRIEF_LIMIT)
  .refine((s) => !!s.trim(), 'Write a brief first.')
const text = z.string().trim().min(1).max(800)
export const briefEdit = z.strictObject({
  before: z.string().min(1).max(3000),
  after: z.string().max(3000),
  question: target,
  reason: text,
  basis: z.string().min(1).max(1000).optional(),
})

export const links = z.array(
  z.strictObject({
    question,
    passage: z.string().min(1).max(3000),
    basis: z.string().max(1000),
    prompt: z.string().max(1000),
    revision: z.int().positive(),
  }),
)

export function mismatches({ base, brief, wording = [] }) {
  const active = ready(base)
  return wording.filter((w) => {
    if (!brief.includes(w.passage)) return false
    const q = base.questions.find((q) => q.id === w.question)
    return !q || q.prompt !== w.prompt || (q.picked && (!active.includes(q) || choice(q) !== w.basis))
  })
}

export function replacement(brief, edit, model) {
  const i = brief.indexOf(edit.before)
  if (
    i < 0 ||
    brief.lastIndexOf(edit.before) !== i ||
    edit.before === edit.after ||
    !subject(model, edit.question)
  )
    throw Error('Choose one unique passage in the current brief and a current question.')
  return prose.parse(brief.slice(0, i) + edit.after + brief.slice(i + edit.before.length))
}

export function nextBrief(state, body) {
  const notes = notebook.parse(body.notes)
  const brief = prose.parse(body.brief)
  if (
    notes.some(
      (n) =>
        !subject(state.base, n.question) &&
        !state.notes?.some((old) => old.id === n.id && old.question === n.question),
    )
  )
    throw Error('The note target is missing. Choose the brief or a current source or decision.')
  const previous = state.brief
  const changed = previous !== brief
  if (changed && state.draft) throw Error('Keep or discard the proposal before saving new wording.')
  if (state.notes?.some((n) => !notes.some((next) => n.id === next.id)))
    throw Error('Keep prior notes. Mark a resolved concern as addressed.')
  state.notes = notes.map((note) => {
    const previous = state.notes?.find((n) => n.id === note.id)
    if (previous) {
      for (const key of ['text', 'question', 'quote', 'origin', 'source', 'revision', 'artifact', 'sourceRevision'])
        if (previous[key] !== note[key]) throw Error('Keep the original note and add a correction separately.')
      if (JSON.stringify(previous.inputs) !== JSON.stringify(note.inputs)) throw Error('Keep the original inputs.')
      return note
    }
    const ref = subject(state.base, note.question)?.reference
    return { ...note, revision: state.n, ...(ref && { sourceRevision: ref.revision }) }
  })
  if (!changed) return
  state.originalBrief ??= state.brief
  state.brief = brief
  state.wording = state.wording?.filter((w) => brief.includes(w.passage))
  state.n++
  invalidatePolls(state, invalidate(state.base, previous, brief))
  delete state.grill
  delete state.followUp
  delete state.carryAnswers
}

// Only explicitly scoped decisions can survive changes elsewhere in a brief.
export function invalidate(model, before, after) {
  const changed = new Set()
  for (const q of model.questions) {
    const prior = q.section && locate(before, q.section)
    const next = q.section && locate(after, q.section)
    if (!prior || !next || prior.text !== next.text) changed.add(q.id)
  }
  return reopen(model, changed)
}

export function invalidatePolls(state, changed) {
  for (const poll of state.polls || []) if (changed.has(poll.card.id)) poll.stale = true
}

export function finalBrief(state) {
  const { base: m, brief, n, context, notes = [], polls = [], followUp, rounds = [], wording = [] } = state
  const conflicts = mismatches(state)
  if (conflicts.length)
    return (
      '# ' +
      m.title +
      ' · Draft v' +
      n +
      ' · Review required\n\nThe following answers and linked wording may disagree. Resolve them in Workshop before handoff. No permission to implement.\n\n' +
      conflicts.map((w) => '- ' + w.question + ' · ' + w.prompt).join('\n') +
      '\n'
    )
  const qs = ready(m)
  const complete = qs.every((q) => q.picked && !q.other)
  const lines = ['# ' + m.title, 'Draft v' + n + ' · For review only. No permission to implement.', brief]
  const section = (title, items) => {
    if (items.length) lines.push('## ' + title, ...items)
  }
  const bullet = (value) => '- ' + String(value).replaceAll('\n', '\n  ')
  const sources = wording.filter((w) => brief.includes(w.passage))
  section(
    'Unconfirmed wording',
    sources
      .filter((w) => !qs.some((q) => q.id === w.question && q.picked))
      .map((w) =>
        bullet(
          w.question +
            ' · Agent wording from v' +
            w.revision +
            ' assumes “' +
            w.basis +
            '”. No active answer has been confirmed.',
        ),
      ),
  )
  const latestSource = rounds.findLast((r) => r.via)
  if (latestSource)
    lines.push(
      'Spec reviewed in ' +
        latestSource.label +
        (latestSource.sourceSection ? ' · ' + latestSource.sourceSection : '') +
        ' · <' +
        latestSource.via +
        '>',
    )
  if (context?.caller)
    lines.push(
      bullet('Origin · ' + context.caller.item),
      bullet('Calling playbook · ' + context.caller.playbook),
    )
  for (const [id, p] of Object.entries(context?.startingPoints || {})) {
    section(
      id + ' · Starting point',
      [
        p.current && bullet('Current behavior · ' + p.current),
        p.current && bullet('Evidence · ' + (p.evidence || 'Still needed')),
        p.preserve && bullet('Preserve · ' + p.preserve),
        p.hypothesis && bullet('Hypothesis to test · ' + p.hypothesis),
      ].filter(Boolean),
    )
  }
  if (context?.endpoint) lines.push('Stop at · ' + context.endpoint)
  section('Delegated choices', (context?.delegated || []).map(bullet))
  section('Design sources', (m.sources || []).map(({id, prompt, reference: ref, passage}) =>
    bullet([id, prompt, prompt !== ref.label && ref.label, revisionLabel(ref.revision), ref.url, passage, ...(ref.snapshot?.facts || [])].filter(Boolean).join(' · '))))
  const anchor = (a) => [a.artifact, a.inputs && JSON.stringify(a.inputs), a.sourceRevision,
    a.revision && 'v' + a.revision].filter(Boolean).join(' · ')
  section('Notes for review', notes.filter((a) => a.disposition === 'Addressed' || a.disposition === 'Idea')
    .map((a) => bullet([a.disposition, a.question, a.text, a.quote, anchor(a), a.origin].filter(Boolean).join(' · '))))
  if (context?.goal) lines.push('Goal · ' + context.goal)
  for (const [key, title] of [
    ['facts', 'Established facts'],
    ['constraints', 'Constraints'],
    ['decisions', 'Prior decisions'],
  ])
    section(title, (context?.[key] || []).map(bullet))
  if (context?.acceptedRevision)
    lines.push('Previously accepted · ' + context.acceptedRevision + ' (earlier revision only)')
  section(
    'Answers kept for review',
    qs
      .filter((q) => q.picked)
      .map((q) => {
        const reason = rounds.findLast(
          (r) => r.kept && r.reason && r.picks?.some(([id, value]) => id === q.id && value === choice(q)),
        )
        return [
          '### ' + q.id + ' · ' + q.prompt,
          'Working choice · ' + choice(q) + (q.other ? ' (unmodeled)' : ''),
          notes.some((a) => a.question === q.id && a.disposition === 'Objection') &&
            'An objection remains open on ' + q.id + '. See Open questions before seeking agreement.',
          ...sources
            .filter((w) => w.question === q.id)
            .map(
              (w) =>
                'Wording source · Agent edit kept in v' +
                w.revision +
                '. The operator separately chose the answer above for review.',
            ),
          reason && 'Operator · ' + reason.reason,
          q.why && 'Trade-off · ' + q.why,
          q.reference &&
            'Source · ' +
              q.reference.label +
              ' · ' +
              revisionLabel(q.reference.revision) +
              (q.reference.url ? ' <' + q.reference.url + '>' : ''),
        ]
          .filter(Boolean)
          .join('\n\n')
      }),
  )
  const focused = scopedDecisions(state)
  section(
    'Focused decisions',
    focused
      .filter((x) => !x.stale && !x.open)
      .map((x) =>
        [
          '### Follow-up to ' + x.question + ' · Recorded in v' + x.revision + ' · ' + x.topic,
          x.decision,
          'Reason · ' + x.reason,
          'Example · ' + x.example + (x.origin ? '\n\nSource · <' + x.origin + '>' : ''),
        ].join('\n\n'),
      ),
  )
  section('Open questions', [
    ...focused
      .filter((x) => x.stale || x.open)
      .map((x) =>
        bullet(
          x.question +
            ' · ' +
            (x.stale ? 'Recheck previous discussion · ' : '') +
            (x.fromPrompt && !x.stale ? '' : x.topic + ' — ') +
            x.decision +
            (x.origin ? ' · <' + x.origin + '>' : ''),
        ),
      ),
    ...qs.filter((q) => !q.picked).map((q) => bullet(q.id + ' · ' + q.prompt)),
    ...[...(context?.openQuestions || []), ...m.unknowns].map(bullet),
    ...notes
      .filter((a) => ['Objection', 'Question'].includes(a.disposition))
      .map((a) =>
        bullet(
          [a.disposition, a.question, a.text, a.quote, anchor(a)].filter(Boolean).join(' · ') + (a.origin ? ' · <' + a.origin + '>' : ''),
        ),
      ),
    ...(!state.draft && followUp?.summary ? [bullet(followUp.summary)] : []),
  ])
  section(
    'Reviewers · advisory only',
    polls.flatMap((t) =>
      t.slots.map(({ reviewer, response: r }) =>
        bullet(
          [
            t.card.id,
            t.stale ? 'Earlier poll · outdated' : t.closed ? 'Voting ended · advisory' : 'Voting open',
            reviewer,
            r ? r.other || t.card.options[r.vote] || r.vote : 'No reply',
            r?.reason,
          ]
            .filter(Boolean)
            .join(' · '),
        ),
      ),
    ),
  )
  section(
    'Saved checks · simulated',
    m.cases
      .filter((c) => c.probe)
      .map((c) => {
        const { question, experiment, inputs, expected } = c.probe
        if (!qs.some((q) => q.id === question && q.picked)) return bullet(c.title + ' · Needs review')
        if (!experiment || changedCheck(m, c) !== 'Matches') return bullet(probeSummary(m, c))
        const exp = m.experiments.find((e) => e.id === experiment)
        const values = Object.entries(inputs).map(([name, value]) => {
          const label = exp.sliders.find((s) => s.variable === name)?.label
          return (label ? label + ' (' + name + ')' : name) + ' = ' + value
        })
        return bullet('Matches · ' + question + ' · ' + values.join(', ') + ' → ' + expected)
      }),
  )
  if (complete) {
    section(
      'Predicted examples · simulated',
      m.cases
        .filter((c) => !c.probe)
        .map((c) =>
          [
            '### ' + c.title,
            ...replay(m, c.steps).map(
              (row, i) => i + 1 + '. ' + row.actor + ' / ' + row.action + ' → ' + result(row),
            ),
          ].join('\n'),
        ),
    )
  } else
    lines.push(
      'Predictions withheld for ' +
        qs.filter((q) => !q.picked || q.other).length +
        ' unanswered or unmodeled choice(s). Recheck them in Workshop.',
    )
  lines.push('For replay and diagnostic details see handoff.md in the workshop directory.')
  return lines.join('\n\n') + '\n'
}
