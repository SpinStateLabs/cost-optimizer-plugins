# Cost Optimizer Local

A free plugin for Cursor that works out costs from a price list inside the plugin. No account, no network, nothing to buy.

| Skill | What it does |
|---|---|
| `prices` | the cost of a number of tokens on one model, or the whole price list |
| `compare` | the same numbers on every model in the list, cheapest first |
| `prompt-check` | fixed rules for a tighter prompt: repeats, vague words, no format or limit |

## Limits
- The prices are the providers' published list prices, read on the date in `prices.json`. They can have changed since.
  The plugin does not update them by itself.
- The result is not your bill. A Cursor plan, included usage, a discount, tax or a fee is not in it. Cursor can bill a model at
  another price than its maker does; see the note that `prices.py list` prints for Cursor.
- You give the token numbers. The plugin does not record your usage and does not count the tokens of a text.
- A comparison is about price only, not quality. The same text has a different number of tokens on different models.
- A model that is not in the list gets no figure. A price the provider does not publish gives "not computable".
- The scripts have automated tests on Windows and Linux. The three skills were also run once each in the Cursor command-line tool
  (2026.12.23, Windows) on 2026-12-28. Not tested in the Cursor editor.

## Your own prices
Copy `prices.json`, change the figures, and add `--prices YOUR_FILE` to a `prices.py` command.

## Needs
Python 3.9 or later, standard library only.

## Install without the marketplace
Copy this folder to `~/.cursor/plugins/local/cost-optimizer-local`, then reload the window.

MIT licence. Published by Spin State Labs.
