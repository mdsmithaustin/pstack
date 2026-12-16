const call = (from, to, name, after, ms, async, required, scope) => ({
  from,
  to,
  name,
  after,
  ms,
  async,
  required,
  scope,
  grant: 'scoped',
  via: 'contract',
})
export const seedArchitecture = [
  {
    title: 'Direct calls',
    reason: 'The caller can confirm a completed refund immediately if every dependency answers.',
    calls: [
      call('Buyer', 'Returns', 'Request return', 0, 20, false, true, 'own return'),
      call('Returns', 'Orders', 'Check delivery', 1, 60, false, true, 'read delivery'),
      call('Returns', 'Warehouse', 'Verify receipt', 2, 100, false, true, 'read receipt'),
      call('Returns', 'Payments', 'Issue refund', 3, 180, false, true, 'refund once'),
      call('Returns', 'Notify', 'Send receipt', 4, 45, true, false, 'send receipt'),
    ],
  },
  {
    title: 'Event handoff',
    reason:
      'The buyer gets an acknowledgement first. Each owner advances its own state after the previous fact arrives.',
    calls: [
      call('Buyer', 'Returns', 'Request return', 0, 20, false, true, 'own return'),
      call('Returns', 'Orders', 'Check delivery', 1, 60, false, true, 'read delivery'),
      call('Returns', 'Warehouse', 'Return requested', 2, 100, true, true, 'publish request'),
      call('Warehouse', 'Payments', 'Receipt verified', 3, 180, true, true, 'publish receipt'),
      call('Payments', 'Notify', 'Refund issued', 4, 45, true, false, 'publish refund'),
    ],
  },
]
export function simulate(shape, fault = -1) {
  const rows = [],
    issues = []
  for (const [i, c] of shape.calls.entries()) {
    const parent = rows[c.after - 1]
    const pending = !!(parent?.pending || c.async)
    const blocked = !!parent && parent.status !== 'ok'
    const status = blocked ? 'skipped' : c.grant === 'none' ? 'denied' : fault === i ? 'timeout' : 'ok'
    const start = parent?.end || 0,
      end = start + (blocked ? 0 : status === 'timeout' ? 1000 : status === 'denied' ? 1 : c.ms)
    rows.push({ ...c, pending, status, start, end })
    const add = (reason, test) => issues.push({ step: i + 1, reason, test })
    if (c.grant === 'broad')
      add(
        'Grant exceeds “' + c.scope + '”.',
        'Limit the caller to this operation and tenant. Test another record.',
      )
    if (c.grant === 'none')
      add('No permission for “' + c.scope + '”.', 'Confirm this call is necessary before granting access.')
    if (c.via === 'storage')
      add(
        c.from + ' depends on ' + c.to + '’s private schema.',
        'Move the operation behind the owning domain’s contract. Can its schema change independently?',
      )
    if (c.required && parent && !parent.required)
      add(
        'Required work depends on an optional result.',
        'Skip the optional step and replay the required path.',
      )
    if (!c.async && parent?.pending)
      add(
        'Synchronous call inside background work.',
        'The original caller has already been released. Identify who retries downstream.',
      )
    if (c.async && c.required)
      add(
        'Required work continues in the background.',
        'Test duplicate delivery, retry exhaustion and a missing completion signal.',
      )
    if (c.after > 0 && parent.from !== c.from && parent.to !== c.from)
      add(
        'The caller cannot see the prerequisite directly.',
        'Identify the missing notification or shared dependency.',
      )
    if (!c.async && rows.slice(0, i).some((r) => r.from === c.to && r.to === c.from && !r.async))
      add(
        'Two domains call each other synchronously.',
        'Check for a cyclic wait and clarify which owner makes this decision.',
      )
  }
  const waiting = rows.filter((r) => !r.pending)
  const blockers = waiting.filter((r) => r.required && r.status !== 'ok')
  const failed = rows.filter((r) => r.required && r.status !== 'ok')
  const ms = Math.max(...waiting.map((r) => r.end), 0)
  const coupling = new Set(waiting.filter((r) => r.required).map((r) => r.to)).size
  const response = blockers.length
    ? 'Blocked'
    : rows.some((r) => r.required && r.pending)
      ? 'Accepted · pending'
      : 'Completed'
  return {
    rows,
    issues,
    ms,
    coupling,
    response,
    final: failed.length
      ? 'Incomplete'
      : rows.some((r) => r.status !== 'ok')
        ? 'Optional work lost'
        : 'All steps complete',
  }
}
export function handoff({ shapes, guarantee, fault, question, spec, revision }) {
  const promise = {
    open: 'Unsettled',
    confirmed: 'Caller requires a confirmed result',
    pending: 'Caller permits a pending acknowledgement',
  }[guarantee]
  return [
    '# Architecture decision under review',
    spec,
    question,
    'Source revision · ' + revision,
    'Decision to test · ' + promise,
    'Proposed alternatives only. No permission to implement. All times and failures are simulated.',
    ...shapes.flatMap((shape) => {
      const result = simulate(shape, fault)
      return [
        '## ' + shape.title,
        shape.reason,
        ...result.rows.map(
          (c, i) =>
            i +
            1 +
            '. ' +
            c.from +
            ' → ' +
            c.to +
            ' / ' +
            c.name +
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
            ') · ' +
            c.status,
        ),
        'Fault · ' +
          (shape.calls[fault]?.name || 'None') +
          '. First response · ' +
          result.response +
          ' at ' +
          result.ms +
          ' ms. End · ' +
          result.final +
          '.',
        ...result.issues.map((c) => '- Step ' + c.step + ' · ' + c.reason + ' ' + c.test),
      ]
    }),
    '## For the architect',
    'Check the actual entry points, contracts and owners. Which step could invalidate the design? Explain which tradeoff decides the recommendation and identify any promise that still needs the operator.',
    'Keep an approval of behavior separate from a choice of implementation.',
  ].join('\n\n')
}
