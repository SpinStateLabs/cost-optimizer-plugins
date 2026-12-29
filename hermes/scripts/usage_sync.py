#!/usr/bin/env python3
"""usage_sync.py — turn Claude Code transcripts into usage-only rows and send them to your cost-optimizer account.

Standard library only. This file is the whole usage sync; the sign-in is co_auth.py. Read them: they are short on purpose.

WHAT IT READS from a transcript line: message.usage (token counts), message.model, message.id, timestamp. Nothing else.
It never reads message content, tool input or output, file paths inside messages, or your prompts.

WHAT IT SENDS, per (session, UTC hour, model): a 16-hex session key, the hour, the model id and seven integers.
  * The session key is sha256(<salt>:<session id>)[:16]. The salt is 32 random bytes created on this machine
    (<data dir>/salt, mode 0600) and never sent, so the service cannot recover a session id from a key.
  * No project name, folder name, working directory, file name, branch, user name or host name is sent or derived.
  * The model id only when it is a public Claude or GPT model name (PUBLIC_MODEL below). Anything else is sent as "unknown": a
    model's name can be text you or your company chose, such as a file path, an address, a deployment or a fine-tuned model.
  * A client code — ONLY when you turn client tagging on (CLAUDE_PLUGIN_OPTION_SEND_CLIENT, off by default) or pass
    --client (with tagging on). It is a code you chose (1-60 of A-Z a-z 0-9 _ -; never a client's name), taken from, in
    order: COST_OPTIMIZER_CLIENT, a `.cost-tag` file (line `client=CODE`, at most 1 KiB) in the session's working folder
    or a folder above it up to your home folder, then the plugin's default client setting. Nothing is trimmed. The working folder is read from the
    hook's input to find that file; it is never sent. --all never sends a client. --dry-run shows it when it would be sent.

    --dry-run            print the exact JSON that would be sent, send nothing (start here)
    --all                every transcript under --projects-dir (default ~/.claude/projects) from the last --since-days
    --transcript PATH    one session (its subagent transcripts are included: they belong to the same session)
    --hook               SessionEnd hook mode: read {"transcript_path": ...} on stdin; send only when sync is turned on
                         (CLAUDE_PLUGIN_OPTION_SYNC_ENABLED); never fails the session (always exit 0)
    --key-for PATH       print the session key of a transcript (for the costline tool), send nothing
    --client CODE        with --transcript: send this client code with that session's rows; client tagging must be on

Server and credential: an API key from COST_OPTIMIZER_API_KEY (or the plugin's CLAUDE_PLUGIN_OPTION_API_KEY) if set, else the
sign-in made by co_auth.py login (~/.cost-optimizer/auth.json) — never an argument, never printed; the server from --server, COST_OPTIMIZER_SERVER or the plugin's setting, else https://cost-optimizer.force-field.ai.
https is required unless the host is localhost. Redirects are refused, so the key is only ever sent to the host you named.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import co_auth  # noqa: E402  (this folder's own file: the sign-in)
except ImportError:   # usage_sync.py downloaded on its own: an API key from the environment still works
    co_auth = None

FIELDS = ("input", "cache_write_5m", "cache_write_1h", "cache_write_unsplit", "cache_read", "output", "messages")
# The only model names that are sent: the vendors' own words, with a version, a date, a context size and (Claude) a cloud prefix.
# No part of it takes free text. A new model family is "unknown" until it is added here.
PUBLIC_MODEL = re.compile(
    r"(?:(?:(?:us|eu|apac|au|jp|ca|global|us-gov)\.)?anthropic\.)?"
    r"claude-(?:(?:opus|sonnet|haiku|fable|mythos)-[0-9]{1,2}(?:-[0-9]{1,2})?|3(?:-[0-9])?-(?:opus|sonnet|haiku))"
    r"(?:[-@]20[0-9]{6})?(?:-v[0-9](?::[0-9])?)?(?:\[[0-9]m\])?"
    r"|gpt-[0-9](?:\.[0-9])?(?:-(?:pro|mini|sol|terra|luna|astra))?(?:-20[0-9]{6}|-20[0-9]{2}-[0-9]{2}-[0-9]{2})?(?:\[[0-9]m\])?")
KEY_OK = re.compile(r"^(co_live_[0-9a-f]{12}_[0-9a-f]{40}|co_oat_[A-Za-z0-9_-]{8,200})$")   # an API key or a sign-in access token
DEFAULT_SERVER = "https://cost-optimizer.force-field.ai"
BATCH = 150           # rows per request (the service accepts 200 and a 64 KiB body)
MAX_COUNT = 10 ** 12
CLIENT_OK = re.compile(r"^[A-Za-z0-9_-]{1,60}$")
WORKTREE = re.compile(r"--?claude-worktrees-|-worktrees-")   # a code is never in git worktree folder shape
RESERVED = ("unallocated", "other", "total", "all")
COST_TAG = ".cost-tag"
MAX_COST_TAG = 1024


def credential(env, server: str, explicit: bool = False):
    """The bearer for the service: an API key from the environment, else the co_auth.py sign-in (None when neither).
    `explicit`: the person named the server with --server; else an API key goes to the default server or this machine only."""
    if co_auth is not None:
        return co_auth.access_token(env, server, explicit=explicit)
    if not explicit and server.rstrip("/") != DEFAULT_SERVER:
        return None
    return (env.get("COST_OPTIMIZER_API_KEY") or env.get("CLAUDE_PLUGIN_OPTION_API_KEY") or "").strip() or None


class SyncError(Exception):
    """A refusal whose text is written here and safe to print: it never carries a key, a path or a server reply header."""


def _int(v) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX_COUNT else 0


def _usage(u: dict) -> dict:
    cc, total_cw = u.get("cache_creation"), _int(u.get("cache_creation_input_tokens"))
    if isinstance(cc, dict):
        cw5, cw1 = _int(cc.get("ephemeral_5m_input_tokens")), _int(cc.get("ephemeral_1h_input_tokens"))
        unsplit = max(total_cw - cw5 - cw1, 0)
    else:
        cw5, cw1, unsplit = 0, 0, total_cw
    return {"input": _int(u.get("input_tokens")), "cache_write_5m": cw5, "cache_write_1h": cw1, "cache_write_unsplit": unsplit,
            "cache_read": _int(u.get("cache_read_input_tokens")), "output": _int(u.get("output_tokens"))}


def _hour(ts) -> str | None:
    if not isinstance(ts, str):
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H")


def read_messages(path: Path) -> dict[str, tuple[str, str, dict]]:
    """{message id: (hour_utc, model, usage)} — the last streamed copy of each message (the largest output count)."""
    final: dict[str, tuple[str, str, dict]] = {}
    try:
        fh = path.open(encoding="utf-8", errors="replace")
    except OSError:
        return final
    with fh:
        for line in fh:
            try:
                d = json.loads(line)
            except (ValueError, RecursionError):
                continue
            m = d.get("message") if isinstance(d, dict) else None
            if not isinstance(m, dict) or not isinstance(m.get("usage"), dict) or not isinstance(m.get("id"), str):
                continue
            usage, hour = _usage(m["usage"]), _hour(d.get("timestamp"))
            if hour is None or sum(usage.values()) == 0:
                continue
            model = _model(m.get("model"))
            prev = final.get(m["id"])
            if prev is None or usage["output"] >= prev[2]["output"]:
                final[m["id"]] = (hour, model, usage)
    return final


def _model(v) -> str:
    """The model id as sent: a public model name, else "unknown". Of a cloud resource name (arn:...), which carries an
    account number, only the last part is looked at."""
    if isinstance(v, str) and "arn:" in v.lower():
        v = v.rsplit("/", 1)[-1]
    return v if isinstance(v, str) and PUBLIC_MODEL.fullmatch(v) else "unknown"


def session_of(path: Path) -> tuple[Path, str]:
    """(main transcript path, session id). A transcript under any `subagents` directory belongs to the session whose
    directory is just above the LAST such component; the main transcript is that directory + '.jsonl'."""
    parts = path.parts
    idx = [i for i, p in enumerate(parts[:-1]) if p == "subagents"]
    if idx and idx[-1] >= 1:
        session_dir = Path(*parts[:idx[-1]])
        return session_dir.with_name(session_dir.name + ".jsonl"), session_dir.name
    return path, path.stem


def session_files(main: Path) -> list[Path]:
    sub = main.with_suffix("") / "subagents"
    return [main] + (sorted(p for p in sub.rglob("*.jsonl") if p.is_file()) if sub.is_dir() else [])


def source_key(salt: str, session_id: str) -> str:
    return hashlib.sha256(f"{salt}:{session_id}".encode()).hexdigest()[:16]


def _read_salt(path: Path) -> str | None:
    try:
        salt = path.read_text(encoding="ascii", errors="strict").strip()
    except (OSError, ValueError):
        return None
    return salt if len(salt) == 64 and set(salt) <= set("0123456789abcdef") else None


def salt_dir(env, given: str | None = None) -> Path:
    """One salt per person, so that the session-end hook and a run by hand give a session the same key. Claude Code gives
    the hook a data folder that a run by hand does not get, so it is not used; a salt that an earlier version left there
    is copied once."""
    if given:
        return Path(given)
    home = Path.home() / ".cost-optimizer"
    if not (home / "salt").exists():
        old = [Path(env["CLAUDE_PLUGIN_DATA"]) / "salt"] if env.get("CLAUDE_PLUGIN_DATA") else []
        old += sorted((Path.home() / ".claude" / "plugins" / "data").glob("cost-optimizer*/salt"))
        salt = next((s for s in map(_read_salt, old) if s), None)
        if salt:
            home.mkdir(parents=True, exist_ok=True)
            try:
                fd = os.open(home / "salt", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                return home   # another run was first
            with os.fdopen(fd, "w", encoding="ascii") as fh:
                fh.write(salt)
    return home


def load_salt(data_dir: Path) -> str:
    """The machine's salt. Created exactly once (O_EXCL); an unreadable or damaged salt is a refusal, never a silent new
    salt — a new salt would give every session a new key and count it a second time."""
    path = data_dir / "salt"
    for _ in range(2):
        try:
            salt = path.read_text(encoding="ascii", errors="strict").strip()
        except FileNotFoundError:
            data_dir.mkdir(parents=True, exist_ok=True)
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                continue   # another run created it between the read and the create: read theirs
            with os.fdopen(fd, "w", encoding="ascii") as fh:
                fh.write(secrets.token_hex(32))
            continue
        except (OSError, ValueError):
            raise SyncError("the salt file cannot be read; nothing was sent (fix its permissions, do not delete it)") from None
        if len(salt) == 64 and set(salt) <= set("0123456789abcdef"):
            return salt
        if salt == "":
            time.sleep(0.05)   # the creating run has not written yet
            continue
        raise SyncError("the salt file is damaged; nothing was sent")
    raise SyncError("the salt file could not be created; nothing was sent")


def rows_for(mains: list[Path], salt: str) -> list[dict]:
    """One row per (session, hour, model): the session's CURRENT totals, so sending them again changes nothing."""
    agg: dict[tuple[str, str, str], dict] = {}
    for main in mains:
        key = source_key(salt, main.stem)
        messages: dict[str, tuple[str, str, dict]] = {}
        for f in session_files(main):   # one message id counts once per session, whichever of its files repeats it
            for mid, entry in read_messages(f).items():
                prev = messages.get(mid)
                if prev is None or entry[2]["output"] >= prev[2]["output"]:
                    messages[mid] = entry
        for hour, model, usage in messages.values():
            row = agg.setdefault((key, hour, model), {f: 0 for f in FIELDS})
            for k, v in usage.items():
                row[k] += v
            row["messages"] += 1
    return [{"source_key": k[0], "hour_utc": k[1], "model": k[2], **v} for k, v in sorted(agg.items())]


