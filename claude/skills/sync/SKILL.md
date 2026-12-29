---
name: sync
description: Preview or send the usage metadata cost-optimizer stores — token counts, model ids, hours and a locally hashed session key — and, for Team and Enterprise owners or admins, the organisation's Anthropic Usage & Cost API counts. Use when the user asks what cost-optimizer uploads, wants to sync or backfill usage, wants their organisation's API usage in cost-optimizer, or after a limit notice.
---

# /cost-optimizer:sync — see the payload, then send it

The script is `${CLAUDE_PLUGIN_ROOT}/scripts/usage_sync.py` (standard library only; one readable file).

This skill is for Claude Code only: it reads Claude Code's session logs. Run with `python3`; on Windows use `python` if
`python3` is not found.

## Steps
1. Always start with the preview — it sends nothing and prints the exact JSON:

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/usage_sync.py" --dry-run --all --since-days 7
   ```

   Show the user the number of sessions and rows and two sample rows. Point out what is absent: no content, no paths, no project names. A model whose name is not a public Claude or GPT name shows as `unknown`.
2. Only when the user says to send it:

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/usage_sync.py" --all --since-days 30
   ```

   Report the counters it prints (`accepted`, `unchanged`, `new_sessions`, `skipped_over_limit`, `skipped_too_old`).
3. Automatic sync at session end is the plugin setting "Sync usage metadata when a session ends" (off by default). Tell the user where it is; do not change settings for them.

## Organisation API usage (Team and Enterprise, owner or admin)
`${CLAUDE_PLUGIN_ROOT}/scripts/api_usage_sync.py` reads the organisation's usage report with the Admin key in the user's own `ANTHROPIC_ADMIN_KEY` and sends counts per (day, model, hashed workspace, four labels). The Admin key never goes to cost-optimizer.
1. The user sets `ANTHROPIC_ADMIN_KEY` in their own shell. Never ask them to paste it into the conversation, never print it, never put it on a command line.
2. Preview first: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/api_usage_sync.py" --dry-run --since-days 7`. Show the row count and two sample rows; point out what is absent: no Admin key, no workspace id or name, no API key id.
3. Only when the user says to send it: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/api_usage_sync.py" --since-days 30`. Report the counters it prints (`accepted`, `unchanged`, `skipped_too_old`, `skipped_row_cap`).
4. `--workspaces` prints which workspace id has which code, on this machine only.

## Rules
- Never send without the user's go-ahead in this conversation, and never before they have seen a preview at least once.
- `skipped_over_limit` means the plan's tracked-session limit was reached: nothing is charged, the transcripts stay on the machine, and the same command backfills after the next period starts or a plan change.
- If the script prints `refused:` or `sync failed`, report that line as printed.
