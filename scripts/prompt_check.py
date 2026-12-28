#!/usr/bin/env python3
"""prompt_check.py — look at a prompt on THIS machine, suggest a tighter one, and ask the service for model advice by label.

Standard library only. The prompt is read from a file or from stdin and is NEVER sent anywhere: not to the service, not to a
model, not to any other host. What this script does:

  1. LOCAL FACTS   characters, words, lines, and a size bucket (S / M / L) in the advisor's read-size labels.
  2. LOCAL LINT    fixed, deterministic rules that suggest a tighter prompt. Each names the rule and the reason. No model rewrites
                   anything and no claim is made about the quality of an answer a changed prompt would get.
  3. MODEL ADVICE  one `advise_model` call (it counts as one advice call on your plan) carrying LABELS ONLY: the task class and
                   risk you pass as flags, the size bucket computed here, and the optional objective / headroom you pass. The
                   answer, including every "not computable" mark, is printed as returned.

  No token count and no cost is produced for the prompt: that needs the vendor's tokenizer, which this script does not have, so
  it is "not computable" and nothing is estimated.

    prompt_check.py PROMPT_FILE|-  --task-class code-build --risk M     check a prompt (- or no file = read stdin)
    --dry-run      print exactly which fields would be sent (labels and the size bucket) and send nothing
    --local-only   print the local facts and lint only; make no advice call
    --read-size S|M|L   override the computed bucket (the advisor's read size is what the TASK will read, not just this prompt)

Server and credential: as usage_sync.py — an API key from COST_OPTIMIZER_API_KEY (or the plugin's CLAUDE_PLUGIN_OPTION_API_KEY),
else the sign-in made by co_auth.py login; never an argument and never printed; the server from --server, COST_OPTIMIZER_SERVER or the plugin's setting. https only (http for
localhost). Redirects are refused.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import co_auth  # noqa: E402  (this folder's own file: the sign-in)

# The advisor's labels, copied from the service's advise_model schema.
TASK_CLASSES = ("architecture", "review-slf", "public-writing", "code-build", "code-review",
                "web-research", "file-sweep", "summarise", "ops-check")
RISKS = ("L", "M", "H")
READS = ("S", "M", "L")
OBJECTIVES = ("cost", "tokens", "time")
HEADROOM = ("high", "low", "exhausted")

DEFAULT_SERVER = "https://cost-optimizer.force-field.ai"
KEY_OK = re.compile(r"^(co_live_[0-9a-f]{12}_[0-9a-f]{40}|co_oat_[A-Za-z0-9_-]{8,200})$")   # an API key or a sign-in access token
MAX_PROMPT_CHARS = 2_000_000

# Size bucket by CHARACTERS, not tokens: without the vendor's tokenizer a token count is not computable. The cut-offs reuse the
# advisor's 50k / 300k boundaries as character counts, and the output says so.
BUCKET_M_FROM = 50_000
BUCKET_L_FROM = 300_000
BUCKET_NOTE = ("size bucket is by characters (S under 50,000, M 50,000 to 300,000, L over 300,000), not by tokens; "
               "pass --read-size when the task will read more than the prompt")

NO_TOKENS = ("No token count and no cost for this prompt: not computable without a tokenizer; nothing was estimated. "
             "The prompt was not sent anywhere.")


class CheckError(Exception):
    """A refusal whose text is written here and safe to print."""


# -- local facts ------------------------------------------------------------------------------------------------------
def facts(text: str) -> dict:
    n = len(text)
    return {"characters": n, "words": len(text.split()), "lines": len(text.splitlines()),
            "size_bucket": "L" if n >= BUCKET_L_FROM else "M" if n >= BUCKET_M_FROM else "S"}


# -- local lint: fixed rules, no model, no quality claim --------------------------------------------------------------
FORMAT_WORDS = re.compile(r"\b(format|json|yaml|xml|csv|table|bullet(?:s|ed)?|markdown|numbered|checklist|headings?|sections?|"
                          r"outline|diff|code block|one line|one-line|paragraphs?|schema|template|step[- ]by[- ]step|as a list|"
                          r"reply with|respond with|return only|output)\b", re.I)
LENGTH_WORDS = re.compile(r"\b(\d+\s*(?:words?|sentences?|lines?|paragraphs?|bullets?|characters?|chars|items?|points?)|"
                          r"(?:at most|no more than|max(?:imum)?|up to|under|within|limit(?:ed)? to|only)\s+\w+|"
                          r"brief(?:ly)?|concise(?:ly)?|short|tl;?dr|one sentence|one paragraph|a few words)\b", re.I)
VAGUE_WORDS = ("improve", "enhance", "optimize", "optimise", "clean up", "tidy", "tweak", "polish", "fix up", "make it better",
               "make better", "look at", "look into", "check out", "deal with", "handle", "stuff", "things", "etc", "somehow",
               "as needed", "as appropriate", "whatever")
ASK_VERBS = ("write", "create", "build", "make", "fix", "add", "remove", "explain", "review", "summarize", "summarise", "list",
             "refactor", "implement", "design", "compare", "find", "update", "convert", "translate", "generate", "draft",
             "check", "test", "analyze", "analyse", "document", "rename", "migrate")
LONG_BLOCK_CHARS = 3000
LONG_BLOCK_LINES = 80
MULTI_ASKS = 4


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", re.sub(r"\s+", " ", s.lower())).strip()


def lint(text: str) -> list[dict]:
    """[{rule, reason, evidence}] — evidence is a count or a word from the fixed lists above, never a quote of the prompt."""
    out: list[dict] = []

    def add(rule: str, reason: str, evidence: str) -> None:
        out.append({"rule": rule, "reason": reason, "evidence": evidence})

    if not FORMAT_WORDS.search(text):
        add("no-output-format", "No output format is stated. Saying the shape you want (a list, a table, JSON, a diff, one "
            "paragraph) usually saves a follow-up call to reshape the answer.", "no format word found")
    if not LENGTH_WORDS.search(text):
        add("no-length-limit", "No length limit is stated. A limit (for example 'under 200 words' or 'at most five bullets') "
            "keeps the answer, and the next turn's context, small.", "no length word found")
    seen: dict[str, int] = {}
    for s in _sentences(text):
        k = _norm(s)
        if len(k.split()) >= 4:
            seen[k] = seen.get(k, 0) + 1
    dup = sum(1 for c in seen.values() if c > 1)
    if dup:
        add("repeated-instruction", "The same sentence appears more than once. Say each instruction once; repeats add length "
            "and can pull in two directions.", f"{dup} sentence(s) repeated")
    paragraphs = re.split(r"\n\s*\n", text)
    fenced = re.findall(r"```.*?```", text, re.S)
    longest = max([len(p) for p in paragraphs] + [len(f) for f in fenced] + [0])
    longest_lines = max([p.count("\n") + 1 for p in paragraphs] + [0])
    if longest >= LONG_BLOCK_CHARS or longest_lines >= LONG_BLOCK_LINES:
        add("long-pasted-context", "A very long block is pasted into the prompt. If it is a file, name the file and the lines "
            "that matter instead; the session can read it when it needs it.",
            f"longest block {longest} characters, {longest_lines} lines")
    low = text.lower()
    vague = [w for w in VAGUE_WORDS if re.search(r"\b" + re.escape(w) + r"\b", low)]
    if vague:
        add("vague-verb", "Vague wording leaves the goal open. Name the outcome you will accept (for example 'rename X to Y' "
            "rather than 'clean up X').", "matched: " + ", ".join(vague[:6]))
    asks = text.count("?")
    for line in text.splitlines():
        first = re.sub(r"^[\s>*\-\d.)]+", "", line).split(" ", 1)[0].lower().strip(":,")
        if first in ASK_VERBS:
            asks += 1
    if asks >= MULTI_ASKS:
        add("multiple-asks", "Several separate asks are in one prompt. One task per prompt gets a sharper answer and a cleaner "
            "retry if one part is wrong.", f"{asks} asks counted (questions and lines starting with a verb)")
    return out


# -- what would be sent -----------------------------------------------------------------------------------------------
def build_arguments(task_class: str | None, risk: str | None, read_size: str, objective: str | None = None,
                    headroom: str | None = None) -> dict:
    """The advise_model arguments: labels only. Nothing from the prompt but the size bucket enters it."""
    if task_class not in TASK_CLASSES:
        raise CheckError("--task-class must be one of: " + ", ".join(TASK_CLASSES))
    if risk not in RISKS:
        raise CheckError("--risk must be one of: " + ", ".join(RISKS))
    if read_size not in READS:
        raise CheckError("--read-size must be one of: " + ", ".join(READS))
    args = {"task_class": task_class, "risk": risk, "read_size": read_size}
    if objective is not None:
        if objective not in OBJECTIVES:
            raise CheckError("--objective must be one of: " + ", ".join(OBJECTIVES))
        args["objective"] = objective
    if headroom is not None:
        if headroom not in HEADROOM:
            raise CheckError("--headroom must be one of: " + ", ".join(HEADROOM))
        args["headroom"] = headroom
    return args


def build_request(arguments: dict) -> dict:
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "advise_model", "arguments": arguments}}


# -- the one advice call ------------------------------------------------------------------------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def endpoint(server: str) -> str:
    u = urllib.parse.urlsplit(server.strip().rstrip("/"))
    local = u.hostname in ("localhost", "127.0.0.1", "::1")
    if u.scheme not in ("https", "http") or not u.hostname or (u.scheme == "http" and not local) or "@" in u.netloc \
            or u.query or u.fragment:
        raise CheckError("server must be an https URL (http only for localhost), without credentials or a query")
    return f"{u.scheme}://{u.netloc}{u.path.rstrip('/')}/mcp"


def ask(url: str, key: str, request: dict, opener=None) -> tuple[bool, str]:
    """(is_error, text) exactly as the service returned them."""
    if not KEY_OK.fullmatch(key):
        raise CheckError("the API key is not in the co_live_ format; nothing was sent")
    opener = opener or urllib.request.build_opener(_NoRedirect()).open
    req = urllib.request.Request(url, data=json.dumps(request).encode(), method="POST",
                                 headers={"content-type": "application/json", "authorization": f"Bearer {key}"})
    with opener(req, timeout=20) as resp:
        out = json.loads(resp.read(1 << 20))
    result = out.get("result") if isinstance(out, dict) else None
    if not isinstance(result, dict):
        raise CheckError("the service gave no result")
    content = result.get("content")
    text = content[0].get("text", "") if isinstance(content, list) and content and isinstance(content[0], dict) else ""
    return bool(result.get("isError")), str(text)


# -- output -----------------------------------------------------------------------------------------------------------
def read_prompt(path: str | None, stdin) -> str:
    try:
        if path and path != "-":
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read(MAX_PROMPT_CHARS + 1)
        else:
            text = stdin.read(MAX_PROMPT_CHARS + 1)
    except OSError:
        raise CheckError("the prompt file cannot be read") from None
    if len(text) > MAX_PROMPT_CHARS:
        raise CheckError(f"the prompt is longer than {MAX_PROMPT_CHARS:,} characters; nothing was checked")
    if not text.strip():
        raise CheckError("the prompt is empty; nothing was checked")
    return text


def main(argv=None, env=os.environ, stdin=sys.stdin, out=sys.stdout, opener=None) -> int:
    ap = argparse.ArgumentParser(description="cost-optimizer prompt check: local facts, local lint, advice by labels only")
    ap.add_argument("prompt_file", nargs="?", help="file holding the prompt; '-' or nothing reads stdin")
    ap.add_argument("--task-class")
    ap.add_argument("--risk")
    ap.add_argument("--read-size")
    ap.add_argument("--objective")
    ap.add_argument("--headroom")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--local-only", action="store_true")
    ap.add_argument("--server")
    a = ap.parse_args(argv)

    def say(msg: str = "") -> None:
        print(msg, file=out)

    try:
        text = read_prompt(a.prompt_file, stdin)
    except CheckError as e:
        say(f"prompt check: {e}")
        return 2
    f = facts(text)
    say("LOCAL FACTS (computed on this machine)")
    say(f"  characters: {f['characters']}   words: {f['words']}   lines: {f['lines']}   size bucket: {f['size_bucket']}")
    say(f"  {BUCKET_NOTE}")
    found = lint(text)
    say("")
    say("LOCAL SUGGESTIONS (fixed rules; no model rewrote anything; no claim that an answer would be better)")
    if not found:
        say("  none of the rules fired")
    for item in found:
        say(f"  [{item['rule']}] {item['reason']} ({item['evidence']})")
    say("")
    say(NO_TOKENS)
    say("")
    say("MODEL ADVICE (labels only)")
    if a.local_only:
        say("  not requested (--local-only): no call was made")
        return 0
    if a.task_class is None and a.risk is None:
        say("  not requested: pass --task-class and --risk (and optionally --objective, --headroom, --read-size) to ask")
        return 0
    try:
        arguments = build_arguments(a.task_class, a.risk, a.read_size or f["size_bucket"], a.objective, a.headroom)
    except CheckError as e:
        say(f"  not requested: {e}")
        return 2
    request = build_request(arguments)
    if a.dry_run:
        say("  --dry-run: nothing is sent. This is the whole of what would be sent to the advise_model tool (one advice call):")
        say(json.dumps({"tool": "advise_model", "arguments": arguments}, indent=2))
        say("  The prompt's words are not in it; only the labels above and the size bucket.")
        return 0
    server = (a.server or env.get("COST_OPTIMIZER_SERVER") or env.get("CLAUDE_PLUGIN_OPTION_SERVER_URL") or DEFAULT_SERVER).strip()
    key = co_auth.access_token(env, server, explicit=bool(a.server))
    if not key:
        say("  advice unavailable: no API key set and not signed in (run co_auth.py login). Nothing was sent.")
        return 0
    try:
        is_error, answer = ask(endpoint(server), key, request, opener)
    except CheckError as e:
        say(f"  advice unavailable: {e}")
        return 0
    except Exception as e:  # noqa: BLE001 — unreachable service, bad reply: local results above stand; the type name only
        say(f"  advice unavailable: the service could not be reached or answered ({type(e).__name__}). "
            "The local facts and suggestions above do not depend on it.")
        return 0
    if is_error:
        say("  the service answered with a refusal or limit (reported as returned):")
    for line in answer.splitlines():
        say("  " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
