#!/usr/bin/env python3
"""Run one T60 tiny arm with Pi and independent frozen QCB replay."""
import argparse
import hashlib
import http.client
import json
import os
import signal
import shutil
import subprocess
import sys
import tempfile
import threading
import socket
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tiny
from t60_http import Server

SEATBELT = Path("/usr/bin/sandbox-exec")
T59 = Path(__file__).resolve().parent.parent / "t59/t59_verdict.py"


def dump(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def endpoint(url):
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme, parsed.hostname, parsed.path) != ("http", "127.0.0.1", "/v1") or (
        parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.port
    ):
        raise ValueError("Pi target must be http://127.0.0.1:PORT/v1")
    return parsed.port


def admit(run, sha):
    if not run or not sha or (run / "outer_exit_code.txt").read_text().strip() != "0":
        raise ValueError("T59 outer verdict and served binary SHA are required")
    verdict = subprocess.run([sys.executable, "-IB", str(T59), str(run)], capture_output=True, text=True, timeout=30)
    if verdict.returncode:
        raise ValueError("T59 live recheck did not pass: " + verdict.stdout)
    identity = {arm: binary_sha for arm, _, binary_sha in
                (line.split() for line in (run / "identity.txt").read_text().splitlines())}
    if sha != identity["cand"]:
        raise ValueError("served binary SHA differs from T59 candidate")
    return identity


def sandbox(argv, *, read=(), write=(), metadata=(), port=None, launcher=None):
    """Use an OS-enforced read allowlist and one loopback destination."""
    if launcher is not None:
        policy = {
            "read": list(map(str, read)), "write": list(map(str, write)),
            "metadata": list(map(str, metadata)), "loopback_port": port,
        }
        return [str(launcher), json.dumps(policy), *map(str, argv)]

    def path_rules(paths):
        return " ".join("(subpath %s)" % json.dumps(str(Path(path).resolve())) for path in paths)
    reads = ("/System", "/usr", "/bin", "/sbin", "/dev/null", "/dev/urandom", "/private/etc/localtime", *read, *write)
    profile = "(version 1)(deny default)(allow process-exec process-fork)(allow sysctl-read)"
    # On the control Mac Node aborts during startup without reading the root
    # directory entry. Keep the allowance literal so it does not cover children.
    profile += '(allow file-read-data (literal "/"))'
    profile += "(allow file-read* %s)" % path_rules(reads)
    # The Python framework resolves its executable through each ancestor.
    # Permit metadata for those entries without permitting sibling file reads.
    metadata_paths = {str(Path(path).resolve()) for path in metadata}
    metadata_paths.update(str(parent) for path in (*reads, *metadata) for parent in Path(path).resolve().parents)
    profile += "(allow file-read-metadata %s)" % " ".join(
        "(literal %s)" % json.dumps(path) for path in sorted(metadata_paths)
    )
    profile += "(allow file-write* %s)" % path_rules(("/dev/null", *write))
    if port is not None:
        profile += '(allow network-outbound (remote ip "localhost:%d"))' % port
    return [str(SEATBELT), "-p", profile, *map(str, argv)]


def run_isolated(argv, *, cwd, env, capture_output, text, timeout, isolated, launcher):
    temp = cwd.parent / "verifier-temp"
    temp.mkdir()
    if isolated:
        # The verifier gets only its writable replay and a read-only test copy.
        python = Path(sys.executable).resolve()
        argv = sandbox(
            [python, *argv[1:]], read=(python.parent.parent, cwd.parent / "test_task.py"),
            write=(cwd, temp), launcher=launcher,
        )
    return subprocess.run(argv, cwd=cwd, env={**env, "TMPDIR": str(temp)},
                          capture_output=capture_output, text=text, timeout=timeout)


def stop_process(process):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            pass
        if sig == signal.SIGTERM:
            try:
                process.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
    return process.wait()


def pi_profile(config, url, model_id, model_context, profile):
    config.mkdir()
    model = {
        "id": model_id,
        "name": model_id,
        "reasoning": False,
        "input": ["text"],
        "contextWindow": model_context,
        "maxTokens": profile["max_tokens"],
        "samplingParams": {
            "temperature": profile["temperature"],
            "reasoning_effort": profile["reasoning_effort"],
        },
        "compat": {"maxTokensField": "max_tokens", "supportsStore": False},
    }
    dump(config / "models.json", {"providers": {"t60-local": {
        "baseUrl": url, "api": "openai-completions", "apiKey": "t60-local", "models": [model],
    }}})
    dump(config / "settings.json", {
        "retry": {"enabled": False, "maxRetries": 0, "provider": {"maxRetries": 0}},
        "compaction": {"enabled": False}, "cacheWarming": {"enabled": False},
    })


