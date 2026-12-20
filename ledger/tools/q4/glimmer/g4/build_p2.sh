#!/bin/bash
# v3.0.484: builds and checks the second parser patch while no task is being measured; writes g4/llama-server.p2 and leaves the switch to a person
cd ~/glimmer || exit 1; S=llama.new; T=~/inkling-lab-v3/toolchains/cuda-12.8; export CUDA_HOME=$T PATH=$T/bin:$PATH
echo "first build:"; grep -hE 'llama-server$' logs/build2.txt logs/build3.txt | cut -c1-16; grep -c Building logs/build3.txt; ls -l --time-style=full-iso $S/common/parsers/muse-glimmer.cpp g4/llama-server | awk '{print $7,$9}' | sed "s#$HOME#~#"
cp $S/common/parsers/muse-glimmer.cpp g4/muse-glimmer.p1.cpp
python3 patch2.py $S && python3 add_test2.py $S || { echo P2_FAIL patch; exit 1; }
cmake --build $S/build -j 28 --target test-chat llama-server > logs/build_p2.txt 2>&1 || { grep -m5 error logs/build_p2.txt; echo P2_FAIL build; exit 1; }
(cd $S && build/bin/test-chat > ../logs/test_chat2.txt 2>&1); rc=$?; grep -a '^LOOSE' logs/test_chat2.txt | sort -u | cut -c1-240; tail -2 logs/test_chat2.txt | cut -c1-200; [ $rc -eq 0 ] || { echo "P2_FAIL test $rc"; exit 1; }
for b in g4/llama-server $S/build/bin/llama-server; do echo "marker in $b: $(grep -ac 'loose tool call reader v2' $b)"; done
grep -aq 'loose tool call reader v2' $S/build/bin/llama-server || { echo P2_FAIL marker; exit 1; }
cp $S/build/bin/llama-server g4/llama-server.p2; sha256sum g4/llama-server.p2 | cut -c1-16; echo P2_OK
