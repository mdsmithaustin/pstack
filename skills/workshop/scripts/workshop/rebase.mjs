import { defaults } from './experiment.mjs'
export function reconcile({ saved, m, example, widgets }, next) {
  const nextModel = next.draft || next.base
  const model = structuredClone(nextModel),
    lost = []
  for (const q of m.questions) {
    const original = saved.questions.find((o) => o.id === q.id)
    if (
      !original ||
      (original.answer === q.answer && original.picked === q.picked && original.other === q.other)
    )
      continue
    const target = model.questions.find((o) => o.id === q.id)
    const value = q.other ?? q.options[q.answer],
      index = target?.options.indexOf(value) ?? -1
    if (
      target &&
      (q.other !== undefined ? JSON.stringify(target.options) === JSON.stringify(q.options) : index >= 0) &&
      JSON.stringify(target.resolves) === JSON.stringify(q.resolves) &&
      JSON.stringify(target.requiresOther) === JSON.stringify(q.requiresOther) &&
      target.prompt === q.prompt &&
      target.situation === q.situation &&
      target.when === q.when &&
      JSON.stringify(target.reference) === JSON.stringify(q.reference)
    ) {
      target.answer = q.other !== undefined ? -1 : index
      target.other = q.other?.trim() === target.other ? target.other : q.other
      target.picked = q.picked
    } else lost.push(q.id + ' · ' + value)
  }
  const title = m.cases[example]?.title
  const chosen = model.cases.findIndex((c) => c.title === title)
  if (title && chosen < 0) lost.push('Example · ' + title)
  const retained = {}
  for (const e of model.experiments || []) {
    if (!widgets[e.id]) continue
    const inputs = defaults(e)
    const previous = saved.experiments?.find((item) => item.id === e.id)
    const prior = previous ? defaults(previous) : {}
    for (const key of Object.keys(inputs)) {
      const value = widgets[e.id][key]
      if (!Number.isFinite(value) || prior[key] !== inputs[key]) continue
      const range = e.sliders.find((s) => s.variable === key)
      if (range && (value < range.min || value > range.max)) lost.push(key + ' · ' + value)
      else inputs[key] = value
    }
    retained[e.id] = inputs
  }
  return { model, example: Math.max(0, chosen), widgets: retained, lost }
}
