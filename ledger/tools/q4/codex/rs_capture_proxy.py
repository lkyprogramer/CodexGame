# v3.0.456 A1 diagnosis: a logging TCP proxy in front of the Responses lab server. Saves each request's line, headers (values of
# auth/cookie/key/token/secret headers redacted) and body under OUT (mode 700/600), then pipes the bytes both ways; a client
# that closes early closes the upstream connection (cancel still reaches the server). usage: proxy.py LHOST LPORT UHOST UPORT OUT
import json, os, socket, sys, threading, time
LH, LP, UH, UP, OUT = sys.argv[1], int(sys.argv[2]), sys.argv[3], int(sys.argv[4]), sys.argv[5]
os.makedirs(OUT, exist_ok=True); os.chmod(OUT, 0o700)
SECRET = ("auth", "cookie", "key", "token", "secret")
seq = [0]; lock = threading.Lock()

def save(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f: f.write(data)

def handle(c):
    u = None
    try:
        buf = b""
        while b"\r\n\r\n" not in buf:
            d = c.recv(65536)
            if not d: return
            buf += d
        head, rest = buf.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        hdrs = {}
        for l in lines[1:]:
            k, _, v = l.partition(":"); hdrs[k.strip().lower()] = v.strip()
        cl = int(hdrs.get("content-length", "0") or 0)
        while len(rest) < cl:
            d = c.recv(1 << 20)
            if not d: break
            rest += d
        with lock:
            seq[0] += 1; n = seq[0]
        meta = {"n": n, "t": time.time(), "line": lines[0], "body_bytes": len(rest),
                "headers": {k: ("<redacted %d>" % len(v)) if any(s in k for s in SECRET) else v for k, v in hdrs.items()}}
        base = os.path.join(OUT, "%04d" % n)
        save(base + ".meta.json", json.dumps(meta).encode())
        if rest: save(base + ".body", rest)
        u = socket.create_connection((UH, UP))
        u.sendall(head + b"\r\n\r\n" + rest)
        def back():
            try:
                while True:
                    d = u.recv(65536)
                    if not d: break
                    c.sendall(d)
            except OSError: pass
            finally:
                try: c.shutdown(socket.SHUT_RDWR)
                except OSError: pass
        t = threading.Thread(target=back, daemon=True); t.start()
        try:
            while True:
                d = c.recv(65536)
                if not d: break
        except OSError: pass
        try: u.shutdown(socket.SHUT_RDWR)
        except OSError: pass
        t.join(timeout=2)
    except Exception as e:
        print("error", repr(e), flush=True)
    finally:
        for s in (u, c):
            try:
                if s: s.close()
            except OSError: pass

srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); srv.bind((LH, LP)); srv.listen(128)
save(os.path.join(OUT, "proxy.pid"), str(os.getpid()).encode())
print("proxy %s:%d -> %s:%d" % (LH, LP, UH, UP), flush=True)
while True:
    c, _ = srv.accept()
    threading.Thread(target=handle, args=(c,), daemon=True).start()
