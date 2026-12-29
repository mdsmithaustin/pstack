# Workshop design format

When `node "<installed skills root>/workshop/scripts/workshop.mjs" readiness` reports `ready`, use the returned `cache` directory for `patches.mjs`, `sections.mjs` and `delivery.mjs`. See `patches.mjs` for exact bounds. Include Interview for questions and Replay for simulations. A recommendation can stand alone. To review a comp or component without a question, add `"sources":[{"id":"S1","prompt":"Checkout button, disabled","passage":"Exact text","reference":{"label":"Library","revision":"R18"}}]` to design. Use `--figma S1=URL` or local captures as below. Conditions can combine earlier answers with `&`. An unmatched action leaves the state unchanged and emits no event. Set the default answers to try the recommendation. Show what still needs agreement.

A question scoped only to one heading can use its unique `section` ID from `sections.mjs`. Changes elsewhere preserve that answer unless a prerequisite changes. Leave cross-cutting choices unscoped.

## Reference for a decision

When a question depends on a specific comp, component or other source, give that question a `reference`. For example, use `{"label":"Returns · Pending screen · node 1:191","revision":"R18"}`. Include an optional `url` only for an approved HTTPS link. Use the source version or a clearly labeled observation date. The link can point to a moving target. Check the stated revision when reviewing.

For approved connected frames use [live Figma links](interactive-workshop.md#live-figma-frames) directly. For a local export, the lead should prepare a PNG beside the input and add a top-level `captures` list alongside `brief`, `design` and `context`. See the [capture example](#figma-capture-example).

Match by file or branch and top-level numeric node ID. Both `1-191` and `1:191` work. Repeated references share a capture. Duplicate inputs and unmatched captures fail. Supply a simple PNG basename, at most 8 MiB and 32 megapixels. Supply the optional `sha256` if the source provides one. Review the bytes and node correspondence before importing. A digest can detect byte changes. It cannot establish provenance.

Use up to 12 optional one-line findings of 240 characters each. For optional reviewed `evidence`, include `frame.id` as a colon-separated node and use plain scalar fields for the frame, each component and the variables. Interactions are strings. Keep the serialized record under 512 KiB. Preserve unknowns. Use consistent ordering for facts and interactions. Keep sensitive fields out of the entire input.

Decisions loads the stored image and facts after a reload. The browser and listener receive reference text, links and digests. The browser loads the PNG locally. The standard listener receives no image bytes or detailed evidence files. Supply those separately to a permitted visual or file-capable harness when needed. Without a capture, the optional comparison PNG stays in the current tab. Keep the example understandable in text.

To add or remove the optional field during review, replace the complete question at its existing index, preserving the remaining fields. Changing the reference reopens that choice for review. Replay the relevant example and retain saved checks.

## Experiments

An experiment is a named OpenUI component. Include it in `experiments`. Set `focus` to its ID to start there. For example, try the consequences of a lost acknowledgement.

```json
{
  "id": "RetryPreview",
  "title": "Invitation status",
  "hint": "Try Retry under each answer to Q1.",
  "vars": [{"name":"attempts","value":0}],
  "formulas": [{"name":"sent","expression":"Q1 == 1 ? attempts + 1 : 1"}],
  "draw": ["rect(10,10,620,150,'mint')", "text(35,70,'Emails sent · ' + sent,'ink')"],
  "sliders": [],
  "buttons": [{"label":"Retry","enabled":"attempts < 3","changes":[{"name":"attempts","expression":"attempts + 1"}]}],
  "output": "sent > 1 ? 'Possible duplicate' : 'Check delivery before retrying'"
}
```

With `"compare":"RetryPreview"` on Q1, Decisions shows the same inputs under each answer. Use the output for the observable result. For each slider the workshop compares up to 129 nearby ticks. Give a slider an optional `readout` naming a formula for display, such as a clock time. Shared buttons need the same enabled action and input changes for every option. At answer review, offer to save both sides of a boundary to preserve the two neighboring inputs and expected outcomes. Recheck any saved example that changes. Make the question's effect visible even if no slider is needed. Use `-1` for an inactive question in formulas. Keep the experiment consistent with the replay under the same inputs.

Expressions use numeric variables, earlier formulas, question IDs, `finalState`, `writes`, `denied`, single-quoted text, arithmetic, comparisons, boolean operators, ternaries and min, max, round, floor, ceil or abs. Sliders take variable, label, min, max and step. Use the 640 by 190 drawing area for rect, circle, line, text and draggable handle shapes. Keep the model illustrative and verify its predictions against the examples.

## Scenarios during grilling

For a modeled follow-up where the result depends on a shared input, attach a scenario to the question. For example, two answers may disagree about notifying someone who closed a page, but agree while the page stays open.

```json
{"title":"Offer visibility","input":"Booking page","samples":[{"label":"Closed","outcomes":[0,1]},{"label":"Open","outcomes":[1,1]}]}
```

Each sample maps every option in order to an existing outcome by zero-based index. Include the original split and a situation where all answers agree. The workshop binds the control to the new example. It drops an invalid comparison and keeps the question. Preserve generated scenarios and saved examples when editing the draft.

## Sequences

For two alternatives use `architecture`, an array of two objects with title, reason and calls. Each call has from, to, name, optional reply label, after (an earlier one-based step or 0 for independent), ms, async, required, scope, grant (scoped, broad or none) and via (contract or storage). Use `guarantee` to compare open, pending and confirmed first replies. Independent branches overlap. Pressure-test a timeout or a missing grant.

Use `delivery` only for the four-party delivery pattern. Start from `seedDelivery` in `delivery.mjs`. It simulates parcel and recipient loops, retries, optional notification, parallel checks and early acknowledgement. For other nested work, model the repeated steps explicitly, label the example's bounds and use a separate experiment where needed.

## Figma capture example

For example, a question with the matching Figma node URL receives this capture automatically.

```json
{
  "captures": [{
    "url": "https://www.figma.com/design/ExampleKey/Returns?node-id=1-191",
    "png": "pending.png",
    "revision": "R18",
    "observedAt": "2026-12-16T18:10:00Z",
    "facts": ["Submit opens Pending. The timeout path is missing."],
    "evidence": {
      "frame": {"id": "1:191", "name": "Pending"},
      "components": {"1:193": {"componentName": "Button", "version": "unknown"}},
      "variables": {"color/text": "#222222"},
      "interactions": ["Submit opens Pending"]
    }
  }]
}
```

## Prototype walkthrough

The lead can supply a top-level `walkthrough` array alongside `brief` and `design` at open. Each step needs a title and caption. For example, use `{"title":"Request the refund","caption":"The warehouse has not received the bag.","png":"request.png","action":"Submit return request","hit":[61,83,28,7]}` followed by a step showing the observed confirmation. Use a text-only step for a measured result.

Use up to 40 steps. Place permitted PNGs beside the input, up to 8 MiB each. The optional `hit` rectangle is left, top, width and height as percentages of that image. Verify it against the visible control. Its action advances the replay to the next step. Use exact images from the prototype. A recorded click is an illustration. Run the real prototype to test the behavior. Workshop keeps the images by digest for export and reopening.
