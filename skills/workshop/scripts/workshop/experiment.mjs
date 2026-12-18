import { runScenario } from './scenario.mjs'
import jsep from 'jsep'
const math = {
  min: Math.min,
  max: Math.max,
  round: Math.round,
  floor: Math.floor,
  ceil: Math.ceil,
  abs: Math.abs,
}
const binary = {
  '+': (a, b) => a + b,
  '-': (a, b) => a - b,
  '*': (a, b) => a * b,
  '/': (a, b) => a / b,
  '%': (a, b) => a % b,
  '==': (a, b) => a === b,
  '===': (a, b) => a === b,
  '!=': (a, b) => a !== b,
  '!==': (a, b) => a !== b,
  '<': (a, b) => a < b,
  '>': (a, b) => a > b,
  '<=': (a, b) => a <= b,
  '>=': (a, b) => a >= b,
}
const unary = { '!': (a) => !a, '-': (a) => -a, '+': (a) => +a }
export const colors = {
  ink: '#162238',
  cobalt: '#214ee0',
  ice: '#dce7ff',
  // Existing saved expressions use these names for the primary mark and its wash.
  green: '#214ee0',
  mint: '#dce7ff',
  slate: '#50637b',
  mist: '#e9edf5',
  orange: '#cf5c19',
  sand: '#fbe7ca',
  grey: '#8495b0',
  white: '#fff',
  red: '#ab3d32',
  blue: '#426aa4',
}
const shapes = { rect: 5, circle: 4, line: 6, text: 4, handle: 8 }
function requireValue(test, message) {
  if (!test) throw Error('Experiment: ' + message)
}
function finite(x) {
  requireValue(Number.isFinite(x) && Math.abs(x) <= 1e10, 'out of range number')
  return x
}
function limit(x) {
  if (typeof x === 'string') requireValue(x.length <= 600, 'text too long')
  else if (typeof x !== 'boolean') finite(x)
  return x
}
function parse(text) {
  requireValue(typeof text === 'string' && text.length <= 600, 'expression size')
  return jsep(text)
}
function compile(node, names) {
  const sub = (n) => compile(n, names)
  switch (node.type) {
    case 'Literal':
      return () => limit(node.value)
    case 'Identifier':
      requireValue(names.has(node.name), 'unknown name ' + node.name)
      return (vars) => vars[node.name]
    case 'ConditionalExpression': {
      const test = sub(node.test),
        a = sub(node.consequent),
        b = sub(node.alternate)
      return (v) => (test(v) ? a(v) : b(v))
    }
    case 'BinaryExpression': {
      const a = sub(node.left),
        b = sub(node.right),
        op = node.operator
      if (op === '&&') return (v) => a(v) && b(v)
      if (op === '||') return (v) => a(v) || b(v)
      requireValue(Object.hasOwn(binary, op), 'operator ' + op)
      return (v) => limit(binary[op](a(v), b(v)))
    }
    case 'UnaryExpression': {
      const a = sub(node.argument)
      requireValue(Object.hasOwn(unary, node.operator), 'unary operator')
      return (v) => limit(unary[node.operator](a(v)))
    }
    case 'CallExpression': {
      const key = node.callee.name
      requireValue(node.callee.type === 'Identifier' && Object.hasOwn(math, key), 'unsupported function')
      const args = node.arguments.map(sub)
      return (v) => finite(math[key](...args.map((a) => a(v))))
    }
    default:
      throw Error('Unsupported expression ' + node.type)
  }
}
export function defaults(exp) {
  return Object.fromEntries(exp.vars.map((v) => [v.name, v.value]))
}
export function compileExperiment(exp, questions) {
  requireValue(/^[A-Z][a-zA-Z0-9]{1,35}$/.test(exp.id), 'component ID')
  requireValue(
    exp.vars.length <= 20 &&
      exp.draw.length <= 50 &&
      exp.formulas.length <= 30 &&
      exp.sliders.length <= 10 &&
      exp.buttons.length <= 12,
    'too many elements',
  )
  if (exp.scenario) return runScenario(exp)
  const names = new Set([...questions.map((q) => q.id), 'writes', 'denied', 'finalState'])
  const add = (name) => {
    requireValue(
      /^[a-z][a-zA-Z0-9]{0,31}$/.test(name) &&
        !names.has(name) &&
        !Object.hasOwn(Object.prototype, name) &&
        !['true', 'false', 'null', 'this'].includes(name),
      'bad or repeated name ' + name,
    )
    names.add(name)
  }
  const initial = defaults(exp)
  for (const v of exp.vars) {
    add(v.name)
    finite(v.value)
  }
  const expression = (s) => compile(parse(s), names)
  const derived = exp.formulas.map((f) => {
    const val = expression(f.expression)
    add(f.name)
    return [f.name, val]
  })
  for (const s of exp.sliders) {
    requireValue(
      Object.hasOwn(initial, s.variable) &&
        (!s.readout || exp.formulas.some((f) => f.name === s.readout)) &&
        s.min < s.max &&
        s.step > 0 &&
        s.min <= initial[s.variable] &&
        initial[s.variable] <= s.max,
      'slider ' + s.variable,
    )
  }
  const draw = exp.draw.map((line) => {
    const n = parse(line),
      kind = n.callee?.name
    requireValue(
      n.type === 'CallExpression' &&
        n.callee.type === 'Identifier' &&
        Object.hasOwn(shapes, kind) &&
        n.arguments.length === shapes[kind],
      'shape ' + line,
    )
    const args = n.arguments.map((a) => compile(a, names))
    return (v) => {
      const a = args.map((fn) => fn(v))
      if (kind === 'handle') {
        requireValue(Object.hasOwn(initial, a[2]) && a[3] < a[4] && a[5] < a[6], 'invalid handle')
        ;[0, 1, 3, 4, 5, 6].forEach((i) => finite(a[i]))
      } else {
        const color = a[kind === 'line' ? 4 : a.length - 1]
        requireValue(Object.hasOwn(colors, color), 'unknown color ' + color)
        a.slice(0, kind === 'text' ? 2 : kind === 'circle' ? 3 : 4).forEach(finite)
        if (kind === 'line') finite(a[5])
      }
      return { kind, a }
    }
  })
  const buttons = exp.buttons.map((b) => {
    const enabled = expression(b.enabled),
      changes = b.changes.map((c) => {
        requireValue(Object.hasOwn(initial, c.name), 'unknown state ' + c.name)
        return [c.name, expression(c.expression)]
      })
    return (v) => ({
      label: b.label,
      enabled: !!enabled(v),
      apply: () => Object.fromEntries(changes.map(([k, fn]) => [k, finite(fn(v))])),
    })
  })
  const output = expression(exp.output)
  return (state, answers, rows) => {
    const values = Object.assign(Object.create(null), initial, state, answers, {
      writes: rows.filter((e) => e.allowed).length,
      denied: rows.filter((e) => !e.allowed && !e.unresolved).length,
      finalState: rows.at(-1)?.to ?? '',
    })
    for (const [k, fn] of derived) values[k] = fn(values)
    return {
      values,
      drawing: draw.map((fn) => fn(values)),
      buttons: buttons.map((fn) => fn(values)),
      output: String(output(values)),
    }
  }
}
export function validateExperiments(m, rows, answers) {
  const list = m.experiments || []
  requireValue(list.filter((e) => !e.scenario).length <= 20, 'at most twenty components')
  const ids = new Set([
    'root',
    'board',
    'interview',
    'replay',
    'records',
    'permissions',
    'map',
    'work',
    'arch',
    'flow',
    'modules',
    'constructor',
  ])
  for (const exp of list) {
    const id = exp.id.toLowerCase()
    requireValue(!ids.has(id), 'duplicate ID')
    ids.add(id)
    const run = compileExperiment(exp, m.questions)
    const state = defaults(exp)
    const check = (x) => run({ ...state, ...x }, answers, rows)
    for (const b of check({}).buttons) if (b.enabled) check(b.apply())
    for (const s of exp.sliders) for (const n of [s.min, s.max]) check({ [s.variable]: n })
  }
}
