import re
s = open("scratch/kv2/sched_http2.sh").read()
a = 'sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service; log "prod stopped ($(systemctl is-active openclaw-qwen38-next.service))"'
assert s.count(a) == 1
s = s.replace(a, '[ "$(systemctl is-active openclaw-qwen38-next.service)" = inactive ] || { log "production is not stopped"; exit 1; }  # n24: this copy never stops or starts production')
b = s.index('  sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service'); e = s.index('  log HTTP_DONE')
s = s[:b] + s[e:]
s = s.replace("Production is stopped around it and started again (left stopped if the driver guard fails).", "Production must be stopped already and stays stopped.")
assert "systemctl start" not in s and "systemctl stop" not in s
open("scratch/n24/http2.sh", "w").write(s)
