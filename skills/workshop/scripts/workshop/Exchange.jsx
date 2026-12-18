import React, { useState } from 'react'

export function downloadText(name, text) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }))
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 4000)
}

export function boardText(notes) {
  return notes.filter((n) => n.shareWithFigJam !== false).map((n) => '[' + n.question + ' ' + n.id + '] ' + n.text.replaceAll('\n', ' ')).join('\n')
}

export function incomingNotes(text, notes, question) {
  const seen = new Set(),
    rows = []
  for (const line of text
    .split(/\r?\n/)
    .map((x) => x.trim())
    .filter(Boolean)) {
    const tag = /^\[(Brief|[QS]\d+) ([\da-f-]{36})\]\s+(.+)$/i.exec(line)
    const note = tag && notes.find((n) => n.id === tag[2] && n.question === tag[1])
    const body = tag?.[3] || line
    const id = note?.question || question
    const key = id + '\n' + body
    if (seen.has(key) || notes.some((n) => n.question === id && n.text === body)) continue
    seen.add(key)
    rows.push({ question: id, text: body, previous: note?.text, unknown: !note })
  }
  return rows
}

export function Exchange({ notes, question, brief, version, add, change }) {
  const [incoming, paste] = useState(''),
    [board, setBoard] = useState(false)
  const [base, remember] = useState(''),
    [merged, resolve] = useState('')
  const conflict = base && base !== brief && incoming !== base && incoming !== brief
  const rows = incomingNotes(incoming, notes, question)
  const value = board ? boardText(notes) : brief
  return (
    <div className="exchange">
      <p>Use the approved Figma connection or copy the selected text. Nothing is published here.</p>
      <div className="options">
        <button
          aria-pressed={!board}
          onClick={() => {
            setBoard(false)
            paste('')
          }}
        >
          Specs
        </button>
        <button
          aria-pressed={board}
          onClick={() => {
            setBoard(true)
            paste('')
          }}
        >
          FigJam
        </button>
      </div>
      <p>
        {board
          ? 'Select notes on the sticky board to include them here. Preserve the ID tag.'
          : 'Only the editable passage travels. Decisions and agreement stay in Workshop.'}
      </p>
      <textarea aria-label="Outgoing text" readOnly value={value} onFocus={(e) => e.target.select()} />
      <button
        onClick={() => {
          if (!board) remember(value)
          downloadText('workshop-v' + version + (board ? '-notes.txt' : '.md'), value)
        }}
      >
        Download for {board ? 'FigJam' : 'Specs'}
      </button>
      {!board && (
        <>
          <label>
            Original shared Markdown
            <input
              type="file"
              accept=".md,.txt"
              onChange={async (e) => {
                const file = e.target.files[0]
                if (file && file.size <= 1000000) {
                  remember((await file.text()).replaceAll('\r\n', '\n'))
                  resolve('')
                }
              }}
            />
          </label>
          {base && (
            <details>
              <summary>Shared version</summary>
              <pre>{base}</pre>
            </details>
          )}
        </>
      )}
      <label>
        Returned {board ? 'sticky notes' : 'Markdown'}
        <textarea
          rows="5"
          value={incoming}
          maxLength={48000}
          onChange={(e) => {
            paste(e.target.value)
            resolve('')
          }}
        />
      </label>
      {board
        ? rows.map((r, i) => (
            <article key={i}>
              <small>{r.unknown ? 'Unmatched · attach to ' + question : 'Variation · ' + r.question}</small>
              {r.previous && <blockquote>{r.previous}</blockquote>}
              <p>{r.text}</p>
              <button disabled={r.text.length > 800} onClick={() => add(r)}>
                Add as separate idea
              </button>
            </article>
          ))
        : incoming.trim() &&
          incoming !== brief && (
            <>
              {incoming === base ? (
                <p>The shared text came back unchanged. Keep your local edits.</p>
              ) : conflict || !base ? (
                <>
                  <p role="alert">
                    {conflict ? 'Both versions changed.' : 'No shared version to compare.'} Reconcile the text
                    before staging it. Decisions remain separate.
                  </p>
                  <button onClick={() => resolve(brief)}>Start from local wording</button>
                  <textarea
                    rows="8"
                    aria-label="Reconciled wording"
                    maxLength={250000}
                    value={merged}
                    onChange={(e) => resolve(e.target.value)}
                  />
                  <button disabled={!merged.trim() || merged === brief} onClick={() => change(merged)}>
                    Stage reconciled wording
                  </button>
                </>
              ) : (
                <>
                  <p>Only the returned text changed. Review and save separately.</p>
                  <button disabled={incoming.length > 250000} onClick={() => change(incoming)}>
                    Stage returned wording
                  </button>
                </>
              )}
            </>
          )}
    </div>
  )
}
