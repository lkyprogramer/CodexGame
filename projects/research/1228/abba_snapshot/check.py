import pathlib, sys, subprocess
q = pathlib.Path(sys.argv[1])
if (q / 'guard-before_paired_A1.log').exists() and not (q / 'interval.done').exists():
    subprocess.run(["bash", str(q / "interval.sh")], check=True)
exec((q / 'check.frozen.py').read_text())
