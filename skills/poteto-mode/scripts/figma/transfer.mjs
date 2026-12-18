import { createServer } from 'node:http'
import { inspect, render } from './design.mjs'
import { compare } from './review.mjs'

function page(html) {
  const chunks = html.match(/.{1,400}/g) || []
  return `<!doctype html><html lang="en"><meta charset="utf-8">
 <title>Alignment transfer</title><style>
 body{font:17px/1.5 system-ui;background:#f3f5ee;color:#103435;max-width:760px;margin:8vh auto;padding:20px}main{background:white;border-radius:22px;padding:28px}h1{letter-spacing:-.04em;font-size:40px}button,textarea{font:inherit;padding:14px 20px;border:0;border-radius:12px}button{background:#133;color:white;cursor:pointer}textarea{display:block;box-sizing:border-box;width:100%;margin:12px 0;background:#eff3ef}#output{height:225px;font:14px/1.6 monospace}summary{cursor:pointer}b{font-size:13px;letter-spacing:.13em}</style>
 <b>ALIGNMENT &nbsp; / &nbsp; LOCAL TRANSFER</b>
 <h1>${html ? 'Review a choice in Figma' : 'Inspect a Design selection'}</h1>
 <main>${html ? '<button id="copy">Copy editable frames</button><p>Paste into an empty private Design canvas. Use Present to explore. Edit the option number and notes in Design, then copy the entire Review frame.</p>' : '<p>Copy only the allowed selection. The inventory includes layer names, hidden text and interaction targets. Inspect before sharing.</p>'}
 <textarea id="input" aria-label="Paste selection" placeholder="Paste a Design selection here"></textarea>
 <p id="message" role="status">Only the local reader receives the selection. No workshop changes.</p>
 <textarea readonly id="output" aria-label="Result"></textarea>
 <button id="save" disabled>Save JSON</button>
 ${html ? '<details><summary>Manual transfer · ' + html.length + ' characters</summary>' + chunks.map((s, i) => '<textarea readonly aria-label="Chunk ' + i + '">' + s.replaceAll('<', '&lt;') + '</textarea>').join('') + '</details>' : ''}</main>
 <script>
 const get=id=>document.getElementById(id),say=t=>get('message').textContent=t
 if(get('copy'))get('copy').onclick=async()=>{
 try{
 const html=Array.from(document.querySelectorAll('details textarea'),t=>t.value).join('')
 await navigator.clipboard.write([new ClipboardItem({'text/html':new Blob([html],{type:'text/html'})})])
 say('Copied. Check the destination before pasting.')
 }catch{say('Clipboard unavailable. Keep the review JSON and use the approved editor path.')}
 }
 get('input').onpaste=async e=>{
 e.preventDefault()
 get('output').value='';get('save').disabled=true
 try{
 const data=e.clipboardData.getData('text/html').split('(figma)')[1]?.split('(')[0]
 if(!data)throw Error('No native selection found.')
 const response=await fetch('/inspect',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
 const value=await response.json()
 if(!response.ok)throw Error(value.error)
 get('output').value=JSON.stringify(value,null,2);get('save').disabled=false
 say('Check the extracted fields before saving. No identity or approval is verified.')
 }catch(err){say(err.message)}
 }
 get('save').onclick=()=>{
 const a=document.createElement('a')
 a.download='${html ? 'selection' : 'inventory'}.json'
 a.href=URL.createObjectURL(new Blob([get('output').value],{type:'application/json'}))
 a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
 }
 </script></html>`
}
export function transfer(base) {
  const html = page(base ? render(base) : '')
  const server = createServer(async (req, res) => {
    const send = (code, data, type = 'application/json') => {
      res.writeHead(code, {
        'Content-Type': type + '; charset=utf-8',
        'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy':
          "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
      })
      res.end(type === 'application/json' ? JSON.stringify(data) : data)
    }
    const host = '127.0.0.1:' + server.address().port
    if (req.headers.host !== host) return send(403, {})
    if (req.url === '/' && req.method === 'GET') return send(200, html, 'text/html')
    if (
      req.method !== 'POST' ||
      req.url !== '/inspect' ||
      req.headers.origin !== 'http://' + host ||
      req.headers['content-type'] !== 'application/json'
    )
      return send(403, {})
    try {
      let text = ''
      for await (const chunk of req) {
        text += chunk.toString('latin1')
        if (text.length > 8100000) return send(413, { error: 'Select fewer layers.' })
      }
      const value = inspect(JSON.parse(text), base)
      if (base) compare(base, { questions: [base.question] }, value)
      send(200, value)
    } catch {
      send(400, {
        error: base
          ? 'Copy one matching Review frame. Check the revision, option number, role notes and original layers.'
          : 'Unsupported selection. Try fewer layers or use a reviewed export.',
      })
    }
  })
  return server
}
