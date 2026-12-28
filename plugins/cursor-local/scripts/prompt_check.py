#!/usr/bin/env python3
"""prompt_check.py: look at a prompt on this machine and suggest a tighter one. No network, no account, no model.

    prompt_check.py PROMPT_FILE      check a file
    prompt_check.py -                read the prompt from stdin

It prints counts (characters, words, lines) and the result of fixed rules. It prints no token count and no cost: that needs
the provider's tokenizer. It never quotes the prompt. Standard library only.
"""
from __future__ import annotations

import re
import sys

MAX_PROMPT_CHARS = 2_000_000

# Size bucket by CHARACTERS, not tokens: without the vendor's tokenizer a token count is not computable. The cut-offs reuse the
# advisor's 50k / 300k boundaries as character counts, and the output says so.
BUCKET_M_FROM = 50_000
BUCKET_L_FROM = 300_000
BUCKET_NOTE = ("size bucket is by characters (S under 50,000, M 50,000 to 300,000, L over 300,000), not by tokens")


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


def main(argv=None, stdin=None, out=None) -> int:
    argv, out = sys.argv[1:] if argv is None else argv, out or sys.stdout
    if len(argv) != 1 or argv[0] in ("-h", "--help"):
        print(__doc__, file=out)
        return 0 if argv else 2
    try:
        if argv[0] == "-":
            text = (stdin or sys.stdin.buffer).read(4 * MAX_PROMPT_CHARS + 4).decode("utf-8", "replace")
        else:
            with open(argv[0], encoding="utf-8", errors="replace") as handle:
                text = handle.read(MAX_PROMPT_CHARS + 1)
    except OSError as e:
        print(f"prompt check: the file cannot be read ({type(e).__name__})", file=out)
        return 2
    if not text.strip() or len(text) > MAX_PROMPT_CHARS:
        print("prompt check: the prompt is empty" if not text.strip() else "prompt check: the prompt is too long", file=out)
        return 2
    f = facts(text)
    print(f"characters: {f['characters']}   words: {f['words']}   lines: {f['lines']}   size bucket: {f['size_bucket']}", file=out)
    print(BUCKET_NOTE, file=out)
    print("\nSuggestions (fixed rules; no claim that an answer would be better):", file=out)
    for item in lint(text):
        print(f"  [{item['rule']}] {item['reason']} ({item['evidence']})", file=out)
    if not lint(text):
        print("  none of the rules fired", file=out)
    print("\nTokens and cost: not computable without the provider's tokenizer. Nothing was sent anywhere.", file=out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
