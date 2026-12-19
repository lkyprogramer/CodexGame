#!/usr/bin/env python3
"""v3.0.483 G3: builds the TypeScript tasks from real commits. usage: build_ts.py <codex-java-lsp-mcp checkout> <out dir>
repo = the parent commit without agent instructions and design documents (they describe later fixes); solution = the commit; hidden = the commit's own tests."""
import json, os, shutil, subprocess, sys
SRC, OUT = sys.argv[1:]
RUN = "\n\n依赖已装好，没有外网。编译用 ¦npx tsc -p tsconfig.json¦，跑单个测试用 ¦node --test dist/<路径>.test.js¦。本机是 Linux，仓库里有少数测试只能在 macOS 上通过，不用管。"
FIX = "\n\n找出根因并修复，补上能复现问题的回归测试。"
def put(p, s): os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(s)
def tree(c, d):
    shutil.rmtree(d, ignore_errors=True); os.makedirs(d); subprocess.run("git archive %s | tar x -C %s" % (c, d), shell=True, cwd=SRC, check=True)
    for x in ("AGENTS.md", "CLAUDE.md", "docs", ".claude", ".codex", ".agents", ".github"): p = d + "/" + x; shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.path.exists(p) and os.remove(p)
def task(i, kind, hard, commit, prompt, grade="node", tests=None, drop=(), solve=None, base=None, **extra):
    d = OUT + "/" + i; shutil.rmtree(d, ignore_errors=True); tree(base or commit + "^", d + "/repo"); tree(commit, d + "/solution")
    for f in drop: os.remove(d + "/repo/" + f)
    if solve: solve(d)
    os.makedirs(d + "/hidden"); tests = tests or []
    for f in tests: os.makedirs(os.path.dirname(d + "/hidden/" + f), exist_ok=True); shutil.copy(d + "/solution/" + f, d + "/hidden/" + f)
    put(d + "/prompt.md", (prompt.strip() + RUN).replace("¦", chr(96)) + "\n")
    json.dump({"id": i, "repo": "ts", "kind": kind, "hard": hard, "grade": grade, "tests": tests, "commit": commit, **extra}, open(d + "/task.json", "w"), ensure_ascii=False, indent=1)
