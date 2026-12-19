import { strict as assert } from 'node:assert'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium } from 'playwright'

const cli = path.resolve(import.meta.dirname, '../../skills/workshop/scripts/workshop.mjs')
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'frame-review-'))
const session = temp + '/session'
const bundle = temp + '/export'
const env = { ...process.env, UNRELATED_SECRET: 'private', PATH: temp + path.delimiter + process.env.PATH }
const run = (cmd, dir = session, ...args) => JSON.parse(execFileSync(process.execPath, [cli, cmd, dir, ...args],
  { stdio: 'pipe', encoding: 'utf8', env }))
const write = (name, obj) => {
  const file = temp + '/' + name + '.json'
  fs.writeFileSync(file, JSON.stringify(obj))
  return file
}
const state = () => JSON.parse(fs.readFileSync(session + '/state.json'))
const link = 'https://www.figma.com/design/ABC/Returns?node-id=1-5'
const excerpt = 'Pay after receipt.'
const brief = 'Day 32\n\n' + excerpt
const png = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR7kAAAAASUVORK5CYII='
fs.writeFileSync(temp + '/screen.png', Buffer.from(png, 'base64'))
fs.writeFileSync(temp + '/codex', `#!/usr/bin/env node
if (process.env.UNRELATED_SECRET) process.exit(1)
if (process.argv[2] === 'mcp') {
  console.log(JSON.stringify([{enabled:true,name:'Figma',transport:{url:'https://mcp.figma.com/mcp'}}]))
} else {
  if (process.argv[2] !== 'app-server') process.exit(1)
  require('node:readline').createInterface({ input: process.stdin }).on('line', line => {
    const {id,method,params} = JSON.parse(line)
    if (id == null) return
    const tools = {get_screenshot:{},get_metadata:{},get_interaction_context:{}}
    let result = {}
    if (method === 'thread/start') result = { thread: {id:'test'} }
    if (method === 'mcpServerStatus/list') result = { data:[{name:'Figma',tools}] }
    if (method === 'mcpServer/tool/call') {
      const node = params.arguments.nodeId
      if (!Object.hasOwn(tools,params.tool)) process.exit(2)
      const text = params.tool === 'get_metadata'
        ? '<frame id="' + node + '" name="Return ' + node + '" width="100" height="80" />'
        : 'Scope ' + node + ' "Return"\\nInteractions (1/1):\\n- interaction 1:1 | ON_CLICK -> NAVIGATE_TO 1:6'
      result = node === '1:9' ? {isError:true} : { content: [params.tool === 'get_screenshot'
        ? {type:'image',mimeType:'image/png',data:'${png}'} : {type:'text',text}] }
    }
    console.log(JSON.stringify({id,result}))
  })
}
`, { mode: 0o700 })

