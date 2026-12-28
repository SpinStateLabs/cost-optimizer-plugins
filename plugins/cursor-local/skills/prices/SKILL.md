---
name: prices
description: Work out what a number of tokens costs at published list prices, from a price list inside the plugin. Use when asked what a request, a session or a model costs. No account and no network.
---

# Cost at list prices

The scripts are in the plugin's `scripts/` folder: from the folder that holds this `SKILL.md`, that is `../../scripts/`.
Build the full path from the path your tool shows for this file. Below, `SCRIPTS` stands for that folder. Run with
`python3`; on Windows use `python` if `python3` is not found.

## Steps
1. Get the token numbers from the person, or from a usage figure the tool shows. Never guess them from the length of a text.
2. One model: `python3 "SCRIPTS/prices.py" cost MODEL --input N --output N`. Add `--cache-read N`, `--cache-write N` or
   `--cache-write-1h N` when known. `--input` is the part that did not come from the cache.
3. For the sum of many requests, add `--total`.
4. The whole list: `python3 "SCRIPTS/prices.py" list`.

## Rules
- Report the figure as printed, with the date of the price list. "not computable" stays "not computable".
- Never fill in a price from memory. A model that is not in the list has no figure here.
- Say that it is a list price, not the person's bill.
