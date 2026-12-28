---
name: cost
description: Show what the person's AI agent sessions cost, from usage stored in cost-optimizer, by model, day or seat for today, 7 days, 30 days or the month. Use when asked what did this cost, how much have I spent, or cost by model.
---

# cost-optimizer cost

Figures come from the cost-optimizer service's tools (`cost_summary`, `costline`), computed from usage metadata on dated
public rate cards.

Only Claude Code's session logs are read for usage. In every other tool, this tool's usage is not recorded. Outside Claude Code, say so before the figures: they cover what was stored from elsewhere (Claude Code, an
organisation API upload), not this tool.

## Steps
1. Call `cost_summary` with `period` (`today`, `7d`, `30d`, `month`; default `7d`) and `group_by` (`model`, `day`,
   `seat`; default `model`).
2. One session, Claude Code only: get its key with `python3 "SCRIPTS/usage_sync.py" --key-for <transcript path>` (prints
   16 hex characters, sends nothing), then call `costline` with that `source_key`.
3. If the answer says no usage is stored, say so.
4. If no tool has a name that ends in `cost_summary` (it can have a prefix, or need loading first), or it answers 401, the
   server is not signed in or not connected: say so, point to the `setup` skill, and stop. Do not look for the figures
   anywhere else.

## Find the scripts
The scripts are in the plugin's `scripts/` folder: from the folder that holds this `SKILL.md`, that is `../../scripts/`.
Build the full path from the path your tool shows for this file. If your tool fills in one of these, it is this skill's
folder: `${CLAUDE_SKILL_DIR}`, `${KIMI_SKILL_DIR}`, `${HERMES_SKILL_DIR}` (one still written with `${` was not filled
in; ignore it). Below, `SCRIPTS` stands for that `scripts/` folder. Run with `python3`; on Windows use `python` if
`python3` is not found.

## Rules
- Quote every figure exactly as returned, with its `rate card:` line. A cell that reads `not computable (<reason>)` is
  reported as such, never replaced by an estimate, and a "priced subtotal" is never presented as the total.
- These are API-equivalent costs on a public rate card, not an invoice. Say so once when a total is shown.
- Propose-only: never change a model, a budget or a plan on the strength of these figures.
- Never put message content, file paths or project names into a tool argument. The tools accept fixed labels and a
  16-hex key only.
