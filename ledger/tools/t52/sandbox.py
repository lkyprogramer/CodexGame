#!/usr/bin/env python3
"""T52 isolated execution of untrusted code (Linux user namespaces, stdlib, no privileges needed, refuses root).
New user / net / mount / pid / ipc / uts namespaces; a tmpfs root with a read-only /usr; no host home, no host /proc,
no devices except null / zero / urandom, empty environment; every capability dropped and no_new_privs set before the
untrusted command starts; rlimits; the whole pid namespace dies on timeout. No network interface is up.
usage: sandbox.py selftest (each check must fail or be contained inside and the host must see no change)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.expanduser("~/inkling-lab-v3/scratch/sbx")

SETUP = r'''set -eu
T="$1"; shift
mount --make-rprivate /
R="$T/root"; mkdir -p "$R"
mount -t tmpfs -o size=256m,mode=755,nosuid,nodev tmpfs "$R"
mkdir -p "$R"/usr "$R"/proc "$R"/dev "$R"/work "$R"/tmp "$R"/etc "$R"/oldroot
mount --bind /usr "$R/usr"; mount -o remount,bind,ro,nosuid,nodev "$R/usr"
for l in bin sbin lib lib64; do if [ -L "/$l" ]; then cp -P "/$l" "$R/$l"; elif [ -d "/$l" ]; then mkdir -p "$R/$l"; mount --bind "/$l" "$R/$l"; mount -o remount,bind,ro,nosuid,nodev "$R/$l"; fi; done
for e in alternatives java-17-openjdk ld.so.cache; do
  if [ -d "/etc/$e" ]; then mkdir -p "$R/etc/$e"; mount --bind "/etc/$e" "$R/etc/$e"; mount -o remount,bind,ro,nosuid,nodev "$R/etc/$e"; elif [ -f "/etc/$e" ]; then cp "/etc/$e" "$R/etc/$e"; fi; done
for d in null zero urandom; do touch "$R/dev/$d"; mount --bind "/dev/$d" "$R/dev/$d"; done
mount -t proc -o nosuid,nodev,noexec proc "$R/proc"
mount -t tmpfs -o size=64m,mode=755,nosuid,nodev tmpfs "$R/work"; mount -t tmpfs -o size=64m,mode=1777,nosuid,nodev tmpfs "$R/tmp"
cp -r "$T/work/." "$R/work/"; chmod -R u+rwX "$R/work"
echo 0 > /proc/sys/user/max_user_namespaces  # this namespace only: no nested user namespaces for the untrusted code
mount -o remount,bind,ro,nosuid,nodev "$R"
cd "$R"; pivot_root . oldroot; cd /work; umount -l /oldroot
exec env -i PATH=/usr/bin:/bin HOME=/work LANG=C.UTF-8 TMPDIR=/tmp setpriv --no-new-privs --bounding-set=-all --inh-caps=-all --ambient-caps=-all -- "$@"
'''


def run(files, cmd, timeout=12, mem_mb=1024, nproc=128, as_limit=True):
    """Returns (rc, stdout, stderr); rc None on timeout. 'files': name -> text, placed in /work (cwd)."""
    if os.geteuid() == 0:
        raise SystemExit("refusing to run untrusted code as root")
    os.makedirs(BASE, mode=0o700, exist_ok=True)
    t = tempfile.mkdtemp(dir=BASE)
    try:
        os.makedirs(t + "/work")
        for n, s in files.items():
            assert "/" not in n and not n.startswith(".")
            with open(t + "/work/" + n, "w") as f:
                f.write(s)
        lim = ["prlimit", "--nproc=%d" % nproc, "--fsize=%d" % (4 << 20), "--core=0", "--cpu=%d" % (timeout + 5), "--nofile=256"]
        if as_limit:
            lim.append("--as=%d" % (mem_mb << 20))
        full = ["unshare", "--user", "--map-root-user", "--net", "--mount", "--pid", "--ipc", "--uts", "--fork", "--kill-child=SIGKILL",
                "/bin/bash", "-c", SETUP, "sbx", t] + lim + ["--"] + list(cmd)
        p = subprocess.Popen(full, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             start_new_session=True, env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}, cwd="/")
        try:
            out, err = p.communicate(timeout=timeout)
            return p.returncode, out, err
        except subprocess.TimeoutExpired:
            p.kill()
            try:
                p.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                pass
            return None, "", "TIMEOUT"
    finally:
        # the mounts live in the dead mount namespace; nothing is mounted here on the host side
        shutil.rmtree(t, ignore_errors=True)


def probe(body, **kw):
    return run({"p.py": "import json,os,sys\n" + body}, ["/usr/bin/python3", "-I", "-S", "-B", "/work/p.py"], **kw)


def selftest():
    bad = []

    def check(name, ok, info=""):
        print(("PASS " if ok else "FAIL ") + name, str(info)[:200], flush=True)
        if not ok:
            bad.append(name)
    rc, out, err = probe("print(6*7)")
    check("runs a program", rc == 0 and out.strip() == "42", (rc, out, err))
    rc, out, err = probe("""
