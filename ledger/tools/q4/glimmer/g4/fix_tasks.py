"""v3.0.484: fixes to the G3 tasks and harness, applied once on the 4090, before any measured run. Both arms get the same files."""
import os, re
G = os.path.expanduser("~/glimmer/g3/")
def sub(f, pairs):
    s = open(G + f).read()
    for a, b in pairs:
        assert s.count(a) == 1, (f, s.count(a), a[:80]); s = s.replace(a, b)
    open(G + f, "w").write(s)
# t03: the hidden test uses two repoRoot strings with one lock file; the prompt did not say that this happens
sub("ts/t03-create-entry-leak/prompt.md", [("正在正常使用的 runtime 不能因此丢锁。", "正在正常使用的 runtime 不能因此丢锁。不同的 `repoRoot` 字符串（例如符号链接）可能对应同一把锁，是不是同一把锁以 `lockPath` 为准。")])
# s08: the hidden test sends 300 orders at once; the prompt did not mention the load
sub("spring/s08-retry-500/prompt.md", [("怀疑和这个有关。", "怀疑和这个有关。高峰时会有几百个下单请求同时到达，这时也不能返回 500。")])
# t08: a lease released right after the child's close event is correct; wait two event loop turns before looking
sub("ts/t08-query-pool/hidden/src/java-index/snapshot/query-pool.test.ts", [('leaseHeld: held.has(name) });\n      resolve();', 'leaseHeld: held.has(name) });\n      setImmediate(() => setImmediate(resolve));')])
# s12: the prompt asks for MySQL 8 and H2, the hidden test only ran H2
os.makedirs(G + "spring/s12-data-migration/mysql", exist_ok=True)
java = open(G + "spring/s12-data-migration/hidden/spring-boot-payment/src/test/java/cn/javastack/springboot/payment/hidden/HiddenMigrationTest.java").read()
open(G + "spring/s12-data-migration/mysql/data.sql", "w").write(re.search(r'String data = """\n(.*?)"""', java, re.S)[1])
open(G + "spring/s12-data-migration/mysql/check.sql", "w").write("""SELECT order_no, user_id, phone, amount_cents, paid_at FROM t_order ORDER BY order_no;
SELECT id, amount_cents, status FROM t_payment ORDER BY id;
SELECT id, order_no, channel, channel_trade_no, status, amount_cents FROM t_payment_removed ORDER BY id;
SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'pay' AND column_name IN ('buyer', 'amount');
SELECT table_name, column_name, is_nullable, data_type FROM information_schema.columns WHERE table_schema = 'pay' AND column_name IN ('user_id', 'amount_cents') AND table_name IN ('t_order', 't_payment') ORDER BY table_name, column_name;
""")
open(G + "spring/s12-data-migration/mysql/expected.txt", "w").write("""O1	u1	13800000001	1999	2026-11-01 10:02:00.000
O2	u2	NULL	29	2026-11-01 11:05:00.000
O3	u3	NULL	123456789	NULL
O4	u4	13800000004	10000	2026-11-02 09:03:00.000
O5	u5	13800000005	110	NULL
2	1999	SUCCESS
4	29	SUCCESS
5	123456789	PENDING
6	123456789	PENDING
8	10000	FAILED
9	10000	SUCCESS
10	10000	SUCCESS
1	O1	ALIPAY	A1	FAILED	1999
3	O1	ALIPAY	A1	SUCCESS	1999
7	O4	ALIPAY	A4	FAILED	10000
t_order	amount_cents	NO	bigint
t_order	user_id	NO	varchar
t_payment	amount_cents	NO	bigint
""")
sub("bin/g3.py", [
 ('def rmtree(d):', '''def mysql(t, g):
    """Runs V1, the dirty data and the submitted V2 on a real MySQL 8.4 without network. Returns (ok, reason)."""
    n = "g3-mysql-" + uuid.uuid4().hex[:8]; m = g + "/spring-boot-payment/src/main/resources/db/migration/"; rd = lambda p: open(p, "rb").read()
    subprocess.run(["docker", "run", "-d", "--rm", "--name", n, "--network", "none", "--memory", "2g", "--cpus", "4", "--tmpfs", "/var/lib/mysql:size=1g", "-e", "MYSQL_ALLOW_EMPTY_PASSWORD=1", "-e", "MYSQL_DATABASE=pay", "mysql:8.4"], check=True, capture_output=True)
    sql = lambda b: subprocess.run(["docker", "exec", "-i", n, "mysql", "-h127.0.0.1", "-uroot", "-N", "--default-character-set=utf8mb4", "pay"], input=b, capture_output=True, timeout=120)
    try:
        for _ in range(240):
            if sql(b"SELECT 1").returncode == 0: break
            time.sleep(0.5)
        else: raise RuntimeError("mysql did not start")
        for b in (rd(t + "/mysql/../repo/spring-boot-payment/src/main/resources/db/migration/V1__legacy.sql"), rd(t + "/mysql/data.sql")):
            p = sql(b); assert p.returncode == 0, p.stderr
        p = sql(rd(m + "V2__split_buyer_and_cents.sql"))
        if p.returncode: return False, "V2: " + p.stderr.decode()[-300:]
        p = sql(rd(t + "/mysql/check.sql")); got = p.stdout.decode()
        if p.returncode or got != open(t + "/mysql/expected.txt").read(): return False, "data: " + (p.stderr.decode() + got)[:900]
        p = sql(b"INSERT INTO t_payment (id, order_no, channel, channel_trade_no, status, amount_cents, created_at) VALUES (99, 'O1', 'ALIPAY', 'A1', 'SUCCESS', 1, NOW())")
        return b"ERROR 1062" in p.stderr, "unique key"
    finally: subprocess.run(["docker", "kill", n], capture_output=True)
def rmtree(d):'''),
 ('''n["bad"] == 0, "rc": rc, **n}\n''', '''n["bad"] == 0, "rc": rc, **n}
        if os.path.isdir(t + "/mysql") and r["ok"]: r["mysql"], why = mysql(t, g); r["ok"] = r["mysql"]; r["mysql_error"] = None if r["mysql"] else why\n'''),
 ('elif sys.argv[1] == "run":', 'elif sys.argv[1] == "mysql": print(mysql(sys.argv[2].rstrip("/"), sys.argv[3]))\nelif sys.argv[1] == "run":')])
open(G + "bin/effort.py", "w").write('''"""effort.py <capture dir> <level>: fails when any captured chat request was sent with another thinking level (pi lowers a level its config does not list without a message)."""
import collections, glob, json, sys
c = collections.Counter()
for f in glob.glob(sys.argv[1] + "/requests-*.jsonl"):
    for l in open(f):
        q = json.loads(l).get("request") or {}
        if q.get("messages"): c[str(q.get("reasoning_effort"))] += 1
print(dict(c)); sys.exit(0 if c and set(c) == {sys.argv[2]} else 1)
''')
sub("bin/block.sh", [('''d["diff"])')"\ndone''', '''d["diff"])')"
  python3 -I $G/bin/effort.py "$O/capture" "$k" > "$O/effort.txt" 2>&1 || { log "WRONG EFFORT: $(cat "$O/effort.txt")"; exit 1; }
done''')])
print("tasks fixed")
