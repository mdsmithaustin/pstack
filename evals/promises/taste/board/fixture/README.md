# Board

Run `node --test`. Open index.html from a local static server for a demo.
The first save reloads the page once. Clear site data to reset.

A move request has a fixed job.id, job.from and job.to. List names are the
keys in job.read(), a fresh snapshot of the board. Card IDs are unique
identities. Titles and notes are editable between visits. Keep other cards
in order. A moved card goes at the end of its target list.

The host calls view(job) on load and after run(job). Return plain text
message and action. An empty action hides the button. Clicking calls run(job).
Only job.save(board) writes storage. It atomically replaces the whole board
and may interrupt after persisting it. The request stays selected.
