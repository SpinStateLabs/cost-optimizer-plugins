---
name: advise
description: Pre-flight model advice - which model and route is cheapest that still meets the quality floor for the task about to run. Use before fanning out more than two subagents, before a high-risk task (public, legal, financial, security, production, irreversible), or when asked which model to use.
---

# cost-optimizer advise: which model for this task

## Steps
1. Classify the request yourself (no extra API call):
   - `task_class`: `architecture`, `review-slf`, `public-writing`, `code-build`, `code-review`, `web-research`,
     `file-sweep`, `summarise` or `ops-check`;
   - `risk`: `H` (public, irreversible, financial, security or legal), `M`, or `L` (draft, scratch, internal);
   - `read_size`: `S` under 50k tokens read, `M` 50k to 300k, `L` over 300k.
2. Call the `advise_model` tool with those three labels (optional: `objective` = `cost` | `tokens` | `time`; `headroom`
   = `high` | `low` | `exhausted` when the person has told you their plan headroom).
3. Report, verbatim from the answer: the `recommendation:` line, the `cheapest floor-meeting:` line, the parameter status
   and the rate-card label.

## Rules
- Pass labels only. The request text never goes into a tool argument.
- Propose-only: do not switch the model or change an agent definition. State what the policy would do; the person decides.
- The models listed may not be the ones this tool can run. Say so when that is the case.
- The parameters are stated priors until outcomes are recorded; say so in one line. "not computable" stays
  "not computable".
- Each call counts against the plan's advice calls per day; report a limit answer as returned, with its reset time.