def find_mains(projects_dir: Path, since_days: int, now: float | None = None) -> list[Path]:
    cutoff = (now or time.time()) - since_days * 86400
    mains = set()
    if projects_dir.is_dir():
        for p in projects_dir.rglob("*.jsonl"):
            try:
                if p.is_file() and p.stat().st_mtime >= cutoff:
                    mains.add(session_of(p)[0])
            except OSError:
                continue
    return sorted(mains)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def endpoint(server: str) -> str:
    u = urllib.parse.urlsplit(server.strip().rstrip("/"))
    local = u.hostname in ("localhost", "127.0.0.1", "::1")
    if u.scheme not in ("https", "http") or not u.hostname or (u.scheme == "http" and not local) or "@" in u.netloc \
            or u.query or u.fragment:
        raise SyncError("server must be an https URL (http only for localhost), without credentials or a query")
    return f"{u.scheme}://{u.netloc}{u.path.rstrip('/')}/mcp"


def call_tool(url: str, key: str, tool: str, arguments: dict, opener=None, request_id: int = 1,
              refused: str = "the service refused the request") -> dict:
    """One MCP tools/call POST with the bearer key; returns the result object. A refusal raises SyncError with the service's
    words (at most 200 characters). Shared by send() and providers_sync.py."""
    if not KEY_OK.fullmatch(key):   # checked here so a malformed key never reaches a header (or an error message)
        raise SyncError("the API key is not in the co_live_ format; nothing was sent")
    opener = opener or urllib.request.build_opener(_NoRedirect()).open
    body = json.dumps({"jsonrpc": "2.0", "id": request_id, "method": "tools/call",
                       "params": {"name": tool, "arguments": arguments}}).encode()
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"content-type": "application/json", "authorization": f"Bearer {key}"})
    with opener(req, timeout=20) as resp:
        out = json.loads(resp.read(1 << 20))
    result = out.get("result") if isinstance(out, dict) else None
    if not isinstance(result, dict) or result.get("isError"):
        text = (result or {}).get("content", [{}])[0].get("text", "") if isinstance(result, dict) else ""
        raise SyncError(f"{refused}: {str(text)[:200] or 'no reason given'}")
    return result


