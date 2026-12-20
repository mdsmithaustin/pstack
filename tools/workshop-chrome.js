test("Workshop chrome sends only B and keeps A queued", async () => {
  const batches = [];
  const chrome = await createChromeHarness({
    fetchImpl: async (url, init) => {
      if (url.endsWith("/prompts")) batches.push(JSON.parse(init.body).prompts.map((pin) => pin.prompt));
      return { ok: true, json: async () => ({ status: "queued" }) };
    },
  });
  for (const [prompt, sendNow] of [["A", false], ["B", true]]) {
    chrome.sendFrameMessage({
      type: "lavish:queuePrompt",
      prompt: { prompt, selector: "main > p", tag: "p", text: "Example" },
      sendNow,
    });
  }
  assert.equal(chrome.postedToFrame.filter((message) => message.type === "lavish:requestSnapshot").length, 1);
  chrome.sendSnapshot("uid=1 body");
  await flushPromises();
  assert.deepEqual(batches, [["B"]]);
  assert.deepEqual(chrome.queued().map((pin) => pin.prompt), ["A"]);
});

test("Workshop chrome retries a failed diagram read and ignores late revisions", async () => {
  let sequence = 0;
  const late = Promise.withResolvers();
  const diagram = (hash) => ({
    ok: true,
    json: async () => ({ sources: [{ index: 0, source: "flowchart TD; A-->" + hash, hash }] }),
  });
  const reads = [{ ok: false }, diagram("B"), late.promise, diagram("D")];
  const chrome = await createChromeHarness({
    fetchImpl: async (url) => {
      if (url.endsWith("/snapshot.json")) return { ok: true, json: async () => ({ sequence }) };
      if (sequence && url.endsWith("/mermaid-sources")) return reads.shift();
      return whiteboardFetch(url);
    },
  });
  const inline = await initializeInlineWhiteboard(chrome);
  const reload = chrome.eventSource().listeners.get("reload");
  const changes = () => inline.posted.filter((m) => m.type === "lavish-whiteboard:sourceChanged").map((m) => m.sourceHash);
  sequence = 1;
  reload();
  await flushPromises();
  chrome.runTimers(800);
  await flushPromises();
  assert.deepEqual(changes(), ["B"]);
  sequence = 2;
  reload();
  await flushPromises();
  sequence = 3;
  reload();
  await flushPromises();
  late.resolve(diagram("C"));
  await flushPromises();
  assert.deepEqual(changes(), ["B", "D"]);
});