def events(path):
    parsed, invalid = [], 0
    for line in path.read_text().splitlines():
        try:
            event = json.loads(line)
            if not isinstance(event, dict) or "type" not in event:
                raise ValueError
        except ValueError:
            invalid += 1
        else:
            parsed.append(event)
    ends = [event for event in parsed if event["type"] == "agent_end"]
    messages = ends[-1].get("messages", []) if len(ends) == 1 else []
    final = messages[-1] if messages else {}
    return {
        "invalid_event_lines": invalid,
        "agent_end_events": len(ends),
        "terminal_role": final.get("role"),
        "terminal_stop_reason": final.get("stopReason"),
        "tool_events": [
            {"type": event["type"], "tool_name": event.get("toolName"), "tool_call_id": event.get("toolCallId"),
             "is_error": event.get("isError")}
            for event in parsed if event["type"] in ("tool_execution_start", "tool_execution_end")
        ],
        "retry_events": [event["type"] for event in parsed if "retry" in event["type"].lower()],
    }


def freeze_initial_workspace(trial, work, mtime):
    workspace_sha = tiny.tree_digest(work)
    fixed_ns = int(datetime.fromisoformat(mtime).timestamp()) * 1_000_000_000
    # Pi tools can list both the workspace and its parent. Set the real
    # metadata after creating all directories, including Pi's private config.
    paths = [trial.parent, trial, *sorted(trial.rglob("*"))]
    for path in paths:
        os.utime(path, ns=(fixed_ns, fixed_ns), follow_symlinks=False)
    return {
        "workspace_sha256": workspace_sha,
        "workspace_mtime_utc": mtime,
        "mtime_ns": {os.path.relpath(path, work): path.stat().st_mtime_ns for path in paths},
    }


