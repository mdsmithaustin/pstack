import React, { useState, useEffect } from 'react'
import { active, choice, revisionLabel } from './model.mjs'

const esc = (s) => String(s).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
function ballot(poll, seat) {
  const { card: c, basis, version } = poll
  const html = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
 <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">
 <title>Workshop · ${esc(c.id)}</title>
 <style>
 *{box-sizing:border-box}body{background:#f6f8fc;color:#162238;margin:6vh auto;max-width:760px;padding:0 22px;font:17px/1.45 system-ui;overflow-wrap:anywhere}
 h1{font:700 2em/1.1 system-ui;letter-spacing:-.035em} small{color:#50637b} label{display:block;padding:14px 18px;border-radius:12px;margin:10px 0;background:white;border:1px solid #dce3ee;cursor:pointer}
 label:has(:checked){background:#edf2ff;outline:2px solid #214ee0}input{accent-color:#214ee0}label span{display:block;border-left:2px solid #a6c3ff;margin:8px;padding-left:15px}
 textarea{width:100%;font:inherit;padding:10px;border-radius:8px;border:1px solid #dce3ee}button{font:inherit;font-weight:600;color:white;background:#214ee0;padding:12px 18px;border:0;border-radius:9px;cursor:pointer}
 #error{color:#a74112}</style>
 <small>Alignment Workshop · v${version} · ${esc(c.id)} / ${esc(seat.reviewer)}</small>
 <h1>${esc(c.prompt)}</h1><p>${esc(c.situation)}</p>
 <p>${esc([c.example, ...Object.entries(c.inputs || {}).map(([k, v]) => k + ' = ' + v)].filter(Boolean).join(' · '))}</p>
 ${c.reference ? '<small>' + esc(c.reference.label + ' · ' + revisionLabel(c.reference.revision)) + '</small>' : ''}
 <div>${c.steps.map((s) => esc(s.actor + ' · ' + s.action)).join(' → ')}</div>
 ${[...c.options, 'Other', 'Abstain'].map((name, i) => '<label><input name="vote" type="radio" value="' + i + '"> <strong>' + esc(name) + '</strong>' + (c.outcomes[i] ? '<span>' + esc(c.outcomes[i]) + '</span>' : '') + '</label>').join('')}
 <textarea hidden id="custom" aria-label="Your own answer" placeholder="What should happen instead?" maxlength="800"></textarea>
 <p>Why? Give an example or explain a concern. Optional for abstentions.</p>
 <textarea aria-label="Reason" id="reason" maxlength="800" rows="3"></textarea>
 <p>This ballot works offline. Return your response privately to the decision owner. Your input is advisory.</p>
 <button id="make">Prepare response</button><p role="alert" id="error"></p>
 <section hidden><p>Send the response file or copy this text into your review channel.</p>
 <button id="save">Download response</button><textarea readonly rows="5" aria-label="Response" id="response"></textarea></section>
 <script>
 const get=id=>document.getElementById(id), output=document.querySelector('section'), count=${c.options.length}
 const selection=()=>Number(document.querySelector(':checked')?.value)
 document.oninput=()=>{output.hidden=true;get('custom').hidden=selection()!==count;get('error').textContent=''}
 get('make').onclick=()=>{
 const i=selection(), reason=get('reason').value.trim(), other=get('custom').value.trim()
 if(isNaN(i)||i===count&&!other||i<=count&&!reason){get('error').textContent='Select an answer and include your reasoning, or abstain.';return}
 const data={basis:'${basis}',slot:'${seat.slot}',vote:i===count?'other':i>count?'abstain':i,reason}
 if(i===count)data.other=other
 output.hidden=false;get('response').value=JSON.stringify(data);get('response').select()
 }
 get('save').onclick=()=>{const link=document.createElement('a');link.download='response-${seat.slot.slice(0, 8)}.json';link.href=URL.createObjectURL(new Blob([get('response').value],{type:'application/json'}));link.click();setTimeout(()=>URL.revokeObjectURL(link.href),3000)}
 </script>`
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([html], { type: 'text/html' }))
  a.download = c.id + '-ballot-' + (poll.slots.indexOf(seat) + 1) + '.html'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 3000)
}

export function Poll({ context, q, inputs, advance, streaming }) {
  const { reviewers, polls, revision, m, saved, round, example } = context
  const [show, open] = useState(false),
    [text, write] = useState(''),
    [busy, wait] = useState(false),
    [error, warn] = useState('')
  const poll = polls?.findLast((t) => t.card.id === q.id && !t.stale)
  useEffect(() => {
    wait(false)
  }, [round])
  useEffect(() => {
    if (show) document.getElementById('reviewers')?.scrollIntoView({ block: 'nearest' })
  }, [show, poll?.id])
  if (!reviewers?.length) return null
  const { qs } = active(m)
  const others = polls.filter((t) => !t.stale && !t.closed && t.card.id !== q.id)
  const earlier = m.questions
    .slice(0, m.questions.indexOf(q))
    .filter(
      (item) =>
        qs.includes(item) &&
        item.picked &&
        JSON.stringify(item) !== JSON.stringify(saved.questions.find((s) => s.id === item.id)),
    )
  const independent = qs.find(
    (item) =>
      !item.picked &&
      item !== q &&
      (!item.when ||
        item.when
          .split('&')
          .every((term) =>
            qs.some((prior) => prior.id === term.split('=')[0] && prior !== q && prior.picked),
          )) &&
      (!item.resolves ||
        (item.resolves.id !== q.id &&
          qs.some((parent) => parent.id === item.resolves.id && parent.picked))) &&
      !others.some((t) => t.card.id === item.id),
  )
  const send = (e, action, response) => {
    if (!window.lavish?.queuePrompt) return warn('Open the live workshop to manage polls.')
    const data = { command: 'poll', action, key: revision, question: q.id, poll: poll?.id, response }
    if (action === 'start')
      Object.assign(data, {
        example: m.cases[example].title,
        inputs,
        earlier: earlier.map(({ id, answer, other }) => ({ id, answer, other })),
      })
    window.lavish.queuePrompt(
      'Workshop / ' +
        { start: 'Open poll', close: 'Close poll', reply: 'Record response' }[action] +
        ' · ' +
        q.id,
      { element: e.currentTarget, sendNow: true, data },
    )
    wait(true)
    warn('')
  }
  const responses = poll?.slots.filter((s) => s.response).length
  const disabled = busy || streaming
  return (
    <>
      <button className="poll-toggle" aria-expanded={show} disabled={streaming} onClick={() => open(!show)}>
        {poll
          ? poll.closed
            ? 'Review poll'
            : 'Poll · ' + responses + '/' + reviewers.length
          : 'Poll reviewers'}
      </button>
      {show && (
        <section className="poll-panel" id="reviewers">
          <div className="poll-title">
            <strong>
              {q.id} · {poll?.closed ? 'Closed poll' : 'Independent review'}
            </strong>
            <button onClick={() => open(false)}>Done</button>
          </div>
          {others.map((t) => (
            <button key={t.id} onClick={() => advance(t.card.id)}>
              Go to {t.card.id} poll
            </button>
          ))}
          {!poll ? (
            <>
              {polls.some((t) => t.card.id === q.id && t.stale) && (
                <p>The previous example changed. Its replies are out of date.</p>
              )}
              <p>
                Prepare a private ballot for each reviewer. Each file includes this question, its example, and
                the outcomes. You choose how to share it.
              </p>
              <p>{reviewers.join(' · ')}</p>
              {earlier.length > 0 && (
                <p>
                  Also save {earlier.map((a) => a.id + ' · ' + choice(a)).join(' / ')} so reviewers see the
                  same example.
                </p>
              )}
              <button disabled={disabled} onClick={(e) => send(e, 'start')}>
                {earlier.length ? 'Save earlier answers and start poll' : 'Start poll'}
              </button>
            </>
          ) : (
            <>
              <p>{poll.card.situation}</p>
              {poll.card.inputs && (
                <p>
                  {[
                    poll.card.example,
                    ...Object.entries(poll.card.inputs).map(([k, v]) => k + ' = ' + v),
                  ].join(' · ')}
                </p>
              )}
              <small>Responses are advisory. Reviewer names are unverified.</small>
              {poll.slots.map((seat, i) => {
                const r = seat.response
                return (
                  <div className="poll-seat" key={seat.slot}>
                    <b>{seat.reviewer}</b>
                    {r ? (
                      <div>
                        {r.vote === 'abstain'
                          ? 'Abstain'
                          : r.other
                            ? 'Other · ' + r.other
                            : poll.card.options[r.vote]}
                        {r.reason && <p>{r.reason}</p>}
                      </div>
                    ) : poll.closed ? (
                      <div>No reply</div>
                    ) : (
                      <button onClick={() => ballot(poll, seat)}>Download ballot {i + 1}</button>
                    )}
                  </div>
                )
              })}
              {!poll.closed && (
                <>
                  {responses < reviewers.length && (
                    <>
                      <label>
                        Return a response file or paste its text
                        <input
                          type="file"
                          accept=".json"
                          onChange={async (e) => {
                            const f = e.target.files[0]
                            if (!f) return
                            if (f.size > 16384) return warn('Choose a response under 16 KiB.')
                            write(await f.text())
                            warn('')
                          }}
                        />
                      </label>
                      <textarea
                        rows={2}
                        aria-label="Response text"
                        maxLength={16384}
                        value={text}
                        onChange={(e) => write(e.target.value)}
                      />
                      <button
                        disabled={disabled || !text.trim()}
                        onClick={(e) => {
                          try {
                            send(e, 'reply', JSON.parse(text))
                            write('')
                          } catch {
                            warn('Paste the full response JSON.')
                          }
                        }}
                      >
                        Record response
                      </button>
                    </>
                  )}
                  <button disabled={disabled} onClick={(e) => send(e, 'close')}>
                    Close poll
                  </button>
                  {independent && (
                    <button disabled={disabled} onClick={() => advance(independent.id)}>
                      Continue with {independent.id}
                    </button>
                  )}
                </>
              )}
              {poll.closed && (
                <p>
                  Review the replies, then choose your own answer. The next round explores unresolved
                  disagreements.
                </p>
              )}
            </>
          )}
          <p role="status">{busy ? 'Saving…' : error || context.pollMessage}</p>
        </section>
      )}
    </>
  )
}
