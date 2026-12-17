import fs from 'node:fs'
import path from 'node:path'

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
      remove('  app.get("/api/:key/export",', '  app.post("/api/end",')
      remove('        export: exportCommand,', '        libraries: librariesCommand')
      remove('<button class="menu-item" id="exportArtifact"', '<div class="menu-rule">')
      remove('<div class="share-overlay" id="shareDialog"', '<div class="ended-overlay layout-gate-overlay"')
      replace(
        '<span class="brand-mark">Lavish</span><span class="brand-support">Editor</span>',
        '<span class="brand-mark">Alignment Workshop</span>',
      )
      replace(
        'title: title ? `${title} \\xB7 Lavish` : "Lavish Editor",',
        'title: title || "Alignment Workshop",',
      )
      src = src.replace(
        /<(!doctype html|div class="layout"|div class="ended-overlay layout-gate-overlay"|title>Lavish Whiteboard).*$/gm,
        (line) => line.replace(/\bLavish( Editor)?\b/g, 'Alignment Workshop'),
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
      replace('warningsWrap.hidden = count === 0 || ended;', 'warningsWrap.hidden = true;')
      remove('const exportArtifactButton =', 'const endButton =')
      remove('function exportFileName()', 'function cancelArtifactLoadRecovery()')
      remove('exportArtifactButton.onclick =', 'endButton.onclick =')
      remove('    } else if (!shareDialog.hidden)', '    } else if (revisionsDrawerOpen)')
      replace('  closeShareDialog();\n', '')
      replace('title ? title + " · Lavish" : loadTimeTitle', 'title || loadTimeTitle')
      src = src.replace(/\bLavish\b/g, 'Alignment Workshop')
      replace(
        'let agentPresence = "waiting";',
        'let agentPresence = "waiting", workshopSeq = 0, focusBrief = "";',
      )
      replace(
        '  if (msg.type === "lavish:queuePrompt") {',
        '  if(msg.type==="alignment-focus") focusBrief=String(msg.focus||"");\n  if (msg.type === "lavish:queuePrompt") {',
      )
      replace(
        '  const clean = { ...prompt };\n  delete clean[internalQueueKeyField];',
        '  const clean = { ...prompt };\n  if(focusBrief && !clean.prompt.startsWith("Workshop / ")) clean.prompt += "\\n\\nCanvas focus: " + focusBrief;\n  delete clean[internalQueueKeyField];',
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
    `async function refreshWorkshop(){
  const response=await fetch('/artifact/'+encodeURIComponent(key)+'/snapshot.json',{cache:'no-store'});
  if(!response.ok)throw Error('Could not read workshop revision');
  const snapshot=await response.json();
  if(snapshot.sequence<=workshopSeq)return;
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
