"""One bounded Qwen4 maintenance window, started explicitly after a confirmed handoff."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan
import trial
from gates import Blocked, HERE, audit_replay, digest, need, write
from plan import (DRIVER, GUARD, LAB, PLAN, PORT, PROD, PRODUCTION, Q4, RESERVE, RUN,
                  SOURCE, TARGET_MAX, TOOLS, WINDOW, verify)

PEER = "01a2afd9-f258-7d93-a739-eaec0bb10973"
PEER_LOCK = Q4 / "q4_abba_20261227_0226/gpu.lock"
LEASE = Q4 / ".gpu-maintenance"
OWNER = LEASE / "owner"
WINDOWS = LAB / "evidence/windows.log"
UNIT = "openclaw-qwen38-next.service"
CTL = "/usr/bin/systemctl"
PROD_PORT = 18343
now = time.monotonic


class DriverError(Blocked):
    pass


def stamp():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def guard(log):
    with log.open("ab") as f:
        result = subprocess.run(["bash", GUARD, "check", DRIVER], stdout=f, stderr=subprocess.STDOUT,
                                timeout=60)
    if result.returncode:
        raise DriverError("driver guard failed")


def output(*cmd):
    return subprocess.check_output(cmd, text=True, timeout=10).strip()


def prop(key):
    return output(CTL, "show", "--property=" + key, "--value", UNIT)


def service(action):
    need(action in ("stop", "start"), "unsupported service operation")
    subprocess.run(["sudo", "-n", CTL, action, UNIT], check=True, timeout=120)


def production():
    need(prop("ActiveState") == "active", "original service inactive")
    pid = int(prop("MainPID"))
    need(pid > 1 and Path(f"/proc/{pid}/exe").samefile(PROD / "bin/astral"),
         "unexpected production executable")
    need(trial.healthy(PROD_PORT), "production not ready")
    return pid


def devices():
    pids = output("nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader,nounits")
    return {int(line) for line in pids.splitlines()}


def free_ports():
    for port in (18344, PORT):
        need(not output("ss", "-Hltn", "sport", "=", f":{port}"), "lab port occupied")


def owns():
    need(OWNER.read_text().strip() == HERE.name, "lease ownership changed")


def idle():
    owns()
    need(prop("ActiveState") == "inactive", "production not stopped")
    free_ports()
    for _ in range(30):
        need(not devices(), "foreign compute process")
        used = int(output("nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"))
        if used < 1024:
            return
        time.sleep(2)
    raise Blocked("GPU memory not released")


def quiet_state():
    need(not output("ss", "-Htn", "state", "established", "sport", "=", f":{PROD_PORT}"),
         "live production client")
    s = (PROD / "logs/requests.jsonl").stat()
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)


def admission():
    owns()
    with PEER_LOCK.open("rb") as f:
        fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
    need(shutil.disk_usage(HERE).free > 4 * 1024**3, "too little free disk")
    need(os.environ.get("CUDA_VISIBLE_DEVICES", "0") == "0"
         and os.environ.get("NVIDIA_VISIBLE_DEVICES", "all") not in ("", "none", "void"),
         "device hidden")
    free_ports()
    pid = production()
    need(devices() == {pid}, "foreign GPU work before stop")
    initial = quiet_state()
    for _ in range(10):
        time.sleep(3)
        need(quiet_state() == initial, "production activity")
    verify(PRODUCTION)
    owns()
    need(production() == pid and devices() == {pid}, "production changed")
    free_ports()
    need(quiet_state() == initial, "production activity before stop")
    return pid


def restore():
    # A timed-out systemctl may still have an active job. Observe before retrying.
    limit = now() + 480
    attempts = 0
    while now() < limit:
        state = prop("ActiveState")
        if state == "active" and trial.healthy(PROD_PORT):
            break
        if state in ("inactive", "failed") and attempts < 2 and now() + 120 < limit:
            if not devices() and int(output("nvidia-smi", "--query-gpu=memory.used",
                                            "--format=csv,noheader,nounits")) < 1024:
                attempts += 1
                try:
                    service("start")
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                    print("restore command", attempts, reason(error), flush=True)
        time.sleep(2)
    else:
        raise Blocked("original service did not recover")
    pid = production()
    verify(PRODUCTION)
    need(devices() == {pid}, "unexpected GPU owner after recovery")
    free_ports()
    return pid


def signal_group(pid, sig):
    try:
        os.killpg(pid, sig)
        return True
    except ProcessLookupError:
        return False


def cleanup_child(pid, reaped):
    # Each lab server and its HTTP clients inherit the child's dedicated session.
    if not signal_group(pid, signal.SIGTERM) and not reaped:
        try:
            os.kill(pid, signal.SIGTERM)  # child still before setsid()
        except ProcessLookupError:
            pass
    for _ in range(50):
        if not reaped:
            reaped = os.waitpid(pid, os.WNOHANG)[0] == pid
        if reaped and not signal_group(pid, 0):
            return
        time.sleep(.2)
    signal_group(pid, signal.SIGKILL)
    if not reaped:
        for _ in range(50):
            if os.waitpid(pid, os.WNOHANG)[0] == pid:
                break
            time.sleep(.2)


def run_child(frozen, start):
    deadline = start + WINDOW - RESERVE
    pid = os.fork()
    if pid == 0:
        try:
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, signal.SIG_DFL)
            os.setsid()
            trial.run(frozen, idle, deadline)
        except BaseException as error:
            print("workload failed", reason(error), flush=True)
            os._exit(1)
        os._exit(0)
    reaped = False
    try:
        while True:
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                reaped = True
                need(os.waitstatus_to_exitcode(status) == 0, "workload failed")
                return
            need(now() < deadline, "recovery reserve reached")
            need(now() - start < TARGET_MAX or (RUN / "target.json").is_file(), "targeted timeout")
            time.sleep(1)
    finally:
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, signal.SIG_IGN)
        cleanup_child(pid, reaped)


def interrupted(signum, frame):
    raise Blocked("operator interruption")


def reason(error):
    return str(error) if isinstance(error, Blocked) else type(error).__name__


def record(status):
    with WINDOWS.open("a") as f:
        f.write(f"{status['start']} {stamp()} minutes=180 run={HERE.name} "
                f"result={status['result']} restored={status['restored']} driver={status['driver']}\n")
    write(RUN / "window.json", status)


def window(frozen, pin):
    # Unowned or failed recovery must never remove another window's marker.
    start = now()
    started_at = stamp()
    LEASE.mkdir(mode=0o700)
    release = True
    try:
        with OWNER.open("x") as f:
            f.write(HERE.name + "\n")
        oid = admission()
        RUN.mkdir(mode=0o700)
        status = dict(start=started_at, old_pid=oid, pin=pin, result="FAILED", restored=False, driver="UNKNOWN")
        stop_at = now()
        release = False
        try:
            print(stamp(), "stopping original", flush=True)
            service("stop")
            run_child(frozen, start)
            status["result"] = "WORKLOAD_COMPLETE"
        except BaseException as error:
            status["error"] = reason(error)
            raise
        finally:
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, signal.SIG_IGN)
            try:
                status["restored_pid"] = restore()
                status["restored"] = True
                status["downtime_s"] = round(now() - stop_at, 3)
                print(stamp(), "original 52f00d6 healthy", flush=True)
            except BaseException as error:
                status["recovery_error"] = reason(error)
                raise
            finally:
                try:
                    guard(RUN / "guard.after.log")
                    status["driver"] = "OK"
                    release = status["restored"]
                finally:
                    status["window_s"] = round(now() - start, 3)
                    record(status)
                need(status["window_s"] <= WINDOW, "window overrun")
    finally:
        if release:
            owns()
            OWNER.unlink()
            LEASE.rmdir()


def analyze(pin):
    need(digest(PLAN) == pin, "wrong analysis plan")
    status = json.loads((RUN / "window.json").read_text())
    need(status["pin"] == pin and status["result"] == "WORKLOAD_COMPLETE" and status["restored"]
         and status["driver"] == "OK" and status["window_s"] <= WINDOW, "unconfirmed window")
    need((RUN / "target.json").is_file(), "target was not accepted")
    root = RUN / "replay"
    need(digest(SOURCE) == plan.FIXED[SOURCE], "replay set changed")
    result = audit_replay(root, SOURCE)
    if result["status"] == "PASS":
        with (root / "comparison.txt").open("xb") as out:
            subprocess.run([sys.executable, "-IB", TOOLS / "tb_replay.py", "cmp",
                            "1.A.jsonl,4.A.jsonl", "2.B.jsonl,3.B.jsonl", SOURCE],
                           cwd=root, stdout=out, check=True, timeout=120)
    write(RUN / "replay.json", result)
    print(json.dumps(result, sort_keys=True), flush=True)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    cmd = parser.add_subparsers(dest="mode", required=True)
    cmd.add_parser("freeze")
    for name in ("check", "enter", "analyze"):
        sub = cmd.add_parser(name)
        sub.add_argument("--pin", required=True)
        if name == "enter":
            sub.add_argument("--handoff", choices=[PEER], required=True)
    args = parser.parse_args()
    if args.mode == "analyze":
        analyze(args.pin)
        return
    if args.mode != "enter":
        os.environ.update(CUDA_VISIBLE_DEVICES="", NVIDIA_VISIBLE_DEVICES="void")
        if args.mode == "freeze":
            plan.freeze()
        else:
            plan.check(args.pin)
            print("verified frozen inputs, CPU only", flush=True)
        return
    need(not RUN.exists() and not LEASE.exists(), "window used or GPU reserved")
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    frozen = plan.check(args.pin)
    guard(HERE / "guard.before.log")
    with (HERE / "gpu.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, interrupted)
        window(frozen, args.pin)
    analyze(args.pin)


if __name__ == "__main__":
    try:
        main()
    except BaseException as exc:
        if isinstance(exc, SystemExit):
            raise
        print(stamp(), "STOP", reason(exc), flush=True)
        sys.exit(3 if isinstance(exc, DriverError) else 1)
