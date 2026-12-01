#!/usr/bin/env python3
"""Supervise the four live HTTP instances and preserve actual client and server exits."""
import argparse
import errno
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ARMS = ("base", "cand")
MODES = ("draft", "plain")
CLIENTS = {
    "t59b": "t59/t59b_http.py",
    "t59a": "t59/t59_http.py",
    "t50": "t50/t50_http.py",
}
HOST = "127.0.0.1"
STOP_RC = -signal.SIGTERM


def owns_listener(pid, port):
    """Check the actual listening socket, independently of any HTTP response."""
    if sys.platform.startswith("linux"):
        address = "0100007F:%04X" % port
        # The per-process net table describes the network namespace. Match its
        # exact IPv4 listener inode to a descriptor held by the launched PID.
        with open("/proc/%d/net/tcp" % pid) as tcp:
            next(tcp)
            sockets = {
                "socket:[%s]" % row[9]
                for row in (line.split() for line in tcp)
                if row[1] == address and row[3] == "0A"
            }
        if len(sockets) != 1:
            return False
        for fd in Path("/proc/%d/fd" % pid).iterdir():
            try:
                if os.readlink(fd) in sockets:
                    return True
            except FileNotFoundError:
                # The server can close a descriptor during enumeration.
                continue
        return False
    if sys.platform == "darwin":
        result = subprocess.run(
            ["/usr/sbin/lsof", "-nP", "-a", "-p", str(pid), "-iTCP:%d" % port, "-sTCP:LISTEN", "-Fn"],
            capture_output=True, text=True, timeout=5,
        )
        return result.returncode == 0 and "n%s:%d" % (HOST, port) in result.stdout.splitlines()
    raise OSError("no listener ownership check for " + sys.platform)


def serving(server, port):
    try:
        return server.poll() is None and owns_listener(server.pid, port) and server.poll() is None
    except FileNotFoundError:
        if server.poll() is None:
            raise
        return False


def require_free_port(port):
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind((HOST, port))
        probe.listen()


def ready(server, port, url, timeout):
    http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout
    while server.poll() is None and time.monotonic() < deadline:
        if serving(server, port):
            try:
                with http.open(url + "/v1/models", timeout=1) as response:
                    listing = json.load(response)
                    if (response.status == 200 and isinstance(listing, dict) and listing.get("object") == "list"
                            and isinstance(listing.get("data"), list) and listing["data"] and serving(server, port)):
                        return True
            except (OSError, ValueError):
                pass
        time.sleep(0.1)
    return False


def run_mode(args, arm, mode):
    label = "%s %s" % (arm, mode)
    url = "http://%s:%d" % (HOST, args.port)
    server = None
    verified = False
    completed = False
    server_rc = None
    try:
        require_free_port(args.port)
        command = [
            str(args.output / ("astral-" + arm)), "serve", args.model, "--checkpoint", args.checkpoint,
            "--host", HOST, "--ctx", "16384", "--port", str(args.port),
        ]
        if mode == "plain":
            command.append("--no-draft")
        log_path = args.output / ("serve-%s-%s.log" % (arm, mode))
        server_env = dict(os.environ)
        server_env.pop("ASTRAL_PREFILL_LOG", None)
        if arm == "cand":
            server_env["ASTRAL_PREFILL_LOG"] = "1"
        with log_path.open("w") as log:
            server = subprocess.Popen(command, env=server_env, stdout=log, stderr=subprocess.STDOUT)
            verified = ready(server, args.port, url, args.ready_timeout)
            if not verified:
                print("%s did not come up as PID %d" % (label, server.pid), flush=True)
            else:
                bypass = {key: HOST for key in ("no_proxy", "NO_PROXY")}
                with (args.output / "exit_codes.txt").open("a") as codes:
                    for key, filename in CLIENTS.items():
                        if not serving(server, args.port):
                            print("%s lost its listener before %s" % (label, key), flush=True)
                            break
                        path = args.output / ("%s-%s-%s.txt" % (arm, mode, key))
                        with path.open("w") as output:
                            result = subprocess.run(
                                [sys.executable, "-I", str(args.tools / filename), url],
                                env={**os.environ, **bypass}, stdout=output, stderr=subprocess.STDOUT,
                            )
                        line = "%s %s rc=%d" % (label, key, result.returncode)
                        print(line, flush=True)
                        print(line, file=codes, flush=True)
                        if not serving(server, args.port):
                            print("%s lost its listener during %s" % (label, key), flush=True)
                            break
                    else:
                        completed = True
                if completed and arm == "cand":
                    with (args.output / ("%s-%s-protocol.txt" % (arm, mode))).open("w") as output:
                        result = subprocess.run(
                            [sys.executable, "-I", str(args.tools / "t59/t59_protocol_http.py"), url,
                             "--prefill-log", str(log_path), "--mode", "plain" if mode == "plain" else "spec"],
                            env={**os.environ, **bypass}, stdout=output, stderr=subprocess.STDOUT,
                        )
                    line = "%s rc=%d" % (label, result.returncode)
                    with (args.output / "protocol_exit_codes.txt").open("a") as codes:
                        print(line, file=codes)
                    print("%s protocol rc=%d" % (label, result.returncode), flush=True)
                    completed = serving(server, args.port)
                    if not completed:
                        print("%s lost its listener during protocol" % label, flush=True)
    except (OSError, subprocess.SubprocessError) as error:
        if isinstance(error, OSError) and error.errno == errno.EADDRINUSE:
            print("%s port %d is already occupied" % (label, args.port), flush=True)
        else:
            print("%s: %s" % (label, error), flush=True)
    finally:
        if server is not None:
            server.terminate()
            try:
                server_rc = server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server_rc = server.wait()
        line = "%s pid=%d ready=%d completed=%d rc=%s" % (
            label, server.pid if server else 0, verified, completed, server_rc,
        )
        with (args.output / "lifecycle.txt").open("a") as lifecycle:
            print(line, file=lifecycle)
        print(line, flush=True)
    return completed and server_rc == STOP_RC


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tools", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--port", type=int, default=8794)
    parser.add_argument("--ready-timeout", type=float, default=150)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or not 0 < args.ready_timeout < float("inf"):
        parser.error("port must be in 1..65535 and ready timeout must be positive and finite")

    def interrupted(sig, _frame):
        raise SystemExit(128 + sig)

    signal.signal(signal.SIGTERM, interrupted)
    ok = True
    for arm in ARMS:
        for mode in MODES:
            if not run_mode(args, arm, mode):
                ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