def attempt(args, case, task, directory, manifest, fixture, isolated, trial):
    directory.mkdir()
    trial.mkdir()
    work = trial / "workspace"
    shutil.copytree(task / "workspace", work)
    profile = manifest["pi"]
    config = trial / "config"
    launcher = getattr(args, "isolation_launcher", None)
    relay = Server(endpoint(args.url), args.model, profile, directory, manifest["budget"]["agent_seconds"])
    relay_url = f"http://127.0.0.1:{relay.server_port}/v1"
    pi_profile(config, relay_url, args.model, args.context, profile)
    home = trial / "home"
    home.mkdir()
    python = Path(sys.executable).resolve()
    env = {"HOME": str(home), "PATH": os.pathsep.join((str(args.node.parent), str(python.parent), os.defpath)),
           "PI_CODING_AGENT_DIR": str(config), "TMPDIR": str(home), "PI_OFFLINE": "1",
           "PYTHONDONTWRITEBYTECODE": "1", "LANG": "en_US.UTF-8"}
    system = f"Date: {profile['system_prompt_date']}\nWork only in this workspace. Deliver the real file changes."
    allowed = ", ".join(case["allowed_changes"])
    prompt = (task / "prompt.md").read_text() + f"\nFor this run, edit only the existing source file {allowed}.\n"
    argv = [str(args.node), str(args.pi), *profile["flags"], "--offline", "--tools", ",".join(profile["tools"]),
            "--thinking", "off", "--model", "t60-local/" + args.model,
            "--system-prompt", system, prompt]
    stdout, stderr = directory / "pi.jsonl", directory / "pi.stderr"
    if isolated:
        argv = sandbox(
            argv, read=(args.node.parent.parent, args.pi.parent.parent.parent, python.parent.parent),
            write=(trial,), metadata=(stdout, stderr), port=relay.server_port, launcher=launcher,
        )
    dump(directory / "initial_workspace.json", freeze_initial_workspace(
        trial, work, profile["workspace_mtime_utc"],
    ))
    started = time.monotonic()
    serving = threading.Thread(target=relay.serve_forever, kwargs={"poll_interval": 0.05})
    serving.start()
    try:
        with stdout.open("w") as output, stderr.open("w") as error:
            proc = subprocess.Popen(argv, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=error,
                                    start_new_session=True)
            try:
                code = proc.wait(timeout=manifest["budget"]["agent_seconds"])
                timeout = False
            except subprocess.TimeoutExpired:
                code = stop_process(proc)
                timeout = True
            except BaseException:
                stop_process(proc)
                raise
            # Remove detached bash tool descendants that stayed in Pi's group.
            if not timeout:
                stop_process(proc)
    finally:
        participant_finished = time.monotonic()
        try:
            relay.stop_and_join()
        finally:
            serving.join(timeout=5)
        if serving.is_alive():
            raise TimeoutError("relay accept loop did not finish")
    participant_elapsed = participant_finished - started
    relay_cleanup_seconds = time.monotonic() - participant_finished
    pi = events(stdout)
    verifier_started = time.monotonic()
    try:
        snapshot_sha = tiny.tree_digest(work)
        shutil.copytree(work, directory / "submission", symlinks=True)
        verdict = tiny.verify(
            task, case, directory / "submission", manifest["budget"]["verifier_seconds"],
            run=lambda *a, **kw: run_isolated(*a, **kw, isolated=isolated, launcher=launcher),
        )
        verdict["submission_sha256"] = snapshot_sha
    except (ValueError, OSError) as error:
        verdict = {"artifact_correct": False, "error": str(error)}
    verified_elapsed = time.monotonic() - verifier_started
    with relay.lock:
        requests = [dict(record) for record in relay.records]
    request_ok = bool(requests) and all(
        item.get("done") and item.get("request_id") and item.get("http_status") == 200
        and item.get("finish_reason") in ("stop", "length", "tool_calls")
        and not item.get("error") and not item.get("relay_cancelled")
        and type(item.get("usage", {}).get("completion_tokens")) is int
        and 0 <= item["usage"]["completion_tokens"] <= profile["max_tokens"]
        for item in requests
    )
    duplicate_requests = len(requests) - len({item.get("request_sha256") for item in requests})
    terminal_ok = (code == 0 and not timeout and request_ok and not duplicate_requests and pi["invalid_event_lines"] == 0 and pi["agent_end_events"] == 1 and
                   pi["terminal_role"] == "assistant" and pi["terminal_stop_reason"] == "stop"
                   and not pi["retry_events"])
    captured = bool(terminal_ok and verdict["artifact_correct"])
    return {
        "case_id": case["case_id"], "attempt": 1, "mode": "CPU_FIXTURE" if fixture else "T60",
        "os_isolated": isolated,
        "participant_seconds": participant_elapsed, "relay_cleanup_seconds": relay_cleanup_seconds,
        "verifier_seconds": verified_elapsed,
        "pi_rc": code, "timed_out": timeout, "terminal_ok": terminal_ok,
        "capture_complete": captured,
        "autonomous_complete": captured if fixture or not captured else None,
        "request_identity_status": "NOT_RUN" if not fixture else "CPU_FIXTURE",
        "first_request_sha256": requests[0].get("request_sha256") if requests else None,
        "http_requests": requests, "duplicate_requests": duplicate_requests,
        **pi, "verifier": verdict,
    }


