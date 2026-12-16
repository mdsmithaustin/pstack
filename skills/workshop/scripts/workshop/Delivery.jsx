import React, { useEffect, useRef, useState } from 'react'
import { deliveryTrace, deliveryBrief, seedDelivery } from './delivery.mjs'

const ink = '#193434',
  call = '#2461b1',
  response = '#047565',
  error = '#ac4324',
  paper = '#ffffff'
const action = (run, label) => ({
  role: 'button',
  tabIndex: 0,
  'aria-label': label,
  onClick: run,
  onKeyDown: (e) => {
    if (['Enter', ' '].includes(e.key)) {
      e.preventDefault()
      run()
    }
  },
})
function Diagram({ d, trace, fold, toggle, inspect, selected, clock }) {
  const host = useRef(null)
  const [w, size] = useState(660)
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => size(Math.max(270, Math.floor(entry.contentRect.width))))
    observer.observe(host.current)
    return () => observer.disconnect()
  }, [])
  const lane = w / 4,
    x = (i) => (i + 0.5) * lane,
    font = w < 470 ? 11 : 13
  let y = 37,
    hidden = null,
    background = null
  const frames = [],
    bars = [],
    rows = [],
    starts = new Map(),
    stack = []
  function label(cx, cy, text, color = ink, bold = false, max = w - 6, back = null) {
    const width = Math.min(max, text.length * font * 0.59 + 10)
    cx = Math.min(w - width / 2 - 2, Math.max(width / 2 + 2, cx))
    return (
      <g>
        {back && <rect x={cx - width / 2} y={cy - font} width={width} height={font + 5} rx="4" fill={back} />}
        <text
          x={cx}
          y={cy}
          fontSize={font}
          fontWeight={bold ? 630 : 500}
          fill={color}
          textLength={text.length * font * 0.57 > max - 4 ? max - 4 : undefined}
          lengthAdjust="spacingAndGlyphs"
        >
          {text}
        </text>
      </g>
    )
  }
  function bar(i, top, end) {
    bars.push(
      <rect
        key={bars.length}
        x={x(i) - 4}
        y={top}
        width="8"
        height={Math.max(3, end - top)}
        rx="2"
        fill="#8fafe0"
      />,
    )
  }
  for (const [i, e] of trace.events.entries()) {
    if (hidden) {
      if (e.type === 'close' && e.group === hidden) hidden = null
      continue
    }
    if (e.type === 'open') {
      const l = x(1) - lane * 0.26 + stack.length * 9,
        r = w - 5 - stack.length * 9
      const top = y + 10
      const closed = !!fold[e.group]
      const box = { top, l, r }
      const title = closed ? 'Expand ' : 'Collapse '
      y += 37
      const summary =
        e.group === 'warehouse'
          ? trace.missing
            ? 'Missing'
            : 'Received'
          : trace.unresolved
            ? 'Unresolved'
            : 'Sent'
      rows.push(
        <g key={i} className="traceHit" {...action(() => toggle(e.group), title + e.text)}>
          <rect x={l} y={top} width={r - l} height="26" rx="6" fill={closed ? '#e3ebfa' : '#edf3fc'} />
          {label(
            (l + r) / 2,
            top + 17,
            (closed ? '▸ ' : '▾ ') + e.text + (closed ? ' · ' + summary : ''),
            ink,
            true,
            r - l,
          )}
        </g>,
      )
      if (closed) {
        hidden = e.group
        y += 5
      } else stack.push(box)
    } else if (e.type === 'close') {
      const { top, l, r } = stack.pop()
      y += 11
      frames.push(
        <rect
          key={i}
          x={l}
          width={r - l}
          y={top}
          height={y - top}
          fill="#edf3fc"
          fillOpacity=".68"
          stroke="#d6e2f1"
          rx="8"
        />,
      )
    } else if (e.type === 'note' || e.type === 'timeout' || e.type === 'async') {
      y += 34
      if (e.type === 'timeout') bar(e.from, starts.get(e.id), y - 12)
      if (e.type === 'async') background = y
      const bad = e.type === 'timeout'
      rows.push(
        <g key={i}>
          {label(
            w * 0.62,
            y - 6,
            e.type === 'async' ? '↳ ' + d.actors[1] + ' worker starts' : e.text,
            bad ? error : ink,
            true,
            w * 0.7,
            bad ? '#ffeada' : '#d9efe8',
          )}
        </g>,
      )
    } else {
      y += 34
      const reply = e.type === 'reply',
        dir = Math.sign(e.to - e.from)
      const a = x(e.from) + dir * 5,
        b = x(e.to) - dir * 5
      const color = reply ? response : call
      if (reply) bar(e.from, starts.get(e.id), y)
      else starts.set(e.id, y)
      const focus = selected === e.id
      const text = e.text + (clock ? ' · ' + e.at + ' ms' : '')
      const active = () => inspect({ ...e, detail: d.actors[e.from] + ' → ' + d.actors[e.to] })
      rows.push(
        <g key={i} className="traceHit" {...action(active, (reply ? 'Reply ' : 'Call ') + e.id + ' ' + text)}>
          <title>
            {d.actors[e.from]} → {d.actors[e.to]} · {text} · {e.at} ms
          </title>
          <rect
            x={0}
            y={y - 26}
            width={w}
            height="32"
            rx="5"
            fill={focus ? '#fcf0d1' : 'transparent'}
            fillOpacity=".72"
          />
          {label((a + b) / 2, y - 7, text, ink, focus, w * 0.87, focus ? '#fcf0d1' : paper)}
          <path
            d={'M' + a + ' ' + y + 'H' + b}
            stroke={color}
            strokeWidth="1.9"
            strokeDasharray={reply ? '5 4' : undefined}
          />
          <path
            d={
              'M' + (b - dir * 7) + ' ' + (y - 4) + ' L' + b + ' ' + y + ' L' + (b - dir * 7) + ' ' + (y + 4)
            }
            fill={reply ? 'none' : color}
            stroke={color}
            strokeWidth="1.65"
          />
        </g>,
      )
    }
  }
  if (background) bar(1, background, y)
  const h = y + 15
  return (
    <div ref={host} className="deliveryPlot">
      <svg
        aria-label="Delivery requests and replies"
        role="group"
        style={{ display: 'block', textAnchor: 'middle' }}
        width="100%"
        height={h}
        viewBox={'0 0 ' + w + ' ' + h}
      >
        {frames}
        {d.actors.map((name, i) => (
          <g key={i}>
            <path d={'M' + x(i) + ' 32 V' + h} stroke="#98b0bc" strokeDasharray="3 4" />
            <rect
              x={i * lane + 2}
              y="3"
              width={lane - 4}
              height="30"
              rx="5"
              fill={i === 1 ? '#cfdef5' : '#e9f0fa'}
            />
            {label(x(i), 23, name, ink, true, lane - 6)}
          </g>
        ))}
        {bars}
        {rows}
      </svg>
      <div className="traceKey">
        <span style={{ color: call }}>━━▶ Call</span>
        <span style={{ color: response }}>┄┄▷ Reply</span>
        <span>▌ Active operation</span>
        <label>
          <input type="checkbox" checked={!!clock} onChange={() => toggle('clock')} /> Times
        </label>
      </div>
    </div>
  )
}

