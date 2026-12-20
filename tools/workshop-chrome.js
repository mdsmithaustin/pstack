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

  const banner = chrome.element("outdatedBanner");
  for (const [start, completed, hash] of [[4, 5, "F"], [6, 6, "G"]]) {
    const retry = Promise.withResolvers();
    reads.push({ ok: false }, retry.promise, diagram(hash));
    sequence = start;
    reload();
    await flushPromises();
    chrome.runTimers(800);
    await flushPromises();
    sequence = completed;
    reload();
    await flushPromises();
    assert.equal(changes().at(-1), hash);
    retry.reject(new Error("Late diagram failure"));
    await flushPromises();
    assert.equal(banner.hidden, true);
  }

  reads.push({ ok: false }, { ok: false });
  sequence = 7;
  reload();
  await flushPromises();
  chrome.runTimers(800);
  await flushPromises();
  assert.equal(banner.hidden, false);
});

for (const [outcome, error] of [["accepted", ""], ["refused", "Revision changed"]]) {
  test(`Workshop chrome retries diagrams without changing the ${outcome} write receipt`, async () => {
    const snapshot = Promise.withResolvers();
    const diagram = Promise.withResolvers();
    let writes = 0;
    let reads = 0;
    const chrome = await createChromeHarness({
      fetchImpl: async (url) => {
        if (url.endsWith("/brief")) {
          writes++;
          return { ok: outcome === "accepted", json: async () => (error ? { error } : { sequence: 1 }) };
        }
        if (url.endsWith("/snapshot.json")) return snapshot.promise;
        if (writes && url.endsWith("/mermaid-sources")) {
          if (++reads === 1) return diagram.promise;
          return { ok: true, json: async () => ({ sources: [{ index: 0, source: "A-->C", hash: "new" }] }) };
        }
        return whiteboardFetch(url);
      },
    });
    const inline = await initializeInlineWhiteboard(chrome);
    const receipts = () => chrome.postedToFrame.filter((m) => m.type === "workshop-saved").map((m) => [m.id, m.error]);
    chrome.sendFrameMessage({ type: "workshop-write", id: "save-1", request: { action: "save" } });
    await flushPromises();
    assert.deepEqual(receipts(), error ? [["save-1", error]] : []);
    snapshot.resolve({ ok: true, json: async () => ({ sequence: 1, key: "current" }) });
    await flushPromises();
    const messages = chrome.postedToFrame
      .filter((m) => m.type === "workshop-update" || m.type === "workshop-saved")
      .map((m) => m.type === "workshop-update" ? m.snapshot.key : m.id);
    assert.deepEqual(messages, error ? ["save-1", "current"] : ["current", "save-1"]);
    assert.deepEqual(receipts(), [["save-1", error]]);
    diagram.resolve({ ok: false });
    await flushPromises();
    chrome.runTimers(800);
    await flushPromises();
    assert.equal(writes, 1);
    assert.deepEqual(receipts(), [["save-1", error]]);
    assert.ok(inline.posted.some((m) => m.type === "lavish-whiteboard:sourceChanged" && m.sourceHash === "new"));
  });
}

test("Workshop chrome reports only unresolved snapshot failures", async () => {
  for (const caller of ["reload", "refused", "accepted"]) {
    for (const delivered of caller === "accepted" ? [3, 2, 1, 0] : [3, 0]) {
      const retry = Promise.withResolvers();
      const snapshots = [{ ok: false }, retry.promise, { ok: true, json: async () => ({ sequence: delivered }) }];
      const chrome = await createChromeHarness({
        fetchImpl: async (url) => {
          if (url.endsWith("/snapshot.json")) return snapshots.shift();
          if (url.endsWith("/brief")) {
            const ok = caller === "accepted";
            return { ok, json: async () => (ok ? { sequence: 2 } : { error: "Conflict" }) };
          }
          return whiteboardFetch(url);
        },
      });
      const reload = chrome.eventSource().listeners.get("reload");
      if (caller === "reload") reload();
      else chrome.sendFrameMessage({ type: "workshop-write", id: "save-2", request: { action: "save" } });
      await flushPromises();
      chrome.runTimers(800);
      await flushPromises();
      if (delivered) {
        reload();
        await flushPromises();
        assert.ok(chrome.postedToFrame.some((m) => m.type === "workshop-update" && m.snapshot.sequence === delivered));
      }
      retry.reject(new Error("Snapshot unavailable"));
      await flushPromises();
      assert.equal(chrome.element("outdatedBanner").hidden, delivered > 0 || caller === "accepted", caller);
      const receipts = chrome.postedToFrame.filter((m) => m.type === "workshop-saved");
      assert.equal(receipts.length, caller === "reload" ? 0 : 1);
      if (caller === "refused") assert.equal(receipts[0].error, "Conflict");
      if (caller === "accepted") {
        if (delivered >= 2) assert.equal(receipts[0].error, "");
        else assert.match(receipts[0].error, /Saved.*Reload/);
      }
    }
  }
});

