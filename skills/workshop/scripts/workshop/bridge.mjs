import fs from 'node:fs'
import path from 'node:path'

export const advanceIntent = /^(?:next round|let['’]s continue|start the next round)[.!]?$/i

// Build a private editor distribution for in-place updates and direct pin sends.
export function editor(dir) {
  const source = path.resolve('node_modules/lavish-axi'),
    out = dir + '/editor'
  const version = JSON.parse(fs.readFileSync(source + '/package.json')).version
  if (version !== '0.1.100') throw Error('Verify editor integration for Lavish ' + version)
  const cmd = out + '/dist/cli.mjs'
  fs.mkdirSync(out + '/dist', { recursive: true })
  for (const file of [
    'LICENSE',
    'THIRD-PARTY-NOTICES.md',
    'package.json',
    'dist/chrome.css',
    'dist/server.mjs',
  ])
    fs.copyFileSync(source + '/' + file, out + '/' + file)
  fs.appendFileSync(
    out + '/dist/chrome.css',
    `
:root{--sage-900:#162844;--sage-700:#29437a;--sage-300:#a6c3ff;--brass-500:#94b7ff;--brass-400:#bfd4ff;--cream-100:#f4f7fc;--font-serif:var(--font-sans);--ink-900:#101923;--ink-800:#14202e;--ink-700:#192737}
.receipt .receipt-step.is-done{color:var(--accent)}
.bar .brand .brand-mark{font:650 16px var(--font-sans);letter-spacing:-.02em}
`,
  )
  for (const folder of ['whiteboard', 'design']) {
    const target = out + '/dist/' + folder
    if (!fs.existsSync(target)) fs.cpSync(source + '/dist/' + folder, target, { recursive: true })
  }
  function patch(file, before, after) {
    let src = fs.readFileSync(source + '/dist/' + file, 'utf8')
    function replace(from, to) {
      if (src.split(from).length !== 2)
        throw Error('Unexpected Lavish integration point in ' + file + ': ' + from)
      src = src.replace(from, () => to)
    }
    function remove(start, end) {
      const i = src.indexOf(start),
        j = src.indexOf(end, i + start.length)
      if (i < 0 || j < 0) throw Error('Missing Workshop boundary: ' + start)
      replace(src.slice(i, j), '')
    }
    if (file === 'cli.mjs') {
      const prompts = '  app.post("/api/:key/prompts", async (req, res, next) => {'
      replace(
        prompts,
        `  app.post(["/api/:key/brief","/api/:key/figma","/api/:key/listener"], async (req,res) => {
        if(!isSameOriginRequest(req, allowedHostnames, allowAnyHostname))return res.sendStatus(403);
        try {
          const session=await store.findByKey(req.params.key);
          if(!session || session.status==="ended")return res.sendStatus(409);
          const dir=await canonicalFile(path10.dirname(attachmentStateRoot));
          if(session.file!==path10.join(dir,"site","index.html"))return res.sendStatus(403);
          if(req.path.endsWith("/listener")){
            const {listenerActive}=await import("../../responder.mjs");
            return res.json({active:listenerActive(dir)});
          }
          if(req.path.endsWith("/figma")){
            if(!req.headers.origin || !req.is("application/json") || allowAnyHostname)return res.sendStatus(403);
            const {exchange}=await import("../../native-figma.mjs");
            res.set("Cache-Control","no-store");
            return res.json(await exchange(dir,req.body));
          }
          if(req.body?.action==="frame" && (!req.headers.origin || !req.is("application/json") || allowAnyHostname))return res.sendStatus(403);
          const {run}=await import("../../session.mjs");
          // Wake the local long poll so the edit need not wait five seconds for its lock.
          events.emit("feedback",req.params.key);
          const result=await run("writeBrief",dir,req.body);
          res.json(result);
        } catch(error) {
          res.status(409).json({error:error.message.slice(0,250)});
        }
      });
` + prompts,
      )
      replace(
        'Your agent is not listening. If this persists, ask your agent to poll for updates from Lavish.',
        'No active listener. You can still send messages. They’ll wait for the agent to reconnect.',
      )
      remove('  app.get("/api/:key/export",', '  app.post("/api/end",')
      remove('        export: exportCommand,', '        libraries: librariesCommand')
      remove('<button class="menu-item" id="exportArtifact"', '<div class="menu-rule">')
      remove('<div class="share-overlay" id="shareDialog"', '<div class="ended-overlay layout-gate-overlay"')
      replace(
        '<span class="brand-mark">Lavish</span><span class="brand-support">Editor</span>',
        '<span class="brand-mark">PStack Workshop</span>',
      )
      replace(
        'title: title ? `${title} \\xB7 Lavish` : "Lavish Editor",',
        'title: title || "PStack Workshop",',
      )
      src = src.replace(
        /\bLavish Editor\b|\bLavish(?=-recommended| (?!server shutdown\b)[A-Za-z])/g,
        'PStack Workshop',
      )
      replace(String.raw`    const sendNowHint = isApplePlatform() ? "\u2318" : "Ctrl";` + '\n', '')
      replace(
        `Enter to queue &middot; ' + sendNowHint + '+Enter to send &middot; paste or drop an image`,
        'Enter to send &middot; Shift+Enter for a new line',
      )
      replace(
        '<button class="lavish-send" type="button">Queue</button>',
        '<button class="lavish-cancel lavish-queue" type="button">Queue</button><button class="lavish-send" type="button">Send</button>',
      )
      replace('function tryQueue() {', 'function submitPin(sendNow) {')
      replace(
        'queueKey: "", attachments: readyAttachments',
        'queueKey: "", sendNow, attachments: readyAttachments',
      )
      replace(
        'postArtifactMessage("lavish:queuePrompt", { prompt: item });',
        'postArtifactMessage("lavish:queuePrompt", { prompt: item, sendNow: options2.sendNow === true });',
      )
      replace(
        `sendButton.onclick = () => {
      tryQueue();
    };`,
        `card.querySelector(".lavish-queue").onclick = () => submitPin(false);
    sendButton.onclick = () => submitPin(true);`,
      )
      replace(
        `const sendNow = (event.ctrlKey || event.metaKey) && (!!textarea.value.trim() || attachments.hasReady());
        const queued = tryQueue();
        if (queued && sendNow) sendQueuedPrompts();`,
        'submitPin(true);',
      )
    }
    if (file === 'chrome-client.js') {
      replace('    eventReconnectDelayMs = 500;', `    if (liveEventFailures && !ended) events.get("reload")();
    eventReconnectDelayMs = 500;`)
      replace(
        '  noteAgentReply(entry.text);',
        '  noteAgentReply(entry.text);\n  if (!ended) events.get("reload")();',
      )
      // Check the local listener only across gaps in the editor's long poll.
      replace(
        'function setAgentPresence(state) {',
        `let waitingTimer, presenceVersion = 0;
function setAgentPresence(state) {
  const version = ++presenceVersion;
  clearTimeout(waitingTimer);
  if (state !== "waiting") return renderPresence(state);
  async function checkListener() {
    if (ended || version !== presenceVersion) return;
    let active = false;
    try {
      const response = await fetch("/api/"+key+"/listener", {method:"POST", signal:AbortSignal.timeout(3000)});
      active = response.ok && (await response.json()).active;
    } catch {}
    if (ended || version !== presenceVersion) return;
    const next = active ? "working" : "waiting";
    if (agentPresence !== next || presenceBanner?.hidden !== active) renderPresence(next);
    if (active) waitingTimer = setTimeout(checkListener, 1500);
  }
  waitingTimer = setTimeout(checkListener, 500);
}
function renderPresence(state) {`,
      )
      replace('Agent is busy; delivered on its next poll', 'Queued while the agent works')
      replace(
        '  ended = true;',
        '  ended = true;\n  try {sessionStorage.removeItem("workshop:unsaved:"+key)} catch {}',
      )
      const message = '  const messageSequence = ++artifactMessageSequence;'
      replace(
        message,
        `  if(msg.type==="workshop-tab" && event.ports[0] && !ended) {
        workshopWorkspace=msg.workspace;
        const port=event.ports[0], slot="workshop:unsaved:"+key;
        port.onmessage=({data:{id,value}})=>{
          if(ended || artifactLoadToken!==messageToken)return port.close();
          try {
            if(value===null)sessionStorage.removeItem(slot);
            else sessionStorage.setItem(slot,JSON.stringify(value));
            port.postMessage({id,ok:true});
          } catch {
            try {sessionStorage.removeItem(slot)} catch {}
            port.postMessage({id,ok:false});
          }
        };
        try {port.postMessage(sessionStorage.getItem(slot))} catch {port.postMessage(null)}
        return;
      }
      if(msg.type==="workshop-figma" && !ended && !terminalSubmission) {
        const reply=(result)=>postToFrame({type:"workshop-figma-receipt",id:msg.id,result});
        if(msg.request.action==="write" && !window.confirm("Publish the reviewed changes to Figma? Other people with file access can see them.")){
          reply({error:"Publishing cancelled. No changes were sent."});
          return;
        }
        fetch("/api/"+encodeURIComponent(key)+"/figma",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(msg.request)})
          .then(async response=>reply(await response.json()))
          .catch(()=>reply({error:"Missing Figma receipt. Check the file before retrying."}));
        return;
      }
      if(msg.type==="workshop-write" && !ended && !terminalSubmission) {
        const reply=(error)=>postToFrame({type:"workshop-saved",id:msg.id,error});
        fetch("/api/"+encodeURIComponent(key)+"/brief",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(msg.request)})
          .then(async response=>{
            const result=await response.json();
            if(!response.ok){reply(result.error||"Save refused.");await refreshWorkshop();return}
            try {await refreshWorkshop(result.sequence)}
            catch {return reply("Saved. Reload to see the current revision before editing again.")}
            reply("");
          }).catch(()=>reply("Check the session and reload before retrying."));
        return;
      }
` + message,
      )
      replace('warningsWrap.hidden = count === 0 || ended;', 'warningsWrap.hidden = true;')
      remove('const exportArtifactButton =', 'const endButton =')
      remove('function exportFileName()', 'function cancelArtifactLoadRecovery()')
      remove('exportArtifactButton.onclick =', 'endButton.onclick =')
      remove('    } else if (!shareDialog.hidden)', '    } else if (revisionsDrawerOpen)')
      replace('  closeShareDialog();\n', '')
      replace('title ? title + " · Lavish" : loadTimeTitle', 'title || loadTimeTitle')
      src = src.replace(/\bLavish\b/g, 'PStack Workshop')
      replace(
        'let agentPresence = "waiting";',
        'let agentPresence = "waiting", workshopSeq = 0, workshopWorkspace, workshopReady = Promise.withResolvers(), focusBrief = "", answerDraft;',
      )
      replace(
        '  if (msg.type === "lavish:queuePrompt") {',
        '  if(msg.type==="alignment-focus") { focusBrief=String(msg.focus||""); answerDraft=msg.draft; workshopReady.resolve(); }\n  if (msg.type === "lavish:queuePrompt") {',
      )
      replace(
        '  const clean = { ...prompt };\n  delete clean[internalQueueKeyField];',
        String.raw`  const clean = { ...prompt };
  if(focusBrief && !clean.prompt.startsWith("Workshop / ")) {
    const focus = JSON.parse(focusBrief);
    if(clean.tag === "message" && ${advanceIntent}.test(clean.prompt.trim())) focus.draft = answerDraft;
    clean.prompt += "\n\nCanvas focus: " + JSON.stringify(focus);
  }
  delete clean[internalQueueKeyField];`,
      )
      replace(
        'userBubbleTextHtml(entry, entry.text)',
        String.raw`userBubbleTextHtml(entry, String(entry.text || "").split("\n\nCanvas focus: ")[0].split("\n\nContext data:\n")[0])`,
      )
      replace(
        'userBubbleTextHtml(prompt, prompt.prompt)',
        String.raw`userBubbleTextHtml(prompt, String(prompt.prompt || "").split("\n\nContext data:\n")[0])`,
      )
      // Submit just the adopted pin. sendQueued() also drains unrelated drafts and approvals.
      replace('enqueuePrompt(msg.prompt);', 'enqueuePrompt(msg.prompt, null, msg.sendNow === true);')
      replace(
        'function enqueuePrompt(rawPrompt, /** @type {FeedbackPreparation | null} */ preparation = null)',
        'function enqueuePrompt(rawPrompt, preparation = null, sendNow = false)',
      )
      replace(
        '  persistQueuedPrompts();\n  render();\n  return true;',
        '  persistQueuedPrompts();\n  if (sendNow) requestSnapshot("submit", [prompt]);\n  render();\n  return true;',
      )

      replace('Done: "✅"', 'Done: "✓"')
      replace('>Working...</span>', '>Updating the design… You can add another message.</span>')
    }
    replace(before, after)
    fs.writeFileSync(out + '/dist/' + file, src)
    if (file === 'cli.mjs') {
      // Reuse the pinned editor's protocol without launching a CLI for each message.
      replace(
        'await run(process.argv.slice(2));',
        'export { canonicalFile, sessionKey, fetchJson, createPollOutput, postAgentReply, readAgentReplyStream };',
      )
      fs.writeFileSync(out + '/dist/client.mjs', src)
    }
  }
  const hook = '  function reportArtifactRevisions() {'
  patch('cli.mjs', hook, '  window.addEventListener("workshop-updated", reportArtifactRevisions);\n' + hook)
  fs.chmodSync(cmd, 0o700)
  const reload = `events.set("reload", () => {
  resetFrame().then((reloaded) => {
    if (reloaded) refreshWhiteboardSource();
  });
});`
  patch(
    'chrome-client.js',
    reload,
    `async function refreshWorkshop(minimum=0){
  const response=await fetch('/artifact/'+encodeURIComponent(key)+'/snapshot.json',{cache:'no-store'});
  if(!response.ok)throw Error('Could not read workshop revision');
  const snapshot=await response.json();
  if(snapshot.workspace!==undefined)await workshopReady.promise;
  if(snapshot.workspace!==workshopWorkspace||!Number.isSafeInteger(snapshot.sequence)||snapshot.sequence<minimum)
    throw Error("Workshop revision unavailable");
  const restored=snapshot.restoredRevision;
  if(snapshot.sequence<workshopSeq)return;
  if(snapshot.sequence===workshopSeq&&
     (!restored||restored.to!==snapshot.key||restored.sequence!==snapshot.sequence))return;
  workshopSeq=snapshot.sequence;
  postToFrame({type:'workshop-update',snapshot});
  if(snapshot.streaming)return;
  const sources=await fetchMermaidSources();
  for(const [index,record] of whiteboards){
    const source=sources.find(s=>s.index===index);
    if(!source||source.hash===record.sourceHash)continue;
    record.source=source.source;
    record.sourceHash=source.hash;
    const update={type:'lavish-whiteboard:sourceChanged',source:source.source,sourceHash:source.hash};
    postToInlineWhiteboard(index,update);
    if(overlayIndex===index)postToWhiteboardOverlay(update);
  }
}
events.set("reload",()=>refreshWorkshop().catch(()=>setTimeout(()=>refreshWorkshop().catch(()=>setChromeOutdated(true,"Refresh to load the workshop update.")),800)));`,
  )
  return cmd
}