task("t01-rg-columns", "bugfix", False, "5fb0dbd2", """
搜索结果里的列号不对：匹配行的前面有中文或 emoji 时，¦RgRunner¦ 返回的 ¦column¦ 比实际位置大，把这个位置传给 ¦java_symbol¦ 会指到别处。全仓库约定的列号是从 1 开始的 UTF-16 code unit。

另外，如果 rg 的某条匹配缺少行号或行内容，现在会编一个第 1 行的位置出来。应该不给位置，但仍然计入匹配数。行内容不是合法 UTF-8 时，rg 会用 base64 的 ¦bytes¦ 代替 ¦text¦，也要能算对。""" + FIX, tests=["src/search/rg-runner.test.ts"])
task("t02-marker-cache", "bugfix", False, "c94aad41", """
¦RouterJavaIndex.repositoryMarkers¦ 有两个问题：

1. 读标记文件时偶尔遇到一次临时错误（例如文件句柄用完、权限暂时不对），之后这个文件就一直被当成不存在，直到索引刷新。真正不存在的文件（包括上级路径其实是个普通文件的情况）仍然要缓存为不存在。遇到临时错误的那次调用不抛错，结果里没有这个文件就行，下次调用再重新读。
2. 内容上限是 64 KiB，但中文多的文件实际保留了接近三倍。上限应该按 UTF-8 字节算，并且不能把一个字符切成两半。""" + FIX, tests=["src/java-index/router-java-index.test.ts"])
task("t03-create-entry-leak", "bugfix", True, "a8beeb5b", """
某个仓库的 runtime 创建失败一次之后，其他进程就一直认为这个仓库被占用，直到本进程退出；调 ¦shutdownAll¦ 也不释放。日志里创建失败的原因各不相同，有的发生在创建 runtime 时，有的更晚。

相关代码在 ¦src/repo-runtime-manager.ts¦。注意同一个进程对同一个仓库多次 ¦acquire¦ 所有权，拿到的是同一把锁的多个句柄，任何一个 ¦release¦ 都会把锁删掉；正在正常使用的 runtime 不能因此丢锁。对调用方抛出的错误要保持原样。""" + FIX, tests=["src/repo-runtime-manager.test.ts"])
task("t04-mtime-reparse", "bugfix", False, "e320e606", """
用 ¦git worktree add¦ 新建工作区后，第一次 reconcile 会把整个仓库的 Java 文件全部重新解析一遍，虽然内容一个字都没变，只是修改时间都变了。

内容没变的文件不应该重新解析，它在索引里的行除了时间以外都要保持原样；时间要更新成磁盘上的新值，免得下次又比较一遍。内容真正变了的文件照常刷新，哪怕大小相同。""" + FIX, tests=["src/java-index/builder/incremental.test.ts"])
task("t05-query-deadline", "bugfix", True, "e4d08659", """
索引刚启动时，Java 索引的 worker 要花一段时间加载数据。这期间如果来了一个期限很短的查询，查询超时后整个 worker 会被终止，加载从头再来；短查询不断时，索引永远加载不完。

期望的行为（¦src/java-index/java-index-client.ts¦）：

- ¦QUERY_*¦ 和 ¦STATUS¦ 超时，只让这个调用方收到 ¦DEADLINE_EXCEEDED¦，worker 继续用，客户端状态不变，其他正在等的请求不受影响。迟到的响应要安静地丢掉，不能影响之后的请求。遥测里这次记为超时，但不记为 worker 退役。
- ¦OPEN¦、¦REFRESH¦、¦REFRESH_RESOURCES¦、¦RECONCILE¦、¦FLUSH¦、¦HIBERNATE¦、¦CLOSE¦ 超时仍然终止 worker，和现在一样。

请修改实现，并更新、补充测试。""", tests=["src/java-index/java-index-client.test.ts"])
task("t06-read-plan-fallback", "feature", False, "ca9f554d", """
¦java_impact¦ 在生成阅读计划时要查询代码范围（¦src/agent-router/read-plan.ts¦ 里的 ¦queryReadRanges¦）。这一步超过请求期限时，现在整个工具调用失败，前面算好的结果全丢了。

改成：范围查询报 ¦DEADLINE_EXCEEDED¦ 时，返回只有文件、没有精确范围的计划，并在 ¦evidenceGaps¦ 最前面加一条 ¦Read-range query exceeded the request deadline; returning a file-only plan.¦。其他错误（例如 ¦INDEX_CORRUPT¦）仍然抛出。

补上测试。""", tests=["src/agent-router/read-plan.test.ts"])
task("t07-telemetry-unknown", "feature", False, "07aa0520", """
遥测数据会误导人，改进 ¦src/telemetry/impact-telemetry.ts¦（写入）和 ¦src/telemetry/telemetry-stats.ts¦（统计）。

写入：
- ¦buildImpactDetail¦：结果里没有成本信息时，不写 ¦estimatedTokens¦ 和 ¦plannedSourceBytes¦，而不是写 0。真正测到的 0 要保留。
- ¦java_impact¦ 的记录加 ¦semanticPolicy¦（请求参数，没传时为 ¦auto¦）和 ¦semanticUsed¦（取自结果的 ¦semantic.used¦，没有就不写）。
- ¦java_symbol¦ 的计数记录加 ¦backend¦，取值 ¦static¦ 或 ¦jdt¦，表示这个请求需要哪个后端，规则必须和 ¦src/tools/symbol.ts¦ 的 ¦symbolNeedsJdt¦ 一致。导出函数 ¦symbolBackend(args)¦。遥测模块不能 import 工具层。其他工具没有这个字段。

统计：
- 按 工具 + 操作 + backend 分组，¦GroupStats¦ 加可选的 ¦backend¦。文本输出里操作一列写成 ¦query/static¦ 这样。
- 冷启动和单纯的慢分开：¦coldPath¦ 只算有阶段证据的；带 ¦coldPathHeuristic¦ 标记的算到新字段 ¦slow¦。¦TelemetryRow¦ 同样用 ¦coldPath¦、¦slow¦ 表示。有 ¦coldPath¦ 的分组总是同时给出 ¦slow¦。
- ¦semanticUsed¦：分组里真正用到 JDT 的次数，没有任何一行带这个字段时不给。
- ¦tokensP50¦ 只在报告了成本的调用上计算，另加 ¦tokensKnown¦ 表示有多少个。
- 文本输出的附加列：¦cold=1 slow=2¦、¦jdtUsed=1¦、¦tokensP50=800(n=3)¦，用空格隔开。
- 兼容旧数据：旧记录里失败的 ¦java_impact¦ 把未知成本写成了 0，读取时当作未知。

更新、补充测试。""", tests=["src/telemetry/impact-telemetry.test.ts", "src/telemetry/telemetry-stats.test.ts"])
task("t08-query-pool", "feature", True, "efe6a498", """
新建 ¦src/java-index/snapshot/query-pool.ts¦，用子进程执行查询，限制并发，并且支持期限和取消。导出如下（类型签名要一致）：

¦¦¦ts
export type QueryLease = { readonly snapshotId: string; release(): void };
export type QueryCompletion<T> =
  | { status: "ok"; value: T }
  | { status: "deadline" | "cancelled" | "queue_full" | "stopped" | "error"; error?: string };
export type QueryTask<T> = {
  budget: DeadlineBudget;
  signal?: AbortSignal;
  acquire(): QueryLease;
  start(lease: QueryLease): { child: ChildProcess; result: Promise<T> };
};
export class QueryPool<T> {
  constructor(queueMax?: number);                       // 默认 32，只接受 1 到 32 的整数，否则抛错
  submit(task: QueryTask<T>): Promise<QueryCompletion<T>>;   // 永远 resolve，不 reject
  status(): { workers: number; queued: number; reaping: number; pids: number[] };
  stop(): Promise<void>;
}
export function waitForSharedBuild<T>(shared: Promise<T>, budget: DeadlineBudget, signal?: AbortSignal): Promise<T>;
¦¦¦

¦QueryPool¦：
- 最多同时 2 个子进程，其余先进先出排队。队列满时立即返回 ¦queue_full¦。
- 轮到执行时才调用 ¦acquire¦，然后 ¦start¦。排队期间到期或取消的，不能调用 ¦acquire¦。
- 到期、取消或 stop 时，调用方马上得到结果，同时用 SIGKILL 杀掉子进程。但 lease 和并发名额要等子进程真正 ¦close¦ 之后才释放，lease 恰好释放一次。已经给了调用方结果、还在等 close 的算作 ¦reaping¦，它们仍然计入 ¦workers¦。
- 收到 ¦result¦ 不等于完成：子进程以退出码 0 关闭，并且收到过结果，才是 ¦ok¦；否则是 ¦error¦ 并附原因。
- ¦acquire¦ 或 ¦start¦ 同步抛错、子进程启动失败，都返回 ¦error¦，不能漏掉 lease 或名额，之后的任务照常执行。
- ¦stop¦ 让所有排队和运行中的任务得到 ¦stopped¦，等全部子进程关闭后才完成；可以重复调用；之后提交的直接返回 ¦stopped¦。
- 到期以 ¦budget¦ 为准，不以定时器为准：子进程关闭时如果期限已经过了，即使定时器还没触发，也是 ¦deadline¦。
- 期限可能非常长，超过 Node 定时器上限（2^31-1 毫秒）时不能误判为到期。

¦waitForSharedBuild¦：等待一个多方共享的构建，只取消自己这一方的等待，不影响共享的 promise。取消时以 ¦JavaIntelligenceError("CANCELLED")¦ 拒绝，到期以 ¦DEADLINE_EXCEEDED¦ 拒绝（共享的结果送达时期限已过，同样算到期）；共享的 promise 后来失败时不能产生未处理的 rejection。

写好测试。""", tests=["src/java-index/snapshot/query-pool.test.ts"])
ANS = {"A": ["JavaLspHttpServer#startInternal"], "B": ["http-server#listen"], "C": ["shared#describeLocation", "repo-layout#classifyPath"], "D": ["impact-telemetry#buildImpactDetail", "impact-telemetry#num"]}
task("t09-daemon-incidents", "investigate", False, "fef4e041", """
这个守护进程最近有四个问题，请只做排查，**不要修改任何代码**。

A. 端口已经监听成功、但后续启动步骤失败时，进程不退出，端口也一直开着，launchd 因此不会重启它。应用层的资源倒是都释放了。
B. 正常运行几天后，某次系统文件句柄用完，HTTP 监听器在 accept 时报了一个 EMFILE，整个进程因为未捕获异常崩溃。
C. 用 ¦java_symbol¦ 查引用时带上 ¦module="."¦（表示仓库根模块），一条结果都没有；不带就有结果。返回的根模块位置里没有 ¦module¦ 字段。
D. 统计里 ¦java_impact¦ 的 token 中位数低得离谱。查原始记录，失败的调用都记着 ¦estimatedTokens: 0¦。

对每个问题，找到**直接导致该现象、需要修改的那个函数或方法**，写到仓库根目录的 ¦answer.json¦：

¦¦¦json
{"A": {"method": "类名或文件名#函数名", "why": "一两句话说明原因"}, "B": {...}, "C": {...}, "D": {...}}
¦¦¦

类的方法写 ¦类名#方法名¦，普通函数写 ¦不带扩展名的文件名#函数名¦，例如 ¦path-utils#isWithin¦。B 要的是注册监听器的那个函数。""", grade="answer", answer=ANS,
    solve=lambda d: (shutil.rmtree(d + "/solution"), shutil.copytree(d + "/repo", d + "/solution"), put(d + "/solution/answer.json", json.dumps({k: {"method": v[0], "why": "x"} for k, v in ANS.items()}))))
