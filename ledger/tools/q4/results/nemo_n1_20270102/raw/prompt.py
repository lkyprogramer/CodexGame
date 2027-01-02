import glob, sys
src, out = sys.argv[1:]
text = "".join(open(p, errors="replace").read() for p in sorted(glob.glob(src + "/src/*.cpp") + glob.glob(src + "/src/models/*.cpp") + glob.glob(src + "/ggml/src/*.c*")))
open(out + "/body.txt", "w").write(text[:900000])
open(out + "/head.txt", "w").write('<s>[MODEL_SETTINGS]{"reasoning_effort": "low"}[/MODEL_SETTINGS][INST]run 1\n')
open(out + "/tail.txt", "w").write("\n\nExplain in detail what the last function above does and then rewrite it with comments.[/INST]")
