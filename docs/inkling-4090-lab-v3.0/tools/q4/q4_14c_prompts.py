#!/usr/bin/env python3
"""Q4-14c long prompts (07 Q4 row, Q4-14c): XM E3 items of runs/q4/q410b_20261205T082248Z/e3.all.jobs.jsonl as
space-separated token-id files. e3_8k is item 2 (8,539 tokens); e3_12k is the first 12,000 ids of item 3 (54,422 tokens;
the whole item OOMs under qwen4-spec with DFlash2 on 24 GB). Prints each file's token count and sha256; the queue checks
the sha256 frozen in it.
usage: q4_14c_prompts.py <e3.all.jobs.jsonl> <out dir>"""
import hashlib
import json
import os
import sys

PROMPTS = (("e3_8k", 2, None), ("e3_12k", 3, 12000))


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__.splitlines()[-1])
    src, out = sys.argv[1], sys.argv[2]
    items = {}
    with open(src) as f:
        for i, line in enumerate(f):
            if i in (2, 3):
                items[i] = json.loads(line)["ids"]
    for name, item, head in PROMPTS:
        ids = items[item][:head] if head else items[item]
        if head and len(ids) != head:
            sys.exit("%s: item %d has %d ids, want at least %d" % (name, item, len(ids), head))
        data = (" ".join(str(int(x)) for x in ids) + "\n").encode()
        path = os.path.join(out, name + ".ids")
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.rename(tmp, path)
        print(name, len(ids), hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    main()
