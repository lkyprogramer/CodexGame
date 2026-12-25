#!/usr/bin/env bash
# What two Terminal-Bench tasks install from the network, fetched once: node 20.19.3, yq with its libraries, the data the jq task generates with faker. usage: extra.sh <src dir>
set -eu
S=$(readlink -f "$1"); E=$HOME/taskbench/extra; mkdir -p "$E/jq"; cd "$E"
[ -d node20 ] || { curl -fsSL --retry 3 -o n.txz https://nodejs.org/dist/v20.19.3/node-v20.19.3-linux-x64.tar.xz; curl -fsSL https://nodejs.org/dist/v20.19.3/SHASUMS256.txt | grep ' node-v20.19.3-linux-x64.tar.xz$' | sed 's# node.*# n.txz#' | sha256sum -c -; mkdir node20; tar -xJf n.txz --strip-components=1 -C node20; rm n.txz; }
[ -d yq ] || { python3 -m venv v; v/bin/pip -q install --target yq/lib yq==3.4.3 pyyaml==6.0.2; mkdir yq/bin; printf '#!/bin/sh\nexec python3 -m yq "$@"\n' > yq/bin/yq; chmod +x yq/bin/yq; v/bin/pip -q install faker==24.0.0; }
[ -f jq/users.json ] || { sed "s#/app/#$E/jq/#g" "$S/tb1/jq-data-processing/task-deps/generate_data.py" > g.py; v/bin/python g.py; rm g.py; }
ls
