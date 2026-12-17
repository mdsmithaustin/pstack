import { caseFor } from './scenario.mjs'
import { active, answers, json, replay } from './model.mjs'
import { compileExperiment, defaults } from './experiment.mjs'

export function variant(model, id, answer) {
  return {
    ...model,
    questions: model.questions.map((q) => (q.id === id ? { ...q, answer, other: undefined } : q)),
  }
}

export function variants(model, question) {
  return question.options.map((_, i) => variant(model, question.id, i))
}

// Follow common paths. With three or more options, prefer a split unique to the pick.
export function firstDifference(models, question) {
  let fallback = null
  const graphs = models.map((m) => active(m).edges)
  const todo = [{ from: models[0].start, steps: [] }]
  const seen = new Set([todo[0].from])
  for (const { from, steps } of todo) {
    const commands = new Map()
    for (const edges of graphs) {
      for (const e of edges) {
        if (e.from === from) commands.set(json([e.actor, e.action]), { actor: e.actor, action: e.action })
      }
    }
    for (const cmd of commands.values()) {
      const rules = graphs.map((edges) =>
        edges.find((e) => e.from === from && e.actor === cmd.actor && e.action === cmd.action),
      )
      const path = [...steps, cmd]
      if (rules.some((r) => !r || r.to !== rules[0]?.to || r.event !== rules[0]?.event)) {
        if (
          !question?.picked ||
          models.length === 2 ||
          distinct(
            models.map((m) => result(replay(m, path).at(-1))),
            question.answer,
          )
        )
          return path
        fallback ??= path
        continue
      }
      const to = rules[0].to
      if (!seen.has(to)) {
        seen.add(to)
        todo.push({ from: to, steps: path })
      }
    }
  }
  return fallback
}

export function result(row) {
  if (row.unresolved) return 'Unresolved'
  return row.allowed
    ? [...new Set([row.to, row.event].filter(Boolean))].join(' · ')
    : 'Denied · stays at ' + row.from
}

export function experimentComparison(models, exp, steps) {
  const run = compileExperiment(exp, models[0].questions)
  const simulations = models.map((m) => ({ a: answers(m), rows: replay(m, steps) }))
  return (inputs) => simulations.map(({ a, rows }) => run(inputs, a, rows))
}

export function distinct(outputs, index) {
  return outputs.every((output, i) => i === index || output !== outputs[index])
}

export function sweep(slider, inputs, simulate, index) {
  const { variable, min, max, step } = slider
  const count = Math.floor((max - min) / step + 1e-8) + 1
  const start = Math.max(0, Math.min(count - 129, Math.round((inputs[variable] - min) / step) - 64))
  const ticks = Array.from({ length: Math.min(129, count) }, (_, i) => {
    const value = +(min + step * (start + i)).toFixed(8)
    try {
      const views = simulate({ ...inputs, [variable]: value })
      return {
        value,
        label:
          slider.readout && views.every((v) => v.values[slider.readout] === views[0].values[slider.readout])
            ? String(views[0].values[slider.readout])
            : String(value),
        split: distinct(
          views.map((v) => v.output),
          index,
        ),
      }
    } catch {
      return { value, label: String(value), split: null }
    }
  })
  const crossings = ticks.slice(1).flatMap((right, i) => {
    const left = ticks[i]
    return left.split !== null && right.split !== null && left.split !== right.split
      ? [[left.value, right.value]]
      : []
  })
  return { slider, ticks, crossings, partial: count > ticks.length }
}

export function currentResult(m, c) {
  const { probe } = c
  if (!active(m).qs.some((q) => q.id === probe.question && !q.other)) return null
  const rows = replay(m, c.steps)
  if (!probe.experiment) return result(rows.at(-1))
  const exp = m.experiments.find((e) => e.id === probe.experiment)
  if (!exp || !probe.inputs || !m.questions.some((q) => q.id === probe.question && q.compare === exp.id))
    return null
  try {
    const initial = defaults(exp)
    if (
      Object.keys(initial).some((k) => !Object.hasOwn(probe.inputs, k)) ||
      Object.keys(probe.inputs).some((k) => !Object.hasOwn(initial, k))
    )
      return null
    if (exp.sliders.some((s) => probe.inputs[s.variable] < s.min || probe.inputs[s.variable] > s.max))
      return null
    return compileExperiment(exp, m.questions)(probe.inputs, answers(m), rows).output
  } catch {
    return null
  }
}

export function outputsFor(m, q, steps, inputs) {
  const models = variants(m, q)
  if (!q.compare) return models.map((other) => result(replay(other, steps).at(-1)))
  const exp = m.experiments.find((e) => e.id === q.compare)
  return experimentComparison(models, exp, steps)(inputs).map((v) => v.output)
}

export function changedCheck(m, c) {
  const p = c.probe
  const actual = currentResult(m, c)
  if (actual === null) return 'Needs review'
  if (actual !== p.expected) return 'Changed'
  const q = m.questions.find((q) => q.id === p.question)
  if (p.experiment !== q.compare || json(q.options) !== json(p.options)) return 'Needs review'
  try {
    return json(outputsFor(m, q, c.steps, p.inputs)) === json(p.outputs) ? 'Matches' : 'Alternatives changed'
  } catch {
    return 'Needs review'
  }
}

export function additionalChecks(m, { question, inputs, example, boundary }) {
  const q = active(m).qs.find((q) => q.id === question)
  if (!q?.picked || q.other) throw Error('Choose a result for an active question first.')
  const steps = q.compare ? caseFor(m, q, m.cases[example])?.steps : firstDifference(variants(m, q), q)
  if (!steps) throw Error('No distinguishing example to keep.')
  const exp = m.experiments.find((e) => e.id === q.compare)
  if (exp && (!inputs || Object.values(inputs).some((n) => !Number.isFinite(n))))
    throw Error('Invalid experiment inputs')
  let samples = [inputs]
  if (boundary) {
    const slider = exp?.sliders.find((s) => s.variable === boundary.variable)
    if (!slider) throw Error('Unknown boundary.')
    const scan = sweep(slider, inputs, experimentComparison(variants(m, q), exp, steps), q.answer)
    const pair = scan.crossings.find((pair) => pair[0] === boundary.left)
    if (!pair) throw Error('The boundary moved. Review the new outcomes.')
    samples = pair.map((value) => ({ ...inputs, [slider.variable]: value }))
  }
  const added = []
  for (const sample of samples) {
    const outputs = outputsFor(m, q, steps, sample)
    if (!boundary && !distinct(outputs, q.answer))
      throw Error('This example cannot distinguish the chosen option.')
    const probe = {
      question,
      option: q.options[q.answer],
      expected: outputs[q.answer],
      options: q.options,
      outputs,
    }
    if (exp) Object.assign(probe, { experiment: q.compare, inputs: sample })
    const c = {
      title:
        question +
        ' · ' +
        (boundary
          ? boundary.variable + ' = ' + sample[boundary.variable]
          : steps.at(-1).action.slice(0, 65)) +
        ' · ' +
        (m.cases.length + added.length + 1),
      steps,
      probe,
    }
    if (currentResult(m, c) === null) throw Error('Cannot replay this example.')
    if (m.cases.some((x) => json(x.probe) === json(probe) && json(x.steps) === json(steps))) continue
    added.push(c)
  }
  return added
}

export function pinExample(m, pin) {
  const added = additionalChecks(m, pin)
  if (!added.length) throw Error('Example already saved.')
  m.cases.push(...added)
}
