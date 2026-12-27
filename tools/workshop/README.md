# Edit the sample brief on your Mac

Use Node 26.13.1 on Apple silicon, a browser and a free local port.
This offline pilot is for one reviewer. Keep the extracted folder private.

1. In Terminal, open the extracted `pstack-workshop` folder with `cd`.
2. Run `node workshop.mjs open`. Open the printed local URL in your browser.
3. Select **Markdown**. Add a sentence to the poster brief and select **Save draft**.
4. When you see **Draft v2**, close the tab. Run `node workshop.mjs close`.
5. Run `node workshop.mjs reopen`. Open the printed URL and check your sentence.
6. Close the tab and run `node workshop.mjs close` again.

Your edits stay in `session/`. Use `reopen` to continue.
To start over, extract the archive in a new folder.
