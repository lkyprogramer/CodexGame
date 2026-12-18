"""Recompute archived public scores. Pass --refresh to replace archives from fixed source revisions."""
import argparse
import concurrent.futures
import hashlib
import io
import json
import math
from pathlib import Path
import statistics
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
SOURCE_DIR = HERE / "cards-loop-sources"
RESULTS_DIR = HERE / "results" / "cards-loop"
RIGHTNOW_ARCHIVE = RESULTS_DIR / "rightnow-data.zip"
QWEN_EVAL_METADATA = RESULTS_DIR / "qwen-eval-metadata.json"
RIGHTNOW = "https://huggingface.co/RightNowAI/RightNow-Mini/resolve/7c3bd43e96c3a03e2d0a63182c910d842aceed62/results/data.zip"
RIGHTNOW_SHA256 = "73ca869d9f90614260d2c7a66a9b6aaa6e7fc2e4cc827e570f7bebe0a61356a3"
QWEN_REVISION = "6dd1db3e9e66ae80e29cfc816f604cc0960e0cec"
QWEN = f"https://huggingface.co/alesha-pro/Looped-Qwen3.8-Flash-Next/resolve/{QWEN_REVISION}/eval_flash_full/"


def paired_change(before, after):
    wins, losses = len(after - before), len(before - after)
    discordant = wins + losses
    tail = sum(math.comb(discordant, k) for k in range(min(wins, losses) + 1))
    return dict(wins=wins, losses=losses, exact_two_sided_p=min(1, 2 * tail / 2**discordant))


def rightnow():
    archive = RIGHTNOW_ARCHIVE.read_bytes()
    assert hashlib.sha256(archive).hexdigest() == RIGHTNOW_SHA256
    with zipfile.ZipFile(io.BytesIO(archive)) as data:
        read = lambda name: json.loads(data.read(name + ".json"))
        ids = set(json.loads((SOURCE_DIR / "RightNowAI__RightNow-Mini/eval/subset.json").read_text())["instance_ids"])
        attempts = {i: set(read(f"deep/att-{i}/summary")["resolved_ids"]) for i in range(1, 33)}
        single = attempts[1]
        summary = dict(single_pass_counts=[len(s) for s in attempts.values()],
                       single_median=statistics.median(map(len, attempts.values())),
                       archive_sha256=RIGHTNOW_SHA256, subset_size=len(ids), by_n={})
        for n in (2, 4, 8, 16, 32):
            oracle = set.union(*(attempts[i] for i in range(1, n + 1)))
            select = read(f"agent/deepA-n{n}/select")
            score = read(f"agent/deepA-n{n}/summary")
            passed = set(score["resolved_ids"])
            assert set(task["instance_id"] for task in select["tasks"]) == ids
            selected_passed = {t["instance_id"] for t in select["tasks"]
                               if t.get("attempt") and t["instance_id"] in attempts[t["attempt"]]}
            majority = [t for t in select["tasks"] if t["how"] == "agreement"]
            subset_majority = [t for t in majority if 2 * t["agree"] <= n]
            summary["by_n"][n] = dict(
                oracle=len(oracle), selected_scores=len(passed), selected_first_scoring=score.get("resolved_first_scoring", len(passed)),
                source_attempt_passed=len(selected_passed), source_attempt_scoring_flip=sorted(selected_passed ^ passed),
                worse_than_first=sorted(single - passed), compared_to_attempt_1=paired_change(single, passed),
                no_patch=sum(t["attempts_with_patch"] == 0 for t in select["tasks"]),
                majority_among_patches=len(majority), majority_not_of_all_attempts=len(subset_majority),
                majority_failed=[t["instance_id"] for t in majority if t["instance_id"] not in passed],
                majority_failed_despite_good_candidate=[t["instance_id"] for t in majority if t["instance_id"] in oracle - passed],
                review_votes_scores=(read(f"agent/deepR-n{n}/summary")["resolved"] if n != 32 else None))
        a8 = set(read("agent/deepA-n8/summary")["resolved_ids"])
        b8 = set(read("agent/deepR-n8/summary")["resolved_ids"])
        c8 = set(read("agent/deepC-n8/summary")["resolved_ids"])
        summary["ruleC_n8"] = dict(passed=len(c8), against_rule_A=paired_change(a8, c8))
        summary["ruleB_n8_against_A"] = paired_change(a8, b8)
        def token_rows(label):
            return read(f"raw/parity/{label}")["rows"]
        base = token_rows("stock")
        assert len(base) == 200
        summary["token_parity"] = {}
        for label, ref in [(j, "stock") for j in ("stock-again", "dflash", "dspark", "dflash-keepcap")] + [("dflash", "dspark"), ("dflash-keepcap", "dspark")]:
            r1, r2 = token_rows(ref), token_rows(label)
            assert len(r1) == len(r2) == 200
            pair = [(a["ids"], b["ids"]) for a, b in zip(r1, r2)]
            diffs = [next((i for i, (a, b) in enumerate(zip(t1, t2), 1) if a != b), min(len(t1),len(t2)) + 1)
                     for t1, t2 in pair if t1 != t2]
            summary["token_parity"][label + "_vs_" + ref] = dict(equal=200-len(diffs), total=200,
                                                               first_diff_min_median_max=[min(diffs), statistics.median(diffs), max(diffs)] if diffs else [])
        alone = [json.loads(line) for line in data.read("alone/timing.jsonl").splitlines()]
        summary["single_task_only_attempts_n8_sample"] = [round(o["seconds"] / 60, 2) for o in alone]
    unary, correction, cap = (60, 30), (0, 8), 30
    before = [cap * math.tanh(u / cap) + c for u, c in zip(unary, correction)]
    after = [cap * math.tanh((u + c) / cap) for u, c in zip(unary, correction)]
    assert before[1] > before[0] and after[0] > after[1]
    summary["counterexample_softcap_order"] = dict(unary=unary, correction=correction, cap=cap, before=before, after=after)
    summary["speed_table_recompute"] = {
        "dc_single_vs_plain_ratio": 729.6/257.7, "dc_single_vs_dspark_ratio": 729.6/548.0,
        "dc_64_aggregate_vs_dspark_ratio": 10323/8437, "dc_single_disable_cap_ratio": 729.6/650.3,
        "dc_64_aggregate_disable_cap_ratio": 10323/8723, "dc_ttft_disable_cap_ratio": 47.8/40.8,
        "dc_4k_prefill_disable_cap_ratio": 46416/54852,
        "dc_64_aggregate_faster_vs_plain_ratio": 10323/6579,
        "bf16_embedding_bytes_201024x2304": 201024 * 2304 * 2
    }
    return summary


