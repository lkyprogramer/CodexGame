"""effort.py <capture dir> <level>: fails when any captured chat request was sent with another thinking level (pi lowers a level its config does not list without a message)."""
import collections, glob, json, sys
c = collections.Counter()
for f in glob.glob(sys.argv[1] + "/requests-*.jsonl"):
    for l in open(f):
        q = json.loads(l).get("request") or {}
        if q.get("messages"): c[str(q.get("reasoning_effort"))] += 1
print(dict(c)); sys.exit(0 if c and set(c) == {sys.argv[2]} else 1)