const browser = await chromium.launch({ executablePath: process.env.CHROME })
try {
  const page = await browser.newPage()
  page.setDefaultTimeout(8000)
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  const info = run('open', session, write('input', {
    brief, design: { title: 'Returns' },
    walkthrough: [{ title: 'Try a return', caption: '</script><script>alert(1)</script>',
      png: 'screen.png', action: 'Submit', hit: [10, 10, 50, 50] }],
  }))
  const build = execFileSync(process.execPath, [cli, 'prepare'], { encoding: 'utf8' }).trim()
  const { run: poll } = await import(build + '/session.mjs')
  const lock = session + '/session.lock'
  fs.writeFileSync(lock, String(process.pid), { flag: 'wx' })
  for (const cmd of ['listen', 'watch-figma'])
    assert.equal((await poll(cmd, session, '1')).event, 'busy')
  assert.equal(fs.readFileSync(lock, 'utf8'), String(process.pid))
  fs.unlinkSync(lock)
  const sync = (url, key = state().key) => run('sync', session, write('frame', { key, url, passage: excerpt }))
  assert.throws(() => sync(link, 'old'), /brief changed/)
  assert.throws(() => sync(link.replace('figma.com', 'figma.com.fake')), /Figma Design/)
  assert.throws(() => sync(link.replace('1-5', '1-9')), /access/)
  assert.equal(state().key, info.key)
  await page.goto(info.url)
  const f = page.frameLocator('#artifact')
  const click = name => f.getByRole('button', {name, exact:true}).first().click()
  const dlg = f.locator('dialog[open]')
  async function openWalkthrough(version) {
    const link = f.getByRole('link', { name: /Walkthrough/ }).first()
    assert.equal(await link.getAttribute('href'), 'walkthrough.html')
    const [tour] = await Promise.all([page.waitForEvent('popup'), link.click()])
    await tour.getByText('Draft v' + version + ' · Read only', { exact: true }).waitFor()
    return tour
  }
  await (await openWalkthrough(1)).close()
  const review = () => dlg.getByRole('heading', {name:'Review Figma frame'}).waitFor()
  const send = async action => {
    const receipt = page.waitForResponse(r => r.url().endsWith('/prompts') && r.request().method() === 'POST')
    await action()
    await receipt
    return run('next', session, '8')
  }
  await page.evaluate(() => window.addEventListener('message', e => {
    if (e.data?.type === 'alignment-focus') window.excerpt = JSON.parse(e.data.focus).passage
  }))
  await f.locator('.ProseMirror p').nth(1).click()
  await f.locator('.ProseMirror p').nth(1).evaluate(el => {
    const range = document.createRange()
    range.selectNodeContents(el)
    window.getSelection().removeAllRanges()
    window.getSelection().addRange(range)
    document.dispatchEvent(new Event('selectionchange'))
  })
  await page.waitForFunction(text => window.excerpt === text, excerpt)
  await page.locator('#chatInput').fill(link)
  assert.ok((await send(() => page.locator('#send').click())).proposal)
  await review()
  assert.equal(await dlg.getByLabel('Exact excerpt').inputValue(), excerpt)
  assert.equal(state().base.sources, undefined)
  assert.equal(state().figma, undefined)
  assert.throws(() => run('export', session, bundle), /proposal/)
  await click('Discard')
  await dlg.waitFor({state:'hidden'})
  assert.equal(state().figma, undefined)
  assert.equal(state().base.sources, undefined)
  assert.ok(sync(link).proposal)
  await page.reload()
  await review()
  await click('Keep frame')
  await dlg.waitFor({state:'hidden'})
  assert.equal(state().n, 2)
  assert.throws(() => sync(link), /already/)
  await click('Add Figma frame')
  await dlg.getByLabel('Figma frame link').evaluate((element, url) => {
    const clipboardData = new DataTransfer()
    clipboardData.setData('text/plain', url)
    element.dispatchEvent(new ClipboardEvent('paste', { clipboardData, bubbles:true, cancelable:true }))
  }, link.replace('1-5','1-6'))
  await review()
  await dlg.getByLabel('Exact excerpt').fill('Made up')
  assert.ok(await dlg.getByRole('button',{name:'Keep frame'}).isDisabled())
  await dlg.getByLabel('Brief passage').selectOption(excerpt)
  await click('Keep frame')
  await dlg.waitFor({state:'hidden'})
  assert.deepEqual(state().base.sources.map(s => s.passage), [excerpt, excerpt])
  assert.equal(state().n, 3)
  assert.equal(state().brief, brief)
  assert.equal((await send(() => click('Check Figma'))).proposal, false)
  assert.equal(state().n, 3)
  const tour = await openWalkthrough(3)
  await tour.getByText('Returns',{exact:true}).waitFor()
  run('export', session, bundle)
  const saved = bundle + '/walkthrough.html'
  assert.ok(!fs.readFileSync(saved,'utf8').includes('<script>alert(1)'))
  await tour.goto(pathToFileURL(saved).href)
  await tour.keyboard.press('ArrowRight')
  await tour.locator('figure img').evaluate(img => img.decode())
  await tour.getByRole('button',{name:'Submit',exact:true}).click()
  await tour.getByRole('button',{name:/Follow.*1:6/}).click()
  await tour.getByText('Return 1:6',{exact:true}).waitFor()
  await tour.locator('figure img').evaluate(img => img.decode())
  assert.equal(state().n, 3)
  run('open', temp + '/offline', bundle + '/design.json')
  assert.ok(fs.existsSync(temp + '/offline/site/walkthrough.html'))
  assert.throws(() => run('open', temp + '/bad', write('bad',{brief,walkthrough:[
    {title:'Invalid',caption:'Test',png:'../screen.png'}]})), /Invalid/)
  await click('Markdown')
  const editor = f.getByLabel('Markdown source')
  const local = brief + '\n\nUnsaved clarification.'
  await editor.fill(local)
  for (const [action, version] of [['Discard', 3], ['Keep frame', 4]]) {
    assert.ok(sync(link.replace('1-5', '1-7')).proposal)
    await review()
    await click(action)
    await dlg.getByRole('button', { name: 'Review with v' + version }).click()
    await dlg.getByRole('button', { name: 'Close' }).click()
    assert.equal(await editor.inputValue(), local)
    assert.equal(state().brief, brief)
    assert.equal(state().n, version)
  }
  await click('Review changes')
  await dlg.getByRole('button', { name: 'Save draft' }).click()
  await f.locator('.brief-actions').getByText('Draft v5').waitFor()
  assert.equal(state().brief, local)
  assert.deepEqual(errors, [])
  console.log('Frame intake, discard, one review, no-op refresh and offline walkthrough passed.')
} finally {
  await browser.close()
  for (const folder of [session,temp + '/offline']) if (fs.existsSync(folder + '/state.json')) run('close', folder)
  fs.rmSync(temp,{recursive:true,force:true})
}
