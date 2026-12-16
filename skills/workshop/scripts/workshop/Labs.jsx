import React, { useState } from 'react'
import {
  outcomes as names,
  condition,
  fields,
  fieldLabels,
  describe,
  candidates,
  distinguish,
  sample,
  probes,
} from './policy.mjs'
export function Choices({ labels, value, onChange }) {
  return (
    <div className="options">
      {labels.map((label, i) => (
        <button key={i} aria-pressed={value === i} onClick={() => onChange(i)}>
          {label}
        </button>
      ))}
    </div>
  )
}
export function Inputs({ x, setX }) {
  return (
    <div className="inputs">
      <label>
        Days after delivery <b>{x.day}</b>
        <input
          type="range"
          min="0"
          max="90"
          value={x.day}
          onChange={(e) => setX({ ...x, day: +e.target.value })}
        />
      </label>
      <Choices labels={condition} value={x.item} onChange={(item) => setX({ ...x, item })} />
    </div>
  )
}
function Edit({ p, set }) {
  return (
    <div className="edits">
      {fields.map((k, i) => (
        <label key={k}>
          {fieldLabels[i]}
          {i === 0 || i === 3 ? (
            <select value={p[k]} onChange={(e) => set({ ...p, [k]: +e.target.value })}>
              {names.map((n, j) => (
                <option key={j} value={j}>
                  {n}
                </option>
              ))}
            </select>
          ) : (
            <input
              type="number"
              min="1"
              max={i === 1 ? 75 : 89}
              value={p[k]}
              onChange={(e) => {
                const v = Math.min(+e.target.max, Math.max(1, Math.round(+e.target.value)))
                set({
                  ...p,
                  [k]: v,
                  ...(i === 1
                    ? { finalWindow: Math.max(p.finalWindow, v) }
                    : { returnWindow: Math.min(p.returnWindow, v) }),
                })
              }}
            />
          )}
        </label>
      ))}
    </div>
  )
}
function diff(p, c) {
  return (
    fields
      .flatMap((k, i) =>
        p[k] === c[k] ? [] : [fieldLabels[i] + ' → ' + ([0, 3].includes(i) ? names[c[k]] : 'day ' + c[k])],
      )
      .join(' · ') || 'Current choices'
  )
}
export function Trace({ p, x, explain, exp, m, go, apply }) {
  const v = explain(p, x)
  return (
    <div>
      <small>Calculation · {describe(x)}</small>
      <h2>{names[v.remedy]}</h2>
      <ol className="trace">
        <li>
          <b>Item condition → {names[v.conditionLimit]}</b>
          <p>
            {x.item === 1
              ? 'Q4 limits an opened and undamaged return.'
              : x.item >= 2
                ? 'Damage takes priority over the opened flag.'
                : 'The item is sealed.'}
          </p>
        </li>
        <li>
          <b>Time window → {names[v.timeLimit]}</b>
          <p>
            Day {x.day} falls{' '}
            {x.day <= p.returnWindow
              ? 'in the standard window'
              : x.day <= p.finalWindow
                ? 'in the late window'
                : 'after the final cutoff'}
            . The cutoffs are days {p.returnWindow} and {p.finalWindow}.
          </p>
        </li>
        <li>
          <b>Result → {names[v.remedy]}</b>
          <p>{v.reason}. The more restrictive of the two limits wins.</p>
        </li>
      </ol>
      <details>
        <summary>Source formulas & interview rationale</summary>
        <p>{m.questions.find((q) => q.id === 'Q4').why}</p>
        {exp.formulas
          .filter((f) => ['timeLimit', 'conditionLimit', 'remedy', 'expired', 'late'].includes(f.name))
          .map((f) => (
            <pre key={f.name}>
              {f.name} = {f.expression}
            </pre>
          ))}
        <p>Deadlines are experimental assumptions. The interview owns Q4.</p>
      </details>
      <Edit p={p} set={apply} />
      <button onClick={() => go('solve')}>Find another outcome →</button>
    </div>
  )
}
export function Solve({ p, x, quote, apply }) {
  const [goal, set] = useState(2)
  const matches = candidates(p, x).filter((c) => quote(c, x) === goal)
  const cost = (c) => fields.filter((k) => p[k] !== c[k]).length
  const best = matches.filter((c) => cost(c) === cost(matches[0]))
  return (
    <>
      <h3>What do you want the buyer to receive?</h3>
      <Choices labels={names} value={goal} onChange={set} />
      <p>
        {best.length
          ? 'Fewest changes across the tested cutoffs and remedies · ' + cost(best[0])
          : 'No match within the tested limits. The latest final day is 89.'}
      </p>
      {best.slice(0, 4).map((c, i) => (
        <div className="entry" key={i}>
          <div>
            <b>{diff(p, c)}</b>
            <p>
              {sample.filter((s) => quote(p, s) !== quote(c, s)).length} of {sample.length} sample orders also
              change.
            </p>
          </div>
          <button onClick={() => apply(c)}>Try it</button>
        </div>
      ))}
    </>
  )
}
export function Compare({ p, x, setX, quote, apply, s, change }) {
  const options = s.forks || [
    { ...p, latePolicy: 0 },
    { ...p, latePolicy: 2 },
  ]
  const group = [p, ...options]
  const witness = distinguish(group, quote)
  return (
    <>
      <div className="three">
        {group.map((c, i) => (
          <article key={i}>
            <small>{['Current', 'Alternative A', 'Alternative B'][i]}</small>
            <h2>{names[quote(c, x)]}</h2>
            <Edit
              p={c}
              set={(v) => (i ? change({ forks: options.map((o, j) => (j === i - 1 ? v : o)) }) : apply(v))}
            />
            {i > 0 && (
              <button
                onClick={() => {
                  change({ forks: options })
                  apply(c)
                }}
              >
                Try {i === 1 ? 'A' : 'B'} as current
              </button>
            )}
          </article>
        ))}
      </div>
      <div className="entry">
        {witness ? (
          <>
            <span>Earliest disagreement · {describe(witness)}</span>
            <button onClick={() => setX(witness)}>Jump to difference</button>
          </>
        ) : (
          'All three agree on days 0–90 for all four conditions.'
        )}
        <button onClick={() => change({ forks: null })}>Reset alternatives</button>
      </div>
    </>
  )
}
export function Teach({ p, x, setX, quote, apply, s, change }) {
  const list = s.lessons || []
  const pool = candidates(p, { day: 30 }).filter((c) => list.every((l) => quote(c, l) === l.result))
  const test = distinguish(pool, quote, list)
  return (
    <>
      <h3>What should happen on this order?</h3>
      <Choices
        labels={names}
        value={list.find((l) => l.day === x.day && l.item === x.item)?.result}
        onChange={(result) =>
          change({ lessons: [...list.filter((l) => l.day !== x.day || l.item !== x.item), { ...x, result }] })
        }
      />
      {list.map((l, i) => (
        <div className="entry" key={i}>
          {describe(l)} → {names[l.result]}
          <button onClick={() => change({ lessons: list.filter((t) => t !== l) })}>Remove</button>
        </div>
      ))}
      <div className="tint">
        <small>{pool.length} matching policies</small>
        <h3>
          {pool.length ? diff(p, pool[0]) : 'No tested policy fits. Check the labels or ask for a new rule.'}
        </h3>
        <p>
          Search uses 14, 30, 45 and current standard days, with 45, 60, 89 and current final days. The
          closest fit appears first.
        </p>
        <div className="options">
          {test && <button onClick={() => setX(test)}>Ask next · {describe(test)}</button>}
          {list.length > 0 && pool.length > 0 && (
            <button className="primary" onClick={() => apply(pool[0])}>
              Preview closest fit
            </button>
          )}
        </div>
      </div>
    </>
  )
}
export function Break({ p, x, setX, quote, s, change }) {
  const keep = s.tests || [],
    cases = probes(p)
  const jumps = cases.filter((o) => o.day && quote(p, o) !== quote(p, { ...o, day: o.day - 1 }))
  const [wanted, set] = useState(2)
  return (
    <>
      <h3>
        {cases.length} boundary probes · {jumps.length} changes within one day
      </h3>
      <p>Challenge the rule that a one-day delay should preserve the remedy. Choose a counterexample.</p>
      <div className="options">
        {jumps.map((o) => (
          <button key={describe(o)} onClick={() => setX(o)}>
            {describe(o)} · {names[quote(p, { ...o, day: o.day - 1 })]} → {names[quote(p, o)]}
          </button>
        ))}
      </div>
      <h3>Expected outcome for {describe(x)}</h3>
      <Choices labels={names} value={wanted} onChange={set} />
      <button
        className="primary"
        onClick={() =>
          change({ tests: [...keep.filter((c) => describe(c) !== describe(x)), { ...x, result: wanted }] })
        }
      >
        Save regression example
      </button>
      {keep.map((o, i) => (
        <div className="entry" key={i}>
          <b>
            {quote(p, o) === o.result ? 'Pass' : 'Mismatch'} · {describe(o)}
          </b>{' '}
          Expected {names[o.result]} · now {names[quote(p, o)]}
          <button onClick={() => change({ tests: keep.filter((t) => t !== o) })}>Remove</button>
        </div>
      ))}
    </>
  )
}
export function Evidence({ p, quote, setX, s, change }) {
  const rows = s.evidence || sample
  const [error, warn] = useState('')
  function load(text) {
    try {
      const lines = text.trim().split(/\r?\n/)
      if (lines.shift().trim() !== 'day,item,actual' || !lines.length || lines.length > 500) throw Error()
      const evidence = lines.map((l) => {
        const [a, b, c, ...extra] = l.split(',').map((k) => k.trim())
        if (extra.length || !/^\d+$/.test(a) || +a > 90 || !condition.includes(b) || !names.includes(c))
          throw Error()
        return { day: +a, item: condition.indexOf(b), actual: names.indexOf(c) }
      })
      change({ evidence })
      warn('')
    } catch {
      warn('Check the header, day (0–90), condition and result. Use 1–500 rows.')
    }
  }
  return (
    <>
      <small>{s.evidence ? 'Local CSV · supplied outcomes' : 'Synthetic fixture · 10 orders'}</small>
      <h2>
        {rows.filter((r) => r.actual !== quote(p, r)).length} of {rows.length} outcomes disagree
      </h2>
      <details>
        <summary>Compare a sanitized CSV</summary>
        <p>
          Local only. Use Sealed, Opened, Damaged or Opened + damaged. Results are Decline, Store credit or
          Refund.
        </p>
        <pre>day,item,actual{'\n'}35,Sealed,Refund</pre>
        <input
          aria-label="Choose sanitized CSV"
          type="file"
          accept=".csv"
          onChange={async (e) => {
            const f = e.target.files[0]
            if (f) load(f.size > 50000 ? '' : await f.text())
          }}
        />
        <button
          onClick={() => {
            change({ evidence: null })
            warn('')
          }}
        >
          Use fixture
        </button>
        {error && <p>{error}</p>}
      </details>
      <div className="table">
        <table>
          <thead>
            <tr>
              <th>Example</th>
              <th>Recorded</th>
              <th>Proposed</th>
              <th>Why</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((o, i) => (
              <tr key={i} className={o.actual !== quote(p, o) ? 'different' : ''}>
                <td>
                  <button onClick={() => setX(o)}>{describe(o)}</button>
                </td>
                <td>{names[o.actual]}</td>
                <td>{names[quote(p, o)]}</td>
                <td>
                  {o.day > p.finalWindow
                    ? 'Cutoff'
                    : o.item === 1
                      ? 'Opened rule' + (o.day > p.returnWindow ? ' + time' : '')
                      : o.day > p.returnWindow
                        ? 'Late rule'
                        : 'Standard'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}
export function Predict({ p, quote, setX, baseline, s, change, go }) {
  const round = s.round
  const [votes, vote] = useState([])
  function start() {
    const cases = probes(p).filter(
      (x) => !(s.tests || []).concat(s.lessons || []).some((t) => describe(t) === describe(x)),
    )
    const pool = cases.length >= 3 ? cases : probes(p)
    const picks = Array.from({ length: 3 }, () => pool.splice(Math.floor(Math.random() * pool.length), 1)[0])
    change({
      round: {
        cases: picks,
        proposed: picks.map((x) => quote(p, x)),
        prior: picks.map((x) => baseline.quote(baseline.policy, x)),
      },
    })
    vote([])
  }
  if (!round)
    return (
      <>
        <p>
          Two people take turns on this device. Each predicts three boundary cases before seeing the model or
          each other’s answers. Both design versions are frozen at the start.
        </p>
        <button className="primary" onClick={start}>
          Deal three cases
        </button>
      </>
    )
  const { cases, a, b, prior, proposed } = round
  const matches = (i) => a[i] === b[i] && b[i] === proposed[i]
  return (
    <>
      <h3>
        {b
          ? cases.filter((_, i) => matches(i)).length + ' of 3 agree with the proposed rule'
          : a
            ? 'Reviewer B · make your own predictions'
            : 'Reviewer A · predict each outcome'}
      </h3>
      {cases.map((o, i) => (
        <article key={i}>
          <b>{describe(o)}</b>
          {!b ? (
            <Choices
              labels={names}
              value={votes[i]}
              onChange={(v) => vote((old) => Object.assign([...old], { [i]: v }))}
            />
          ) : (
            <>
              <p>
                Reviewer A · {names[a[i]]} / Reviewer B · {names[b[i]]}
              </p>
              <p>
                Starting design · {names[prior[i]]} / Proposal · {names[proposed[i]]}
              </p>
              {!matches(i) && (
                <button
                  onClick={() => {
                    setX(o)
                    go('why')
                  }}
                >
                  Reopen this decision →
                </button>
              )}
            </>
          )}
        </article>
      ))}
      <div className="options">
        {!b && (
          <button
            className="primary"
            disabled={!cases.every((_, i) => Number.isInteger(votes[i]))}
            onClick={() => {
              change({ round: { ...round, [a ? 'b' : 'a']: votes } })
              vote([])
            }}
          >
            {a ? 'Reveal answers' : 'Hide answers & pass device'}
          </button>
        )}
        <button onClick={start}>New round</button>
      </div>
    </>
  )
}
export function Phone({ x, p, quote, setX, s, change, go, apply }) {
  const remedy = quote(p, x),
    key = JSON.stringify([x.day, x.item, p, remedy]),
    sent = key === s.sent
  return (
    <div className="split">
      <div className="stage">
        <div className="phone">
          <div className="statusLine">
            9:41 <span>▴ ◉ ▰</span>
          </div>
          <div className="mobileTitle">Return an item</div>
          <div className="product">
            <svg viewBox="0 0 78 86" width="70" aria-label="Amber weekend bag">
              <rect width="78" height="86" rx="12" fill="#f0e8dc" />
              <path d="M21 35 Q21 6 36 11 Q51 14 50 34" fill="none" stroke="#8a4123" strokeWidth="4" />
              <path d="M11 32 L61 29 L69 68 Q44 78 9 69Z" fill="#be5d27" />
              <path d="M14 33 L57 35 L53 71 L11 69Z" fill="#df803f" />
              <path d="M26 29L25 71 M44 29L45 71" stroke="#8b4325" strokeWidth="4" />
              <path d="M14 37L55 38" stroke="#70361b" strokeWidth="2" />
            </svg>
            <div>
              <b>Weekender</b>
              <div>Clay · $128.00</div>
              <div>Delivered {x.day}d ago</div>
            </div>
          </div>
          {['Opened', 'Arrived damaged'].map((t, i) => (
            <button
              className="switch"
              key={i}
              role="switch"
              aria-checked={!!(x.item & (1 << i))}
              onClick={() => setX({ ...x, item: x.item ^ (1 << i) })}
            >
              {t}
              <span />
            </button>
          ))}
          <div className="receipt">
            <small>{sent ? 'Request received' : 'Available today'}</small>
            <b>
              {sent
                ? 'We’ll email your label'
                : ['Outside policy', '$128 store credit', '$128 refund'][remedy]}
            </b>
          </div>
          <button className="primary" disabled={sent || !remedy} onClick={() => change({ sent: key })}>
            {sent ? 'Requested ✓' : remedy ? 'Request return' : 'Return unavailable'}
          </button>
        </div>
      </div>
      <div className="inspector">
        <small>Try the buyer’s experience</small>
        <h2>When should the offer change?</h2>
        <Inputs x={x} setX={setX} />
        <div className="options">
          {[p.returnWindow, p.returnWindow + 1, p.finalWindow + 1].map((day, i) => (
            <button key={i} onClick={() => setX({ ...x, day })}>
              Day {day}
            </button>
          ))}
        </div>
        <div className="tint">
          <small>Interview · Q4</small>
          <h3>Opened, undamaged items</h3>
          <Choices
            labels={names}
            value={p.openedRule}
            onChange={(openedRule) => apply({ ...p, openedRule })}
          />
        </div>
        <button className="link" onClick={() => go('why')}>
          Why {names[remedy].toLowerCase()}? →
        </button>
      </div>
    </div>
  )
}
export function Contract({ p, x, quote, s, change }) {
  const mode = s.contract ?? 0,
    result = quote(p, x)
  const old = result === 2
  const obj = { remedy: ['decline', 'credit', 'refund'][result], amount: result ? 128 : 0 }
  const response = mode === 0 ? obj : mode === 1 ? { ...obj, refundable: old } : old
  const legacy = typeof response === 'boolean' || typeof response.refundable === 'boolean'
  const modern = typeof response.remedy === 'string'
  return (
    <div className="split">
      <div>
        <small>Shared package · proposal</small>
        <h2>quoteReturn()</h2>
        <Choices
          labels={['Object', 'Add legacy field', 'Boolean']}
          value={mode}
          onChange={(contract) => change({ contract })}
        />
        <pre className="code">
          {'quoteReturn(' +
            JSON.stringify({ day: x.day, opened: !!(x.item % 2), damaged: x.item >= 2 }, null, 2) +
            ')\n\n// Result\n' +
            JSON.stringify(response, null, 2)}
        </pre>
      </div>
      <div>
        <small>Consumer checks</small>
        {[
          ['Storefront v1', legacy, old ? 'Refund' : 'No refund', 'Needs a boolean or refundable field.'],
          ['Mobile v2', modern, names[result], 'Needs a remedy and amount.'],
        ].map(([t, ok, value, reason]) => (
          <article key={t}>
            <h3>{t}</h3>
            <b className={ok ? 'pass' : 'fail'}>{ok ? 'Pass · ' + value : 'Incompatible'}</b>
            <p>{reason}</p>
          </article>
        ))}
        <p>These are simulated client contracts. A boolean cannot distinguish a credit from a rejection.</p>
      </div>
    </div>
  )
}
