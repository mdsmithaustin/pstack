import { z } from 'zod/v4'
import { outcome, sticky } from './fields.mjs'

const field = z.string().max(800)
const revision = z.object({ key: z.uuid(), n: z.int().positive(), brief: z.string() })
const notes = z.array(sticky)
const passage = z.string().nullable()
const draft = z.object({
  key: z.uuid(),
  brief: z.string(),
  notes,
  baseBrief: z.string(),
  baseNotes: notes,
  section: z.string().optional(),
  via: z.string().optional(),
  viaUrl: z.string().optional(),
  earlier: z.array(z.string()).optional(),
  alternatives: z.tuple([passage, passage]).optional(),
  resolution: revision.extend({ text: passage }).optional(),
})
const grill = z.object({
  at: revision.extend({ prompt: z.string(), answer: z.string() }),
  value: outcome.extend({ topic: field, decision: field, example: field, reason: field }),
  recording: z.boolean(),
  message: field,
  edited: z.literal(true),
  prior: z.enum(['', 'notes', 'figma', 'handoff']),
  kind: z.enum(['spec', 'jam']),
  card: z.string().nullable(),
  scope: z.object({ url: z.string(), id: z.string() }).nullable(),
})
const entry = z.object({
  workspace: z.uuid(),
  at: z.number(),
  draft: draft.optional(),
  grill: grill.optional(),
})

// The sandbox has no storage access. Keep private text on a dedicated
// channel to this tab, outside the prompt, snapshot and save protocols.
let tab,
  sequence = 0
export async function recover(workspace) {
  const token = new URLSearchParams(location.search).get('artifact_load_token')
  if (!token || parent === window) return
  return new Promise((done) => {
    const { port1, port2 } = new MessageChannel()
    const timeout = setTimeout(() => {
      port1.close()
      done()
    }, 1200)
    port1.onmessage = ({ data }) => {
      clearTimeout(timeout)
      tab = port1
      let saved
      try {
        if (data) saved = entry.parse(JSON.parse(data))
      } catch {}
      done(saved?.workspace === workspace && Date.now() - saved.at < 12 * 60 * 60 * 1000 ? saved : undefined)
    }
    parent.postMessage({ type: 'workshop-tab', artifact_load_token: token }, location.origin, [port2])
  })
}

export function keepInTab(workspace, draft, grill, warn) {
  if (!tab) return warn(!!(draft || grill))
  const id = ++sequence
  const timer = setTimeout(() => warn(!!(draft || grill)), 1200)
  tab.onmessage = ({ data }) => {
    if (data.id !== id) return
    clearTimeout(timer)
    warn(!data.ok && !!(draft || grill))
  }
  const value = draft || grill ? { workspace, at: Date.now(), draft, grill } : null
  tab.postMessage({ id, value })
  return () => clearTimeout(timer)
}
