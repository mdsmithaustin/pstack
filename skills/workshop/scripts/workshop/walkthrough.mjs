import fs from 'node:fs'
import { frame, frameLinks } from './snapshots.mjs'
import { choice, ready, replay } from './model.mjs'

const asset = name => fs.readFileSync(new URL(name, import.meta.url), 'utf8')
const style = asset('walkthrough.css')
const player = asset('player.mjs')

export function walkthrough(dir, { base, brief, n, notes, walkthrough: authored }) {
  const steps = [{ kind: 'Brief', title: base.title, body: brief }]
  for (const note of notes || []) {
    if (note.disposition === 'Question' && note.question === 'Brief')
      steps.push({ kind: 'Brief note', title: note.text, body: note.quote || base.summary || brief })
  }
  for (const s of authored || [])
    steps.push({ kind: 'Prototype', title: s.title, body: s.caption, image: s.sha256, action: s.action, hit: s.hit })
  const linked = new Map()
  const frames = []
  const questions = ready(base)
  for (const item of [...(base.sources || []), ...questions]) {
    const ref = item.reference
    if (!ref?.snapshot) continue
    const key = frame(ref.url)
    const page = { kind: 'Figma · ' + item.id, title: ref.label, image: ref.snapshot.sha256,
      body: item.passage || item.prompt, facts: ref.snapshot.facts.join(' · ') }
    if (item.passage && !brief.includes(item.passage)) page.kind += ' · Recheck passage'
    linked.set(key, steps.length)
    frames.push({ page, ref, key })
    steps.push(page)
  }
  for (const { page, ref, key } of frames) {
    page.links = frameLinks(dir, ref).filter(url => url !== key && linked.has(url)).map(url => linked.get(url))
  }
  for (const q of questions) {
    steps.push({ kind: (q.picked ? 'Draft choice' : 'Open choice') + ' · ' + q.id,
      title: q.prompt, body: q.situation || q.why, rows: q.options,
      facts: q.picked ? 'In this draft · ' + choice(q) : 'No answer recorded' })
  }
  for (const c of base.cases) {
    steps.push({ kind: 'Simulated example', title: c.title, body: 'Predicted from this draft and its defaults.',
      rows: replay(base, c.steps).map(s => s.actor + ' · ' + s.action + ' → ' +
        (s.unresolved ? 'Unresolved' : s.allowed ? s.to + (s.event ? ' · ' + s.event : '') : 'No change')) })
  }
  const data = JSON.stringify(steps).replaceAll('<', '\\u003c')
  return `<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>PStack Workshop walkthrough</title><style>${style}</style>
<header><b>PStack Workshop / Walkthrough</b><span>Draft v${n} · Read only</span></header>
<main><aside aria-live="polite"><small></small><h1></h1><p></p><div id="links"></div>
<nav><button id="back" aria-label="Previous step">←</button><button id="next"></button></nav></aside>
<section><figure><img alt="" tabindex="0" role="button"><button id="hit" hidden></button></figure>
<article></article></section></main>
<footer><nav id="steps" aria-label="Jump to step"></nav><span>← → to navigate · Select an image to enlarge</span></footer>
<dialog><img alt="Enlarged capture"><button id="close">Close</button></dialog>
<script type="application/json" id="pages">${data}</script><script>${player}</script></html>`
}
