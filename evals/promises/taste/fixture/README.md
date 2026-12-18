# Orders

Use `node --test` for the smoke check. Serve this folder locally and open
index.html in a fresh browser context for a demo. A click exports 517 orders
in batches of 200. The page reloads once after the second write. Clear site
data to reset. The source stays fixed for the life of the export.

The host calls view(job) on load and after run(job). Return plain text for
message and action. An empty action hides the button. The job API is the
only interface to storage. Output is an append-only list. append(batch)
writes a whole batch durably and can interrupt before returning. save(count)
updates a separate durable checkpoint. output and checkpoint are readable
after a fresh start. Keep the batch size, including a short last batch.
