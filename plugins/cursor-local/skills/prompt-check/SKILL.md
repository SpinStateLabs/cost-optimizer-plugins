---
name: prompt-check
description: Check a prompt before running it, with fixed rules on this computer (length, repeats, vague words, missing format or limit). Use when asked to check, tighten or size up a prompt. No account and no network.
---

# Check a prompt

The scripts are in the plugin's `scripts/` folder: from the folder that holds this `SKILL.md`, that is `../../scripts/`.
Build the full path from the path your tool shows for this file. Below, `SCRIPTS` stands for that folder. Run with
`python3`; on Windows use `python` if `python3` is not found.

## Steps
1. Put the prompt in a file the person names, or pipe it on stdin.
2. `python3 "SCRIPTS/prompt_check.py" PROMPT_FILE` (`-` reads stdin).
3. Report the output as printed.

## Rules
- It gives no token count and no cost. Do not add one.
- The suggestions come from fixed rules. Do not rewrite the prompt unless the person asks, and do not claim that a changed
  prompt gets a better answer.
