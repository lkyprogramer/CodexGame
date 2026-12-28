set -eu
cd "$HOME/inkling-lab-v3/runs/q4/q4_abba_20261227_0226"
while ! grep -q exit= attribute.status; do sleep 10; done
tail -1 attribute.status |grep -q exit=0
exec flock -w 120 gpu.lock bash new/all.sh build gates replay ae live attribute
