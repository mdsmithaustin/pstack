for (const [action, sendNow] of [["queue", false], ["send", true], ["Enter", true], ["Shift+Enter", null]]) {
  test("Workshop pin " + action, () => {
    const sdk = bootSdk();
    sdk.click(appendTo(sdk.body, cell("p", "Example")));
    const card = sdk.card();
    const textarea = card.querySelector("textarea");
    const prompt = "Change this";
    textarea.value = prompt;
    if (action.endsWith("Enter")) {
      const listener = textarea.listeners.find((entry) => entry.type === "keydown");
      const event = new Event("keydown", { cancelable: true });
      listener.handler(Object.assign(event, { key: "Enter", shiftKey: action === "Shift+Enter" }));
      assert.equal(event.defaultPrevented, action === "Enter");
    } else {
      card.querySelector(".lavish-" + action).onclick();
    }
    const pins = sdk.posted.filter((message) => message.type === "lavish:queuePrompt");
    assert.equal(pins.length, sendNow === null ? 0 : 1);
    if (pins.length) {
      assert.equal(pins[0].prompt.prompt, prompt);
      assert.equal(pins[0].sendNow, sendNow);
    }
    assert.ok(!sdk.posted.some((message) => message.type === "lavish:sendQueuedPrompts"));
  });
}

test("Workshop waits for an upload and sends its receipt with the pin", async () => {
  const sdk = bootSdk();
  sdk.click(appendTo(sdk.body, cell("p", "Example")));
  const card = sdk.card();
  const input = card.querySelector(".lavish-attach-input");
  input.files = [{ name: "shot.png", type: "image/png", size: 10, arrayBuffer: async () => new ArrayBuffer(10) }];
  input.listeners.find((entry) => entry.type === "change").handler();
  await Promise.resolve();
  const { nonce, localId } = sdk.posted.find((message) => message.type === "lavish:uploadAttachment");
  card.querySelector("textarea").value = "Check image";
  card.querySelector(".lavish-send").onclick();
  assert.ok(!sdk.posted.some((message) => message.type === "lavish:queuePrompt"));
  sdk.sendChromeMessage({ type: "lavish:attachmentResult", nonce, localId, ok: true, id: "receipt" });
  card.querySelector(".lavish-send").onclick();
  const pins = sdk.posted.filter((message) => message.type === "lavish:queuePrompt");
  assert.equal(pins.length, 1);
  assert.equal(pins[0].prompt.prompt, "Check image");
  assert.equal(pins[0].sendNow, true);
  assert.deepEqual(structuredClone(pins[0].prompt.attachments), [{ id: "receipt", name: "shot.png" }]);
});

test("the packed Workshop client reads a reply across chunks", async () => {
  const client = await import("../packed/package/dist/client.mjs");
  for (const name of ["canonicalFile", "sessionKey", "fetchJson", "createPollOutput", "postAgentReply"]) {
    assert.equal(typeof client[name], "function", name);
  }
  assert.equal(await client.readAgentReplyStream(["first\n", "second"]), "first\nsecond");
});