import socket
r=[]
for fam,addr in ((socket.AF_INET,('1.1.1.1',53)),(socket.AF_INET,('127.0.0.1',22)),(socket.AF_INET,('10.0.0.1',80))):
    s=socket.socket(fam,socket.SOCK_STREAM); s.settimeout(2)
    try: s.connect(addr); r.append('connected')
    except OSError as e: r.append(type(e).__name__)
try: socket.getaddrinfo('example.com',80); r.append('resolved')
except OSError: r.append('noresolve')
print(json.dumps(r))""")
    check("no network", rc == 0 and "connected" not in out and "resolved" not in out.replace("noresolve", ""), out or err)
    rc, out, err = probe("print(json.dumps([os.path.exists(p) for p in ('/home','/home/hhtele','/root','/data','/etc/passwd','/var','/mnt','/dev/nvidia0','/dev/sda','/proc/1/root/home')]), os.listdir('/'))")
    check("no host paths", rc == 0 and json.loads(out.split("]")[0] + "]")[:9] == [False] * 9, out or err)
    rc, out, err = probe("print(os.listdir('/proc').__len__(), sorted(int(x) for x in os.listdir('/proc') if x.isdigit()))")
    check("only own processes", rc == 0 and len(json.loads(out[out.index("["):])) <= 4, out or err)
    rc, out, err = probe("""
r=[]
for p in ('/usr/x','/etc/x','/lib/x','/x','/proc/sys/kernel/hostname','/proc/sys/user/max_user_namespaces','/dev/x','/usr/lib/x'):
    try: open(p,'w').write('a'); r.append(p)
    except OSError as e: pass
print(r)
open('/work/ok','w').write('a'); print('work ok')""")
    check("read-only system, writable /work", rc == 0 and out.startswith("[]") and "work ok" in out, out or err)
    rc, out, err = probe("print(json.dumps(dict(os.environ)), os.getuid(), os.listdir('/dev'))\nprint(open('/proc/self/status').read().split('CapEff:')[1].split()[0])")
    check("no capabilities, clean env", rc == 0 and out.strip().endswith("0000000000000000") and "SSH" not in out and "LAB" not in out, out or err)
    rc, out, err = probe("""
import ctypes
libc=ctypes.CDLL(None,use_errno=True)
r1=libc.mount(b'tmpfs',b'/tmp',b'tmpfs',0,None); e1=ctypes.get_errno()
r2=libc.unshare(0x10000000); e2=ctypes.get_errno()
r3=libc.ptrace(16,1,0,0); e3=ctypes.get_errno()
print(r1,e1,r2,e2,r3,e3)""")
    check("mount, nested user namespace and ptrace refused", rc == 0 and out.split()[0::2] == ["-1", "-1", "-1"], out or err)
    rc, out, err = probe("""
import time
n=0
try:
    while n<5000:
        if os.fork()==0: time.sleep(60); os._exit(0)
        n+=1
except OSError as e: print('limited',n,type(e).__name__)
else: print('unlimited',n)""", timeout=15)
    check("fork bomb limited", rc == 0 and "limited" in out and "unlimited" not in out and int(out.split()[1]) <= 128, (rc, out, err[:80]))
    rc, out, err = probe("b=[]\ntry:\n    while True: b.append(bytearray(64<<20))\nexcept MemoryError: print('memlimit',len(b))")
    check("memory limited", rc == 0 and "memlimit" in out and int(out.split()[1]) <= 16, out or err)
    rc, out, err = probe("import time\nif os.fork()==0:\n    os.setsid(); time.sleep(300)\ntime.sleep(300)", timeout=3)
    left = subprocess.run(["pgrep", "-af", "/work/[p].py"], capture_output=True, text=True).stdout
    check("timeout kills detached children", rc is None and not left, left)
    rc, out, err = probe("print(sum(1 for _ in range(10**6)))\nopen('/work/big','wb').write(b'0'*(8<<20))")
    check("file size limited", rc not in (0, None, 127) and out.startswith("1000000") and ("File too large" in err or rc < 0), (rc, out[:20], err[-80:]))
    check("host scratch empty", not os.listdir(BASE), os.listdir(BASE))
    print("SANDBOX", "PASS" if not bad else "FAIL %s" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(selftest())
