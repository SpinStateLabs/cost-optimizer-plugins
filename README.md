# cost-optimizer plugin

Service: https://cost-optimizer.force-field.ai · Privacy: https://cost-optimizer.force-field.ai/privacy

A plugin for AI coding tools that connects them to a cost-optimizer account: cost figures, model advice, a local prompt
check. Its skills only propose. The server they connect to also has tools that change your
budget, auto-reload, client codes and provider list, if you or your agent call them. An independent product of Spin State Labs, not
affiliated with or endorsed by the makers of the tools named here.

## What works where

**Usage is recorded from Claude Code only.** The sync script reads Claude Code session logs. In every other tool, that
tool's usage is not recorded: you get sign-in, rate cards, model advice, the prompt check, the provider list and the
figures already stored in your account.

Everything outside Claude Code is built from each tool's documentation and source. Most install commands below were
tried on the real tool, not all. Outside Claude Code, sign-in has been tested in Pi only.

## Install

| Tool | Install |
|---|---|
| Claude Code | `claude plugin marketplace add SpinStateLabs/cost-optimizer-plugins`, then `claude plugin install cost-optimizer@spinstate-cost-optimizer` |
| Codex CLI and app | `codex plugin marketplace add SpinStateLabs/cost-optimizer-plugins`, then `codex plugin add cost-optimizer@spinstate-cost-optimizer` |
| Cursor | copy the repository to `~/.cursor/plugins/local/cost-optimizer`, then reload the window. See also below |
| Devin CLI | `devin plugins install SpinStateLabs/cost-optimizer-plugins` |
| Factory Droid | `droid plugin marketplace add SpinStateLabs/cost-optimizer-plugins`, then `droid plugin install cost-optimizer@spinstate-cost-optimizer` |
| Gemini CLI | `gemini extensions install https://github.com/SpinStateLabs/cost-optimizer-plugins` |
| GitHub Copilot CLI | `copilot plugin marketplace add SpinStateLabs/cost-optimizer-plugins`, then `copilot plugin install cost-optimizer@spinstate-cost-optimizer` |
| Grok Build | `grok plugin install SpinStateLabs/cost-optimizer-plugins` (Grok asks you to confirm that you trust it) |
| Kimi Code | `/plugins install https://github.com/SpinStateLabs/cost-optimizer-plugins` |
| OpenCode 2.x | `opencode plugin add github:SpinStateLabs/cost-optimizer-plugins` |
| Pi | `pi install https://github.com/SpinStateLabs/cost-optimizer-plugins` |
| Qwen Code | `qwen extensions install SpinStateLabs/cost-optimizer-plugins:cost-optimizer` |
| Hermes Agent | `hermes plugins install SpinStateLabs/cost-optimizer-plugins/hermes --enable` |
| Antigravity CLI | `agy plugin install https://github.com/SpinStateLabs/cost-optimizer-plugins` |
| Muse | `muse plugins marketplace add spinstate SpinStateLabs/cost-optimizer-plugins`, `muse plugins install cost-optimizer@spinstate`, `muse plugins approve cost-optimizer` |

`SpinStateLabs/cost-optimizer-plugins` is this repository. Then ask your agent to run the `setup` skill.

**Without an account, in Cursor:** `plugins/cursor-local` is a separate, free plugin, Cost Optimizer Local. It works out costs
from a price list inside the plugin and uses no network. It is the only plugin this repository lists for Cursor's marketplace.

## Sign in
Each tool signs in to the MCP server `https://cost-optimizer.force-field.ai/mcp` with OAuth; no key is in this package.
The scripts sign in separately with `python3 scripts/co_auth.py login` (`python` on Windows). That keeps a refresh token
in `~/.cost-optimizer/auth.json` (folder 0700, file 0600; on Windows these modes do not restrict access further than your
user folder does). `co_auth.py logout` revokes it and deletes the file. An API key in `COST_OPTIMIZER_API_KEY` works
instead, for CI. The scripts send it to `cost-optimizer.force-field.ai` or this machine only, unless you pass `--server`.

- **Antigravity** uses its own sign-in return address. Whether the server accepts it is not verified.
- **Muse** plugins cannot sign in to a server: add it to your own `settings.json` (the `setup` skill shows how).

## What is in it
Skills `setup`, `cost`, `advise`, `prompt-check`, `providers`. In Claude Code also `sync` and a session-end hook, which
is **off** until you turn on "Sync usage metadata when a session ends". The hook tries `python3`, then `python`; on
Windows without Git Bash, Claude Code runs hooks in PowerShell, where this command fails and nothing is synced.

## What leaves your machine
- **MCP tools:** the arguments your agent passes to the server's tools. The skills tell it to pass fixed labels only. The
  server also has tools that store what you give them (budgets, auto-reload, client codes, providers, usage rows).
- **prompt-check:** task class, risk, a size bucket and optional objective and headroom. The script never sends the
  prompt text.
- **providers:** the names `openai`, `huggingface`, `google` for key variables that are set. Never a key. The script also
  reads your account status to keep the providers you already have.
- **Sign-in:** a client registration named "cost-optimizer plugin". No host name.
- **Usage sync (Claude Code only, off by default):** per session, UTC hour and model: a 16-character session key hashed
  with a salt that stays on your machine (`~/.cost-optimizer/salt`; do not delete it, or sessions count again; if you ran the
  earlier version both by hand and at session end, sessions sent then can count twice once), the hour, the model id and
  seven integers. The model id is sent only when it is a public Claude or GPT model name; any other name (a file path, a
  deployment, a fine-tuned or custom model) is sent as `unknown`. `scripts/usage_sync.py --dry-run --all` prints the
  exact payload and sends nothing. Message content, paths, folder and project names are never in it.
- **Client code (Claude Code only, off by default):** one code you chose per session (never a client's name), from
  `COST_OPTIMIZER_CLIENT`, a `.cost-tag` file in the session's folder or above it, or your default client setting.
- **Organisation API usage (Claude Code `sync` skill; Team and Enterprise, owner or admin):**
  `scripts/api_usage_sync.py` reads your Anthropic usage report from `api.anthropic.com` with your own
  `ANTHROPIC_ADMIN_KEY`, and sends counts per day, model (by the same rule), hashed workspace and four labels to
  cost-optimizer. The Admin key is sent to `api.anthropic.com` only.

The scripts need Python 3.9 or later, standard library only. They refuse redirects, and refuse plain `http` except to
`localhost`.

## Changes

**0.1.2**
- Fixed a privacy fault in usage sync (off by default) and the organisation report. Versions 0.1.0 and 0.1.1 sent a model's
  name as it stood, up to 80 characters. If you use a model whose name holds a file path, an e-mail address or another
  private name, that text was sent, though this page said paths and names never are. Now only public Claude and GPT model
  names are sent, and any other name is sent as `unknown`.
- The service keeps a model's name only when its price list has it. For any other name it keeps a short code made from the
  name, not the name.
- A model that is not Claude or GPT now shows as `unknown`, without a price. If you send sessions again that had one, their
  tokens can count twice once, under the old entry and under `unknown`.

**0.1.1** (28 December 2026)
- Fixed: the `setup` skill named a sign-in command for Pi that does not work. In Pi, use `/mcp login cost-optimizer`.
- The `cost` skill now stops and points to `setup` when you are not signed in.
- The `setup` skill now says how to end a tool's access: signing out in the tool may not be enough.

## Licence
MIT. The service has its own terms and plans.