def fetch_qwen_arm(key):
    suite, t = key
    rows = {}
    summary = None
    sha = hashlib.sha256()
    source_url = f"{QWEN}{suite}_T{t}.jsonl"
    with urllib.request.urlopen(source_url, timeout=40) as response:
        for line in response:
            sha.update(line)
            row = json.loads(line)
            if row.get("summary"):
                assert summary is None
                summary = {k: row[k] for k in ("n", "passed", "avg_tokens", "avg_think_tokens", "cap_hits", "wall_sec")}
                continue
            i = row["i"]
            assert i not in rows
            assert row["T"] == t
            assert type(row["passed"]) is bool
            rows[i] = {k: row[k] for k in ("i", "passed", "tokens", "think_tokens", "finish")}
    assert summary is not None and summary["n"] == len(rows)
    return dict(source_url=source_url, sha256=sha.hexdigest(), rows=list(rows.values()), summary=summary)


def refresh_inputs(suites):
    with urllib.request.urlopen(RIGHTNOW, timeout=30) as response:
        archive = response.read(1_300_000)
    assert hashlib.sha256(archive).hexdigest() == RIGHTNOW_SHA256
    keys = [(s["suite"], t) for s in suites for t in (1, 2)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        arms = {f"{suite}_T{t}": arm for (suite, t), arm in zip(keys, pool.map(fetch_qwen_arm, keys))}
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    RIGHTNOW_ARCHIVE.write_bytes(archive)
    QWEN_EVAL_METADATA.write_text(json.dumps({"source_revision": QWEN_REVISION, "arms": arms},
                                            indent=2, sort_keys=True) + "\n")


def qwen(published):
    total_tokens, total_pass, total_cap, total_wall = ([0, 0] for _ in range(4))
    suites, total_n = {}, 0
    archived = json.loads(QWEN_EVAL_METADATA.read_text())
    assert archived["source_revision"] == QWEN_REVISION
    arms = {}
    for label, arm in archived["arms"].items():
        rows = {row["i"]: row for row in arm["rows"]}
        assert arm["source_url"] == f"{QWEN}{label}.jsonl"
        assert len(arm["rows"]) == len(rows) == arm["summary"]["n"]
        assert all(set(row) == {"i", "passed", "tokens", "think_tokens", "finish"} for row in rows.values())
        assert sum(row["passed"] for row in rows.values()) == arm["summary"]["passed"]
        arms[label] = (rows, arm["summary"], arm["sha256"])
    for s in published["suites"]:
        suite = s["suite"]
        (t1, sum1, sha1), (t2, sum2, sha2) = (arms[f"{suite}_T{t}"] for t in (1, 2))
        assert set(t1) == set(t2) and len(t1) == s["n"]
        passed1, passed2 = ({i for i, row in t.items() if row["passed"]} for t in (t1, t2))
        wins_losses = paired_change(passed1, passed2)
        assert len(passed1) == s["t1_passed"] and len(passed2) == s["t2_passed"]
        assert wins_losses["wins"] == s["paired_wins"] and wins_losses["losses"] == s["paired_losses"]
        both_pass = passed1 & passed2
        no_cap = {i for i in t1 if t1[i]["finish"] == t2[i]["finish"] == "stop"}
        caps = [{i for i, row in t.items() if row["finish"] == "length"} for t in (t1, t2)]
        tokens = [sum(row["tokens"] for row in t.values()) for t in (t1, t2)]
        thinking = [sum(row["think_tokens"] for row in t.values()) for t in (t1, t2)]
        tokens_both_pass = [sum(t[i]["tokens"] for i in both_pass) for t in (t1, t2)]
        assert list(map(len, caps)) == [sum1["cap_hits"], sum2["cap_hits"]]
        wall = [sum1["wall_sec"], sum2["wall_sec"]]
        assert all(abs(a - b) < 0.01 for a, b in zip(wall, [s["t1_wall_sec"], s["t2_wall_sec"]]))
        suites[suite] = dict(n=len(t1), passes=[len(passed1), len(passed2)], **wins_losses,
                              output_tokens=tokens, thinking_tokens=thinking, both_pass_tokens=tokens_both_pass,
                              caps=list(map(len, caps)), wall_seconds_published=wall,
                              untruncated_both_arms=dict(n=len(no_cap), **paired_change(passed1 & no_cap, passed2 & no_cap)),
                              shared_cap_count=len(caps[0]&caps[1]), first_capped_t2_passed=len(caps[0]&passed2),
                              row_files_sha256=[sha1, sha2])
        for j in range(2):
            total_tokens[j] += tokens[j]
            total_pass[j] += [len(passed1), len(passed2)][j]
            total_cap[j] += len(caps[j])
            total_wall[j] += wall[j]
        total_n += len(t1)
    means = [n / total_n for n in total_tokens]
    # QSA KV slots grow 12 -> 16. Equal per-slot bytes, no prefix-cache effects.
    prompt_break_even = 3 * means[0] - 4 * means[1]
    return dict(suites=suites, combined=dict(
        n=total_n, passed=total_pass, tokens=total_tokens, caps=total_cap, wall_seconds_sum_published=total_wall,
        completion_reduction=1-total_tokens[1]/total_tokens[0], wall_reduction=1-total_wall[1]/total_wall[0],
        time_over_total_pass_ratio=(total_wall[1]/total_pass[1])/(total_wall[0]/total_pass[0]),
        effective_tok_per_s_ratio=(total_tokens[1]/total_wall[1])/(total_tokens[0]/total_wall[0]),
        illustrative_qsa_kv_break_even_prompt_tokens=prompt_break_even,
        illustrative_qsa_kv_ratio_at_100k=16/12*(100_000+means[1])/(100_000+means[0])))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Download the pinned public evaluation evidence")
    args = parser.parse_args()
    published = json.loads((SOURCE_DIR / "alesha-pro__Looped-Qwen3.8-Flash-Next/scoreboard.json").read_text())
    if args.refresh:
        refresh_inputs(published["suites"])
    print(json.dumps({"rightnow": rightnow(), "qwen": qwen(published)}, indent=2, sort_keys=True))
