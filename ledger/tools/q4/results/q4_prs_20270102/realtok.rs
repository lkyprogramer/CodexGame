
#[cfg(test)]
mod realtok {
    fn walk(d: &std::path::Path, out: &mut Vec<std::path::PathBuf>) {
        for e in std::fs::read_dir(d).unwrap().flatten() {
            let p = e.path();
            if p.is_dir() { if !p.ends_with("target") { walk(&p, out) } } else if p.extension().is_some_and(|x| ["rs", "md", "cuh", "py", "json"].iter().any(|y| x == *y)) { out.push(p) }
        }
    }
    #[test]
    fn real_files() {
        for (kind, path) in [("qwen4", std::env::var("QTOK").unwrap()), ("inkling", std::env::var("ITOK").unwrap())] {
            let p = std::path::Path::new(&path);
            let (tok, data) = if kind == "qwen4" { let q = super::Qwen4Chat::from_file(p).unwrap(); (q.tok, q.data) } else { let t = crate::chat::InklingChat::from_file(p).unwrap().tok; let mut d = t.clone(); d.with_added_vocabulary(tokenizers::AddedVocabulary::new()); (t, d) };
            let mut j: serde_json::Value = serde_json::from_slice(&std::fs::read(p).unwrap()).unwrap();
            j["added_tokens"] = serde_json::json!([]);
            let old = tokenizers::Tokenizer::from_bytes(j.to_string()).unwrap();
            let mut files = Vec::new();
            walk(std::path::Path::new("../.."), &mut files);
            let (mut n, mut bytes, mut texts) = (0usize, 0usize, 0usize);
            let mut check = |s: &str| {
                let (a, b) = (data.encode(s, false).unwrap(), old.encode(s, false).unwrap());
                assert_eq!(a.get_ids(), b.get_ids());
                n += a.get_ids().len(); bytes += s.len(); texts += 1;
            };
            for f in files { if let Ok(s) = std::fs::read_to_string(f) { if s.len() < 2_000_000 { check(&s) } } }
            for t in tok.get_added_vocabulary().get_vocab().keys() { check(t); check(&format!("a {t}b\n{t}{t} 中文")); }
            println!("REALTOK {kind}: {texts} texts, {bytes} bytes, {n} ids the same");
        }
    }
}