function Select({ label, value, options, edit }) {
  return (
    <label>
      {label}
      <select value={value} onChange={(e) => edit(e.target.value)}>
        {options.map(([v, text]) => (
          <option value={v} key={v}>
            {text}
          </option>
        ))}
      </select>
    </label>
  )
}
export function Delivery({ s, m, change, revision, note }) {
  const source = m.delivery || seedDelivery
  const base = JSON.stringify(source)
  const d = s.delivery?.base === base ? s.delivery.value : source
  const trace = deliveryTrace(d)
  const [selection, inspect] = useState(null)
  const [fold, setFold] = useState({})
  const toggle = (key) => setFold({ ...fold, [key]: !fold[key] })
  const patch = (edit) => {
    change({ delivery: { base, value: { ...d, ...edit } } })
    inspect(null)
  }
  const count = (label, key, values) => (
    <Select
      label={label}
      value={d[key]}
      options={values.map((i) => [i, i])}
      edit={(v) => patch({ [key]: +v })}
    />
  )
  const selected =
    selection &&
    trace.events.find((e) => e.id === selection.id && e.type === selection.type && e.text === selection.text)
  const mode = s.answer ?? 0
  const compare = deliveryTrace({ ...d, policy: d.policy === 'queue' ? 'wait' : 'queue' })
  const checks = (
    <div className="checks">
      <small>Pressure tests</small>
      <p>
        {d.policy === 'queue'
          ? 'What makes the notification job durable before Orders replies?'
          : 'Should a slow notification hold the delivery result open?'}
      </p>
      <p>
        {d.required
          ? 'Who reconciles a required notification after a lost reply?'
          : 'Why would an optional notice need to delay verification?'}
      </p>
      <p>
        {d.parallel
          ? 'Can checks join safely if a parcel changes while we read it?'
          : 'Which parcel checks can overlap without changing the answer?'}
      </p>
      <p>Can Orders read just the receipt for this parcel, without access to the entire warehouse record?</p>
    </div>
  )
  const owners = (
    <div className="checks">
      <small>Ownership</small>
      <p>
        {d.actors[1]} owns the reply to {d.actors[0]}. {d.actors[2]} owns proof of receipt. {d.actors[3]} owns
        the notification result.
      </p>
      <p>
        Keep the same message ID on retry. A timeout leaves delivery unknown. A cancellation request cannot
        recall a delivered message.
      </p>
    </div>
  )
  function download() {
    const text = [
      '# Interactive Workshop',
      s.question,
      'Draft · ' + revision,
      deliveryBrief(d),
      deliveryBrief({ ...d, policy: d.policy === 'queue' ? 'wait' : 'queue' }),
      'Proposed behavior only.',
    ].join('\n\n')
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([text], { type: 'text/markdown' }))
    a.download = 'delivery-sequence.md'
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 3000)
  }
  return (
    <div className="deliveryLab">
      <div className="deliveryInputs">
        <Select
          label="Notification policy"
          value={d.policy}
          edit={(policy) => patch({ policy })}
          options={[
            ['wait', 'Wait for Notify'],
            ['queue', 'Queue and reply'],
          ]}
        />
        <Select
          label="Simulated outcome"
          value={d.fault}
          edit={(fault) => {
            setFold({ ...fold, warehouse: false, notify: false, retry: false })
            patch({ fault })
          }}
          options={[
            ['ok', 'All calls succeed'],
            ['timeout', 'Notify times out'],
            ['once', 'First attempt times out'],
            ['missing', 'Receipt missing'],
          ]}
        />
      </div>
      {mode === 1 && checks}
      {mode === 2 && owners}
      <div className="deliveryBody">
        <div>
          <Diagram
            d={d}
            trace={trace}
            fold={fold}
            toggle={toggle}
            inspect={inspect}
            selected={selected?.id}
            clock={fold.clock}
          />
          <div className="deliveryResult" aria-live="polite">
            <b>
              {d.actors[0]} gets “{trace.response}” at {trace.released} ms
            </b>
            <p>{trace.outcome}</p>
            <span>
              Simulation ends at {trace.finished} ms ·{' '}
              {d.policy === 'queue' ? 'Wait for Notify' : 'Queue and reply'} would reply at {compare.released}{' '}
              ms.
            </span>
          </div>
          {selected && (
            <div className="pairInfo">
              <button onClick={() => inspect(null)}>Close</button>
              <b>
                {selection.detail} · {selected.at} ms
              </b>
              <p>
                {trace.events
                  .filter((e) => e.id === selected.id)
                  .map((e) => e.text)
                  .join(' → ')}{' '}
                · Pair {selected.id}
              </p>
            </div>
          )}
        </div>
        <div className="deliverySide">
          <h3>Replay the sequence</h3>
          <div className="deliveryFields">
            {count('Parcels', 'parcels', [1, 2, 3, 4])}
            {count('Recipients', 'recipients', [1, 2, 3, 4])}
            <Select
              label="Parcel checks"
              value={+d.parallel}
              options={[
                [0, 'In order'],
                [1, 'Parallel + join'],
              ]}
              edit={(v) => patch({ parallel: !!+v, parcels: +v ? Math.max(d.parcels, 2) : d.parcels })}
            />
            {count('Retries per notice', 'retries', [0, 1, 2, 3])}
            <Select
              label="After last timeout"
              value={d.recovery}
              options={[
                ['review', 'Reconcile'],
                ['cancel', 'Request cancellation'],
              ]}
              edit={(recovery) => patch({ recovery })}
            />
            <Select
              label="Notification"
              value={+d.required}
              options={[
                [1, 'Required'],
                [0, 'Optional'],
              ]}
              edit={(v) => patch({ required: !!+v })}
            />
          </div>
          <p className="hint">Select a request or reply to see its pair. Select a loop heading to fold it.</p>
          <details>
            <summary>How the simulation works</summary>
            <p>
              In parallel, parcel branches share a start time and join after the slowest one. Turn on Times to
              see each branch’s clock. A missing receipt affects the last parcel.
            </p>
            <p>
              Timeouts affect the first recipient. Each deadline is 1 second. Retries reuse the same message
              ID. The queue assumes durable storage and no scheduling delay. A required queued notice still
              needs recovery after a failure.
            </p>
          </details>
        </div>
      </div>
      {mode === 0 && (
        <details>
          <summary>Pressure tests and ownership</summary>
          {checks}
          {owners}
        </details>
      )}
      <div className="options">
        <button
          onClick={() => {
            change({ delivery: null })
            setFold({})
            inspect(null)
          }}
        >
          Reset sequence
        </button>
        <button onClick={download}>Download architect brief ↓</button>
        <button
          className="primary"
          onClick={(e) => {
            window.lavish.queuePrompt('Workshop / Propose delivery sequence', {
              element: e.currentTarget,
              queueKey: 'delivery',
              sendNow: true,
              data: { key: revision, command: 'delivery', delivery: d },
            })
            note('Sent the delivery sequence for review.')
          }}
        >
          Propose sequence edits
        </button>
      </div>
    </div>
  )
}
