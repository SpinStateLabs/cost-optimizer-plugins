---
name: prompt-check
description: Check a prompt before running it - local size facts, local suggestions for a tighter prompt, and one model-advice call by labels only. The script never sends the prompt text. Use when asked to check, tighten or size up a prompt.
---

# cost-optimizer prompt-check

A local script reads the prompt, counts characters, words and lines, applies fixed rules and prints suggestions. The only
thing it sends to the service is the advice request: task class, risk, a size bucket and optional objective and headroom.
(You, the agent, already have whatever prompt the person put in the chat; that is between them and their model provider.)

## Find the scripts
The scripts are in the plugin's `scripts/` folder: from the folder that holds this `SKILL.md`, that is `../../scripts/`.
Build the full path from the path your tool shows for this file. If your tool fills in one of these, it is this skill's
folder: `${CLAUDE_SKILL_DIR}`, `${KIMI_SKILL_DIR}`, `${HERMES_SKILL_DIR}` (one still written with `${` was not filled
in; ignore it). Below, `SCRIPTS` stands for that `scripts/` folder. Run with `python3`; on Windows use `python` if
`python3` is not found.

## Steps
1. Get the prompt into a file the person names, or pipe it to the script on stdin. Do not put the prompt into any tool
   argument other than the script's own file or stdin.
2. Classify the task yourself: `task_class` (`architecture`, `review-slf`, `public-writing`, `code-build`,
   `code-review`, `web-research`, `file-sweep`, `summarise`, `ops-check`) and `risk` (`H`, `M`, `L`).
3. Show what would be sent first:
   `python3 "SCRIPTS/prompt_check.py" PROMPT_FILE --task-class <class> --risk <H|M|L> --dry-run`
4. Run it (counts as one advice call on the plan):
   `python3 "SCRIPTS/prompt_check.py" PROMPT_FILE --task-class <class> --risk <H|M|L>`
   Options: `--objective cost|tokens|time`, `--headroom high|low|exhausted`, `--read-size S|M|L`, `--local-only` (no call).
5. Report the output as printed, with its "not computable" marks.

## Rules
- No token count and no cost is produced for a prompt; nothing is estimated. Never add a figure of your own.
- The suggestions come from fixed local rules. Do not rewrite the prompt unless the person asks, and make no claim that a
  changed prompt will get a better answer.
- The size bucket is by characters, not tokens. Say so when quoting it.
- If the service is unreachable or there is no sign-in, the local results still stand; report that advice is unavailable.