test("Workshop chrome waits for the committed revision before acknowledging a write", async () => {
  const snapshots = [1, 2];
  const chrome = await createChromeHarness({
    fetchImpl: async (url) => {
      if (url.endsWith("/brief")) return { ok: true, json: async () => ({ sequence: 2 }) };
      if (url.endsWith("/snapshot.json")) return { ok: true, json: async () => ({ sequence: snapshots.shift() }) };
      return whiteboardFetch(url);
    },
  });
  chrome.sendFrameMessage({ type: "workshop-write", id: "save-2", request: { action: "save" } });
  await flushPromises();
  assert.ok(!chrome.postedToFrame.some((m) => m.type === "workshop-saved"));
  chrome.runTimers(800);
  await flushPromises();
  const messages = chrome.postedToFrame.filter((m) => m.type === "workshop-saved" || m.snapshot?.sequence === 2);
  assert.deepEqual(messages.map((m) => m.type), ["workshop-update", "workshop-saved"]);
  assert.equal(messages[1].error, "");
});

test("Workshop chrome warns when only an older snapshot request succeeds", async () => {
  for (const caller of ["reload", "refused"]) {
    const older = Promise.withResolvers();
    const latest = Promise.withResolvers();
    const snapshots = [{ ok: true, json: async () => ({ sequence: 1 }) }, older.promise, latest.promise, { ok: false }];
    const chrome = await createChromeHarness({
      fetchImpl: async (url) => {
        if (url.endsWith("/brief")) return { ok: false, json: async () => ({ error: "Conflict" }) };
        if (url.endsWith("/snapshot.json")) return snapshots.shift();
        return whiteboardFetch(url);
      },
    });
    const reload = chrome.eventSource().listeners.get("reload");
    reload();
    await flushPromises();
    reload();
    if (caller === "reload") reload();
    else chrome.sendFrameMessage({ type: "workshop-write", id: "save-3", request: { action: "save" } });
    await flushPromises();
    older.resolve({ ok: true, json: async () => ({ sequence: 2 }) });
    await flushPromises();
    const updates = chrome.postedToFrame.filter((m) => m.type === "workshop-update");
    assert.deepEqual(updates.map((m) => m.snapshot.sequence), [1, 2]);
    latest.reject(new Error("Latest snapshot unavailable"));
    await flushPromises();
    chrome.runTimers(800);
    await flushPromises();
    assert.equal(chrome.element("outdatedBanner").hidden, false, caller);
    assert.equal(chrome.element("outdatedText").textContent, "Refresh to load the workshop update.", caller);
    const receipts = chrome.postedToFrame.filter((m) => m.type === "workshop-saved");
    assert.deepEqual(receipts.map((m) => m.error), caller === "refused" ? ["Conflict"] : []);
  }
});

test("Workshop chrome credits a retry started after another refresh began", async () => {
  for (const caller of ["reload", "refused"]) {
    const latestRetry = Promise.withResolvers();
    const snapshots = [
      { ok: false },
      { ok: false },
      { ok: true, json: async () => ({ sequence: 3 }) },
      latestRetry.promise,
    ];
    const chrome = await createChromeHarness({
      fetchImpl: async (url) => {
        if (url.endsWith("/snapshot.json")) return snapshots.shift();
        if (url.endsWith("/brief")) return { ok: false, json: async () => ({ error: "Conflict" }) };
        return whiteboardFetch(url);
      },
    });
    const reload = chrome.eventSource().listeners.get("reload");
    reload();
    await flushPromises();
    if (caller === "reload") reload();
    else chrome.sendFrameMessage({ type: "workshop-write", id: "save-3", request: { action: "save" } });
    await flushPromises();
    chrome.runTimers(800);
    await flushPromises();
    assert.ok(chrome.postedToFrame.some((m) => m.type === "workshop-update" && m.snapshot.sequence === 3));
    latestRetry.reject(new Error("Latest retry failed"));
    await flushPromises();
    assert.equal(chrome.element("outdatedBanner").hidden, true, caller);
    const receipts = chrome.postedToFrame.filter((m) => m.type === "workshop-saved");
    assert.deepEqual(receipts.map((m) => m.error), caller === "refused" ? ["Conflict"] : []);
  }
});

test("Workshop chrome replays the newest startup revision when the canvas is ready", async () => {
  let sequence = 0;
  const chrome = await createChromeHarness({
    fetchImpl: async (url) => url.endsWith("/snapshot.json")
      ? { ok: true, json: async () => ({ sequence: ++sequence }) }
      : whiteboardFetch(url),
  });
  const reload = chrome.eventSource().listeners.get("reload");
  reload();
  await flushPromises();
  reload();
  await flushPromises();
  chrome.postedToFrame.length = 0;
  const ready = { type: "alignment-focus", focus: "{}" };
  chrome.sendFrameMessage({ ...ready, artifact_load_token: "previous" });
  assert.equal(chrome.postedToFrame.length, 0);
  chrome.sendFrameMessage(ready);
  chrome.sendFrameMessage(ready);
  const updates = chrome.postedToFrame.filter((m) => m.type === "workshop-update");
  assert.deepEqual(updates.map((m) => m.snapshot.sequence), [2]);
});

