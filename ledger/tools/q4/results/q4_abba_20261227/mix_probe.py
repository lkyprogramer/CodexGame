"""Keep the v3.0.523 mixed probe and add order variants and per-event alignment."""
from pathlib import Path
import sys

source, dest = map(Path, sys.argv[1:])
s = source.read_text()
s = s.replace("    start=now()\n    conn,r=call", "    start=now()\n    origin=time.time_ns()//1000\n    conn,r=call")
s = s.replace("    return dict(ttft_ms=", "    return dict(origin_us=origin,first_us=origin+round(1e6*(stamps[0]-start)),second_us=origin+round(1e6*(stamps[1]-start)),ttft_ms=")
s = s.replace("        for trial in range(4):", """        for trial in range(12):
            skew=[0,-0.02,0.02][trial//4]""")
block = '''            c=pool.submit(request,"large%d"%trial,"background",64,1728,threading.Event())
            d=pool.submit(request,"short%d"%trial,"interactive",96,39,threading.Event())'''
assert s.count(block)==1
s = s.replace(block,'''            large=lambda: pool.submit(request,"large%d"%trial,"background",64,1728,threading.Event())
            short=lambda: pool.submit(request,"short%d"%trial,"interactive",96,39,threading.Event())
            if skew<0:
                d=short()
                time.sleep(-skew)
                c=large()
            else:
                c=large()
                if skew: time.sleep(skew)
                d=short()''')
s = s.replace("dict(trial=trial,elapsed", "dict(trial=trial,skew=skew,elapsed")
assert "second_us" in s
dest.write_text(s)