def send(url: str, key: str, rows: list[dict], opener=None, tool: str = "ingest_usage") -> dict:
    """POST the rows in batches to `tool` (ingest_usage, or api_usage_sync.py's ingest_api_usage); returns the summed
    counters the service answered with."""
    if not KEY_OK.fullmatch(key):   # checked here so a malformed key never reaches a header (or an error message)
        raise SyncError("the API key is not in the co_live_ format; nothing was sent")
    opener = opener or urllib.request.build_opener(_NoRedirect()).open
    total: dict[str, int] = {}
    for i in range(0, len(rows), BATCH):
        result = call_tool(url, key, tool, {"rows": rows[i:i + BATCH]}, opener, i // BATCH + 1, "the service refused the rows")
        for k, v in (result.get("structuredContent") or {}).items():
            if isinstance(v, int) and not isinstance(v, bool):
                total[k] = v if k in ("sessions_used", "sessions_limit", "rows_stored", "rows_limit") else total.get(k, 0) + v
    return total


def _truthy(v) -> bool:
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


def client_ok(v) -> bool:
    """The same rule as the service: 1-60 of [A-Za-z0-9_-], not a reserved word in
    any letter case, not in worktree shape. Nothing is trimmed or corrected: a code that does not pass is not used."""
    return isinstance(v, str) and bool(CLIENT_OK.fullmatch(v)) and v.lower() not in RESERVED and not WORKTREE.search(v)


def parse_cost_tag(raw: bytes) -> str | None:
    """The client code of a `.cost-tag` file's bytes, or None when the file is refused. The rule:
    at most 1 KiB of ASCII; blank lines skipped; every other line exactly `client=CODE`
    or `project=LABEL`, once each, no comments, nothing trimmed; a client line is required. Refused, never corrected."""
    if len(raw) > MAX_COST_TAG:
        return None
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        return None
    kv: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        key, sep, value = line.partition("=")
        if not sep or key not in ("client", "project") or key in kv:
            return None
        kv[key] = value
    if not client_ok(kv.get("client")):
        return None
    if "project" in kv and not CLIENT_OK.fullmatch(kv["project"]):
        return None
    return kv["client"]


def find_cost_tag(cwd: str, home: Path | None) -> str | None:
    """The client code of the first `.cost-tag` walking up from cwd (the session's folder, then each folder above it):
    never above the home folder (when cwd is inside it), never the drive root. The walk stops at the first file found;
    a refused file is not passed over for one higher up (None: the session falls to the next source)."""
    try:
        start = Path(cwd).resolve()
        home = home.resolve() if home else None
    except (OSError, RuntimeError, ValueError):
        return None
    inside = home is not None and (start == home or home in start.parents)
    for d in (start, *start.parents):
        if d == Path(d.anchor):
            return None
        f = d / COST_TAG
        if f.is_file():
            try:
                with open(f, "rb") as fh:
                    raw = fh.read(MAX_COST_TAG + 1)   # at most one byte past the cap, never the whole file
            except OSError:
                return None
            return parse_cost_tag(raw)
        if inside and d == home:
            return None
    return None


def client_for(env, cwd: str | None, home: Path | None) -> tuple[str | None, str]:
    """(client code, where it came from) when client tagging is on, else (None, 'off'). Sources in order: the
    COST_OPTIMIZER_CLIENT variable, a .cost-tag file from cwd, the plugin's default client; a source with an unusable code
    is passed over (values are used exactly as set: nothing is trimmed)."""
    if not _truthy(env.get("CLAUDE_PLUGIN_OPTION_SEND_CLIENT")):
        return None, "off"
    v = env.get("COST_OPTIMIZER_CLIENT")
    if client_ok(v):
        return v, "environment"
    if isinstance(cwd, str) and cwd:
        v = find_cost_tag(cwd, home)
        if v:
            return v, "cost-tag file"
    v = env.get("CLAUDE_PLUGIN_OPTION_DEFAULT_CLIENT")
    if client_ok(v):
        return v, "default setting"
    return None, "none found"


def main(argv=None, env=os.environ, stdin=sys.stdin, out=sys.stdout) -> int:
    ap = argparse.ArgumentParser(description="cost-optimizer usage-only sync (numbers, model ids, hours and a hashed session key)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--transcript")
    ap.add_argument("--hook", action="store_true")
    ap.add_argument("--key-for")
    ap.add_argument("--projects-dir")
    ap.add_argument("--since-days", type=int, default=30)
    ap.add_argument("--server")
    ap.add_argument("--data-dir")
    ap.add_argument("--client")
    a = ap.parse_args(argv)

    def say(msg: str) -> None:
        print(msg, file=out)

    try:
        salt = load_salt(salt_dir(env, a.data_dir))
        if a.key_for:
            say(source_key(salt, session_of(Path(a.key_for))[1]))
            return 0
        client, client_from = None, "off"
        if a.client is not None and not (a.transcript and client_ok(a.client)
                                         and _truthy(env.get("CLAUDE_PLUGIN_OPTION_SEND_CLIENT"))):
            raise SyncError("--client goes with --transcript, needs client tagging turned on, and is 1 to 60 characters "
                            "of A-Z, a-z, 0-9, _ and - (not unallocated, other, total or all)")
        if a.hook:
            if not _truthy(env.get("CLAUDE_PLUGIN_OPTION_SYNC_ENABLED")):
                return 0
            try:
                hook_in = json.loads(stdin.read() or "{}")
                path = hook_in.get("transcript_path")
            except (ValueError, AttributeError):
                hook_in, path = {}, None
            if not isinstance(path, str) or not path:
                return 0
            mains = [session_of(Path(path))[0]]
            client, client_from = client_for(env, hook_in.get("cwd"), Path.home())
        elif a.transcript:
            mains = [session_of(Path(a.transcript))[0]]
            client, client_from = (a.client, "--client") if a.client else client_for(env, None, None)
        elif a.all:
            mains = find_mains(Path(a.projects_dir or Path.home() / ".claude" / "projects"), a.since_days)
        else:
            say("nothing to do: pass --dry-run with --all or --transcript, or see --help")
            return 2
        rows = rows_for(mains, salt)
        if client:   # one session per hook or --transcript run: every row of it carries the same code
            rows = [{**r, "client": client} for r in rows]
        if a.dry_run:
            shown = {"would_send_to": "ingest_usage", "sessions": len({r['source_key'] for r in rows}), "rows": rows}
            if client_from != "off":
                shown["client_tagging"] = {"client": client, "from": client_from}
            say(json.dumps(shown, indent=1))
            return 0
        if not rows:
            if not a.hook:
                say("no usage found: nothing sent")
            return 0
        server = (a.server or env.get("COST_OPTIMIZER_SERVER") or env.get("CLAUDE_PLUGIN_OPTION_SERVER_URL") or DEFAULT_SERVER).strip()
        key = credential(env, server, explicit=bool(a.server))
        if not key:
            if not a.hook:
                say("refused: no API key set and not signed in (run co_auth.py login)")
            return 0 if a.hook else 2
        total = send(endpoint(server), key, rows)
        if not a.hook:
            say(f"sent {len(rows)} rows of {len({r['source_key'] for r in rows})} sessions: "
                + " ".join(f"{k}={v}" for k, v in sorted(total.items())))
        return 0
    except Exception as e:  # noqa: BLE001 — never a traceback with a path in it; never fail a session's end
        if not a.hook:
            # only this script's own refusals are printed in words; any other error is its type name, nothing more
            say(f"sync failed: {e}" if isinstance(e, SyncError) else f"sync failed ({type(e).__name__})")
        return 0 if a.hook else 1


if __name__ == "__main__":
    raise SystemExit(main())
