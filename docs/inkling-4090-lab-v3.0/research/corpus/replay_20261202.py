"""Replay the 2 December source lookup and selected numbers on the CPU, offline."""
from pathlib import Path
import json
import runpy
from statistics import median
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
LAB = ROOT.parents[1]
BATCH = ROOT / "snapshots/20261202_lunwen"


def read(path):
    return json.loads(path.read_bytes())


def equal(found, expected, label):
    if found != expected:
        raise ValueError(f"Mismatch: {label}")


def source_lookup():
    manifest = read(BATCH / "manifest.json")
    fixture = read(BATCH / "source-lookup.json")
    repos = {r["source"]: r for r in manifest["repositories"]}
    hits, misses = [], []
    for case in fixture["results"]:
        source = case["url"]
        repo = repos.get(source)
        matches = []
        if repo:
            equal(source, f"https://github.com/{repo['id']}/tree/{repo['revision']}", "pinned repository")
            for item in manifest["inputs"]:
                if repo["id"] in item["repositories"]:
                    matches.append({k: item[k] for k in ("input", "mechanisms", "receipt", "next_evidence")})
                    if not (BATCH / item["receipt"]).is_file():
                        raise ValueError(f"Missing source receipt: {item['receipt']}")
        equal(matches, case["matches"], source)
        (hits if matches else misses).append(source)
    equal((len(hits), len(set(hits)), len(misses)), (4, 3, 1), "3 independent sources, repeat, unknown")
    equal(len({repos[url]["id"].split("/")[0] for url in hits}), 3, "independent source owners")
    print("T63-B: 3 distinct pinned sources, repeat hit, unknown revision missed")


def task_numbers():
    result = read(BATCH / "cards-loop-recompute.json")
    saved = runpy.run_path(str(BATCH / "cards-loop-recompute.py"))
    qwen = saved["qwen"](read(saved["SOURCE_DIR"] / "alesha-pro__Looped-Qwen3.8-Flash-Next/scoreboard.json"))
    equal(qwen, result["qwen"], "Qwen paired task rows and wall time")
    q = qwen["combined"]
    print(f"Looped-Qwen: {q['n']} cases, passed {q['passed']}, tokens {q['tokens']}, seconds {q['wall_seconds_sum_published']}")
    witness = read(ROOT / "snapshots/20261202_publication/numeric-witnesses.json")["rightnow"]
    reference = result["rightnow"]
    equal(witness["sha256"], reference["archive_sha256"], "RightNow source ZIP")
    tasks = witness["tasks"]
    ids = {t["id"] for t in tasks}
    equal((len(tasks), len(ids)), (reference["subset_size"], reference["subset_size"]), "RightNow case coverage")
    equal(ids, set(read(saved["SOURCE_DIR"] / "RightNowAI__RightNow-Mini/eval/subset.json")["instance_ids"]), "RightNow task identity")
    counts = [sum(i in t["passing_attempts"] for t in tasks) for i in range(1, 33)]
    equal(counts, reference["single_pass_counts"], "RightNow single attempt totals")
    selected = []
    for n in (2, 4, 8, 16, 32):
        truth = reference["by_n"][str(n)]
        chosen = {t["id"] for t in tasks if n in t["rule_a_passes_at_n"]}
        first = {t["id"] for t in tasks if 1 in t["passing_attempts"]}
        oracle = sum(any(i <= n for i in t["passing_attempts"]) for t in tasks)
        equal((len(chosen), oracle), (truth["selected_scores"], truth["oracle"]), f"RightNow N={n}")
        equal((len(chosen-first), len(first-chosen)), (truth["compared_to_attempt_1"]["wins"], truth["compared_to_attempt_1"]["losses"]), "paired changes")
        selected.append(len(chosen))
    parity = {}
    for arm, rows in witness["same_token_sequence_as_stock_by_row"].items():
        expected = reference["token_parity"][arm + "_vs_stock"]
        equal((sum(rows), len(rows)), (expected["equal"], expected["total"]), "greedy parity " + arm)
        parity[arm] = sum(rows)
    equal([round(t["seconds"]/60, 2) for t in witness["isolated_n8"]], reference["single_task_only_attempts_n8_sample"], "RightNow isolated N=8 times")
    print(f"RightNow: selected {selected}, greedy parity / 200 {parity}")


def kernel_numbers():
    source = read(BATCH / "hf-vibesys.json")
    expected = source["vibesys"]["b300_medians_replayed_from_raw_samples"]
    compared = set()
    for record in source["snapshots"]:
        path = Path(record["path"])
        if path.suffix != ".jsonl":
            continue
        case = path.parent.name
        arm = "agent" if path.name.startswith("final-agent-") else "baseline"
        rows = [json.loads(line) for line in (BATCH / path).read_text().splitlines() if line.strip()]
        row, = rows
        samples = row["candidate_timing"]["cuda_event_ms"]
        equal((median(samples), len(samples), row["contract_sha256"]),
              (expected[case][arm]["event_p50_ms"], expected[case][arm]["count"], expected[case][arm]["contract_sha256"]), str(path))
        compared.add((case, arm))
    equal(compared, {(case, arm) for case in expected for arm in ("agent","baseline")}, "B300 coverage")
    print(f"VibeSys: {len(compared)} B300 per-arm device-event medians")
    recorded = read(BATCH / "lab-replay.json")
    for task, args in [("k20", ["tools/k20/k20_v2_sum.py", "tools/k20/results/req.txt", "tools/k20/results"]),
                       ("k24", ["tools/k24/k24_sum.py", "tools/k24/results/time.txt"])]:
        output = subprocess.check_output([sys.executable, "-IB", *args], cwd=LAB, text=True)
        equal(output.splitlines(), recorded[task]["stdout"], task + " timing summary")
    print("K20 and K24: paired timing summaries reproduced from the Lab rows")


if __name__ == "__main__":
    source_lookup()
    task_numbers()
    kernel_numbers()
