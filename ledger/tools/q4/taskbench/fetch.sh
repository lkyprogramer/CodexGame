#!/usr/bin/env bash
# Fetches the pinned public sources of the light tasks. usage: fetch.sh <src dir>
set -eu
D=${1:?}; mkdir -p "$D"; cd "$D"
get() { # <dir> <owner/repo> <commit> <paths ...>
  local d=$1 r=$2 c=$3; shift 3; [ -d "$d.git" ] || git clone -q --filter=blob:none --no-checkout "https://github.com/$r" "$d.git"
  rm -rf "$d"; mkdir "$d"; git -C "$d.git" archive "$c" "$@" | tar -x -C "$d"
}
get sonar InfronAI/Sonar 7a73378d377128236fb3e061941e071ba04da81a suites/datasets LICENSE
get kbench ahtx/kindi-bench aeac89aa581f5cc1564d7b85daea6fc2fd88bc73 kbench
get pinch pinchbench/skill 819384ae830492365b8363fc26bc2602e73f216d tasks assets
get tb1x harbor-framework/terminal-bench-1 d28711d0da2675d0bb1d56de45ae5df6082438a3 original-tasks/analyze-access-logs original-tasks/heterogeneous-dates original-tasks/log-summary original-tasks/jq-data-processing original-tasks/npm-conflict-resolution
rm -rf tb1; mv tb1x/original-tasks tb1; rm -rf tb1x
