import { createHash, randomUUID } from 'node:crypto'
import { z } from 'zod/v4'
import { active, json, replay, choice, prerequisites } from './model.mjs'
import { variants, firstDifference, outputsFor } from './compare.mjs'
import { defaults } from './experiment.mjs'

export const reviewers = z
  .array(z.string().trim().min(1).max(60))
  .max(12)
  .refine((a) => new Set(a.map((s) => s.toLowerCase())).size === a.length)
  .default([])
const reply = z.strictObject({
  slot: z.uuid(),
  basis: z.string().regex(/^[a-f0-9]{64}$/),
  vote: z.union([z.int().min(0).max(3), z.enum(['other', 'abstain'])]),
  reason: z.string().trim().max(800),
  other: z.string().trim().min(1).max(800).optional(),
})
const hash = (value) => createHash('sha256').update(json(value)).digest('hex')
function snapshot(model, id, example, inputs) {
  const { qs } = active(model)
  const q = qs.find((q) => q.id === id)
  if (!q) throw Error('This question is inactive.')
  const exp = q.compare && model.experiments.find((e) => e.id === q.compare)
  const c = exp && model.cases.find((c) => c.title === example)
  const steps = (exp ? c?.steps : firstDifference(variants(model, q), q)) ??
    (q.recommendation && (!exp || !model.cases.length) ? [] : undefined)
  if (!steps) throw Error('Select an example with distinct outcomes first.')
  if (exp) {
    const vars = defaults(exp)
    if (
      !inputs ||
      Object.keys(inputs).length !== Object.keys(vars).length ||
      Object.keys(vars).some((k) => !Number.isFinite(inputs[k]))
    )
      throw Error('Check the example inputs.')
  }
  const trace = variants(model, q).map((m) => replay(m, steps))
  const required = new Set(prerequisites(q))
  const prior = []
  for (const p of qs.slice(0, qs.indexOf(q)).reverse()) {
    if (!required.has(p.id)) continue
    prior.push([p.id, p.prompt, p.situation, p.section, p.reference, p.when, p.resolves, ...(p.requiresOther || []), choice(p)])
    for (const id of prerequisites(p)) required.add(id)
  }
  const card = {
    id,
    prompt: q.prompt,
    situation: q.situation || exp?.hint || model.summary,
    options: q.options,
    example: c?.title,
    inputs: exp ? inputs : undefined,
    steps,
    outcomes: exp || steps.length ? outputsFor(model, q, steps, inputs) : [],
    reference: q.reference && {
      label: q.reference.label,
      revision: q.reference.revision,
      sha256: q.reference.snapshot?.sha256,
    },
  }
  const rules = model.edges.filter((e) => e.when.split('&').some((t) => t.startsWith(q.id + '=')))
  return {
    card,
    basis: hash([
      card,
      q.when,
      q.resolves,
      ...(q.requiresOther || []),
      q.reference,
      q.section,
      prior,
      rules,
      exp,
      trace,
    ]),
  }
}
export function stale(poll, model) {
  try {
    return poll.basis !== snapshot(model, poll.card.id, poll.card.example, poll.card.inputs).basis
  } catch {
    return true
  }
}
export function tally(poll) {
  return poll.slots.map(({ reviewer, response }) => ({
    reviewer,
    answer: !response
      ? 'No reply'
      : response.vote === 'abstain'
        ? 'Abstain'
        : response.vote === 'other'
          ? 'Other · ' + response.other
          : poll.card.options[response.vote],
    reason: response?.reason,
  }))
}
export function challenge(poll, model) {
  const q = model.questions.find((item) => item.id === poll.card.id)
  const votes = poll.slots.flatMap((s) =>
    s.response && s.response.vote !== 'abstain' ? [s.response.vote] : [],
  )
  return (
    votes.includes('other') || new Set(votes).size > 1 || (!!q?.picked && votes.some((v) => v !== q.answer))
  )
}
export function pollCommand(state, model, p) {
  if (!state.reviewers?.length) throw Error('This workshop is solo.')
  const polls = (state.polls ??= [])
  if (p.action === 'start') {
    if (polls.length >= 32) throw Error('Review the existing polls before starting a new workshop.')
    const { basis, card } = snapshot(model, p.question, p.example, p.inputs)
    if (polls.some((t) => !t.stale && t.card.id === p.question && (!t.closed || t.basis === basis)))
      throw Error('There is already a poll for this question.')
    polls.push({
      id: randomUUID(),
      basis,
      card,
      version: state.n,
      slots: state.reviewers.map((reviewer) => ({ reviewer, slot: randomUUID() })),
    })
    return 'Poll opened for ' + card.id + '. Share a separate ballot with each reviewer.'
  }
  const poll = polls.find((t) => t.id === p.poll)
  if (!poll || poll.closed || poll.stale || stale(poll, model))
    throw Error('Poll closed or out of date. Check the current example.')
  if (p.action === 'close') {
    poll.closed = true
    return (
      'Poll closed for ' +
      poll.card.id +
      '. ' +
      tally(poll)
        .map((r) => r.reviewer + ' · ' + r.answer)
        .join(' / ')
    )
  }
  const result = reply.safeParse(p.response)
  if (p.action !== 'reply' || !result.success) throw Error('Expected a Workshop ballot response.')
  const r = result.data,
    seat = poll.slots.find((s) => s.slot === r.slot)
  if (!seat || r.basis !== poll.basis) throw Error('Different poll or example.')
  if (seat.response) throw Error('This reviewer slot already has a response.')
  if (
    r.vote >= poll.card.options.length ||
    (r.vote === 'other') !== !!r.other ||
    (r.vote !== 'abstain' && !r.reason)
  )
    throw Error('Check the choice and reason.')
  seat.response = r
  return 'Response recorded for ' + seat.reviewer + '.'
}
