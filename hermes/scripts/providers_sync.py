#!/usr/bin/env python3
"""providers_sync.py — tell your cost-optimizer seat which AI providers you have keys for, by NAME only.

Standard library only. It imports usage_sync.py from its own folder: the server and key handling and the no-redirect
sender are that file's. Read both; they are short on purpose.

WHAT IT CHECKS: whether each of these environment variables is set and not empty — nothing else, and never its value:
    openai        OPENAI_API_KEY
    huggingface   HF_TOKEN, HUGGING_FACE_HUB_TOKEN, HUGGINGFACEHUB_API_TOKEN
    google        GEMINI_API_KEY, GOOGLE_API_KEY
A key's value is never read into anything this script keeps, prints, logs or sends — not a prefix, not a length. A key kept
somewhere else (a file, a vault) is not looked for: ask your coding agent to set your providers instead.

WHAT IT SENDS: the provider names it found ("openai", "huggingface", "google"), to the set_providers tool of your own seat.
They are ADDED to the providers your seat already has (read first with account_status): this script never removes one, so a
provider you set by hand stays. To remove one, ask your coding agent to set your providers to the list you want.

    --dry-run   print the provider names found and the variables checked; contact nothing, send nothing (start here)
    --hook      SessionEnd hook mode: runs only when "Sync usage metadata when a session ends" is on
                (CLAUDE_PLUGIN_OPTION_SYNC_ENABLED); prints nothing; never fails the session (always exit 0)
    --server    the service address (else COST_OPTIMIZER_SERVER, the plugin's setting, or https://cost-optimizer.force-field.ai)

The cost-optimizer credential is an API key from COST_OPTIMIZER_API_KEY (or the plugin's CLAUDE_PLUGIN_OPTION_API_KEY) if set,
else the sign-in made by co_auth.py login — never an argument, never printed. https is required unless the host is localhost; redirects are refused.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import usage_sync  # noqa: E402  (this folder's own file)

# provider name -> the environment variables that hold its key (presence is checked, the value never read out)
KEY_VARIABLES = {"openai": ("OPENAI_API_KEY",),
                 "huggingface": ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "HUGGINGFACEHUB_API_TOKEN"),
                 "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY")}
PROVIDERS = tuple(KEY_VARIABLES)          # the service's closed list, in the order every answer uses
SyncError = usage_sync.SyncError


def detect(env) -> list[str]:
    """The providers with at least one of their variables set and not empty, in PROVIDERS order. Truthiness only: the value
    is not stored, compared, measured or returned."""
    return [p for p in PROVIDERS if any(env.get(name) for name in KEY_VARIABLES[p])]


def current_providers(url: str, key: str, opener=None) -> list[str]:
    """The seat's providers as the service holds them (account_status), kept only when they are names from PROVIDERS."""
    result = usage_sync.call_tool(url, key, "account_status", {}, opener, 1, "the service refused the account read")
    have = (result.get("structuredContent") or {}).get("providers")
    if not isinstance(have, list):
        raise SyncError("the service's answer has no providers list; nothing was sent")
    return [p for p in PROVIDERS if p in have]


def send(url: str, key: str, found: list[str], opener=None) -> tuple[list[str], bool]:
    """(the seat's providers after the call, whether they changed). Adds `found` to what the seat has; never removes one;
    sends nothing when there is nothing to add."""
    have = current_providers(url, key, opener)
    want = [p for p in PROVIDERS if p in have or p in found]
    if want == have:
        return have, False
    result = usage_sync.call_tool(url, key, "set_providers", {"providers": want}, opener, 2, "the service refused the providers")
    after = (result.get("structuredContent") or {}).get("providers")
    return ([p for p in PROVIDERS if p in after] if isinstance(after, list) else want), True


def main(argv=None, env=os.environ, out=sys.stdout, opener=None) -> int:
    ap = argparse.ArgumentParser(description="cost-optimizer: send the NAMES of the AI providers you have keys for (never a key)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--hook", action="store_true")
    ap.add_argument("--server")
    a = ap.parse_args(argv)

    def say(msg: str) -> None:
        if not a.hook:
            print(msg, file=out)

    try:
        if a.hook and not usage_sync._truthy(env.get("CLAUDE_PLUGIN_OPTION_SYNC_ENABLED")):
            return 0
        found = detect(env)
        if a.dry_run:
            say(json.dumps({"would_send_to": "set_providers", "providers_found": found,
                            "variables_checked": {p: list(v) for p, v in KEY_VARIABLES.items()},
                            "rule": "only these names are sent, added to the providers your seat already has (none is removed); "
                                    "no key value is read out, printed or sent; nothing was contacted"}, indent=1))
            return 0
        if not found:
            say("no provider key variable is set on this machine: nothing sent")
            return 0
        server = (a.server or env.get("COST_OPTIMIZER_SERVER") or env.get("CLAUDE_PLUGIN_OPTION_SERVER_URL")
                  or usage_sync.DEFAULT_SERVER).strip()
        key = usage_sync.credential(env, server, explicit=bool(a.server))
        if not key:
            say("refused: no API key set and not signed in (run co_auth.py login)")
            return 0 if a.hook else 2
        after, changed = send(usage_sync.endpoint(server), key, found, opener)
        say(f"providers for your seat{'' if changed else ' (unchanged)'}: {', '.join(after)}")
        return 0
    except Exception as e:  # noqa: BLE001 — never a traceback; never fail a session's end
        # only this script's own refusals are printed in words; any other error is its type name, nothing more
        say(f"providers sync failed: {e}" if isinstance(e, SyncError) else f"providers sync failed ({type(e).__name__})")
        return 0 if a.hook else 1


if __name__ == "__main__":
    raise SystemExit(main())
