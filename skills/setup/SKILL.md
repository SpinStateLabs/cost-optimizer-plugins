---
name: setup
description: Sign in to cost-optimizer and check that the plugin is connected (account, plan, limits, what is used). Use right after installing the plugin, when switching accounts, or when a cost-optimizer tool answers 401, a limit or a trial notice.
---

# cost-optimizer setup: sign in, and what plan am I on

Signing in opens the person's browser; they finish there. Nothing is typed into the chat.

Only Claude Code's session logs are read for usage. In every other tool, this tool's usage is not recorded. Say this to the person once if they are not in Claude Code.

## 1. Sign in the MCP server (by tool)
Tell the person the line for the tool they are using. Menu wording varies by version.

| Tool | How to sign in |
|---|---|
| Claude Code | open `/mcp`, select `cost-optimizer`, sign in |
| Codex CLI | `codex mcp login cost-optimizer` |
| Codex in the desktop app | sign in from the app's MCP server settings |
| Cursor | sign in from the MCP list in Customize |
| Devin CLI | `devin mcp login cost-optimizer` |
| Factory Droid | `/mcp`, or `droid mcp auth` |
| Gemini CLI | `/mcp auth cost-optimizer` |
| GitHub Copilot CLI | `/mcp auth cost-optimizer` |
| Grok Build | Grok opens the browser when the server asks for sign-in |
| Kimi Code | `/mcp-config login cost-optimizer` |
| OpenCode | `opencode mcp auth cost-optimizer` |
| Pi | inside Pi: `/mcp`, or `/mcp login cost-optimizer` (the shell command `pi mcp login` does not see plugin servers) |
| Qwen Code | `/mcp auth cost-optimizer` |
| Hermes Agent | `hermes mcp login` with the server name that `hermes mcp list` shows |
| Antigravity | sign in from its MCP server list. Whether our server accepts Antigravity's sign-in address is not verified; if it fails, say so |
| Muse | plugin servers cannot sign in. The person adds `{"type": "streamable-http", "url": "https://cost-optimizer.force-field.ai/mcp"}` under `mcpServers.cost-optimizer` in their own `settings.json`, then runs `muse mcp login cost-optimizer` |

Do not edit the person's settings or permissions yourself. These commands come from each tool's documentation or
source; if one does not exist in their version, say so instead of guessing another.

## 2. Sign in the scripts
Needed only for the `providers` and `prompt-check` skills (in Claude Code also `sync` and the session-end hook).

## Find the scripts
The scripts are in the plugin's `scripts/` folder: from the folder that holds this `SKILL.md`, that is `../../scripts/`.
Build the full path from the path your tool shows for this file. If your tool fills in one of these, it is this skill's
folder: `${CLAUDE_SKILL_DIR}`, `${KIMI_SKILL_DIR}`, `${HERMES_SKILL_DIR}` (one still written with `${` was not filled
in; ignore it). Below, `SCRIPTS` stands for that `scripts/` folder. Run with `python3`; on Windows use `python` if
`python3` is not found.

Run `python3 "SCRIPTS/co_auth.py" login`. It opens the browser and prints the sign-in address too; tell the person to
finish there, then wait for `Signed in: account ...`. `co_auth.py whoami` prints the account and plan. If the person has
set `COST_OPTIMIZER_API_KEY` (CI, scripts), skip this: the key is used instead. A tool that sandboxes commands may block
the network or the browser; then the person runs the command in their own terminal.

## 3. Check
Call the `account_status` tool. Report: plan, seats, tracked sessions used / limit for the period, advice calls used
today / limit, history (retention days), and on a trial the trial end date and the date the stored data is deleted.
If the tool is unavailable or answers 401, the server is not signed in (repeat step 1). If `notice` is set (trial ended,
account suspended), quote it as returned.

## Switching accounts
Clear the sign-in of `cost-optimizer` in the tool and sign in again; for the scripts run `co_auth.py logout` then
`co_auth.py login`. `account_status` shows which account is in use.

Signing out in a tool may only delete its local copy (Pi does). To end the access itself, the person revokes the app on
their cost-optimizer account page: API keys, Connected apps.

Never ask the person to paste a key or token into the chat. Never print `~/.cost-optimizer/auth.json`.
