#!/usr/bin/env python3
"""prices.py: what a number of tokens costs at published list prices. No network, no account. Standard library only.

    prices.py list [--provider NAME]                              the price list, with its date and sources
    prices.py cost MODEL --input N --output N [...]               one model
    prices.py compare --input N --output N [...] [--provider X]   every model, cheapest first

Token numbers: --input (not from cache), --output, --cache-read, --cache-write, --cache-write-1h.
They are read as ONE request. For the total of many requests add --total: long-context prices are then left out, and the
output says so. --prices FILE uses your own list in the same form (your contract prices, for example).

The figures come from prices.json beside this folder. Nothing is estimated: where a provider states no price for something
you used, the cost is "not computable".
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

LIST = Path(__file__).resolve().parent.parent / "prices.json"
KINDS = ("input", "output", "cache_read", "cache_write", "cache_write_1h")
MILLION = Decimal(1_000_000)


def load(path) -> dict:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle, parse_float=Decimal, parse_int=Decimal, parse_constant=refuse)
    for p in data["providers"]:
        for m in p["models"]:
            if not all(isinstance(v, str) and v for v in (data["read_on"], p["name"], p["source"], m["id"])):
                raise ValueError("a name, id, source or date is missing")
            later = m.get("then") or {}
            for part in (m, later, m.get("long_context") or {}):
                for kind in KINDS:
                    if not (part.get(kind) is None or isinstance(part[kind], Decimal) and part[kind] >= 0):
                        raise ValueError("a price is not a number")
            if m.get("long_context") and not isinstance(m["long_context"]["above_input_tokens"], Decimal):
                raise ValueError("above_input_tokens is not a number")
    return data


def refuse(word):
    raise ValueError(word)


def models(data: dict, provider: str | None = None, today: str = ""):
    """The models with the prices valid today: "until" and "then" hold a price change the provider has announced."""
    today = today or date.today().isoformat()
    for p in data["providers"]:
        if provider is None or p["name"].lower() == provider.lower():
            for m in p["models"]:
                yield p, {**m, **m["then"]} if today > m.get("until", "9999") else m


def cost(model: dict, used: dict, total: bool) -> tuple[Decimal | None, str]:
    """(USD or None, a remark). None when a price that is needed is not published."""
    prices, remark = dict(model), ""
    tier = model.get("long_context")
    if tier:
        read = sum(used[k] for k in KINDS if k != "output")
        if total:
            remark = "long-context prices not included"
        elif read > tier["above_input_tokens"]:
            prices.update({k: tier.get(k) for k in KINDS})
            remark = "long-context price"
    missing = [k for k in KINDS if used[k] and prices.get(k) is None]
    if missing:
        return None, "no published price for " + ", ".join(k.replace("_", " ") for k in missing)
    return sum((used[k] * prices[k] for k in KINDS if used[k]), Decimal(0)) / MILLION, remark


def money(value: Decimal | None) -> str:
    if value is None:
        return "not computable"
    text = f"{value:.10f}".rstrip("0")  # exact: at most 6 decimals of a price per million more
    whole, _, part = text.partition(".")
    return f"USD {whole}.{part.ljust(2, '0')}"


def count(text: str) -> Decimal:
    if not text.isascii() or not text.isdigit() or len(text) > 15:
        raise argparse.ArgumentTypeError("a whole number of tokens, without separators")
    return Decimal(text)


def price(value) -> str:
    return "-" if value is None else f"{value:f}"


def main(argv=None, out=None) -> int:
    out = out or sys.stdout
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("list", "cost", "compare"))
    ap.add_argument("model", nargs="?")
    for kind in KINDS:
        ap.add_argument("--" + kind.replace("_", "-"), type=count, default=Decimal(0))
    ap.add_argument("--total", action="store_true", help="the numbers are the sum of many requests")
    ap.add_argument("--provider")
    ap.add_argument("--prices", default=str(LIST))
    a = ap.parse_args(argv)
    try:
        data = load(a.prices)
        found = list(models(data, a.provider))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"the price list cannot be read ({type(e).__name__})", file=out)
        return 2
    if a.what == "cost":
        found = [(p, m) for p, m in found if a.model and a.model.lower() in [m["id"].lower(), *m.get("aliases", [])]]
    if not found:
        print("not in the price list: no figure given. See: prices.py list", file=out)
        return 2
    used = {k: getattr(a, k) for k in KINDS}
    if a.what == "list":
        print("USD per 1M tokens: input | output | cache read | cache write | cache write 1h", file=out)
        for p, m in found:
            print(f"{p['name']}  {m['id']}: " + " | ".join(price(m.get(k)) for k in KINDS), file=out)
            tier = m.get("long_context")
            if tier:
                print(f"    above {tier['above_input_tokens']:f} input tokens: "
                      + " | ".join(price(tier.get(k)) for k in KINDS), file=out)
            if m.get("note"):
                print(f"    {m['note']}", file=out)
    else:
        if not any(used.values()):
            print("give at least one token number, for example --input 20000 --output 1500", file=out)
            return 2
        rows = [(*cost(m, used, a.total), p, m) for p, m in found]
        rows.sort(key=lambda r: (r[0] is None, r[0] or 0, r[3]["id"]))
        for value, remark, p, m in rows:
            print(f"{money(value)}  {m['id']} ({p['name']})" + (f"  [{remark}]" if remark else ""), file=out)
    print(f"\nList prices read on {data['read_on']}. They can have changed. Not your bill: a plan, a discount, tax or "
          "a fee of your tool is not included.", file=out)
    for name, source, note in dict.fromkeys((p["name"], p["source"], p.get("note")) for p, _m in found):
        print(f"Source, {name}: {source}" + (f"\n    {note}" if note else ""), file=out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
