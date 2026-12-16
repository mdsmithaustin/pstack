export const seedDelivery = {
  policy: 'wait',
  fault: 'ok',
  parcels: 1,
  recipients: 1,
  parallel: false,
  retries: 0,
  recovery: 'review',
  required: true,
  actors: ['Returns', 'Orders', 'Warehouse', 'Notify'],
  steps: [
    { name: 'Check delivery', reply: 'Verified', ms: 20 },
    { name: 'Find parcel', reply: 'Parcel ID', ms: 40 },
    { name: 'Check receipt', reply: 'Received', ms: 60 },
    { name: 'Send notice', reply: 'Sent', ms: 45 },
  ],
}

export function deliveryTrace(d) {
  const [root, find, check, notify] = d.steps
  const events = []
  const add = (type, at, text, extra = {}) => events.push({ type, at, text, ...extra })
  let serial = 0
  function request(step, from, to, at, suffix = '') {
    const id = ++serial
    const meta = { id, step, from, to }
    add('call', at, (step === null ? 'Cancel notice' : d.steps[step].name) + suffix, meta)
    return (end, text, timeout = false) =>
      add(timeout ? 'timeout' : 'reply', end, text, { ...meta, from: to, to: from })
  }
  function group(id, text, at, run) {
    add('open', at, text, { group: id })
    const end = run()
    add('close', end, text, { group: id })
    return end
  }
  const reply = request(0, 0, 1, 0)
  let now = root.ms,
    missing = false,
    unresolved = false,
    response,
    released
  const release = (text) => {
    released = now
    response = text
    reply(now, text)
  }
  const batch = d.parallel && d.parcels > 1
  const mode = batch ? 'Parallel' : 'Loop'
  const noun = d.parcels === 1 ? 'parcel' : 'parcels'
  now = group('warehouse', mode + ' · ' + d.parcels + ' ' + noun, now, () => {
    let end = now
    for (let i = 1; i <= d.parcels; i++) {
      let t = batch ? now : end
      const suffix = d.parcels === 1 ? '' : ' · ' + i
      const found = request(1, 1, 2, t, suffix)
      found((t += find.ms), find.reply + suffix)
      const received = request(2, 1, 2, t, suffix)
      missing = d.fault === 'missing' && i === d.parcels
      received((t += check.ms), missing ? 'Missing' : check.reply + suffix)
      end = Math.max(end, t)
    }
    if (batch) add('note', end, 'Join · all parcels checked')
    return end
  })
  if (missing) {
    release('Pending receipt')
  } else {
    if (d.policy === 'queue') {
      add('note', now, 'Save notification job')
      release(root.reply + ' · queued')
      add('async', now, 'Start worker', { from: 1, to: 1 })
    }
    now = group(
      'notify',
      'Loop · ' + d.recipients + (d.recipients === 1 ? ' recipient' : ' recipients'),
      now,
      () => {
        let t = now
        for (let i = 1; i <= d.recipients; i++) {
          const suffix = d.recipients === 1 ? '' : ' · ' + i
          const send = () => {
            for (let attempt = 0; attempt <= d.retries; attempt++) {
              const done = request(3, 1, 3, t, attempt ? ' · retry ' + attempt : suffix)
              const timeout = i === 1 && (d.fault === 'timeout' || (d.fault === 'once' && !attempt))
              if (!timeout) {
                done((t += notify.ms), notify.reply + suffix)
                return t
              }
              done((t += 1000), 'Deadline · no reply', true)
            }
            if (d.recovery === 'cancel') {
              const cancel = request(null, 1, 3, t)
              cancel((t += notify.ms), 'Cancel requested')
            } else add('note', t, 'Reconcile by message ID')
            unresolved = true
            return t
          }
          if (d.retries && i === 1 && ['timeout', 'once'].includes(d.fault))
            group('retry', 'Retry · up to ' + d.retries + ' more', t, send)
          else send()
        }
        return t
      },
    )
    if (d.policy === 'wait')
      release(
        unresolved && d.required
          ? 'Notice unknown'
          : root.reply + (unresolved ? ' · notice unknown' : ' · sent'),
      )
  }
  const outcome = missing
    ? 'No notification work starts until every parcel has a receipt.'
    : unresolved
      ? (d.policy === 'queue'
          ? 'The original reply stands. '
          : d.required
            ? 'Confirmation is blocked. '
            : 'Verification stands. ') +
        (d.recovery === 'cancel'
          ? 'Cancellation requested. Check whether the notice was already sent.'
          : 'Delivery is unknown. Reconcile before resending.')
      : d.policy === 'queue'
        ? 'The worker finishes after the caller is released.'
        : 'All recipients acknowledged before the reply.'
  return { events, released, finished: now, response, outcome, missing, unresolved }
}

export function deliveryBrief(d) {
  const r = deliveryTrace(d)
  return [
    '## Delivery sequence · simulated',
    'Notification policy · ' +
      d.policy +
      ' · ' +
      (d.required ? 'required' : 'optional') +
      ' · ' +
      d.retries +
      ' retries · ' +
      d.recovery +
      ' on exhaustion · scenario ' +
      d.fault,
    'Reply · ' + r.response + ' at ' + r.released + ' ms. ' + r.outcome,
    ...r.events
      .filter((e) => e.type !== 'close')
      .map(
        (e) =>
          '- ' +
          e.at +
          ' ms · ' +
          e.type +
          ' ' +
          (e.id ? '#' + e.id + ' ' : '') +
          (e.from != null && e.type !== 'timeout' ? d.actors[e.from] + ' → ' + d.actors[e.to] + ' · ' : '') +
          e.text,
      ),
    'Check durable acceptance, deduplication, cancellation semantics and recovery ownership before relying on these outcomes.',
  ].join('\n')
}
