#!/usr/bin/env python3
"""Approximate independent binary paired-world sample size; use pilot stratified cluster simulations for formal design."""
import argparse, math
from statistics import NormalDist
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--discordance',type=float,required=True);p.add_argument('--effect',type=float,required=True);p.add_argument('--power',type=float,default=.8);p.add_argument('--alpha',type=float,default=.025);a=p.parse_args()
assert 0<a.discordance<=1 and 0<a.effect<1 and .5<a.power<1 and 0<a.alpha<.5
n=math.ceil(a.discordance*(NormalDist().inv_cdf(1-a.alpha)+NormalDist().inv_cdf(a.power))**2/a.effect**2)
print(f'Approximation: {n} independent paired binary worlds; one-sided alpha={a.alpha}, effect/margin={a.effect}, discordance={a.discordance}. NOT a powered claim for clustered multi-item outcomes.')
