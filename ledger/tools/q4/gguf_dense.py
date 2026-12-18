import struct, sys, collections
p = sys.argv[1]
f = open(p, "rb")
def rd(fmt): s = struct.calcsize("<" + fmt); return struct.unpack("<" + fmt, f.read(s))
def rs(): n, = rd("Q"); return f.read(n).decode("utf-8", "replace")
assert f.read(4) == b"GGUF"
ver, = rd("I"); nt, nkv = rd("QQ")
SZ = {0:"B",1:"b",2:"H",3:"h",4:"I",5:"i",6:"f",7:"?",10:"Q",11:"q",12:"d"}
def val(t):
    if t in SZ: return rd(SZ[t])[0]
    if t == 8: return rs()
    if t == 9:
        et, n = rd("IQ"); return [val(et) for _ in range(n)]
    raise ValueError(t)
for _ in range(nkv):
    k = rs(); t, = rd("I"); v = val(t)
TN = {0:"F32",1:"F16",8:"Q8_0",10:"Q2_K",11:"Q3_K",12:"Q4_K",13:"Q5_K",14:"Q6_K",15:"Q8_K",16:"IQ2_XXS",17:"IQ2_XS",18:"IQ3_XXS",19:"IQ1_S",20:"IQ4_NL",21:"IQ3_S",22:"IQ2_S",23:"IQ4_XS",29:"IQ1_M",30:"BF16"}
by = collections.defaultdict(list)
for _ in range(nt):
    n = rs(); nd, = rd("I"); dims = rd("Q" * nd); ty, = rd("I"); off, = rd("Q")
    if ".ffn_gate_exps" in n or ".ffn_up_exps" in n or ".ffn_down_exps" in n or "gate_up_exps" in n: continue
    import re
    key = re.sub(r"blk\.\d+\.", "blk.N.", n)
    by[key].append((TN.get(ty, ty), dims))
for k in sorted(by):
    c = collections.Counter(t for t, d in by[k])
    print("%-48s %-40s %s" % (k, dict(c), by[k][0][1]))
