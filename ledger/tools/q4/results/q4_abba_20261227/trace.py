"""Instrument a private diagnostic copy. The optional control changes only mixed-class accounting."""
from pathlib import Path
import sys

root = Path(sys.argv[1])
assert root.name.startswith("trace-")
p = root / "crates/api/src/qwen4engine/turns.rs"
s = p.read_text()
if sys.argv[2] == "control":
    assert s.count("a.vt += x.charge_batch(mixed, a.job.class, part);") == 1
    s = s.replace("a.vt += x.charge_batch(mixed, a.job.class, part);", "a.vt += x.charge(a.job.class, false, part);")
stamp = "std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_micros()"
mark = "    let Some((class, prefill)) = prepare(b, rx, run, id)"
assert s.count(mark) == 1
s = s.replace(mark, '''    let trace_start = ''' + stamp + ''';
    let trace_left = |a: &Active| match &a.ph { Phase::Prefill(p) => p.left(a.job.prompt.len()), Phase::Decode(_) => 0 };
    let before = run.iter().find(|a| a.id == id).map(trace_left).unwrap_or(0);
    let heads = t.iter().filter(|t| t.prefill.is_some()).count();
''' + mark)
end = "    let st = &mut a.st;\n    (st.turns, st.sessions)"
assert s.count(end) == 1
s = s.replace(end, '''    if prefill || a.st.tokens.len() < 10 {
        let vt = b.turns.as_ref().unwrap().vt;
        eprintln!("TRACE {} {} {} {} {} {} {} {} {:.3} {:.3} {}",
            trace_start, ''' + stamp + ''', a.id, if class==Class::Interactive { "I" } else { "B" },
            a.job.prompt.len(), before, trace_left(a), heads, vt[0], vt[1], a.st.tokens.len());
    }
''' + end)
p.write_text(s)
p = root / "crates/api/src/qwen4engine/rounds.rs"
s = p.read_text()
marker = "        let mut fin = emit(job, st, t);"
assert s.count(marker) == 1
p.write_text(s.replace(marker, marker + '\n        eprintln!("EMIT {} {}", ' + stamp + ', job.prompt.len());'))
