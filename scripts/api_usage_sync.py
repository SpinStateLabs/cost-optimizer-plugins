#!/usr/bin/env python3
"""api_usage_sync.py — send your organisation's Anthropic Usage & Cost API usage report to your cost-optimizer account, as counts.

Standard library only. It imports usage_sync.py from its own folder: the machine salt, the server and key handling and the
no-redirect sender are that file's. Read both; they are short on purpose. Team and Enterprise plans; the cost-optimizer key
must belong to the account's owner or an admin.

WHAT IT READS: one GET endpoint, https://api.anthropic.com/v1/organizations/usage_report/messages, in daily buckets grouped by
model, workspace_id, service_tier, context_window, speed and inference_geo. Nothing else is called.
Your Admin key comes from ANTHROPIC_ADMIN_KEY only — never an argument, never printed, sent only to api.anthropic.com, and
redirects are refused. An Admin key can do much more than read usage (it manages members, workspaces and API keys): this
script makes that one GET call and nothing else, and the key never goes to cost-optimizer.

WHAT IT SENDS, per (UTC day, model, workspace, service tier, context window, speed, inference geo): the day, the model id,
a workspace key, the four labels and six integers (uncached input, 5m and 1h cache writes, cache reads, output, web
searches). The workspace key is 'default' for the default workspace, else 'w_' + sha256(<salt>:workspace:<id>)[:12] with the
salt usage_sync.py keeps on this machine. Never sent: the Admin key, a workspace id or name, an API key id, an account id.
A model id with characters outside [A-Za-z0-9._:[]/@-], and a missing label, are sent as "unknown".

    --dry-run           print the exact JSON that would be sent, send nothing (start here)
    --since-days N      UTC days back from today, today included (default 7, at most 400)
    --workspaces        print which workspace id has which key, on this machine only; send nothing

Two separate credentials: ANTHROPIC_ADMIN_KEY (Anthropic's Usage & Cost API, read here, never sent to cost-optimizer) and the
cost-optimizer credential, found as usage_sync.py finds it (COST_OPTIMIZER_API_KEY, else the co_auth.py login sign-in; --server or
COST_OPTIMIZER_SERVER). Sending the same days again replaces them; nothing is counted twice. Usage typically appears in the
report within about 5 minutes (platform.claude.com usage-cost-api page), so today's row grows until the day ends.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import usage_sync  # noqa: E402  (this folder's own file)

API = "https://api.anthropic.com/v1/organizations/usage_report/messages"
API_VERSION = "2023-06-01"     # the anthropic-version header of the Usage & Cost API
ADMIN_KEY_OK = re.compile(r"^sk-ant-[A-Za-z0-9_-]{16,300}$")
GROUP_BY = ("model", "workspace_id", "service_tier", "context_window", "speed", "inference_geo")
LABELS = {"service_tier": ("standard", "batch", "flex", "flex_discount", "priority", "priority_on_demand"),
          "context_window": ("0-200k", "200k-1M"), "speed": ("standard", "fast"), "inference_geo": ("global", "us", "not_available")}
COUNTS = ("input", "cache_write_5m", "cache_write_1h", "cache_read", "output", "web_search_requests")
MAX_DAYS = 400
MAX_PAGES = 200
SyncError = usage_sync.SyncError


def workspace_key(salt: str, workspace_id) -> str:
    if workspace_id is None:
        return "default"   # the report's null workspace_id, when grouping by workspace, is the default workspace
    return "w_" + hashlib.sha256(f"{salt}:workspace:{workspace_id}".encode()).hexdigest()[:12]


def report_url(start: datetime, end: datetime, page: str | None) -> str:
    pairs = [("starting_at", start.strftime("%Y-%m-%dT%H:%M:%SZ")), ("ending_at", end.strftime("%Y-%m-%dT%H:%M:%SZ")),
             ("bucket_width", "1d"), ("limit", "31")] + [("group_by[]", g) for g in GROUP_BY]
    if page:
        pairs.append(("page", page))
    return f"{API}?{urllib.parse.urlencode(pairs)}"


def fetch(admin_key: str, start: datetime, end: datetime, opener=None) -> list[dict]:
    """Every daily bucket in [start, end), across pages. Fails closed: any non-200 or malformed body is a refusal."""
    if not ADMIN_KEY_OK.fullmatch(admin_key):   # checked here so a malformed key never reaches a header (or a message)
        raise SyncError("ANTHROPIC_ADMIN_KEY is not in the sk-ant- format; nothing was read or sent")
    opener = opener or urllib.request.build_opener(usage_sync._NoRedirect()).open
    buckets: list[dict] = []
    page = None
    for _ in range(MAX_PAGES):
        req = urllib.request.Request(report_url(start, end, page), method="GET",
                                     headers={"x-api-key": admin_key, "anthropic-version": API_VERSION})
        try:
            with opener(req, timeout=30) as resp:
                body = json.loads(resp.read(8 << 20))
        except urllib.error.HTTPError as e:   # every 3xx too: redirects are never followed
            code = e.code
            e.close()
            raise SyncError(f"the usage report answered HTTP {code}; nothing was sent"
                            + (" (is the key an Admin key of this organisation?)" if code in (401, 403) else "")) from None
        except (urllib.error.URLError, OSError, ValueError):
            raise SyncError("the usage report could not be read; nothing was sent") from None
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, list) or not all(isinstance(b, dict) for b in data):
            raise SyncError(BAD_SHAPE)
        buckets += data
        if not body.get("has_more"):
            return buckets
        page = body.get("next_page")
        if not isinstance(page, str) or not page:
            raise SyncError("the usage report said there is more but gave no next page; nothing was sent")
    raise SyncError(f"more than {MAX_PAGES} pages; use a shorter --since-days")


BAD_SHAPE = "the usage report answer was not in the documented shape; nothing was sent"


def _n(v, required: bool = True) -> int:
    """A documented count, or a refusal: a missing, negative, fractional, text or oversized count is never sent as 0 (the
    service would price a row with a lost count as exact). An absent optional count (web searches) is 0."""
    if v is None and not required:
        return 0
    if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= usage_sync.MAX_COUNT:
        return v
    raise SyncError(BAD_SHAPE)


def _obj(v) -> dict:
    if v is None:
        return {}
    if not isinstance(v, dict):
        raise SyncError(BAD_SHAPE)
    return v


def rows_for(buckets: list[dict], salt: str) -> list[dict]:
    """One row per (day, model, workspace key, labels): results that map to the same key are added (e.g. two unknown labels)."""
    out: dict[tuple, dict] = {}
    for b in buckets:
        day = str(b.get("starting_at", ""))[:10]
        try:
            datetime.strptime(day, "%Y-%m-%d")
        except ValueError:
            raise SyncError("a usage report bucket has no valid start date; nothing was sent") from None
        results = b.get("results")
        if results is None:
            results = []
        if not isinstance(results, list) or not all(isinstance(r, dict) for r in results):
            raise SyncError(BAD_SHAPE)
        for r in results:
            cc, stu = _obj(r.get("cache_creation")), _obj(r.get("server_tool_use"))
            counts = {"input": _n(r.get("uncached_input_tokens")),
                      "cache_write_5m": _n(cc.get("ephemeral_5m_input_tokens"), required=False),
                      "cache_write_1h": _n(cc.get("ephemeral_1h_input_tokens"), required=False),
                      "cache_read": _n(r.get("cache_read_input_tokens")), "output": _n(r.get("output_tokens")),
                      "web_search_requests": _n(stu.get("web_search_requests"), required=False)}
            if not any(counts.values()):
                continue
            model = r.get("model")
            model = model if isinstance(model, str) and usage_sync.MODEL_OK.fullmatch(model) else "unknown"
            labels = {f: (r.get(f) if r.get(f) in allowed else "unknown") for f, allowed in LABELS.items()}
            ws = r.get("workspace_id")
            key = (day, model, workspace_key(salt, ws if isinstance(ws, str) and ws else None), *labels.values())
            row = out.setdefault(key, {"day": day, "model": model, "workspace": key[2], **labels, **dict.fromkeys(COUNTS, 0)})
            for f in COUNTS:
                row[f] = min(row[f] + counts[f], usage_sync.MAX_COUNT)
    return [out[k] for k in sorted(out)]


def main(argv=None, env=os.environ, out=sys.stdout, opener=None, now: datetime | None = None) -> int:
    ap = argparse.ArgumentParser(description="cost-optimizer: send your organisation's Usage & Cost API counts (no Admin key leaves "
                                             "this machine)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--since-days", type=int, default=7)
    ap.add_argument("--workspaces", action="store_true")
    ap.add_argument("--server")
    ap.add_argument("--data-dir")
    a = ap.parse_args(argv)

    def say(msg: str) -> None:
        print(msg, file=out)

    try:
        if not 1 <= a.since_days <= MAX_DAYS:
            raise SyncError(f"--since-days must be from 1 to {MAX_DAYS}")
        salt = usage_sync.load_salt(usage_sync.salt_dir(env, a.data_dir))
        admin_key = (env.get("ANTHROPIC_ADMIN_KEY") or "").strip()
        if not admin_key:
            raise SyncError("no Admin key: set ANTHROPIC_ADMIN_KEY in this shell (it is read from there only, never printed)")
        now = now or datetime.now(timezone.utc)
        end = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        start = end - timedelta(days=a.since_days)
        buckets = fetch(admin_key, start, end, opener)
        if a.workspaces:
            ids = sorted({r.get("workspace_id") for b in buckets for r in (b.get("results") or []) if isinstance(r, dict)
                          and isinstance(r.get("workspace_id"), str)})
            say("workspace id -> key (this machine only; nothing was sent)")
            say("(default workspace) -> default")
            for w in ids:
                say(f"{w} -> {workspace_key(salt, w)}")
            return 0
        rows = rows_for(buckets, salt)
        if a.dry_run:
            say(json.dumps({"would_send_to": "ingest_api_usage", "days": a.since_days, "rows": rows}, indent=1))
            return 0
        if not rows:
            say("no API usage in the report for these days: nothing sent")
            return 0
        server = (a.server or env.get("COST_OPTIMIZER_SERVER") or env.get("CLAUDE_PLUGIN_OPTION_SERVER_URL")
                  or usage_sync.DEFAULT_SERVER).strip()
        key = usage_sync.credential(env, server, explicit=bool(a.server))   # the cost-optimizer credential, not the Anthropic Admin key
        if not key:
            say("refused: no cost-optimizer API key set and not signed in (run co_auth.py login)")
            return 2
        total = usage_sync.send(usage_sync.endpoint(server), key, rows, tool="ingest_api_usage")
        say(f"sent {len(rows)} rows for {a.since_days} day(s): " + " ".join(f"{k}={v}" for k, v in sorted(total.items())))
        return 0
    except Exception as e:  # noqa: BLE001 — never a traceback, a key or a path; this script's own refusals are words
        say(f"api usage sync failed: {e}" if isinstance(e, SyncError) else f"api usage sync failed ({type(e).__name__})")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
