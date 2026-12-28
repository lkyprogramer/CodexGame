"""r28 item 10: only the 124 directed requests of the fourth batch (3 previews, PF_LAST_STATE ABBA, MERGE_GREEDY_AHEAD ABBA). No replay, production untouched (it is stopped)."""
import json, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan, trial
from gates import need, digest
def out(*c): return subprocess.check_output(c, text=True).strip()
def idle():
    need((plan.Q4 / '.gpu-maintenance/owner').read_text().strip() == 'r28', 'lease')
    need(subprocess.run(['systemctl', 'is-active', 'openclaw-qwen38-next.service'], capture_output=True, text=True).stdout.strip() == 'inactive', 'production runs')
    for _ in range(60):
        if not out('nvidia-smi', '--query-compute-apps=pid', '--format=csv,noheader,nounits') and int(out('nvidia-smi', '--query-gpu=memory.used', '--format=csv,noheader,nounits')) < 1024: return
        time.sleep(2)
    need(False, 'GPU busy')
frozen = json.loads(plan.PLAN.read_text())
need(digest(plan.PLAN) == '2de61745521b3502e44788e3d59090650d4bb52609e3c2b3c6e2a00cd8b1ffe9', 'plan')
plan.verify(plan.FIXED); need(plan.previews() == frozen['settings'], 'settings changed'); plan.RUN.mkdir()
boots = set()
try: trial.targeted(frozen, idle, boots); print('DIRECTED_OK servers', len(boots), flush=True)
except BaseException as e: print('DIRECTED_STOP', type(e).__name__, e, flush=True); raise
