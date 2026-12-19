#!/usr/bin/env python3
"""List the metadata and the tensor types of a GGUF file from its first bytes (v3.0.480).

Usage: python3 -I glimmer_gguf_header.py HEAD.bin
HEAD.bin is the start of the file (24 MB covers Glimmer 1.5), e.g. `curl -r 0-24000000`.
Sizes follow from the tensor shapes and types; no weights are read.
"""
import struct, sys, collections, json
b = open(sys.argv[1],'rb').read(); o=0
def rd(f):
    global o
    s=struct.calcsize('<'+f); v=struct.unpack_from('<'+f,b,o)[0]; o+=s; return v
def st():
    global o
    n=rd('Q'); s=b[o:o+n]; o+=n; return s.decode('utf8','replace')
T={0:'B',1:'b',2:'H',3:'h',4:'I',5:'i',6:'f',7:'?',10:'Q',11:'q',12:'d'}
def val(t):
    if t==8: return st()
    if t==9:
        et=rd('I'); n=rd('Q'); r=[val(et) for _ in range(n)]; return r if n<80 else ('arr',n)
    return rd(T[t])
magic=b[:4]; o=4; ver=rd('I'); nt=rd('Q'); nk=rd('Q')
print(magic,ver,nt,nk)
for _ in range(nk):
    k=st(); t=rd('I'); v=val(t)
    if 'chat_template' in k or 'merges' in k: v='(len %d)'%len(v) if isinstance(v,str) else v
    print(' ',k,'=',str(v)[:260])
G={0:('F32',1,4),1:('F16',1,2),2:('Q4_0',32,18),3:('Q4_1',32,20),8:('Q8_0',32,34),10:('Q2_K',256,84),11:('Q3_K',256,110),12:('Q4_K',256,144),13:('Q5_K',256,176),14:('Q6_K',256,210),30:('BF16',1,2)}
agg=collections.defaultdict(lambda:[0,0,0]); tot=0; first={}
import re
for _ in range(nt):
    n=st(); nd=rd('I'); d=[rd('Q') for _ in range(nd)]; ty=rd('I'); off=rd('Q')
    e=1
    for x in d: e*=x
    g=G.get(ty,('T%d'%ty,1,0)); by=e//g[1]*g[2]; tot+=by
    key=(re.sub(r'blk\.\d+\.','blk.N.',n),g[0],tuple(d)); a=agg[key]; a[0]+=1; a[1]+=e; a[2]+=by
for k,v in sorted(agg.items(), key=lambda kv:-kv[1][2]): print('%-40s %-5s %-18s n=%d params=%.4fB GB=%.4f'%(k[0],k[1],k[2],v[0],v[1]/1e9,v[2]/1e9))
print('total GB',tot/1e9)
