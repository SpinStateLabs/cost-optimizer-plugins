---
name: compare
description: Compare what the same work would cost on each model in the plugin's price list, cheapest first. Use before a large job, before starting several subagents, or when asked for a cheaper model. No account and no network.
---

# Compare models by cost

The scripts are in the plugin's `scripts/` folder: from the folder that holds this `SKILL.md`, that is `../../scripts/`.
Build the full path from the path your tool shows for this file. Below, `SCRIPTS` stands for that folder. Run with
`python3`; on Windows use `python` if `python3` is not found.

## Steps
1. Get the expected token numbers from the person or from an earlier, similar run. If there are none, say that no figure is
   possible and show the price list instead (`python3 "SCRIPTS/prices.py" list`).
2. `python3 "SCRIPTS/prices.py" compare --input N --output N` (same options as the `prices` skill; `--provider NAME` for one).
3. Show the cheapest few that the person can use in this tool, with the date of the price list.

## Rules
- The list compares price only. It says nothing about quality: say so, and let the person choose.
- The same text gives a different number of tokens on different models, so a comparison is approximate. Say so.
- Propose only. Do not switch the model.
