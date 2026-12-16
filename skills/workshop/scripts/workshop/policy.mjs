import { answers, replay } from './model.mjs'
import { defaults, compileExperiment } from './experiment.mjs'
export const outcomes = ['Decline', 'Store credit', 'Refund']
export const condition = ['Sealed', 'Opened', 'Damaged', 'Opened + damaged']
export const fields = ['openedRule', 'returnWindow', 'finalWindow', 'latePolicy']
export const fieldLabels = ['Opened items', 'Standard through', 'Final day', 'Late remedy']
export const describe = (x) => 'Day ' + x.day + ' · ' + condition[x.item]
export const sample = [
  [7, 0, 2],
  [12, 1, 1],
  [21, 2, 2],
  [30, 0, 2],
  [31, 0, 0],
  [35, 1, 0],
  [43, 2, 2],
  [60, 0, 1],
  [61, 3, 1],
  [74, 1, 0],
].map(([day, item, actual]) => ({ day, item, actual }))
export function engine(m) {
  const exp = m.experiments.find((e) => e.id === 'ReturnEligibility')
  const params = defaults(exp),
    a = answers(m)
  const policy = {
    returnWindow: params.returnWindow,
    finalWindow: params.finalWindow,
    latePolicy: params.latePolicy,
    openedRule: a.Q4,
  }
  const calc = compileExperiment({ ...exp, draw: [], buttons: [] }, m.questions)
  const rows = replay(m, m.cases[0].steps),
    cache = new Map()
  function explain(p, x) {
    const key = fields.map((k) => p[k]).join('/') + '/' + x.day + '/' + x.item
    if (!cache.has(key))
      cache.set(
        key,
        calc(
          { ...params, ...p, daysSinceDelivery: x.day, opened: x.item % 2, damaged: +(x.item >= 2) },
          { ...a, Q4: p.openedRule },
          rows,
        ).values,
      )
    return cache.get(key)
  }
  return { policy, explain, quote: (p, x) => explain(p, x).remedy, exp }
}
export function candidates(p, x) {
  const all = []
  const uniq = (a) => [...new Set(a)]
  for (const returnWindow of uniq([p.returnWindow, 14, 30, 45, Math.min(75, Math.max(1, x.day))]))
    for (const finalWindow of uniq([p.finalWindow, 45, 60, 89, Math.min(89, Math.max(1, x.day))]))
      if (finalWindow >= returnWindow)
        for (const latePolicy of [0, 1, 2])
          for (const openedRule of [0, 1, 2]) all.push({ returnWindow, finalWindow, latePolicy, openedRule })
  const distance = (c) => fields.filter((k) => p[k] !== c[k]).length
  const shift = (c) => Math.abs(p.returnWindow - c.returnWindow) + Math.abs(p.finalWindow - c.finalWindow)
  return all.sort((a, b) => distance(a) - distance(b) || shift(a) - shift(b))
}
export function distinguish(policies, quote, skip = []) {
  if (policies.length < 2) return
  for (let day = 0; day <= 90; day++)
    for (let item = 0; item < 4; item++) {
      const x = { day, item }
      if (
        !skip.some((o) => o.day === day && o.item === item) &&
        new Set(policies.map((p) => quote(p, x))).size > 1
      )
        return x
    }
}
export function probes(p) {
  const days = [
    0,
    p.returnWindow - 1,
    p.returnWindow,
    p.returnWindow + 1,
    p.finalWindow - 1,
    p.finalWindow,
    p.finalWindow + 1,
    90,
  ]
  return Array.from(new Set(days.filter((d) => d >= 0 && d <= 90))).flatMap((day) =>
    condition.map((_, item) => ({ day, item })),
  )
}
export const briefs = {
  arch: [
    'Architecture',
    'Check the delivery and notification sequence inside Orders, or compare ways to process a refund.',
    'Which calls must finish before we reply?',
  ],
  screen: [
    'Mobile returns',
    'Design a self-service return screen for a buyer using a phone.',
    'What should the buyer see when a return is late?',
  ],
  flow: [
    'Order workflow',
    'Model a warehouse order workflow with concurrent shipping, cancellation and support requests.',
    'Can the warehouse ship during a recall?',
  ],
  sdk: [
    'Shared library',
    'Share the return eligibility SDK between a legacy storefront and a new mobile app.',
    'Can we change the response schema without breaking the existing client?',
  ],
}
export function route(spec, open) {
  const patterns = {
    arch: /\b(architecture|architectural|orchestrat\w*|sequence|calls?|caller|blocking|sync|async|asynchronous|synchronous|depend\w*|coupl\w*|ddd|bounded context|least privilege|domain boundar\w*|microservices?|service boundaries)\b/gi,
    screen:
      /\b(screen|ui|ux|mobile|phone|ios|layout|interface|button|see|visual|page|form|website|app|design system)\b/gi,
    flow: /\b(flow|orders?|messaging|workflow|events?|concurren\w*|state machine|queue|race|warehouse|ship\w*|roles?|recall|transitions?|permissions?|handoff|back[- ]?end)\b/gi,
    sdk: /\b(library|shared|component|api|contract|client|schema|response|breaking|compatib\w*|backward\w*|sdk|package|version|types?|props?)\b/gi,
  }
  const ranked = Object.entries(patterns)
    .map(([id, re]) => {
      const a = spec.match(re) || [],
        b = open.match(re) || []
      return {
        id,
        score: Math.min(3, a.length) + 4 * b.length,
        terms: [...new Set([...b, ...a])].slice(0, 3),
      }
    })
    .sort((a, b) => b.score - a.score)
  return ranked[0].score === ranked[1].score ? { id: 'ask', terms: [] } : ranked[0]
}
