set -eu
while ! grep -q ' done$' new/queue.out; do
  for f in new/{build,gates,fixed,ae,live,attribute}.status;do if test -e "$f" && grep -q 'exit=[1-9]' "$f";then exit 2;fi;done
  sleep 30
done
exec flock -w 120 gpu.lock bash correct.sh
