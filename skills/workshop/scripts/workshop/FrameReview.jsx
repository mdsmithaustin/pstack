import React, { useState } from 'react'

export function FrameInput({ selection, busy, write }) {
  const [url, setUrl] = useState('')
  const preview = (link) => write('frame', { url: link.trim(), passage: selection })
  return (
    <form className="frame-input" onSubmit={(e) => { e.preventDefault(); preview(url) }}>
      <p>Paste a Design frame link to read the image and prototype details from Figma.</p>
      {selection && <blockquote>{selection}</blockquote>}
      <input autoFocus type="url" required aria-label="Figma frame link" placeholder="https://www.figma.com/design/…?node-id=…"
        value={url} disabled={busy} onChange={(e) => setUrl(e.target.value)}
        onPaste={(e) => {
          const link = e.clipboardData.getData('text/plain').trim()
          if (!link) return
          e.preventDefault()
          setUrl(link)
          preview(link)
        }} />
      <button className="primary" disabled={busy || !url.trim()}>{busy ? 'Reading Figma…' : 'Preview frame'}</button>
    </form>
  )
}

export function FrameReview({ source, brief, review, blocked, write }) {
  const { label, snapshot, url } = source.reference
  const parts = brief.split(/(?:\r?\n[ \t]*){2,}/).map(t => t.trim()).filter(t => t && !/^#{1,6} [^\n]+$/.test(t) && t.length <= 3000)
  const [passage, select] = useState(source.passage || (parts.length === 1 ? parts[0] : ''))
  const [zoom, enlarge] = useState(false)
  const valid = passage.trim() && brief.includes(passage)
  return (
    <div className="frame-pair">
      <div className={'frame-stage' + (zoom ? ' enlarged' : '')}>
        <button type="button" onClick={() => enlarge(!zoom)} aria-label={zoom ? 'Fit frame' : 'Zoom frame'}>
          <img src={'references/' + snapshot.sha256 + '.png'} alt={label} />
        </button>
      </div>
      <div className="frame-context">
        <small>{source.id} · FIGMA</small>
        <h3>{label}</h3>
        <a href={url} target="_blank" rel="noopener noreferrer">Open in Figma ↗</a>
        {review ? <>
          <label>Brief passage
            <select aria-label="Brief passage" value={parts.includes(passage) ? passage : ''} disabled={blocked}
              onChange={e => select(e.target.value)}>
              <option value="">Choose a paragraph</option>
              {parts.map((text, i) => <option key={i} value={text}>{i + 1} · {text.slice(0, 90)}</option>)}
            </select>
          </label>
          <textarea aria-label="Exact excerpt" placeholder="Exact words from the brief" rows={5}
            maxLength={3000} value={passage} disabled={blocked} onChange={e => select(e.target.value)} />
          {passage && !valid && <p role="alert">Use the exact wording of the current brief.</p>}
          <div className="options">
            <button className="primary" disabled={blocked || !valid} onClick={() => write('keep', { passage })}>Keep frame</button>
            <button disabled={blocked} onClick={() => write('discard')}>Discard</button>
          </div>
        </> : <>
          <blockquote>{passage}</blockquote>
          {!valid && <p>Recheck this passage against the brief.</p>}
        </>}
        <p>{snapshot.facts.join(' · ')}</p>
      </div>
    </div>
  )
}