test("Workshop chrome retains feedback and reports invalid canvas context until retry", async () => {
  const cycle = {};
  cycle.self = cycle;
  for (const context of [{ focus: "{" }, { focus: "null" }, { focus: "[]" }, { draft: cycle }, { draft: { id: 1n } }]) {
    const sent = [];
    const chrome = await createChromeHarness({
      fetchImpl: async (url, init) => {
        if (url.endsWith("/prompts")) sent.push(JSON.parse(init.body).prompts[0].prompt);
        return { ok: true, json: async () => ({ status: "queued" }) };
      },
    });
    chrome.sendFrameMessage({ type: "alignment-focus", focus: "{}", ...context });
    chrome.element("chatInput").value = "next round";
    chrome.element("send").click();
    chrome.sendSnapshot("uid=1 body");
    await flushPromises();
    assert.deepEqual(sent, []);
    assert.deepEqual(chrome.queued().map((pin) => pin.prompt), ["next round"]);
    assert.equal(chrome.element("sendHint").hidden, false);
    assert.match(chrome.element("sendHint").textContent, /still queued/);
    chrome.sendFrameMessage({ type: "alignment-focus", focus: "{}", draft: { answers: [1] } });
    chrome.element("send").click();
    chrome.sendSnapshot("uid=1 body");
    await flushPromises();
    assert.deepEqual(sent, ['next round\n\nCanvas focus: {"draft":{"answers":[1]}}']);
  }
});

test("Workshop chrome notices a listener that starts after the first check", async () => {
  let active = false;
  const chrome = await createChromeHarness({
    fetchImpl: async (url) => url.endsWith("/listener") ? { ok: true, json: async () => ({ active }) } : whiteboardFetch(url),
  });
  chrome.runTimers(500);
  await flushPromises();
  assert.equal(chrome.element("presenceBanner").hidden, false);
  active = true;
  chrome.runTimers(1500);
  await flushPromises();
  assert.equal(chrome.element("presenceBanner").hidden, true);
});

test("Workshop chrome clears each refresh warning only after its own recovery", async () => {
  for (const revision of [1, 2]) {
    let sequence = 1;
    let available = true;
    const late = Promise.withResolvers();
    const diagrams = [{ ok: false }, { ok: false }, late.promise];
    const chrome = await createChromeHarness({
      fetchImpl: async (url) => {
        if (url.endsWith("/snapshot.json")) return { ok: available, json: async () => ({ sequence }) };
        if (url.endsWith("/mermaid-sources") && diagrams.length) return diagrams.shift();
        return whiteboardFetch(url);
      },
    });
    const reload = chrome.eventSource().listeners.get("reload");
    const banner = chrome.element("outdatedBanner");
    for (const ok of [true, false]) {
      available = ok;
      reload();
      await flushPromises();
      chrome.runTimers(800);
      await flushPromises();
      assert.equal(banner.hidden, false);
    }
    available = true;
    sequence = revision;
    reload();
    await flushPromises();
    assert.equal(banner.hidden, false);
    late.resolve({ ok: true, json: async () => ({ sources: [] }) });
    await flushPromises();
    assert.equal(banner.hidden, true);
    available = false;
    reload();
    await flushPromises();
    chrome.runTimers(800);
    await flushPromises();
    chrome.eventSource().listeners.get("chrome-outdated")({ data: JSON.stringify({ reason: "upgrade" }) });
    const message = chrome.element("outdatedText").textContent;
    available = true;
    reload();
    await flushPromises();
    assert.equal(banner.hidden, false);
    assert.equal(chrome.element("outdatedText").textContent, message);
  }
});

test("Workshop chrome clears a snapshot warning after an overlapping retry succeeds", async () => {
  const late = Promise.withResolvers();
  const snapshots = [{ ok: false }, { ok: false }, late.promise, { ok: false }];
  const chrome = await createChromeHarness({
    fetchImpl: async (url) => url.endsWith("/snapshot.json") ? snapshots.shift() : whiteboardFetch(url),
  });
  const reload = chrome.eventSource().listeners.get("reload");
  reload();
  reload();
  await flushPromises();
  chrome.runTimers(800);
  await flushPromises();
  assert.equal(chrome.element("outdatedBanner").hidden, false);
  late.resolve({ ok: true, json: async () => ({ sequence: 1 }) });
  await flushPromises();
  assert.equal(chrome.element("outdatedBanner").hidden, true);
});
