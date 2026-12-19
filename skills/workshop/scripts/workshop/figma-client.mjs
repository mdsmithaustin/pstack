import { hostEnv } from './host.mjs'
import { canvasCode } from './figma-canvas.mjs'
import { execFileSync, spawn } from 'node:child_process'
import { createInterface } from 'node:readline'

const endpoint = 'https://mcp.figma.com/mcp'
const allowed = new Set([
  'create_session', 'get_screenshot', 'get_metadata', 'get_variable_defs',
  'get_code_connect_map', 'get_interaction_context',
])

// Codex owns OAuth and the MCP transport. Never start a model turn or accept server requests.
export async function connectFigma() {
  // Lavish uses a session-local HOME. Only the Codex transport uses the signed-in host profile.
  const env = hostEnv('CODEX_HOME')
  if (process.env.WORKSHOP_CONNECTOR_HOME) env.HOME = process.env.WORKSHOP_CONNECTOR_HOME
  let servers
  try {
    servers = JSON.parse(execFileSync('codex', ['mcp', 'list', '--json'], {
      env, encoding: 'utf8', timeout: 15000, stdio: ['ignore', 'pipe', 'ignore'],
    }))
  } catch {
    throw Error('Cannot inspect Codex MCP connections. Check the host CLI or use local captures.')
  }
  const matches = servers.filter(s => s.enabled && s.transport?.url === endpoint)
  if (matches.length !== 1) throw Error('Expected one enabled official Figma MCP connection in Codex')
  const server = matches[0].name
  const child = spawn('codex', ['app-server'], { env, stdio: ['pipe', 'pipe', 'ignore'] })
  const pending = new Map()
  let sequence = 0
  const close = () => child.kill()
  const send = (message) => child.stdin.write(JSON.stringify(message) + '\n')
  const fail = () => {
    for (const done of pending.values()) done({ error: true })
  }
  child.on('error', fail).on('exit', fail)
  child.stdin.on('error', fail)
  createInterface({ input: child.stdout }).on('line', (line) => {
    let message
    try { message = JSON.parse(line) } catch { return }
    if (message.method && message.id != null)
      send({ id: message.id, error: { code: -32601, message: 'Unsupported request' } })
    else pending.get(message.id)?.(message)
  })
  function request(method, params) {
    return new Promise((resolve, reject) => {
      const id = ++sequence
      const timer = setTimeout(() => {
        pending.delete(id)
        reject(Error('Figma MCP timed out. Try again later.'))
      }, 60000)
      pending.set(id, (message) => {
        clearTimeout(timer)
        pending.delete(id)
        if (message.error) reject(Error('Codex could not complete ' + method + '. Check Figma MCP access.'))
        else resolve(message.result)
      })
      send({ id, method, params })
    })
  }
  try {
    await request('initialize', {
      clientInfo: { name: 'alignment', title: 'Alignment', version: '1.0.0' },
      capabilities: { experimentalApi: true },
    })
    send({ method: 'initialized' })
    const { thread } = await request('thread/start', {
      ephemeral: true, approvalPolicy: 'never', sandbox: 'read-only',
    })
    const threadId = thread.id
    const list = await request('mcpServerStatus/list', { threadId, serverName: server })
    const tools = list.data.find(s => s.name === server)?.tools
    if (!tools?.get_screenshot || !tools.get_metadata)
      throw Error('Figma reads unavailable. Check MCP sign-in and tool access.')
    return {
      close,
      tools,
      async workshop(fileKey, sessionId, input, board) {
        if (!tools.use_figma || !tools.create_session || (board && !tools.get_figjam))
          throw Error('Enable the remote Figma MCP with native file access.')
        const call = (tool, args) =>
          request('mcpServer/tool/call', { threadId, server, tool, arguments: { fileKey, sessionId, ...args } })
        if (board && input.node && input.kind === 'jam') {
          const tree = await call('get_figjam', { nodeId: input.node, includeImagesOfNodes: false })
          if (tree.isError) throw Error('Cannot inspect this FigJam section. Check the link and access.')
        }
        const skills = ['figma-use']
        if (board) skills.push('figma-use-figjam')
        if (input.kind === 'spec') skills.push('figma-spec')
        if (input.action !== 'read') skills.push('figma-generate-design')
        return call('use_figma', {
          code: canvasCode(input),
          description: 'Workshop · ' + input.action + (input.kind === 'spec' ? ' working brief' : ' question stickies'),
          skillNames: skills.map(name => 'resource:' + name).join(','),
        })
      },
      callTool({ name, arguments: args }) {
        if (!allowed.has(name) || !tools[name]) throw Error('Unsupported Figma read')
        return request('mcpServer/tool/call', { threadId, server, tool: name, arguments: args })
      },
    }
  } catch (error) {
    close()
    throw error
  }
}
