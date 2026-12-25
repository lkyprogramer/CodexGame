#!/usr/bin/env python3
"""CPU-only audit of public retrospective D1 records, not an independent model run."""
import argparse, collections, csv, gzip, hashlib, json, math, pathlib, random, statistics
ROOT = pathlib.Path(__file__).resolve().parents[1]
D = ROOT/'evidence/upstream_snapshot/CodexGame/projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1'
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--out',type=pathlib.Path);args=ap.parse_args()
 p=D/'formal_confirm.jsonl'; rp=D/'g3_confirm_results.json.gz'
 assert sha(p)=='afbd2a9b9d5846c07dbef3ab38488166c55532bc346c7ce6e19e6ffab4f70d73'
 assert sha(rp)=='bf75601714b7ebe97327686906b39f24076ba63bc804d46b6c7f07e64bd5b777'
 items=[json.loads(l) for l in p.read_text().splitlines()]; assert len(items)==64 and len({x['case_id'] for x in items})==64
 groups=collections.defaultdict(list)
 for i,x in enumerate(items): groups[x['group_id']].append(i)
 assert len(groups)==32 and all(len(v)==2 for v in groups.values())
 # Source arrays have no case IDs; validate frozen input identity and lengths; retain positional assumption.
 r=json.load(gzip.open(rp,'rt')); assert r['confirm_n']==64 and r['confirm_sha256']==sha(p)
 a=r['part_a']; md=r['part_d_transfer_M']; b=r['part_b']
 arms={'B/native_R2':a['B0'],'B/native_R3':a['F3'],'M/native_R2':md['M_native']['R2'],'M/native_R3':md['M_native']['R3'],'M/C32_R2':md['M_plus_B_c32_kl']['R2'],'M/C32_R3':md['M_plus_B_c32_kl']['R3']}
 for label,v in a['arms'].items():
  arms['B/'+label+'_R2']=v['R2'];arms['B/'+label+'_R3']=v['R3']
 for label,v in [('B/bs1_native_R2',b['B0']),('B/bs1_native_R3',b['F3'])]: arms[label]=v
 for label,v in b['arms'].items():
  for depth in ('R2','R3'):
   if depth in v: arms['B/bs1_'+label+'_'+depth]=v[depth]
 def pair_exacts(v):
  assert len(v['exacts'])==len(v['nlls'])==64
  assert all(math.isfinite(n) for n in v['nlls'])
  return {g:all(v['exacts'][i] for i in ix) for g,ix in groups.items()}
 def ci(delta):
  rng=random.Random(4090); stats=sorted(statistics.mean(rng.choices(delta,k=len(delta))) for _ in range(10000))
  return [stats[int(.025*len(stats))],stats[int(.975*len(stats))]]
 rows=[]
 for label,v in arms.items():
  pair=pair_exacts(v); correct=sum(v['exacts']); nll=statistics.mean(v['nlls'])
  assert abs(v['acc']-correct/64)<1e-8 and abs(v['mean_nll']-nll)<1e-6
  family=collections.Counter()
  for key,ix in groups.items():
   family[items[ix[0]]['family']]+=int(pair[key])
  base_label='M/native_R2' if label.startswith('M/') else ('B/bs1_native_R2' if '/bs1_' in label else 'B/native_R2')
  base=arms[base_label]
  bpair=pair_exacts(base)
  repairs=sum(not bpair[g] and pair[g] for g in pair);breaks=sum(bpair[g] and not pair[g] for g in pair)
  n=repairs+breaks
  p_exact=min(1,2*sum(math.comb(n,i) for i in range(min(repairs,breaks)+1))/2**n) if n else 1
  dn=[statistics.mean(v['nlls'][i]-base['nlls'][i] for i in ix) for ix in groups.values()]
  da=[statistics.mean(int(v['exacts'][i])-int(base['exacts'][i]) for i in ix) for ix in groups.values()]
  rows.append(dict(arm=label,nll=nll,correct=correct,accuracy=correct/64,both_correct=sum(pair.values()),by_family=dict(family),repairs=repairs,breaks=breaks,p_exact_world=p_exact,delta_nll=statistics.mean(dn),delta_nll_ci=ci(dn),delta_acc=statistics.mean(da),delta_acc_ci=ci(da)))
 by={x['arm']:x for x in rows}
 assert [by[k]['both_correct'] for k in ['B/native_R2','B/native_R3','B/g3b_ctrl_c32_kl_R2','B/g3b_ctrl_c32_kl_s4091_R2','B/g3b_ctrl_c32_kl_s4092_R2','B/g3b_ctrl_c32_hard_R2','M/native_R2','M/C32_R2','M/native_R3']]==[4,11,9,9,6,12,4,9,11]
 assert by['M/C32_R2']['p_exact_world']==.0625
 splits={k:[json.loads(x) for x in (D/f'formal_{k}.jsonl').read_text().splitlines()] for k in ('train','dev','confirm')}
 prefix_sets={k:{x['prefix'] for x in v} for k,v in splits.items()}
 for i in prefix_sets:
  for j in prefix_sets:
   if i!=j: assert not prefix_sets[i]&prefix_sets[j]
 report={'status':'RETROSPECTIVE_CPU_RECOMPUTATION_NOT_NEW_MODEL_EVALUATION','n_items':64,'n_worlds':32,'array_alignment':'source order; verified frozen input hash and lengths; no independent per-item IDs in score arrays','input_sha256':sha(p),'result_sha256':sha(rp),'distinct_targets':{k:len({str(x['target']) for x in v}) for k,v in splits.items()},'rows':rows}
 if args.out:
  args.out.mkdir(parents=True,exist_ok=True)
  (args.out/'historical_recomputed.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
  with (args.out/'historical_recomputed.csv').open('w',newline='') as f:
   w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
 print('OK historical arrays: 64 assertions, 32 groups; zero exact prefix overlap')
 for k in ['B/native_R2','B/native_R3','B/g3b_ctrl_c32_kl_R2','B/g3b_ctrl_c32_kl_s4091_R2','B/g3b_ctrl_c32_kl_s4092_R2','B/g3b_ctrl_c32_hard_R2','M/native_R2','M/C32_R2','M/native_R3']:
  x=by[k];print(f"{k:36s} NLL={x['nll']:.4f} correct={x['correct']}/64 both={x['both_correct']}/32")
 print('Mini repaired/broken:',by['M/C32_R2']['repairs'],by['M/C32_R2']['breaks'],'p',by['M/C32_R2']['p_exact_world'])
if __name__=='__main__':main()