def precheck(args, where):
    launcher = getattr(args, "isolation_launcher", None)
    if launcher is None and not SEATBELT.is_file():
        raise ValueError("provide the workstation's isolation launcher with --isolation-launcher")
    if launcher is not None and not os.access(launcher, os.X_OK):
        raise ValueError("isolation launcher is not executable")
    # Exercise the same allowlist with a real Node process. A sandbox launcher
    # already inside another sandbox can fail and must never run Pi unconfined.
    with (tempfile.TemporaryDirectory(prefix="t60-sandbox-probe-") as temp,
          socket.socket() as allowed, socket.socket() as forbidden):
        scratch = Path(temp)
        workspace = scratch / "workspace"
        workspace.mkdir()
        denied = scratch / "controller-only"
        denied.write_text("sentinel")
        for listener in (allowed, forbidden):
            listener.bind(("127.0.0.1", 0))
            listener.listen()
        port = allowed.getsockname()[1]
        script = """
const fs = require("node:fs"), net = require("node:net");
const [hidden, allowed, denied] = process.argv.slice(1);
fs.writeFileSync("probe", "ok");
const deniedFile = (err) => ["EPERM", "EACCES", "ENOENT", "ENOTDIR"].includes(err.code);
try { fs.readFileSync(hidden); process.exit(7); }
catch (e) { if (!deniedFile(e)) process.exit(8); }
try { fs.writeFileSync(hidden + "-write", "unexpected"); process.exit(11); }
catch (e) { if (!deniedFile(e)) process.exit(12); }
const probe = (port) => new Promise(resolve => {
  const socket = net.createConnection({host: "127.0.0.1", port: Number(port)});
  socket.once("connect", () => { socket.destroy(); resolve("connected"); });
  socket.once("error", err => resolve(err.code));
  socket.setTimeout(1000, () => { socket.destroy(); resolve("timeout"); });
});
(async () => {
  if (await probe(allowed) !== "connected") process.exit(9);
  if (!["EPERM", "EACCES", "ECONNREFUSED", "EHOSTUNREACH", "ENETUNREACH", "timeout"].includes(await probe(denied))) process.exit(10);
})();
"""
        argv = sandbox([args.node, "-e", script, str(denied), port, forbidden.getsockname()[1]],
                       read=(args.node.parent.parent,), write=(workspace,), port=port, launcher=launcher)
        result = subprocess.run(argv, cwd=workspace, env={"PATH": os.defpath}, capture_output=True, text=True, timeout=10)
        (where / "sandbox-probe.stderr").write_text(result.stderr)
        if result.returncode or not (workspace / "probe").is_file() or denied.with_name(denied.name + "-write").exists():
            raise ValueError(f"required filesystem and loopback isolation probe failed (rc={result.returncode})")
        dump(where / "sandbox-probe.json", {
            "exit_code": result.returncode,
            "work_read_write": True, "controller_read_denied": True, "controller_write_denied": True,
            "allowed_loopback": True, "other_listening_loopback_denied": True,
        })


