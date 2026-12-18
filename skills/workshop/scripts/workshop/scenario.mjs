import { z } from 'zod/v4'

const short = z.string().trim().min(1).max(48)
export const scenario = z.strictObject({
  title: short,
  input: short,
  samples: z
    .array(
      z.strictObject({
        label: short.max(24),
        outcomes: z.array(z.int().nonnegative()).min(2).max(4),
      }),
    )
    .min(2)
    .max(12),
})

export function caseFor(m, q, fallback) {
  const exp = m.experiments.find((e) => e.id === q.compare)
  if (!exp?.scenario) return fallback
  return m.cases.find((c) => !c.probe && c.title === exp.scenario.example)
}

function baseline(s, count) {
  const { samples } = s
  const start = samples.findIndex((row) => row.outcomes.every((n, i) => n === i))
  if (
    start < 0 ||
    !samples.some((row) => new Set(row.outcomes).size === 1) ||
    samples.some((row) => row.outcomes.length !== count || row.outcomes.some((n) => n >= count)) ||
    new Set(samples.map((row) => row.label.toLowerCase())).size !== samples.length
  )
    return -1
  return start
}

// Only the labels and the index of an existing consequence come from the listener.
export function attachScenario(model, q, example, raw) {
  const parsed = scenario.safeParse(raw)
  if (!parsed.success) return
  const s = parsed.data,
    value = baseline(s, q.options.length)
  const id = 'Explore' + q.id
  if (value < 0 || model.experiments.some((e) => e.id.toLowerCase() === id.toLowerCase())) return
  const outcomes = q.options.map((_, i) => model.edges.find((e) => e.when === q.id + '=' + i)?.to)
  if (outcomes.some((x) => !x) || new Set(outcomes).size !== outcomes.length) return
  q.compare = id
  model.experiments.push({
    id,
    title: s.title,
    hint: s.input + ' · Try each case to see when the answers differ.',
    scenario: { ...s, question: q.id, example: example.title, outcomes },
    vars: [{ name: 'sample', value }],
    formulas: [],
    draw: [],
    buttons: [],
    sliders: [
      { variable: 'sample', label: s.input, readout: 'label', min: 0, max: s.samples.length - 1, step: 1 },
    ],
    output: 'outcome',
  })
}

export function validateScenario(m, e) {
  const s = e.scenario
  const q = m.questions.find((q) => q.id === s.question && q.compare === e.id)
  const fresh = { ...m, experiments: [] }
  if (q) {
    const c = caseFor(m, q)
    const last = c?.steps.at(-1)
    if (
      last &&
      m.edges.some(
        (edge) => edge.when === q.id + '=0' && edge.actor === last.actor && edge.action === last.action,
      )
    )
      attachScenario(fresh, { ...q }, c, { title: s.title, input: s.input, samples: s.samples })
  }
  if (
    !fresh.experiments[0] ||
    JSON.stringify(fresh.experiments[0].scenario) !== JSON.stringify(s) ||
    JSON.stringify(e.sliders) !== JSON.stringify(fresh.experiments[0].sliders) ||
    JSON.stringify(e.vars) !== JSON.stringify(fresh.experiments[0].vars) ||
    e.formulas.length ||
    e.draw.length ||
    e.buttons.length ||
    e.output !== 'outcome' ||
    m.questions.some((item) => item.compare === e.id && item.id !== s.question)
  )
    throw Error('Scenario no longer matches its question and outcomes.')
}

export function runScenario(exp) {
  const { samples, question, outcomes } = exp.scenario
  return ({ sample = exp.vars[0].value }, answers) => {
    const row = samples[sample],
      selected = answers[question]
    if (!row) throw Error('Unknown scenario input')
    const active = selected >= 0
    const output = active
      ? outcomes[row.outcomes[selected]]
      : 'Choose a listed outcome to compare this scenario.'
    const drawing = []
    const width = 560 / samples.length
    const palette = ['cobalt', 'orange', 'blue', 'ink']
    for (const [i, r] of samples.entries()) {
      const x = 40 + i * width
      const color = active ? palette[r.outcomes[selected]] : 'grey'
      drawing.push({ kind: 'rect', a: [x, 80, width - 5, 38, i === sample ? color : 'ice'] })
      drawing.push({ kind: 'line', a: [x, 115, x + width - 5, 115, color, 6] })
    }
    drawing.push(
      { kind: 'text', a: [40, 48, row.label, 'ink'] },
      {
        kind: 'text',
        a: [40, 164, new Set(row.outcomes).size === 1 ? 'Same outcome' : 'Outcomes differ', 'ink'],
      },
      {
        kind: 'handle',
        a: [
          40 + width / 2 - 2.5 + sample * width,
          98,
          'sample',
          40 + width / 2 - 2.5,
          600 - width / 2 - 2.5,
          0,
          samples.length - 1,
          exp.sliders[0].label,
        ],
      },
    )
    return { values: { sample, label: row.label }, output, drawing, buttons: [] }
  }
}
