#!/usr/bin/env bash
# v3.0.482 G2 part 3: the 13 pi tasks x 3 and the 11-step client gate on Glimmer; both scripts are the Qwen4 ones with the server and the model name changed.
# The client gate starts production again when it ends.
set -u; L0=$HOME/inkling-lab-v3; O=$L0/runs/q4/gl_g2; source "$L0/scratch/gl/gl_lib.sh"; M=openclaw/Muse-Glimmer-1.5-30B; A=$HOME/pi/agent-gl
[ "$(systemctl is-active $U)" = active ] && { log "production is active"; exit 1; }
if [ ! -d "$A" ]; then cp -a "$HOME/pi/agent-pa" "$A"; python3 -IB - "$A" $M <<'E'
import json, sys
a, m = sys.argv[1:]; p = a + "/models.json"; d = json.load(open(p)); v = d["providers"].pop("qwen4-lab"); x = v["models"][0]
x.update(id=m, name="Muse Glimmer 1.5 (4090)", thinkingLevelMap={"off": "low", "minimal": "low"}); d["providers"]["glimmer-lab"] = v; json.dump(d, open(p, "w"), indent=1)
json.dump({"defaultProvider": "glimmer-lab", "defaultModel": m, "defaultThinkingLevel": "high"}, open(a + "/settings.json", "w"), indent=1)
E
fi
sed 's#agent-pa"#agent-gl"#' "$HOME/pi/bin/pi-pa" > "$HOME/pi/bin/pi-gl"; chmod +x "$HOME/pi/bin/pi-gl"; grep -q agent-gl "$HOME/pi/bin/pi-gl" || { log "pi-gl"; exit 1; }
grep -rlE 'qwen4-lab|Qwen4-35B' "$A" --include=*.md --include=*.json --include=*.ts 2>/dev/null | xargs -r sed -i "s#qwen4-lab#glimmer-lab#g; s#openclaw/Qwen4-35B-A3B#$M#g"
python3 -IB - <<'E'
import os, re
s = open("scratch/q4_pa_run_v4.sh").read()
a, b = s.index('export PABIN='), s.index('PI="$HOME/pi/bin/$PIW"')
s = s[:a] + 'PALOG="$O/requests.jsonl"; bash scratch/gl/gl_serve.sh - "$O" || { log "serve failed"; exit 1; }\ntrap \'bash scratch/gl/gl_stop.sh "$O"\' EXIT\n' + s[b:]
s = s.replace('kill $SPID; wait $SPID 2>/dev/null; trap - EXIT', 'bash scratch/gl/gl_stop.sh "$O"; trap - EXIT')
assert "SPID" not in s; open("scratch/gl/gl_pa.sh", "w").write(s)
h = open("scratch/sched/q4_sched_http.sh").read()
for x, y in (("scratch/hp/hp_serve.sh", "scratch/gl/gl_serve.sh"), ("scratch/hp/hp_stop.sh", "scratch/gl/gl_stop.sh"), ("openclaw/Qwen4-35B-A3B", "openclaw/Muse-Glimmer-1.5-30B")):
    assert x in h; h = h.replace(x, y)
h, n = re.subn(r'model_catalog_url = .*\n', '', h); assert n == 1
h = h.replace('web_search = "disabled"\n', 'web_search = "disabled"\nmodel_context_window = 200000\n', 1); open("scratch/gl/gl_http.sh", "w").write(h)
E
bash -n scratch/gl/gl_pa.sh && bash -n scratch/gl/gl_http.sh || { log "derived scripts"; exit 1; }
bash scratch/gl/gl_pa.sh gl_r3 3 pi-gl 0 ab; log "pi tasks done"
PI_WRAP=pi-gl bash scratch/gl/gl_http.sh /bin/true "$O/http" x; log "client gate done, production $(systemctl is-active $U)"
log PART3_DONE
