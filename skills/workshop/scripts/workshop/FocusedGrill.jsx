import React, { useRef, useState } from 'react'

function Challenge({ reply }) {
  const [full, expand] = useState(false)
  const text = reply.summary.trim()
  const long = text.length > 280
  const followUp = text.match(/\bFollow-up:\s*([^\n]{1,280}\?)$/i)?.[1]
  const excerpt = followUp || text.slice(0, 210).replace(/\s+\S*$/, '') + '…'
  return (
    <div className="grill-answer">
      <small>{long && !full && followUp ? 'Agent question' : 'Agent'}</small>
      <p>{full || !long ? text : excerpt}</p>
      {long && (
        <button className="quiet" aria-expanded={full} onClick={() => expand(!full)}>
          {full ? 'Show less' : 'Read full reply'}
        </button>
      )}
    </div>
  )
}

export function FocusedGrill({ value, update, question, notes, data, locked, moved, record, back }) {
  const [message, type] = useState('')
  const [included, include] = useState([])
  const [recording, setRecording] = useState(!!value.replaces)
  const heading = useRef()
  const scope = 'Scope · ' + JSON.stringify(value.topic)
  const replies = data.rounds.filter(
    (r) => r.question === question.id && r.grillPrompt?.split('\n')[1] === scope,
  )
  const last = replies.at(-1)
  const concerns = notes.filter((n) => n.question === question.id && n.disposition !== 'Addressed')
  const patch = (fields) => update({ ...value, ...fields })
  function switchMode(next) {
    setRecording(next)
    heading.current.closest('dialog').scrollTo(0, 0)
    heading.current.focus({ preventScroll: true })
  }
  const field = (key, label, rows = 2) => (
    <label>
      {label}
      <textarea
        rows={rows}
        maxLength={800}
        value={value[key]}
        onChange={(e) => patch({ [key]: e.target.value })}
      />
    </label>
  )
  function send(e) {
    const evidence = concerns
      .filter((n) => included.includes(n.id))
      .map((n) => n.disposition + ' · ' + n.text)
    const text = [
      'Focused grill · ' + question.id,
      scope,
      message.trim() || 'Test this point with one concrete exception. What must I decide?',
      ...evidence.map((t) => 'Quoted evidence · ' + JSON.stringify(t)),
    ].join('\n')
    window.lavish.queuePrompt(text, { element: e.currentTarget, sendNow: true })
    type('')
    include([])
  }
  return (
    <div className="focus-grill">
      <div className="scope-row">
        <small>
          {question.id} · Draft v{data.n}
        </small>
        {value.origin && (
          <a href={value.origin} target="_blank" rel="noreferrer">
            Source in Figma ↗
          </a>
        )}
      </div>
      <h3 ref={heading} tabIndex={-1}>
        {question.prompt}
      </h3>
      {value.topic !== question.prompt && (!last || value.topic.length <= 110) && (
        <p className="scope-text">{value.topic}</p>
      )}
      <details className="scope-details">
        <summary>{last ? 'Review context and discussion' : 'Review or change focus'}</summary>
        <p>{question.situation || question.why}</p>
        {field('topic', 'What should we look at more closely?', 3)}
        {replies.map((r) => (
          <div className="grill-history" key={r.id}>
            <p>
              <b>You</b> · {r.grillPrompt.split('\n').slice(2).join('\n')}
            </p>
            <p>
              <b>Agent</b> · {r.summary}
            </p>
          </div>
        ))}
      </details>
      {!recording ? (
        <>
          <div aria-live="polite">{last && <Challenge key={last.id} reply={last} />}</div>
          <label>
            {last ? 'Your reply' : 'What should the agent challenge?'}
            <textarea
              aria-label="Follow-up for this grill"
              value={message}
              rows={2}
              maxLength={800}
              onChange={(e) => type(e.target.value)}
              placeholder={
                last
                  ? 'Answer or ask a follow-up…'
                  : 'Leave blank for a counterexample, or ask your own question…'
              }
            />
          </label>
          {concerns.length > 0 && (
            <details>
              <summary>
                Include team notes{included.length > 0 && ' · ' + included.length + ' selected'}
              </summary>
              {concerns.map((n) => (
                <label key={n.id}>
                  <input
                    type="checkbox"
                    checked={included.includes(n.id)}
                    onChange={(e) =>
                      include(e.target.checked ? [...included, n.id] : included.filter((id) => id !== n.id))
                    }
                  />{' '}
                  {n.disposition} · {n.text}
                </label>
              ))}
            </details>
          )}
          <div className="options grill-actions">
            <button
              className={last && !message.trim() ? '' : 'primary'}
              disabled={locked || !value.topic.trim()}
              onClick={send}
            >
              {message.trim() ? 'Send to agent' : last ? 'Another example' : 'Ask for an example'}
            </button>
            <button className={last && !message.trim() ? 'primary' : ''} onClick={() => switchMode(true)}>
              Record outcome →
            </button>
            <button className="quiet" onClick={back}>
              Back without recording
            </button>
          </div>
        </>
      ) : (
        <>
          {last && (
            <div className="grill-recall">
              <Challenge key={last.id} reply={last} />
            </div>
          )}
          <div className="options">
            {['Decision', 'Open question'].map((s, i) => (
              <button key={s} aria-pressed={value.open === !!i} onClick={() => patch({ open: !!i })}>
                {s}
              </button>
            ))}
          </div>
          {field('decision', value.open ? 'What is still unresolved?' : 'What should happen?')}
          {!value.open && (
            <>
              {field('reason', 'Why this choice?')}
              {field('example', 'Example and expected result')}
            </>
          )}
          <div className="options grill-actions">
            <button
              className="primary"
              onClick={record}
              disabled={
                locked ||
                !value.topic.trim() ||
                !value.decision.trim() ||
                (!value.open && (!value.reason.trim() || !value.example.trim()))
              }
            >
              Record in brief
            </button>
            <button className="quiet" onClick={() => switchMode(false)}>
              ← Back to discussion
            </button>
          </div>
        </>
      )}
      {moved ? (
        <p role="alert">
          The draft changed during this grill. Return to the decision and check the new wording before
          recording.
        </p>
      ) : (
        locked && <p>Save edits and finish pending reviews before recording.</p>
      )}
    </div>
  )
}
