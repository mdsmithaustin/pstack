import React from 'react'
import { simulate, handoff } from './sequence.mjs'
import { Choices } from './Labs.jsx'
function Chart({ result, step, pick }) {
  const { rows } = result,
    nodes = [...new Set(rows.flatMap((c) => [c.from, c.to]))]
  const w = Math.max(630, nodes.length * 128),
    lane = w / nodes.length,
    h = rows.length * 94 + 61
  const center = (n) => lane * (nodes.indexOf(n) + 0.5)
  return (
    <div className="seqscroll">
      <svg
        className="sequence"
        width={w}
        viewBox={'0 0 ' + w + ' ' + h}
        role="group"
        aria-label="Interactive call sequence"
      >
        {nodes.map((n, i) => (
          <g key={n}>
            <line x1={center(n)} x2={center(n)} y1="39" y2={h} stroke="#b2c0da" strokeDasharray="3 4" />
            <rect
              x={i * lane + 4}
              y="3"
              width={lane - 8}
              height="36"
              rx="8"
              fill={i === 0 ? '#193887' : '#edf2ff'}
            />
            <text x={center(n)} y="26" fill={i === 0 ? 'white' : '#162238'} fontSize="13" fontWeight="650">
              {n}
            </text>
          </g>
        ))}
        {rows.map((r, i) => {
          const a = center(r.from),
            b = center(r.to),
            y = 85 + i * 94,
            dir = Math.sign(b - a),
            mid = (a + b) / 2
          const ink =
            r.status === 'skipped'
              ? '#6e7c93'
              : r.status !== 'ok'
                ? '#ac3828'
                : r.async
                  ? '#653fc4'
                  : '#214ee0'
          return (
            <g
              className="message"
              key={i}
              tabIndex={0}
              role="button"
              aria-label={'Edit step ' + (i + 1) + ' ' + r.name}
              onClick={() => pick(i)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault()
                  pick(i)
                }
              }}
            >
              <rect
                x="0"
                width={w}
                y={y - 38}
                height="90"
                rx="8"
                fill={i === step ? '#edf2ff' : 'transparent'}
                opacity=".85"
              />
              <text x={mid} y={y - 11} fill={ink} fontSize="13" fontWeight="600">
                {i + 1} · {r.name}
              </text>
              <path
                d={'M' + a + ' ' + y + ' H' + b}
                strokeWidth="2"
                stroke={ink}
                strokeDasharray={r.async ? '7 4' : null}
              />
              <path
                d={'M' + (b - 9 * dir) + ' ' + (y - 5) + ' L' + b + ' ' + y + ' l' + -9 * dir + ' 5'}
                strokeWidth="2"
                stroke={ink}
                fill={r.async ? 'none' : ink}
              />
              <circle cx={a} cy={y} r="4" fill={ink} />
              {!r.async && r.status !== 'skipped' && (
                <g aria-label={'Reply to ' + r.name}>
                  {r.status !== 'timeout' && (
                    <>
                      <path d={'M' + b + ' ' + (y + 32) + ' H' + a} stroke={ink} strokeDasharray="4 4" />
                      <path
                        d={
                          'M' +
                          (a + 8 * dir) +
                          ' ' +
                          (y + 28) +
                          ' L' +
                          a +
                          ' ' +
                          (y + 32) +
                          ' l' +
                          8 * dir +
                          ' 4'
                        }
                        stroke={ink}
                        fill="none"
                      />
                    </>
                  )}
                  <text x={mid} y={y + 46} fill={ink} fontSize="11">
                    {r.status === 'ok'
                      ? r.reply || 'Result'
                      : r.status === 'timeout'
                        ? 'No reply · timeout'
                        : 'Denied'}
                  </text>
                </g>
              )}
              <text x={mid} y={y + 18} fill={ink} fontSize="11">
                {r.async ? 'Async' : 'Sync'} · {r.required ? 'Required' : 'Optional'} ·{' '}
                {r.status === 'ok' ? r.ms + ' ms' : r.status}
              </text>
            </g>
          )
        })}
      </svg>
    </div>
  )
}
import { Delivery } from './Delivery.jsx'
export function Architecture(props) {
  const { s, change, m } = props
  if (!m.delivery) return <Alternatives {...props} />
  if (!m.architecture.length) return <Delivery {...props} />
  return (
    <>
      <div className="traceSwitch">
        <Choices
          labels={['Delivery sequence', m.returnsLab ? 'Refund alternatives' : 'Compare alternatives']}
          value={s.refund ? 1 : 0}
          onChange={(i) => change({ refund: !!i })}
        />
      </div>
      {s.refund ? <Alternatives {...props} /> : <Delivery {...props} />}
    </>
  )
}
function Alternatives({ m, s, change, note, revision }) {
  const index = s.shape || 0,
    shapes = m.architecture.map((v, i) =>
      s.variants?.[i]?.base === JSON.stringify(v) ? s.variants[i].value : v,
    )
  const shape = shapes[index],
    step = Math.min(s.step ?? 2, shape.calls.length - 1),
    call = shape.calls[step]
  const fault = s.fault ?? -1
  const results = shapes.map((v) => simulate(v, fault))
  const result = results[index]
  const pick = (step) => change({ step })
  function set(patch) {
    const value = { ...shape, calls: shape.calls.map((c, i) => (i === step ? { ...c, ...patch } : c)) }
    change({ variants: { ...s.variants, [index]: { base: JSON.stringify(m.architecture[index]), value } } })
  }
  const mode = s.answer ?? 0
  const guarantee = s.guarantee ?? m.guarantee
  const qualify = results
    .map((r, i) => ({ i, r }))
    .filter(({ r }) => r.response !== 'Blocked' && (guarantee === 'pending' || r.response === 'Completed'))
    .sort((a, b) => a.r.ms - b.r.ms)
  const winner = qualify[0]
  const criterion =
    guarantee === 'open'
      ? 'Decide what the first response must mean.'
      : winner
        ? shapes[winner.i].title +
          ' has the shortest simulated wait among compatible replies. ' +
          (winner.r.final === 'Incomplete'
            ? 'Background work failed. Who owns recovery?'
            : 'Check ownership and retry behavior before choosing.')
        : 'Neither reply meets this promise under the selected failure.'
  function download() {
    const text = handoff({ shapes, guarantee, fault, question: s.question, spec: s.spec, revision })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(new Blob([text], { type: 'text/markdown' }))
    link.download = 'architect-brief.md'
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 4000)
  }
  const controls = (
    <div className="editCall" id="sequence-controls">
      <small>
        Step {step + 1} · {call.from} → {call.to}
      </small>
      <h3>{call.name}</h3>
      <label>
        Caller
        <select value={call.from} onChange={(e) => set({ from: e.target.value })}>
          {[...new Set(shape.calls.flatMap((c) => [c.from, c.to]))]
            .filter((n) => n !== call.to)
            .map((n) => (
              <option key={n}>{n}</option>
            ))}
        </select>
      </label>
      <label>
        Depends on
        <select value={call.after} onChange={(e) => set({ after: +e.target.value })}>
          <option value="0">Start independently</option>
          {shape.calls.slice(0, step).map((c, i) => (
            <option value={i + 1} key={i}>
              {i + 1} · {c.name}
            </option>
          ))}
        </select>
      </label>
      <Choices
        labels={['Synchronous', 'Asynchronous']}
        value={+call.async}
        onChange={(v) => set({ async: !!v })}
      />
      <Choices
        labels={['Optional', 'Required']}
        value={+call.required}
        onChange={(v) => set({ required: !!v })}
      />
      <label>
        <span>Grant for {call.from}</span>
        <select value={call.grant} onChange={(e) => set({ grant: e.target.value })}>
          <option value="scoped">Only {call.scope}</option>
          <option value="broad">All operations</option>
          <option value="none">None</option>
        </select>
      </label>
      <label>
        <span>Domain boundary</span>
        <select value={call.via} onChange={(e) => set({ via: e.target.value })}>
          <option value="contract">{call.to} contract</option>
          <option value="storage">Direct access to {call.to} storage</option>
        </select>
      </label>
      <button onClick={() => change({ fault: step === fault ? -1 : step })}>
        {step === fault ? 'Restore step' : 'Time out this step'}
      </button>
    </div>
  )
  const findings = (
    <div className="checks">
      <small>Pressure tests · {result.issues.length} prompts</small>
      {result.issues.map((t, i) => (
        <div className="entry" key={i}>
          <div>
            <b>
              {t.step} · {t.reason}
            </b>
            <p>{t.test}</p>
          </div>
          <button onClick={() => pick(t.step - 1)}>Inspect step {t.step}</button>
        </div>
      ))}
      {!result.issues.length && (
        <p>
          No flags from the current checks. Try widening a grant or making a required call depend on an
          optional one.
        </p>
      )}
      <p>
        {result.coupling} required destinations on the foreground path.{' '}
        {result.coupling > 2
          ? 'Which ones can change without a coordinated release?'
          : 'Which fact must be durable before acknowledging the request?'}
      </p>
    </div>
  )
  const compare = (
    <div className="shapes">
      {results.map((r, i) => (
        <button key={i} aria-pressed={i === index} onClick={() => change({ shape: i })}>
          <small>
            {i ? 'B' : 'A'} · {shapes[i].title}
          </small>
          <strong>
            {r.response} · {r.ms} ms
          </strong>
          <span>
            {r.final} · {r.coupling} required destinations
          </span>
        </button>
      ))}
    </div>
  )
  const ownership = (
    <details open={mode === 2}>
      <summary>Architect handoff · what decides the shape?</summary>
      <p>
        For each step, the destination is the proposed owner. Identify who can change the authoritative state
        and whether the caller knows private data structures. A message subscriber may own a different state
        than its publisher.
      </p>
      <p>
        Can the caller leave with work still pending? Who owns the final state? Does that owner have enough
        information to retry safely?
      </p>
      {results.map((r, i) => (
        <div key={i}>
          <h3>{shapes[i].title}</h3>
          <p>{shapes[i].reason}</p>
          <div className="table">
            <table>
              <thead>
                <tr>
                  <th>After</th>
                  <th>Owner</th>
                  <th>Capability</th>
                  <th>Completion</th>
                </tr>
              </thead>
              <tbody>
                {r.rows.map((row, j) => (
                  <tr key={j}>
                    <td>{row.after || 'Start'}</td>
                    <td>{row.to}</td>
                    <td>{row.scope}</td>
                    <td>{row.status === 'ok' ? row.end + ' ms' : row.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
      <p>
        Illustrative timing. Calls start after their named prerequisite, independent branches overlap, and a
        timeout takes 1 second. Required background work can still fail after acknowledgement. These prompts
        cannot establish production access controls or reliability.
      </p>
    </details>
  )
  return (
    <>
      <div className="sequenceTop">
        <div className="entry">
          <label>
            Failure at{' '}
            <select value={fault} onChange={(e) => change({ fault: +e.target.value })}>
              <option value="-1">None</option>
              {shape.calls.map((c, i) => (
                <option key={i} value={i}>
                  {i + 1} · {c.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="promise">
          <b>Reply</b>
          <Choices
            labels={['Still open', 'Confirmed result', 'Pending is OK']}
            value={['open', 'confirmed', 'pending'].indexOf(guarantee)}
            onChange={(i) => change({ guarantee: ['open', 'confirmed', 'pending'][i] })}
          />
        </div>
      </div>
      {compare}
      <p className="criterion">{guarantee === 'open' ? shape.reason : criterion}</p>
      {mode === 1 && findings}
      {mode === 2 && ownership}
      <div className="diagram">
        <div>
          <Chart result={result} step={step} pick={pick} />
          <p className="hint">
            Choose an arrow to edit it. Solid calls wait. Dashed arrows show replies or background calls as
            labeled. Both designs use the same failure step.
          </p>
        </div>
        {controls}
      </div>
      {mode !== 1 && findings}
      {mode !== 2 && ownership}
      <div className="options">
        <button onClick={() => change({ variants: {}, fault: -1, step: 2, guarantee: m.guarantee })}>
          Reset both designs
        </button>
        <button onClick={download}>Download architect brief ↓</button>
        <button
          className="primary"
          onClick={(e) => {
            window.lavish.queuePrompt('Workshop / Propose sequence edits', {
              element: e.currentTarget,
              queueKey: 'sequence',
              data: { key: revision, command: 'architecture', shapes, guarantee },
            })
            note('Sequence edits queued. Send in Conversation to create a proposal.')
          }}
        >
          Queue sequence edits
        </button>
      </div>
    </>
  )
}
