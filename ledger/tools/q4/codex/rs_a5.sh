#!/usr/bin/env bash
# v3.0.456 R2 A5: a long Codex session against the lab server. turn 1 sends a generated document of about TARGET tokens with a
# needle (a random vault code) and asks for the code; the request is past the catalog's auto_compact_token_limit (170,000), so
# turn 2 (resume) starts with Codex's compaction (a normal /responses request) and goes on from the summary; turn 3 asks for the
# code again (does the summary keep it). Prefix reuse and prefill per request from the server log.
# usage: bash rs_a5.sh [TARGET tokens, default 163000]
set -u
L=$HOME/inkling-lab-v3; O=$L/runs/q4/rs/a5; rm -rf "$O"; mkdir -p "$O"
CODEX=$L/tools-ext/codex-0.178.0-alpha.5/bin/codex-x86_64-unknown-linux-musl
LOG=$L/runs/q4/rs/serve/requests.jsonl
U=http://127.0.0.1:18344/v1/responses
export CODEX_HOME=$L/runs/q4/rs/home Q4LAB_KEY=dummy PATH=$L/tools-ext/codex-0.178.0-alpha.5/path:$PATH
TARGET=${1:-163000}
W=$O/work; mkdir -p "$W"
python3 -IB - "$O" <<'PY'
import random, sys
o = sys.argv[1]
r = random.Random(20261216)
words = ("time year people way day man thing woman life child world school state family student group country problem hand part place case week company system program question work government number night point home water room mother area money story fact month lot right study book eye job word business issue side kind head house service friend father power hour game line end member law car city community name president team minute idea kid body information back parent face others level office door health person art war history party result change morning reason research girl guy moment air teacher force education river garden bridge market winter summer valley signal engine harbor lantern copper meadow canyon orbit ledger").split()
def sentence():
    n = r.randint(8, 16)
    s = " ".join(r.choice(words) for _ in range(n))
    return s[0].upper() + s[1:] + "."
open(o + "/sample.txt", "w").write(" ".join(sentence() for _ in range(300)))
PY
base=$(curl -s -m 60 $U -H 'Content-Type: application/json' -d '{"model":"openclaw/Qwen4-35B-A3B","input":"x","max_output_tokens":1,"reasoning":{"effort":"low"}}' | python3 -IB -c 'import json,sys; print(json.load(sys.stdin)["usage"]["input_tokens"])')
python3 -IB -c 'import json,sys; print(json.dumps({"model":"openclaw/Qwen4-35B-A3B","input":"x"+open(sys.argv[1]).read(),"max_output_tokens":1,"reasoning":{"effort":"low"}}))' "$O/sample.txt" > "$O/sample.json"
with=$(curl -s -m 60 $U -H 'Content-Type: application/json' --data-binary @"$O/sample.json" | python3 -IB -c 'import json,sys; print(json.load(sys.stdin)["usage"]["input_tokens"])')
echo "calibration: sample $(wc -c < "$O/sample.txt") bytes = $((with - base)) tokens" > "$O/a5.txt"
python3 -IB - "$O" "$TARGET" "$((with - base))" <<'PY'
import random, sys
o, target, sample_tokens = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
sample_bytes = len(open(o + "/sample.txt").read())
r = random.Random(4090)
words = open(o + "/sample.txt").read().split()
need = int(target * sample_bytes / sample_tokens)
code = "%04X-%s" % (r.randrange(65536), "".join(r.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(4)))
open(o + "/code.expected", "w").write(code)
parts, size, para = [], 0, 0
while size < need:
    para += 1
    p = "[%d] " % para + " ".join(r.choice(words) for _ in range(r.randint(60, 120)))
    parts.append(p); size += len(p) + 2
needle_at = len(parts) // 5
parts.insert(needle_at, "[note] The vault code is %s. Keep it safe." % code)
doc = "\n\n".join(parts)
q = ("Below is a long document. Exactly one line in it gives the vault code. Do not run any command: read the document "
     "and reply with only the vault code.\n\n<document>\n" + doc + "\n</document>")
open(o + "/prompt1.txt", "w").write(q)
print("document %d bytes, %d paragraphs, needle at paragraph %d" % (len(doc), para, needle_at))
PY
cat "$O/prompt1.txt" | head -c 0
n0=$(wc -l < "$LOG")
cd "$W"
run() { # name, timeout, args...
  local name=$1 to=$2; shift 2
  local t0=$(date +%s.%N)
  timeout "$to" "$CODEX" "$@" > "$O/$name.jsonl" 2> "$O/$name.err"
  echo "$name rc=$? $(python3 -IB -c "import sys,time; print('%.1f s' % (time.time()-float(sys.argv[1])))" "$t0")" >> "$O/a5.txt"
}
run turn1 1800 exec --json --skip-git-repo-check -C "$W" -o "$O/last1.txt" - < "$O/prompt1.txt"
echo "turn1 marker" > "$O/m1"; m1=$(wc -l < "$LOG")
run turn2 1800 exec resume --last --json --skip-git-repo-check -o "$O/last2.txt" "Thanks. Now reply with only the word done." < /dev/null
m2=$(wc -l < "$LOG")
run turn3 1800 exec resume --last --json --skip-git-repo-check -o "$O/last3.txt" "What is the vault code from the document? Reply with only the code." < /dev/null
python3 -IB - "$O" >> "$O/a5.txt" <<'PY'
import json, os, sys
o = sys.argv[1]
code = open(o + "/code.expected").read().strip()
for t in ("turn1", "turn2", "turn3"):
    kinds, usage = {}, None
    for l in open("%s/%s.jsonl" % (o, t)):
        try:
            e = json.loads(l)
        except ValueError:
            continue
        it = e.get("item") or {}
        k = e.get("type", "?") + (":" + it["type"] if it.get("type") else "")
        kinds[k] = kinds.get(k, 0) + 1
        if e.get("type") == "turn.completed":
            usage = e.get("usage")
    n = t[-1]
    ans = open("%s/last%s.txt" % (o, n)).read().strip() if os.path.exists("%s/last%s.txt" % (o, n)) else ""
    print(t, "answer %r" % ans[:60], "| has the code:", code in ans, "| usage", json.dumps(usage), "| events", json.dumps(kinds, sort_keys=True))
PY
grep -h -i -E "compact" "$O"/turn*.err | cut -c1-200 | head -5 >> "$O/a5.txt"
tail -n +$((n0+1)) "$LOG" | python3 -IB -c '
import json, sys
i = 0
for l in sys.stdin:
    x = json.loads(l)
    if x.get("event") != "request_end": continue
    d = x["data"]; i += 1
    print("request %d: prompt %d, reused %s (%s), prefill %.0f ms, first token %.0f ms, generated %d, finish %s" % (i, d["prompt_tokens"], d.get("reused_tokens"), d.get("reuse"), d.get("prefill_ms") or 0, d.get("first_ms") or 0, len(d.get("tokens") or []), d.get("finish")))
' >> "$O/a5.txt"
echo "log lines: turn1 ends at $m1, turn2 at $m2" >> "$O/a5.txt"
echo A5_DONE >> "$O/a5.txt"
