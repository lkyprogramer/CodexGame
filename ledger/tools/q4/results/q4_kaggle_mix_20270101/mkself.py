
import json, os, re
X = "~/tmp/kgl2"
ref = open(X + "/ref/run.py").read(); b = open(X + "/b/run.py").read()
F = json.loads(json.loads(re.search(r'loads\((".*")\)', ref.split("\n", 1)[0])[1]))
c = F["qx2_kl.cpp"]
def rep(s, a, b2, n=1): assert s.count(a) == n, (a[:80], s.count(a)); return s.replace(a, b2)
c = rep(c, 'const bool ref = mode == "ref";', 'const bool gen = mode == "gen", ref = mode == "ref" || gen;')
c = rep(c, 'if (j.first < 1 || j.first >= j.ids.size())', 'if (j.first < 1 || (gen ? j.first != j.ids.size() : j.first >= j.ids.size()))')
c = rep(c, 'cap = std::max(cap, j.ids.size());', 'cap = std::max(cap, j.ids.size() + (gen ? 260 : 0));')
c = rep(c, '        for (size_t n = 0; n < jobs.size(); ++n) {\n', r'''        if (gen) {   // continues every sequence with up to 256 tokens drawn from the model's own distribution (temperature 1)
            const llama_vocab * vocab = llama_model_get_vocab(model);
            std::mt19937_64 rng(20270101);
            for (size_t n = 0; n < jobs.size(); ++n) {
                Job & j = jobs[n]; const int len = (int) j.ids.size(); const double t0 = (double) ggml_time_us();
                llama_memory_clear(llama_get_memory(ctx), true);
                llama_batch b = llama_batch_init(params.n_batch, 0, 1);
                auto put = [&](int s, int e) {
                    b.n_tokens = e - s;
                    for (int p = s; p < e; ++p) { const int i = p - s; b.token[i] = j.ids[p]; b.pos[i] = p; b.n_seq_id[i] = 1; b.seq_id[i][0] = 0; b.logits[i] = p + 1 == (int) j.ids.size(); }
                    if (llama_decode(ctx, b)) throw std::runtime_error(j.item + ": decode failed");
                };
                for (int s = 0; s < len; s += params.n_batch) put(s, std::min(len, s + params.n_batch));
                for (int g = 0; g < 256; ++g) {
                    llama_synchronize(ctx); const float * l = llama_get_logits_ith(ctx, -1); const double z = logz(l, nv);
                    double u = std::uniform_real_distribution<double>(0, 1)(rng), a = 0; int t = -1, best = 0;
                    for (int i = 0; i < nv; ++i) { if (l[i] > l[best]) best = i; a += std::exp((double) l[i] - z); if (a >= u) { t = i; break; } }
                    if (t < 0) t = best;
                    j.ids.push_back(t);
                    if (llama_vocab_is_eog(vocab, t)) break;
                    if (g < 255) put((int) j.ids.size() - 1, (int) j.ids.size());
                }
                llama_batch_free(b);
                out << json{{"item", j.item}, {"ids", j.ids}, {"first", j.first}}.dump() << '\n'; out.flush();
                std::fprintf(stderr, "%zu/%zu %s +%zu %.0fs\n", n + 1, jobs.size(), j.item.c_str(), j.ids.size() - j.first, ((double) ggml_time_us() - t0) / 1e6);
            }
            llama_backend_free(); return 0;
        }
        for (size_t n = 0; n < jobs.size(); ++n) {
''')
c = rep(c, '#include <numeric>\n', '#include <numeric>\n#include <random>\n')
F["qx2_kl.cpp"] = c
head = 'FILES = __import__("json").loads(' + json.dumps(json.dumps(F)) + ')\n'
body = ref.split("\n", 1)[1]
j0, j1 = body.index("def jobs():"), body.index("try: jobs()")
body = body[:j0] + r'''def jobs():
    from huggingface_hub import hf_hub_download
    from tokenizers import Tokenizer
    global tk
    tk = Tokenizer.from_file(hf_hub_download("lmstudio-community/Qwen4-35B-A3B-MLX-4bit", "tokenizer.json")); enc = lambda s: tk.encode(s, add_special_tokens=False).ids
    for s in ("<|im_start|>", "<|im_end|>", "<think>", "</think>"): assert len(enc(s)) == 1, s
    rng = random.Random(20270102); out = []
    def add(tag, n, text):
        i = enc(text + "<|im_start|>assistant\n<think>" + ("" if n % 2 == 0 else "</think>")); out.append({"item": "%s%03d%s" % (tag, n, "r" if n % 2 == 0 else "d"), "ids": i, "first": len(i)})
    def traj(split, total, want, tag):
        n = tries = 0
        while n < want and tries < 60:
            tries += 1
            try: rs = rows("SWE-bench/SWE-smith-trajectories", "default", split, rng.randrange(0, total), 4)
            except Exception as e: say(tag, "rows", repr(e)[:120]); continue
            for r in rs[:2]:
                if n >= want: break
                ms = r.get("messages") or r.get("trajectory")
                if isinstance(ms, str): ms = json.loads(ms)
                if not ms: continue
                text, marks = "", []
                for m in ms:
                    c = m.get("content") or ""
                    if isinstance(c, list): c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
                    role = {"ai": "assistant", "human": "user", "tool": "user"}.get(m.get("role"), m.get("role") or "user")
                    if role == "assistant" and 5000 <= len(text) <= 24000: marks.append(text)
                    for t in (m.get("tool_calls") or []):
                        f = t.get("function") or {}; c += "\n<tool_call>\n" + json.dumps({"name": f.get("name"), "arguments": f.get("arguments")}, ensure_ascii=False) + "\n</tool_call>"
                    if m.get("role") == "tool": c = "<tool_response>\n" + c + "\n</tool_response>"
                    text += "<|im_start|>" + role + "\n" + c + "<|im_end|>\n"
                    if len(text) > 24000: break
                if marks: add(tag, n, rng.choice(marks)); n += 1
        say(tag, n); assert n >= want * 3 // 4, tag
    traj("tool", 24000, 24, "T"); traj("xml", 26000, 16, "S")
    ZQ = ["请用要点总结上文，并指出其中可能不准确的地方。", "根据上文提出三个有深度的问题，并逐一回答。", "把上文的关键事实整理成表格，再写一段 200 字的评论。", "上文里提到的时间、人物和因果关系分别是什么？请逐条核对。"]; n = 0
    for k in range(20):
        if n >= 16: break
        try:
            for r in rows("wikimedia/wikipedia", "20231101.zh", "train", rng.randrange(0, 1300000), 20):
                if n < 16 and len(r["text"]) > 1500: add("Z", n, "<|im_start|>user\n" + r["title"] + "\n\n" + r["text"][:6000] + "\n\n" + ZQ[n // 2 % 4] + "<|im_end|>\n"); n += 1
        except Exception as e: say("zh", repr(e)[:200])
    say("Z", n); assert n >= 12; n = 0
    JQ = ["请审查这个类的并发安全问题，指出具体行并给出修改后的代码。", "Explain the control flow of this class and write a JUnit 5 test for its most error-prone method.", "这个类有哪些性能隐患？请给出优化方案和改写后的关键方法。", "Refactor the longest method of this class into smaller methods and show the full new code."]
    t = tarfile.open(fileobj=io.BytesIO(get("https://codeload.github.com/spring-projects/spring-framework/tar.gz/refs/tags/v6.2.0"))); fs = sorted(m.name for m in t.getmembers() if m.name.endswith(".java") and "/main/" in m.name and 9000 < m.size < 26000); rng.shuffle(fs)
    for f in fs[:16]:
        s = t.extractfile(f).read().decode("utf-8", "replace"); s = s[s.find("package "):]
        add("J", n, "<|im_start|>user\n" + f.split("/", 1)[1] + "\n\n~~~java\n" + s + "\n~~~\n\n" + JQ[n // 2 % 4] + "<|im_end|>\n"); n += 1
    say("J", n); open(W + "/prompts.jsonl", "w").write("".join(json.dumps(x) + "\n" for x in out)); say("prompts", len(out), "tokens", sum(len(x["ids"]) for x in out))
''' + body[j1:]
k0 = body.index('B = "/tmp/bin"'); k1 = body.index("th.join()\n")
bb = b.split("\n", 2)[2]; bb = bb[bb.index("def sh(c):"):bb.index('print(sh("find /tmp/%s -name qx2-kl')].replace("def sh(c)", "def sh2(c)").replace("sh(", "sh(").replace("=sh(", "=sh2(").replace("(sh(", "(sh2(").replace("or sh(", "or sh2(")
body = body[:k0] + bb + 'B = "/tmp/bin"; os.makedirs(B, exist_ok=True); sh("find /tmp/%s -name qx2-kl -type f -exec cp {} /tmp/bin/ \\\\; ; cp /tmp/bin/qx2-kl /kaggle/working/" % ok); say("program", sh("sha256sum /tmp/bin/qx2-kl").strip())\n' + body[k1:]
body = rep(body, 'if not run("q8", ["ref"', '''if not run("gen", ["gen", H, W + "/prompts.jsonl", W + "/gen.jsonl"], CPU8): sys.exit(1)
G = [x for x in map(json.loads, open(W + "/gen.jsonl")) if len(x["ids"]) - x["first"] >= 24]; open(W + "/jobs.jsonl", "w").write("".join(json.dumps(x) + "\\n" for x in G))
say("kept", len(G), "tokens", sum(len(x["ids"]) for x in G), "scored", sum(len(x["ids"]) - x["first"] for x in G))
for x in G[::9]: print("----", x["item"], tk.decode(x["ids"][x["first"]:], skip_special_tokens=False)[:420], flush=True)
if not run("q8", ["ref"''')
body = body.replace("T0 = time.time(); W =", "import shutil\nT0 = time.time(); W =", 1)
body = rep(body, 'print("libcuda",c,flush=True)\n', 'print("libcuda",c,flush=True)\nr,o=sh2("cd /tmp/llama && g++ -std=c++17 -fsyntax-only -Iinclude -Icommon -Iggml/include -Ivendor /tmp/s/qx2_kl.cpp"); print("syntax rc",r,o[-3000:] if r else "",flush=True)\nif r: os._exit(1)\n')
open(X + "/self_dbg.txt", "w").write(body); s = head + body; compile(s, "self", "exec")
os.makedirs(X + "/self", exist_ok=True); open(X + "/self/run.py", "w").write(s)
m = json.load(open(X + "/ref/kernel-metadata.json")); m["id"] = "ACCOUNT/gguf-kl-self"; m["title"] = "gguf kl self"; m["kernel_sources"] = []; json.dump(m, open(X + "/self/kernel-metadata.json", "w"), indent=1)
open(X + "/self_cpp.txt", "w").write(c)
