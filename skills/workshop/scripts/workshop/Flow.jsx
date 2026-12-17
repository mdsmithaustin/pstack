import React from 'react'
import { active, replay } from './model.mjs'
import { Choices } from './Labs.jsx'
const stencils = [
  ['Retry queue', 'What happens after the last retry?', ['Manual review', 'Dead letter queue']],
  ['Delivery event', 'How should a duplicate delivery be handled?', ['Ignore duplicate', 'Investigate']],
  ['Order record', 'Which version should a write accept?', ['Expected version', 'Latest version']],
  ['Access check', 'Who may request a recall?', ['Buyer only', 'Buyer and support']],
  ['Review state', 'Who clears the review?', ['Support', 'Warehouse']],
  ['Dead letter queue', 'Who owns failed messages?', ['Operations', 'Order team']],
]
export function Sketch({ s, change, renderView }) {
  const items = s.sketch || []
  const add = (i) => change({ sketch: [...items, { i, answer: null }] })
  return (
    <>
      <small>Build a proposal</small>
      <p>Add a step between receipt and restocking. The interview follows the objects you place.</p>
      <div className="options">
        {stencils.map(([name], i) => (
          <button
            key={i}
            draggable
            onDragStart={(e) => e.dataTransfer.setData('text/plain', String(i))}
            onClick={() => add(i)}
          >
            + {name}
          </button>
        ))}
      </div>
      <div
        className="routeBox"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault()
          const v = e.dataTransfer.getData('text/plain')
          if (/^[0-5]$/.test(v)) add(+v)
        }}
      >
        <strong>Receipt</strong> →{' '}
        {items.length
          ? items.map(({ i }, k) => (
              <React.Fragment key={k}>
                <strong>{stencils[i][0]}</strong> →{' '}
              </React.Fragment>
            ))
          : 'Drop a step here → '}
        <strong>Restock</strong>
      </div>
      {items.map(({ i, answer }, k) => (
        <article key={k}>
          <div className="entry">
            <h3>{stencils[i][1]}</h3>
            <button onClick={() => change({ sketch: items.filter((_, j) => j !== k) })}>Remove</button>
          </div>
          <Choices
            labels={stencils[i][2]}
            value={answer}
            onChange={(answer) => change({ sketch: items.map((o, j) => (j === k ? { i, answer } : o)) })}
          />
        </article>
      ))}
      {!!items.length && (
        <button
          className="primary"
          disabled={items.some((t) => t.answer == null)}
          onClick={(ev) =>
            window.lavish.queuePrompt(
              'Propose this change between receipt and restocking. ' +
                items
                  .map(
                    ({ i, answer }) => stencils[i][0] + ' / ' + stencils[i][1] + ' ' + stencils[i][2][answer],
                  )
                  .join(' → '),
              { element: ev.currentTarget, queueKey: 'sketch' },
            )
          }
        >
          Queue proposal for Conversation
        </button>
      )}
      <p>
        For a freehand edit, open the whiteboard below the diagram. Its library includes these six objects.
      </p>
      {renderView('Map')}
    </>
  )
}
export function Actors({ s, change, m, select, go }) {
  const actors = [...new Set(m.edges.map((e) => e.actor))]
  const role = actors.includes(s.actor) ? s.actor : m.returnsLab ? 'Warehouse' : actors[0],
    trail = s.trail || [],
    rows = replay(m, trail),
    state = rows.at(-1)?.to || m.start
  const buttons = [...new Set(m.edges.filter((e) => e.actor === role).map((e) => e.action))]
  const ready = active(m).edges.filter((e) => e.from === state)
  const perform = (action) => change({ trail: [...trail, { actor: role, action }] })
  return (
    <>
      <div className="routeBox">
        <strong>{m.start}</strong>
        {rows.map((r, i) =>
          r.allowed ? (
            <React.Fragment key={i}>
              → <strong>{r.to}</strong>
            </React.Fragment>
          ) : null,
        )}
      </div>
      <div className="split">
        <div>
          <small>Act as</small>
          <Choices
            labels={actors}
            value={actors.indexOf(role)}
            onChange={(i) => change({ actor: actors[i] })}
          />
          <article>
            <h3>
              {role} · {state}
            </h3>
            <p>
              {m.returnsLab &&
                {
                  Buyer: 'View order status and make requests.',
                  Warehouse: 'Handle the parcel and inventory.',
                  Carrier: 'Confirm handoff to the buyer.',
                  Support: 'Assist the buyer with cancellation.',
                }[role]}
            </p>
            <div className="options">
              {buttons
                .filter((a) => ready.some((e) => e.actor === role && e.action === a))
                .map((a) => (
                  <button key={a} className="primary" onClick={() => perform(a)}>
                    {a}
                  </button>
                ))}
            </div>
            <p>Next actor · {[...new Set(ready.map((e) => e.actor))].join(' or ') || 'End of path'}</p>
            <details>
              <summary>Try a blocked action</summary>
              <div className="options">
                {buttons
                  .filter((a) => !ready.some((e) => e.actor === role && e.action === a))
                  .map((a) => (
                    <button key={a} onClick={() => perform(a)}>
                      {a}
                    </button>
                  ))}
              </div>
            </details>
          </article>
          <div className="options">
            <button onClick={() => change({ trail: trail.slice(0, -1) })} disabled={!trail.length}>
              Undo
            </button>
            <button onClick={() => change({ trail: [] })}>Start over</button>
            <button onClick={() => go('Map')}>Full state diagram</button>
          </div>
        </div>
        <div>
          <small>Interview · {m.questions[0].id}</small>
          <h3>{m.questions[0].prompt}</h3>
          <Choices
            labels={m.questions[0].options}
            value={m.questions[0].answer}
            onChange={(v) => select(m.questions[0].id, v)}
          />
          <h3>Events under current rules</h3>
          {rows.length ? (
            rows
              .slice()
              .reverse()
              .map((r, i) => (
                <div className="event" key={i}>
                  {r.actor} · {r.action}
                  <br />
                  <b className={r.allowed ? 'pass' : 'fail'}>
                    {r.unresolved
                      ? 'Unresolved'
                      : r.allowed
                        ? r.event + ' · v' + r.version
                        : 'Denied · no write'}
                  </b>
                </div>
              ))
          ) : (
            <p>Try an action, then switch roles and trace the result.</p>
          )}
        </div>
      </div>
    </>
  )
}