def main(args, fixture=False, requested_cases=None, exercise_isolation=False):
    isolated = not fixture or exercise_isolation
    args.pi, args.node = (path.resolve(strict=True) for path in (args.pi, args.node))
    args.output = args.output.resolve()
    args.qcb_root = args.qcb_root.resolve(strict=True)
    if args.t59_run:
        args.t59_run = args.t59_run.resolve(strict=True)
    upstream_port = endpoint(args.url)
    engine_port = getattr(args, "engine_listen_port", None)
    if engine_port is None:
        engine_port = upstream_port
    if not 1 <= engine_port <= 65535:
        raise ValueError("invalid engine listening port")
    if getattr(args, "isolation_launcher", None):
        args.isolation_launcher = args.isolation_launcher.resolve(strict=True)
    if not 1 <= args.context <= 1_000_000:
        raise ValueError("invalid context capacity")
    manifest = json.loads(tiny.MANIFEST.read_text())
    args.output.mkdir()
    args.output_created = True
    if not fixture:
        admit(args.t59_run, args.server_sha256)
    if isolated:
        precheck(args, args.output)
    with tempfile.TemporaryDirectory(prefix="t60-version-") as temp:
        version = subprocess.run([args.node, args.pi, "--version"], cwd=temp,
                                 env={"HOME": temp, "PI_CODING_AGENT_DIR": temp, "PI_OFFLINE": "1",
                                      "PATH": str(args.node.parent) + os.pathsep + os.defpath},
                                 capture_output=True, text=True, timeout=10)
    if version.returncode or version.stdout.strip() != manifest["pi"]["version"]:
        raise ValueError("Pi version differs from the frozen manifest")
    node_version = subprocess.run([args.node, "--version"], env={"PATH": os.defpath}, capture_output=True,
                                  text=True, timeout=10, check=True).stdout.strip()
    if node_version != manifest["pi"]["node_version"]:
        raise ValueError("Node version differs from the frozen manifest")
    if tiny.digest((args.qcb_root / "MANIFEST.sha256").read_bytes()) != manifest["source"]["package_manifest_sha256"]:
        raise ValueError("QCB package manifest hash mismatch")
    selected = [case for case in manifest["cases"] if requested_cases is None or case["case_id"] in requested_cases]
    tasks = {case["case_id"]: tiny.case_inputs(args.qcb_root, case) for case in selected}
    if not tasks:
        raise ValueError("no frozen cases were selected")
    if isolated:
        # Check the known-correct control before any generation or Pi tool call.
        case = next(case for case in selected if case["case_id"] == "AT002")
        task = tasks["AT002"]
        with tempfile.TemporaryDirectory(prefix="t60-oracle-probe-") as temp:
            work = Path(temp) / "workspace"
            shutil.copytree(task / "workspace", work)
            (allowed,) = case["allowed_changes"]
            reference = (task / "reference" / allowed).read_bytes()
            if tiny.digest(reference) != case["known_good_sha256"]:
                raise ValueError("known-correct QCB control hash mismatch")
            (work / allowed).write_bytes(reference)
            oracle = tiny.verify(
                task, case, work, manifest["budget"]["verifier_seconds"],
                run=lambda *a, **kw: run_isolated(*a, **kw, isolated=True, launcher=getattr(args, "isolation_launcher", None)),
            )
            dump(args.output / "oracle-probe.json", oracle)
            if not oracle["artifact_correct"]:
                raise ValueError("known-correct control did not pass in the independent isolation environment")
    if not fixture:
        server = http.client.HTTPConnection("127.0.0.1", endpoint(args.url), timeout=5)
        try:
            server.request("GET", "/v1/models")
            with server.getresponse() as response:
                if response.status != 200:
                    raise ValueError("candidate did not return model metadata")
                models = json.load(response)
        finally:
            server.close()
        if not isinstance(models, dict) or not any(
            isinstance(model, dict) and model.get("id") == args.model and model.get("max_model_len") == args.context
            for model in models.get("data", [])
        ):
            raise ValueError("candidate model ID or context differs from the requested arm")
        dump(args.output / "models.json", models)
    shared = args.output.parent / "paired-workspace"
    dump(args.output / "run.json", {"mode": "CPU_FIXTURE" if fixture else "T60", "arm": args.arm, "os_isolated": isolated,
                                     "participant_workspace": str(shared / "participant/workspace"),
                                     "server_identity_status": "OPERATOR_REPORTED" if not fixture else "CPU_FIXTURE",
                                     "t59_run": str(args.t59_run), "server_sha256": args.server_sha256,
                                     "pi_version": version.stdout.strip(), "node_version": node_version, "profile": manifest["pi"],
                                     "model": args.model, "context": args.context, "url": args.url,
                                     "engine_listen_port": engine_port,
                                     "manifest_sha256": hashlib.sha256(tiny.MANIFEST.read_bytes()).hexdigest(),
                                     "case_ids": list(tasks), "budget": manifest["budget"]})
    receipts = []
    shared.mkdir()
    try:
        for case in selected:
            case_id = case["case_id"]
            if receipts and receipts[-1].get("suppress_followup"):
                record = {"case_id": case_id, "status": "NOT_RUN", "capture_status": "NOT_RUN", "suppress_followup": True}
            else:
                trial = shared / "participant"
                try:
                    record = attempt(args, case, tasks[case_id], args.output / case_id, manifest, fixture, isolated, trial)
                    captured = record["capture_complete"]
                    record["capture_status"] = "PASS" if captured else "FAIL"
                    record["status"] = ("PASS" if fixture else "NOT_RUN") if captured else "FAIL"
                    # Stop on incomplete HTTP or client startup failure until
                    # the controller verifies that the service has drained.
                    requests = record["http_requests"]
                    record["suppress_followup"] = (
                        record["timed_out"] or (record["pi_rc"] != 0 and not requests)
                        or any(not request.get("done") or request.get("relay_cancelled") for request in requests)
                    )
                except (ValueError, OSError, subprocess.SubprocessError) as exception:
                    record = {"case_id": case_id, "status": "FAIL", "capture_status": "FAIL",
                              "error": str(exception), "suppress_followup": True}
                finally:
                    if trial.exists():
                        shutil.rmtree(trial)
            receipts.append(record)
            dump(args.output / "summary.json", receipts)
    finally:
        shutil.rmtree(shared)
    return 0 if len(receipts) == len(selected) and all(r["capture_status"] == "PASS" for r in receipts) else 1



def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("pi", "node", "output", "qcb-root", "t59-run"):
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ("url", "model", "server-sha256"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--context", type=int, required=True)
    parser.add_argument("--engine-listen-port", type=int,
                        help="actual engine port when different from the controller's local forward")
    parser.add_argument("--isolation-launcher", type=Path,
                        help="optional trusted adapter receiving a policy JSON argument followed by the command")
    parser.add_argument("--arm", choices=("base", "cand"), required=True)
    args = parser.parse_args()
    try:
        return main(args)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        if getattr(args, "output_created", False):
            dump(args.output / "blocked.json", {"status": "BLOCKED", "error": str(error)})
        print(f"T60 BLOCKED {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(cli())
