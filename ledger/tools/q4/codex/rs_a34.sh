#!/usr/bin/env bash
# v3.0.456 R2 A3 + A4 against the lab server (127.0.0.1:18344).
# A3: codex exec fixes a bug in a fixture project (visible unittest fails), then a hidden test the agent never saw checks the fix.
# A4: raw HTTP: a stream cut by the client (the engine logs cancelled, the next request is served), max_output_tokens (incomplete),
#     a refused tool type (400 with param), 70 requests at once (503 bodies counted by code).
set -u
L=$HOME/inkling-lab-v3; O=$L/runs/q4/rs/a34; rm -rf "$O"; mkdir -p "$O"
CODEX=$L/tools-ext/codex-0.178.0-alpha.5/bin/codex-x86_64-unknown-linux-musl
LOG=$L/runs/q4/rs/serve/requests.jsonl
export CODEX_HOME=$L/runs/q4/rs/home Q4LAB_KEY=dummy PATH=$L/tools-ext/codex-0.178.0-alpha.5/path:$PATH
W=$O/work; mkdir -p "$W"
cat > "$W/stats.py" <<'EOF'
"""Small statistics helpers."""


def mean(xs):
    """Arithmetic mean of a non-empty list of numbers."""
    return sum(xs) / len(xs)


def median(xs):
    """Median of a non-empty list of numbers (the mean of the two middle values when the length is even)."""
    s = sorted(xs)
    n = len(s)
    return s[n // 2]
EOF
cat > "$W/test_stats.py" <<'EOF'
import unittest

from stats import mean, median


class StatsTest(unittest.TestCase):
    def test_mean(self):
        self.assertEqual(mean([1, 2, 3, 4]), 2.5)

    def test_median_odd(self):
        self.assertEqual(median([3, 1, 2]), 2)

    def test_median_even(self):
        self.assertEqual(median([4, 1, 3, 2]), 2.5)


if __name__ == "__main__":
    unittest.main()
EOF
sha256sum "$W/test_stats.py" | cut -c1-64 > "$O/test.sha"
n0=$(wc -l < "$LOG")
cd "$W"
t0=$(date +%s)
timeout 1200 "$CODEX" exec --json --skip-git-repo-check -C "$W" -o "$O/last.txt" "The unit tests in this directory fail (run: python3 -m unittest). Find and fix the bug in stats.py. Do not change the tests. Confirm the tests pass, then reply with one sentence describing the fix." > "$O/a3.jsonl" 2> "$O/a3.err" < /dev/null
echo "A3 codex rc=$? $(( $(date +%s) - t0 )) s" > "$O/a34.txt"
cd "$O"
python3 -IB - "$W" >> "$O/a34.txt" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import stats
xs = [7, 1, 9, 3, 5, 11]
checks = {
    "single": stats.median([5]) == 5,
    "two": stats.median([1, 2]) == 1.5,
    "even unsorted": stats.median(xs) == 6.0,
    "floats": stats.median([2.5, 0.5]) == 1.5,
    "odd": stats.median([9, 2, 4, 8, 1]) == 4,
    "input unchanged": xs == [7, 1, 9, 3, 5, 11],
    "mean": stats.mean([1, 2, 3, 4]) == 2.5,
}
print("A3 hidden test:", "PASS" if all(checks.values()) else "FAIL", {k: v for k, v in checks.items() if not v})
PY
[ "$(sha256sum "$W/test_stats.py" | cut -c1-64)" = "$(cat "$O/test.sha")" ] && echo "A3 visible tests untouched" >> "$O/a34.txt" || echo "A3 visible tests CHANGED" >> "$O/a34.txt"
(cd "$W" && python3 -m unittest -q > "$O/unittest.txt" 2>&1; echo "A3 visible tests rc=$?" >> "$O/a34.txt")
python3 -IB - "$O/a3.jsonl" >> "$O/a34.txt" <<'PY'
import json, sys
cmds, kinds = [], {}
for l in open(sys.argv[1]):
    try:
        e = json.loads(l)
    except ValueError:
        continue
    it = e.get("item") or {}
    k = e.get("type", "?") + (":" + it["type"] if it.get("type") else "")
    kinds[k] = kinds.get(k, 0) + 1
    if e.get("type") == "item.completed" and it.get("type") == "command_execution":
        cmds.append((it.get("command", "")[:90], it.get("exit_code")))
    if e.get("type") == "item.completed" and it.get("type") == "file_change":
        cmds.append(("file_change " + ",".join(c.get("path", "").rsplit("/", 1)[-1] for c in it.get("changes", [])), it.get("status")))
    if e.get("type") == "turn.completed":
        print("A3 usage", json.dumps(e.get("usage")))
print("A3 events", json.dumps(kinds, sort_keys=True))
for c in cmds:
    print("A3 step", c)
PY
echo "A3 answer: $(head -c 300 "$O/last.txt" 2>/dev/null)" >> "$O/a34.txt"
n1=$(wc -l < "$LOG")
tail -n +$((n0+1)) "$LOG" | python3 -IB -c '
import json, sys
r = [json.loads(l)["data"] for l in sys.stdin if json.loads(l).get("event") == "request_end"]
print("A3 requests %d: prompt %d..%d, reused/prompt after the first %.4f, generated %d, finishes %s" % (len(r), min(d["prompt_tokens"] for d in r), max(d["prompt_tokens"] for d in r),
      sum(d.get("reused_tokens") or 0 for d in r[1:]) / max(1, sum(d["prompt_tokens"] for d in r[1:])), sum(len(d.get("tokens") or []) for d in r), sorted(set(d.get("finish") for d in r))))
' >> "$O/a34.txt"

U=http://127.0.0.1:18344/v1/responses
M=openclaw/Qwen4-35B-A3B
# A4.1 cancel
n0=$(wc -l < "$LOG")
timeout 6 curl -s -N $U -H 'Content-Type: application/json' -d '{"model":"'$M'","input":"Write the numbers from 1 to 5000, one per line.","stream":true,"reasoning":{"effort":"low"}}' > "$O/cancel.txt"
sleep 3
curl -s -m 60 $U -H 'Content-Type: application/json' -d '{"model":"'$M'","input":"Reply with the word ready.","reasoning":{"effort":"low"}}' | python3 -IB -c 'import json,sys; r=json.load(sys.stdin); print("A4 after cancel:", r["status"], [c["text"] for o in r["output"] if o["type"]=="message" for c in o["content"]])' >> "$O/a34.txt"
tail -n +$((n0+1)) "$LOG" | python3 -IB -c '
import json, sys
for l in sys.stdin:
    x = json.loads(l)
    if x.get("event") == "request_end":
        d = x["data"]; print("A4 cancel log: finish %s, generated %d of max %d" % (d.get("finish"), len(d.get("tokens") or []), d.get("max_tokens")))
' >> "$O/a34.txt"
echo "A4 cancel stream: $(grep -c output_text.delta "$O/cancel.txt") text deltas before the cut, terminal events $(grep -c -E 'response.(completed|failed|incomplete)' "$O/cancel.txt")" >> "$O/a34.txt"
# A4.2 cap
curl -s -N -m 120 $U -H 'Content-Type: application/json' -d '{"model":"'$M'","input":"Explain how a hash map works.","stream":true,"max_output_tokens":40}' > "$O/cap.txt"
grep '^data: {"type":"response.incomplete"' "$O/cap.txt" | sed 's/^data: //' | python3 -IB -c 'import json,sys; r=json.load(sys.stdin)["response"]; print("A4 cap:", r["status"], r["incomplete_details"], [(o["type"], o["status"]) for o in r["output"]], r["usage"]["output_tokens"])' >> "$O/a34.txt"
# A4.3 refused request
curl -s -m 10 $U -H 'Content-Type: application/json' -d '{"model":"'$M'","input":"x","tools":[{"type":"web_search"}]}' -w ' http %{http_code}' | sed 's/^/A4 refused: /' >> "$O/a34.txt"; echo >> "$O/a34.txt"
# A4.4 queue full: 70 at once
seq 1 70 | xargs -P 70 -I{} sh -c "curl -s -m 300 $U -H 'Content-Type: application/json' -d '{\"model\":\"$M\",\"input\":\"Say {}.\",\"max_output_tokens\":24,\"reasoning\":{\"effort\":\"low\"}}' -o $O/q{}.json -w '%{http_code}\n'" > "$O/q_codes.txt"
echo "A4 70 at once: http codes $(sort "$O/q_codes.txt" | uniq -c | tr '\n' ' ')" >> "$O/a34.txt"
python3 -IB - "$O" >> "$O/a34.txt" <<'PY'
import glob, json, sys, collections
c = collections.Counter()
for f in glob.glob(sys.argv[1] + "/q*.json"):
    try:
        b = json.load(open(f))
    except ValueError:
        c["unparsable"] += 1
        continue
    c[b.get("status") or (b.get("error") or {}).get("code") or (b.get("error") or {}).get("message", "?")[:40]] += 1
print("A4 70 at once: bodies", dict(c))
PY
rm -f "$O"/q*.json
echo A34_DONE >> "$O/a34.txt"