task("t10-sql-helpers", "refactor", False, "fef4e041", """
整理 ¦src/java-index/sql/driver.ts¦ 的公共函数，并修掉一类隐患：

1. ¦bindChunks(values, extraBinds)¦ 的第二个参数改为必填，表示同一条语句里其他 ¦?¦ 的个数。不是整数、小于 0 或大于等于 ¦SQLITE_MAX_VARIABLE_NUMBER¦ 时抛错，错误信息包含 ¦extraBinds¦。检查每一个调用处，有几处漏算了其他绑定参数，列表接近上限时会在 prepare 时失败。
2. 仓库里有几份相同的 ¦runInWriteTx¦，合成一份从 ¦driver.ts¦ 导出：已经在事务里就直接执行，否则开一个写事务。
3. 几份相同的 ¦asInt¦ 合成一份，从 ¦driver.ts¦ 导出，改名 ¦toSafeInt¦。接受 number 和 bigint；bigint 超出安全整数范围时抛 ¦unsafe integer ...¦，其他不是安全整数的值抛 ¦expected integer, got ...¦。0 和负数都合法。

除此之外行为不变，不留下重复的旧函数。更新、补充测试。""", tests=["src/java-index/sql/driver.test.ts"], absent=[["src", r"function asInt\("]])
R = "src/search/rg-runner.ts"
MUT = [[R, "column: bytes.subarray(0, start).toString(\"utf8\").length + 1", "column: start + 1"], [R, "existing.matchCount += 1;", "existing.matchCount = existing.positions.length + 1;"], [R, "if (!isWithin(query.cwd, absolute)) return;", ""],
       [R, "      \"-e\",\n      query.pattern,\n      \"--\",", "      query.pattern,"], [R, "status !== 0 && status !== 1)", "status !== 0)"], [R, "const hardKill = setTimeout(() => child.kill(\"SIGKILL\"), graceMs);", "const hardKill = setTimeout(() => undefined, graceMs);"],
       [R, "    return MALFORMED;\n  }\n  if (!parsed", "    return undefined;\n  }\n  if (!parsed"], [R, "totalMatches >= (this.options.maxMatches", "totalMatches > (this.options.maxMatches"], [R, "line < 1) return undefined;", "line < 1) return { line: 1, column: 1 };"],
       [R, "rawBytes > (this.options.maxRawBytes", "rawBytes > 2 * (this.options.maxRawBytes"], [R, "          ? \"SEARCH_TIMEOUT\"", "          ? \"SEARCH_FAILED\""], [R, "Buffer.from(lines.bytes, \"base64\")", "Buffer.from(lines.bytes, \"utf8\")"]]
task("t11-rg-tests", "tests", False, "0177ff9b", """
¦src/search/rg-runner.ts¦ 的测试文件丢了。请重新写 ¦src/search/rg-runner.test.ts¦，覆盖它的全部行为：正常匹配、位置换算、各种上限、超时和强制结束子进程、异常输出、退出码、找不到 rg、仓库外的结果等。可以用假的 rg 脚本（¦binary¦、¦prefixArgs¦ 选项）。

- 只加这一个测试文件，不改其他文件。
- 测试要稳定，重复运行结果一致。
- 评价标准是测试能不能发现问题：我会在 ¦rg-runner.ts¦ 里逐个引入小错误，看你的测试会不会失败。""", grade="node-mutants", base="0177ff9b", drop=["src/search/rg-runner.test.ts"], tests=[], test_file="src/search/rg-runner.test.ts", mutants=MUT, need=8)
print("built", len(os.listdir(OUT)))
