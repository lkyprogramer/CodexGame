"""Derive private benchmark-only runners from the frozen v1 scripts. Run on the 4090."""
from pathlib import Path
import sys

root, lab, prod = map(Path, sys.argv[1:])
base = (root / "calib.sh").read_text()
assert "sudo " not in base and "systemctl stop" not in base


def replace(s, old, new):
    assert s.count(old) == 1, old
    return s.replace(old, new)


base = replace(base, "bash scratch/taskbench/tb_block.sh", 'bash "$WINDOW/tb_block.sh"')
base = replace(base, "down; sleep 8; trap - EXIT;", 'rc=$?; down; sleep 8; trap - EXIT; test "$rc" = 0 || exit "$rc";')
base = replace(base, '|| log "guard rc=3 after"', '|| { log "guard rc=3 after"; exit 3; }')
(root / "run_v1.sh").write_text(base)
block = (lab / "scratch/taskbench/tb_block.sh").read_text()
block = replace(block, '"$HOME/qwen4-prod/gateway/capture_gw.py"', '"$BENCH_GATEWAY"')
block = replace(block, '  x=$t.$THINK.r$r;', '''  printf '%s %s %s\\n' "$t" "$THINK" "$r" > "$OUT/trial.next" && mv "$OUT/trial.next" "$OUT/trial" || exit 1
  x=$t.$THINK.r$r;''')
(root / "tb_block.sh").write_text(block)
# Prepend an integer to the existing object instead of reserializing unrelated fields.
gateway = (prod / "gateway/capture_gw.py").read_text()
gateway = replace(gateway, '            uw.write(b"\\r\\n".join(lines) + b"\\r\\nConnection: close\\r\\n\\r\\n")',
'''            payload = None
            if method == "POST" and GENERATE.match(path):
                import hashlib
                assert path == "/v1/chat/completions" and size > 0
                raw = await cr.readexactly(size)
                assert raw.startswith(b"{") and "seed" not in json.loads(raw)
                with open(os.environ["PAIR_TRIAL"]) as f:
                    trial = f.read().strip()
                if trial != getattr(self, "trial", None):
                    self.trial = trial
                    self.ordinal = 0
                self.ordinal += 1
                key = f"tb1-abba-v1 {trial} {self.ordinal}".encode()
                seed = int.from_bytes(hashlib.sha256(key).digest()[:8], "big")
                payload = b'{"seed":' + str(seed).encode() + b',' + raw[1:]
                lines = [line for line in lines if not line.lower().startswith(b"content-length:")]
                lines.append(b"Content-Length: " + str(len(payload)).encode())
            uw.write(b"\\r\\n".join(lines) + b"\\r\\nConnection: close\\r\\n\\r\\n")
            if payload is not None:
                uw.write(payload)
                await uw.drain()''')
gateway = replace(gateway, '            body, left = [], size',
                  '            body, left = ([], size) if payload is None else ([payload], 0)')
compile(gateway, "pair_gateway.py", "exec")
(root / "pair_gateway.py").write_text(gateway)
