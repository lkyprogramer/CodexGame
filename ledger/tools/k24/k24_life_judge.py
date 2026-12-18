"""K24 lifecycle verdict: python3 -I k24_life_judge.py <run dir>. Stdlib only.

Reads life_{off,on}.json (k24_life.py), spec_{off,on}.jsonl (ASTRAL_SPEC_LOG with proposals) and
serve_{off,on}.log. Gates are listed in k24_life.sh. Exit 0 PASS, 1 FAIL, 2 unreadable input.
"""
import json
import sys
from pathlib import Path

MARK = "K24 prefill graph reused"


def main():
    o = Path(sys.argv[1])
    try:
        life = {a: json.loads((o / f"life_{a}.json").read_text()) for a in ("off", "on")}
        rounds = {a: [json.loads(x) for x in (o / f"spec_{a}.jsonl").read_text().splitlines() if x.strip()] for a in ("off", "on")}
        logs = {a: (o / f"serve_{a}.log").read_text(errors="replace") for a in ("off", "on")}
    except (OSError, ValueError) as e:
        print(f"unreadable input: {e}")
        return 2
    fails = []
    names = [[r["name"] for r in life[a]] for a in ("off", "on")]
    if names[0] != names[1] or not names[0]:
        fails.append(f"request lists differ: {names}")
    else:
        for x, y in zip(life["off"], life["on"]):
            if x.get("cancel_sent_after_s") is not None:
                continue
            for k in ("text", "finish_reason", "usage"):
                if x.get(k) != y.get(k):
                    fails.append(f"tokens: {x['name']} {k} differs off vs on")
            for a, r in (("off", x), ("on", y)):
                if (r.get("usage") or {}).get("completion_tokens") != 64:
                    fails.append(f"tokens: {r['name']} ({a}) completion_tokens {(r.get('usage') or {}).get('completion_tokens')} != 64")
        for a in ("off", "on"):
            by = {r["name"]: r for r in life[a]}
            if by["I"].get("text") != by["A"].get("text"):
                fails.append(f"tokens: I != A in arm {a}")
    strip = {a: [{k: v for k, v in r.items() if k != "ms"} for r in rounds[a]] for a in ("off", "on")}
    if not strip["off"] or strip["off"] != strip["on"]:
        n = next((i for i, (p, q) in enumerate(zip(strip["off"], strip["on"])) if p != q), min(len(strip["off"]), len(strip["on"])))
        fails.append(f"rounds: {len(strip['off'])} vs {len(strip['on'])} rows, first difference at row {n}")
    for a in ("off", "on"):
        for r in life[a]:
            if r.get("cancel_sent_after_s") is None:
                continue
            ev = r.get("events") or []
            cancels = [e for e in ev if e[1] == "cancel"]
            if not (len(cancels) == 1 and ev[-1] == cancels[0] and 0 <= cancels[0][2] < r["n"]):
                fails.append(f"cancel: {r['name']} ({a}) events {ev}")
    if MARK not in logs["on"] or MARK in logs["off"]:
        fails.append(f"marker: on {MARK in logs['on']}, off {MARK in logs['off']}")
    for a in ("off", "on"):
        print(f"{a}: {len(life[a])} requests, {len(rounds[a])} spec rows; " + ", ".join(
            f"{r['name']} {r.get('seconds', 'cancel@' + str(r.get('cancel_sent_after_s')))}" for r in life[a]))
        for r in life[a]:
            if r.get("events"):
                print(f"  {a} {r['name']} prefill events: {r['events']}")
    for f in fails:
        print("FAIL", f)
    print("K24_LIFE", "FAIL" if fails else "PASS")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
