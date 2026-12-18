import { subjects } from './subjects.mjs'
import fs from 'node:fs'
import path from 'node:path'
import { createHash } from 'node:crypto'
import { attach, frame } from './snapshots.mjs'
import { connectFigma } from './figma-client.mjs'

function readObject(result, name) {
  try {
    const value = result.structuredContent ?? JSON.parse(result.content[0].text)
    if (value && typeof value === 'object' && !Array.isArray(value)) return value
  } catch {}
  throw Error('Unexpected Figma response for ' + name)
}

function mappings(result) {
  const entries = Object.entries(readObject(result, 'Code Connect'))
  return Object.fromEntries(entries.map(([id, entry]) => {
    const { componentName = null, version = null, label = null, hasTemplate = null, source } = entry
    const url = URL.canParse(source) && new URL(source)
    const safe = url && url.protocol === 'https:' && !url.username && !url.password
    return [id, { componentName, version, label, hasTemplate, source: safe ? url.origin + url.pathname : '' }]
  }))
}

function interactions(result, id) {
  const text = result.content[0]?.text || ''
  const count = /Interactions \((\d+)\/(\d+)\)/.exec(text)
  const rows = text.split('\n').filter(line => line.startsWith('- interaction '))
  if (!text.startsWith('Scope ' + id + ' ') || !count || rows.length !== +count[1] || +count[1] !== +count[2])
    throw Error('Incomplete Figma interaction data. Check the selected frame.')
  return rows.sort()
}

function metadata(result, id) {
  const xml = result.content[0]?.text || ''
  const node = /^<(?:frame|instance|component|section|group)\s+([^>]+)>/.exec(xml)
  if (!node) throw Error('Select a specific Figma frame or component')
  const props = Object.fromEntries([...node[1].matchAll(/(\w+)="([^"]*)"/g)].map(m => [m[1], m[2]]))
  const { name, width, height } = props
  if (props.id !== id || !name || !(+width > 0 && +height > 0))
    throw Error('Figma returned a different or empty node')
  // Placement of the whole comp on its page is unrelated to a decision.
  const layers = createHash('sha256').update(xml.slice(node[0].length).trim()).digest('hex')
  return { id, name, width, height, layers }
}

async function capture(client, url, sessionId, dir, index) {
  const fileKey = new URL(url).pathname.split('/')[2]
  const nodeId = new URL(url).searchParams.get('node-id').replace('-', ':')
  const read = async (name, options = {}) => {
    const args = { fileKey, nodeId, ...options }
    if (sessionId && client.tools[name].inputSchema?.properties?.sessionId) args.sessionId = sessionId
    const result = await client.callTool({ name, arguments: args })
    if (result.isError) throw Error('Cannot read ' + name + '. Check Figma access and rate limits.')
    return result
  }
  const [meta, shot, vars, map, actions] = await Promise.all([
    read('get_metadata'),
    read('get_screenshot', { enableBase64Response: true, maxDimension: 1024 }),
    client.tools.get_variable_defs && read('get_variable_defs'),
    client.tools.get_code_connect_map && read('get_code_connect_map'),
    client.tools.get_interaction_context && read('get_interaction_context', { limit: 1000 }),
  ])
  const root = metadata(meta, nodeId)
  const evidence = { frame: root }
  // Only inline MCP content is permitted. Never follow asset URLs or run supplied commands.
  const data = shot.content.find(c => c.type === 'image' && c.mimeType === 'image/png')?.data
  if (!data || data.length > 12 * 1024 * 1024) throw Error('Expected a bounded inline PNG from Figma')
  const png = 'frame-' + index + '.png'
  fs.writeFileSync(path.join(dir, png), Buffer.from(data, 'base64'), { flag: 'wx', mode: 0o600 })
  if (vars) evidence.variables = readObject(vars, 'variables')
  if (map) evidence.components = mappings(map)
  if (actions) evidence.interactions = interactions(actions, nodeId)
  const count = (entries, label) => (entries ? Object.keys(entries).length : 'Unavailable') + ' ' + label
  const facts = [
    root.width + ' × ' + root.height + ' · ' + count(evidence.components, 'mappings') + ' · ' +
      count(evidence.variables, 'definitions'),
    evidence.interactions?.length && evidence.interactions.every(s => s.includes(' | ON_HOVER -> '))
      ? evidence.interactions.length + ' hover interactions. No click path returned.'
      : count(evidence.interactions, 'prototype interactions'),
  ]
  return { url, png, revision: 'Figma MCP', observedAt: new Date().toISOString(), facts, evidence }
}

export function bindings(model, links) {
  const sources = {}
  for (const link of links) {
    const i = link.indexOf('=')
    const id = link.slice(0, i)
    const url = frame(link.slice(i + 1))
    if (!url || !subjects(model).some(q => q.id === id) || Object.hasOwn(sources, id))
      throw Error('Use one --figma Q1=URL per decision or S1=URL per source, with a Figma Design node link')
    sources[id] = url
  }
  return sources
}

export async function previewFrame(model, link, dir, connect) {
  const url = typeof link === 'string' && link.length <= 2000 && frame(link)
  if (!url) throw Error('Paste a Figma Design frame link with a numeric node ID.')
  const existing = model.sources || []
  if (existing.length >= 60) throw Error('This brief already has 60 design sources.')
  if (subjects(model).some(s => frame(s.reference?.url) === url))
    throw Error('This frame is already in the brief. Open its source to check for changes.')
  let n = 1
  while (existing.some(s => s.id === 'S' + n)) n++
  const id = 'S' + n
  const next = { ...model, sources: [...existing, { id, prompt: 'Figma frame' }] }
  const result = await pull(next, { [id]: url }, dir, connect)
  const source = result.design.sources.at(-1)
  source.prompt = source.reference.label
  return { ...result, id, url }
}

export async function pull(model, sources, dir, connect = connectFigma) {
  const urls = [...new Set(Object.values(sources))]
  if (!urls.length || urls.some(url => !url || frame(url) !== url))
    throw Error('No approved Figma frames to check')
  const working = structuredClone(model)
  const staging = fs.mkdtempSync(path.join(dir, 'figma-'))
  let client
  try {
    client = await connect()
    let sessionId
    if (client.tools.create_session) {
      const result = await client.callTool({
        name: 'create_session',
        arguments: { fileKey: new URL(urls[0]).pathname.split('/')[2], description: 'Check Alignment decision frames' },
      })
      if (result.isError) throw Error('Cannot start Figma session')
      sessionId = readObject(result, 'session').sessionId
      if (!sessionId) throw Error('Missing Figma session')
    }
    const inputs = []
    for (const url of urls) {
      const input = await capture(client, url, sessionId, staging, inputs.length)
      inputs.push(input)
      for (const q of subjects(working).filter(q => sources[q.id] === url)) {
        const same = frame(q.reference?.url) === url
        if (!same) q.reference = { label: input.evidence.frame.name.slice(0, 100), url, revision: 'Figma MCP' }
        const prior = q.reference.snapshot
        if (prior?.evidence) {
          const old = JSON.parse(fs.readFileSync(path.join(dir, 'references', prior.evidence + '.json')))
          for (const field of ['components', 'variables', 'interactions'])
            if (old[field] && !input.evidence[field]) throw Error('Missing previously available ' + field)
        }
      }
    }
    return attach(working, inputs, staging, dir)
  } finally {
    client?.close()
    fs.rmSync(staging, { recursive: true, force: true })
  }
}
