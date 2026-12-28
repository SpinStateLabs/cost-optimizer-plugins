---
name: providers
description: Tell cost-optimizer which AI providers (OpenAI, Hugging Face, Google Gemini) this seat has keys for, so model advice also lists their models. Sends provider names only, never a key. Use when asked why advice shows only Claude, or to add or remove a provider.
---

# cost-optimizer providers: which providers your advice lists

Model advice always lists Claude (plan and API). It also lists OpenAI, Hugging Face or Google Gemini models when the seat
has that provider set. The script checks only whether these variables are set, never what they hold:
OpenAI `OPENAI_API_KEY`; Hugging Face `HF_TOKEN`, `HUGGING_FACE_HUB_TOKEN`, `HUGGINGFACEHUB_API_TOKEN`; Google Gemini
`GEMINI_API_KEY`, `GOOGLE_API_KEY`. Some tools hide such variables from commands they run; then the script finds none.

## Find the scripts
The scripts are in the plugin's `scripts/` folder: from the folder that holds this `SKILL.md`, that is `../../scripts/`.
Build the full path from the path your tool shows for this file. If your tool fills in one of these, it is this skill's
folder: `${CLAUDE_SKILL_DIR}`, `${KIMI_SKILL_DIR}`, `${HERMES_SKILL_DIR}` (one still written with `${` was not filled
in; ignore it). Below, `SCRIPTS` stands for that `scripts/` folder. Run with `python3`; on Windows use `python` if
`python3` is not found.

## Steps
1. Preview first. It contacts nothing and sends nothing: `python3 "SCRIPTS/providers_sync.py" --dry-run`
   Show `providers_found`: no key, no part of a key, no length of a key.
2. Only when the person says to send it: `python3 "SCRIPTS/providers_sync.py"`
   It adds the names it found to the seat's providers and prints the seat's list. It never removes one.
3. A key kept elsewhere, or removing a provider: call the `set_providers` tool with the full list the person wants, for
   example `{"providers": ["openai", "google"]}`. The list replaces the seat's list; `[]` removes them all.
4. In Claude Code only, when "Sync usage metadata when a session ends" is on, the same check runs at session end.

## Rules
- Never ask for a key in the conversation, never print one, never put one on a command line, never read a key file.
- Never send without the person's go-ahead in this conversation, and never before they have seen the preview.
- New providers' models start from an untested prior; their cost reads "not computable" until usage of that model is
  stored. Do not estimate.
- If the script prints `refused:` or `providers sync failed`, report that line as printed.
