# Hermes setup check

Hermes picks a subagent's model through named model routes from its `advanced-delegation` plugin. This page checks that setup and configures the routes. It never installs the plugin. Before it writes to Hermes's config, it copies the config to `config.yaml.bak-<UTC timestamp>` beside it.

1. **Work out which Hermes this is.** Run `ls /.dockerenv; hermes --version` and say which case applies in your reply. `hermes --version` prints an `Install method:` line.

   | Case | How to tell | Hermes config | Models file Hermes reads |
   |---|---|---|---|
   | Inside the Hermes container | `Install method: docker`, and `/.dockerenv` exists | `$HERMES_HOME/config.yaml` | `$HOME/.agents/anyharness-models.md` |
   | On the host, Hermes in a container | `Install method: docker`, and no `/.dockerenv` | `~/.hermes/config.yaml` | `~/.hermes/home/.agents/anyharness-models.md` |
   | On the host, Hermes installed natively | any other install method | `~/.hermes/config.yaml` | `~/.agents/anyharness-models.md` |

   In the second case the home folder Hermes works in is the host's `~/.hermes/home`, so a models file in the host's `~/.agents/` is invisible to Hermes. Say so when only that one exists. Inside the container, use `$HOME`, not `$HERMES_HOME`, to find the models file.

2. **Check the plugin.** Run `hermes plugins list` and find the `advanced-delegation` row. When it is missing or not enabled, tell the user that Hermes needs it to run a role on its own model, and that they install it with `hermes plugins install advanced-delegation --enable`. Do not run that command. Skip steps 3 to 5.

3. **Set the mode.** Run `hermes delegation config --show`. When the mode is not Model routes and the models file has an arm under `## hermes` that names a provider, set `delegation.backend: model_map` in Hermes's config. Leave any default route unset, so a delegation that picks no route still runs on the parent's model.

4. **Compare arms with routes.** In the models file from step 1, every arm under `## hermes` that names a provider needs a route with exactly the same name, such as `codex/gpt-6.2-sol@high`. List each arm that has no route. List each route that no arm uses, for information only.

5. **Add the missing routes.** For each arm with no route, write its definition:
   - `name`: the arm, exactly.
   - `provider`: Hermes's own name for the arm's provider. `codex` is `openai-codex`, `claude` is `anthropic`, `grok` is `xai`. For any other word, use the key under `providers:` in Hermes's config that equals the word or ends with it, such as `hmvstudio1` for `studio1`. When none fits, do not guess: leave that route out and tell the user which provider you could not match.
   - `model` and `reasoning_effort`: from the arm. Leave out `reasoning_effort` when the arm has no `@<effort>`.
   - `description`: one line saying what the route is for.

   Add the routes under `delegation.backends.model_map.options` in Hermes's config, keeping every route already there. Run `hermes delegation config --show` and confirm each new route appears. In your reply, list the routes you added and the backup file. Route changes apply to new Hermes sessions.
