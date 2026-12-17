import { createHash } from 'node:crypto'
import { isDeepStrictEqual as same } from 'node:util'

const digest = (value) => createHash('sha256').update(JSON.stringify(value)).digest('hex')
function check(ok, message) {
  if (!ok) throw Error(message)
}
function line(value, max = 100) {
  check(
    typeof value === 'string' && value.trim() && value.length <= max && !/[\x00-\x1f\x7f]/.test(value),
    'Expected a single line of at most ' + max + ' characters',
  )
  return value
}
function list(values, max, read) {
  check(Array.isArray(values) && values.length && values.length <= max, 'Expected 1 to ' + max + ' entries')
  return values.map((v) => read(v))
}
function locate(design, id) {
  const matches = design.questions.filter((q) => q.id === id)
  check(matches.length === 1, 'Missing or ambiguous question')
  const { prompt, options, answer, when, reference } = matches[0]
  check(
    /^Q[1-9]\d*$/.test(id) &&
      Array.isArray(options) &&
      options.length >= 2 &&
      options.length <= 4 &&
      new Set(options).size === options.length,
    'Use a workshop question with distinct options',
  )
  check(!when || typeof when === 'string', 'Invalid condition')
  check(Number.isInteger(answer) && typeof options[answer] === 'string', 'Invalid answer')
  const question = {
    id,
    prompt: line(prompt, 240),
    options: list(options, 4, (v) => line(v)),
    answer,
    when: when || '',
  }
  if (reference) {
    question.reference = { label: line(reference.label), revision: line(reference.revision) }
    if (reference.snapshot || reference.evidence) {
      const evidence = reference.snapshot ? digest(reference.snapshot) : reference.evidence
      check(/^[a-f0-9]{64}$/.test(evidence), 'Invalid snapshot fingerprint')
      question.reference.evidence = evidence
    }
    if (reference.url) question.reference.url = line(reference.url, 2000)
  }
  return question
}
export function pack(design, brief) {
  const q = locate(design, line(brief.id, 32))
  const seats = list(brief.reviewers, 4, (v) => line(v, 24))
  check(
    seats.includes(brief.owner) && new Set(seats).size === seats.length,
    'Use unique reviewers including the decision owner',
  )
  const paths = list(brief.paths, 4, (p) => ({
    result: line(p.result, 100),
    action: line(p.action, 32),
    steps: list(p.steps, 6, (s) => line(s, 64)),
  }))
  check(paths.length === q.options.length, 'Supply one outcome and trace per option in workshop order')
  const data = {
    format: 'alignment.figma/1',
    question: q,
    revision: line(brief.revision, 32),
    owner: brief.owner,
    reviewers: seats,
    example: line(brief.example, 160),
    tasks: list(brief.tasks, 20, (v) => line(v, 140)),
    paths,
  }
  return { ...data, stamp: digest(data) }
}
export function validate(base) {
  check(base?.format === 'alignment.figma/1', 'Unknown review format')
  const rebuilt = pack({ questions: [base.question] }, { ...base, id: base.question.id })
  check(same(base, rebuilt), 'Review changed. Use the original export.')
  return rebuilt
}
export function compare(base, current, readback) {
  const { question: q, stamp, reviewers, tasks, example, paths, revision, owner } = validate(base)
  const local = locate(current, q.id)
  check(readback?.format === 'alignment.selection/1' && readback.stamp === stamp, 'Wrong selection or revision')
  const { choice, notes, node } = readback
  check(Number.isInteger(choice) && choice >= 0 && choice < q.options.length, 'Unsupported choice')
  check(Array.isArray(notes) && notes.length === reviewers.length, 'Missing reviewer slots')
  check(/^\d+:\d+$/.test(line(node, 48)), 'Invalid node')
  const responses = notes.map((v, i) => {
    const note = line(v, 240)
    const kind =
      /^(Ask|Support|Challenge|Hold|Sign|Test)\b/i.exec(note)?.[1].toLowerCase() ??
      (note === 'Awaiting response' ? 'waiting' : 'note')
    return { role: reviewers[i], kind, note, verified: false }
  })
  const open = responses.filter((r) => ['ask', 'challenge', 'hold', 'test', 'note'].includes(r.kind))
  const poll = Object.fromEntries(
    ['support', 'challenge', 'hold', 'waiting'].map((k) => [
      k,
      responses.filter((r) => r.kind === k).map((r) => r.role),
    ]),
  )
  const active = new Map()
  for (const candidate of current.questions) {
    if (
      !candidate.when ||
      candidate.when.split('&').every((term) => {
        const [id, index] = term.split('=')
        return active.get(id) === Number(index)
      })
    )
      active.set(candidate.id, candidate.answer)
  }
  const drift = !active.has(q.id) || !same({ ...local, answer: q.answer }, q)
  const state = drift
    ? 'remap'
    : choice === local.answer
      ? 'same'
      : choice === q.answer
        ? 'local'
        : local.answer === q.answer
          ? 'incoming'
          : 'conflict'
  const index = current.questions.findIndex((item) => item.id === q.id)
  const candidate =
    state === 'incoming' || state === 'conflict'
      ? {
          purpose:
            'Draft for review only. Compare the local choice with this alternative and replay before acceptance.',
          resolveConflictFirst: state === 'conflict',
          changes: [['/questions/' + index + '/answer', choice]],
          from: local.options[local.answer],
          to: q.options[choice],
        }
      : null
  return {
    format: 'alignment.review/1',
    candidate,
    attribution: 'Slots follow the exported reviewer order. Roles are labels. Author identities are unknown.',
    evidence: digest([stamp, node, choice, notes]),
    node,
    revision,
    question: q.id,
    prompt: q.prompt,
    owner,
    state,
    shared: q.answer,
    local: local.answer,
    incoming: choice,
    options: q.options,
    currentOptions: local.options,
    example,
    expected: paths[choice],
    responses,
    poll,
    open,
    signoffClaims: responses.filter((r) => r.kind === 'sign'),
    requests: open.map((r) => ({ from: r.role, to: owner, example, request: r.note })),
    recheck: state === 'same' && !open.length ? [] : tasks,
    tasks,
    acceptance: 'unverified',
    execution: 'blocked',
  }
}
export function propose(base, current, readback, status, confirmation) {
  const r = compare(base, current, readback)
  check(status && typeof status.key === 'string', 'Missing workshop status')
  check(
    !status.listener && !status.pending && !status.ended,
    'Pause the listener and settle pending feedback first',
  )
  check(r.state === 'incoming' || r.state === 'conflict', 'No applicable change')
  const required = r.question + '=' + (r.state === 'conflict' ? r.local + '->' : '') + r.incoming
  check(confirmation === required, 'Review the diff and confirm ' + required)
  return {
    key: line(status.key),
    changes: r.candidate.changes,
    reply:
      'Review the proposed choice for ' +
      r.question +
      ' and replay its examples. Evidence ' +
      r.evidence.slice(0, 12) +
      '. Acceptance remains open.',
  }
}
