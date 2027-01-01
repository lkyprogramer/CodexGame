import json,os,sys
H=os.path.expanduser("~");R=H+"/inkling-lab-v3/runs/q4/r28/merged/";X=H+"/taskbench/runs/"
G={"A_old":[R+"v2_A.jsonl",R+"v2_B.jsonl",X+"r29_cand/merged.jsonl"],"A_new":[X+"r29_mqa/merged.jsonl"],"M1":[X+"r29_mx/merged.jsonl"],"M2":[X+"r29_mx2/merged.jsonl"]}
K=["task","ok","timeout","model_s","wall_s","tool_s","out","out_think","turns","in_new","ttft_sum_s","decode_think_s","decode_text_s","decode_args_s"]
for g,fs in G.items():
  for f in fs:
    if not os.path.exists(f): continue
    for l in open(f):
      r=json.loads(l); print(json.dumps([g]+[r.get(k) for k in K]))
