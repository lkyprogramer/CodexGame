"""Build-time test mutations for a separate disposable checkout only."""
import pathlib,sys
base=pathlib.Path(sys.argv[1])
assert base.name=="fault-src"
def change(path,old,new):
    p=base/"crates/api/src/qwen4engine"/path
    s=p.read_text()
    assert s.count(old)==1,old
    p.write_text(s.replace(old,new))
change("sampling.rs","    let mass = sp.row_mass(found.as_ref()",'''    let fault = (f32::NEG_INFINITY, Some(Vec::new()));
    let target = if sp.seed==9366101 {
        assert!(found.is_some());
        eprintln!("P23_FAULT first_gpu");
        Some(&fault)
    } else { found.as_ref().map(|rows| &rows[0]) };
    let mass = sp.row_mass(target''')
change("sampling.rs","sp.row_mass(target.map(|rows| &rows[0]),","sp.row_mass(target,")
line="        let Some(mass) = sp.row_mass(found.map(|f| &f[i]), || read(i), st, scratch)? else { return Ok(None) };"
change("sampling.rs",line,'''        let inject = match sp.seed {
            9366102 => st.rounds>0 && i==0,
            9366103 => st.merged.0>0 && i==0,
            9366104 => i==1,
            _ => false,
        };
        let mass = if inject {
            assert!(found.is_some());
            if sp.seed==9366102 {
                let mut row=read(i)?;
                row.fill(f32::NAN);
                eprintln!("P23_FAULT full_row");
                sp.row_mass(None, || Ok(row), st, scratch)?
            } else {
                eprintln!("P23_FAULT {} merged={} i={}", sp.seed, st.merged.0, i);
                sp.row_mass(Some(&(f32::NEG_INFINITY,Some(vec![]))), || unreachable!(), st, scratch)?
            }
        } else {sp.row_mass(found.map(|f| &f[i]), || read(i), st, scratch)?};
        let Some(mass)=mass else {return Ok(None)};''')
change("sampling.rs","        s.rollback()?;","        s.rollback()?; eprintln!(\"P23_FAULT rolled_back\");")
change("turns.rs","        s.commit_share(j, &mut share, kept)?;",'''        let retry = d.sp.as_ref().is_some_and(|sp|sp.seed==9366105) && st.merged.0==0;
        if retry {
            assert!(s.commit_share(j,&mut share,share.tokens.len()).is_err());
        }
        s.commit_share(j, &mut share, kept)?;
        if retry {
            assert!(s.commit_share(j,&mut share,kept).is_err());
            eprintln!("P23_FAULT retry_ok");
        }'''.replace('share,share.tokens.len()', 'share,usize::MAX'))

# Separate selftest only. Same 127/109 scale codes and 0x77 values as R13.
p=base/"crates/testing/src/selftest/gemm.rs"
s=p.read_text()
for a,b in [
    ("(128usize, 1024usize, 128usize)", "(5120usize, 17408usize, 128usize)"),
    ("let packed = vec![0x33; n * k / 2];","let packed = vec![0x77; n * k / 2];"),
    ("let native = 1.5 * 2f32.powi(-18)", "let native = 6.0 * 2f32.powi(-18)"),
    ("native != converted && converted > 0.0","nv.qs != mx && converted > 0.0"),
]:
    assert s.count(a)==1, a
    s=s.replace(a,b)
p.write_text(s)
