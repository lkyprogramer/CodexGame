#![allow(dead_code)]
// v3.0.492 PERF-9: time of a request's Lookup::new and first propose (the struct is copied from qwen4engine.rs).
struct Lookup {
    n: usize,
    min: usize,
    cap: usize,
    /// The prompt's length; `seq` holds the prompt and the tokens sent so far.
    p0: usize,
    seq: Vec<u32>,
    /// n-gram hashes (0: an empty slot) and their latest start; at most half the slots are used.
    keys: Vec<u64>,
    vals: Vec<usize>,
    used: usize,
    /// The n-grams starting before `built` are in the table.
    built: usize,
}

impl Lookup {
    /// `limit`: the most tokens the request's prompt and output can hold (the table takes twice as many slots).
    fn new(n: usize, min: usize, cap: usize, prompt: &[u32], limit: usize) -> Lookup {
        let slots = (2 * limit.max(prompt.len())).next_power_of_two().max(1024);
        Lookup { n, min, cap, p0: prompt.len(), seq: prompt.to_vec(), keys: vec![0; slots], vals: vec![0; slots], used: 0, built: 0 }
    }

    fn hash(g: &[u32]) -> u64 {
        let mut h = 0x243F_6A88_85A3_08D3u64;
        for &t in g {
            h = (h ^ u64::from(t)).wrapping_mul(0x9E37_79B9_7F4A_7C15).rotate_left(29);
        }
        h ^= h >> 32;
        h = h.wrapping_mul(0xD6E8_FEB8_6659_FD93);
        (h ^ (h >> 32)) | 1
    }

    fn insert(&mut self, at: usize) {
        let h = Self::hash(&self.seq[at..at + self.n]);
        let mask = self.keys.len() - 1;
        let mut i = (h as usize) & mask;
        loop {
            if self.keys[i] == h {
                self.vals[i] = at;
                return;
            }
            if self.keys[i] == 0 {
                // Past half the slots, new n-grams are left out (a probe always meets an empty slot).
                if 2 * (self.used + 1) <= self.keys.len() {
                    (self.keys[i], self.vals[i]) = (h, at);
                    self.used += 1;
                }
                return;
            }
            i = (i + 1) & mask;
        }
    }

    fn find(&self, h: u64) -> Option<usize> {
        let mask = self.keys.len() - 1;
        let mut i = (h as usize) & mask;
        loop {
            match self.keys[i] {
                0 => return None,
                k if k == h => return Some(self.vals[i]),
                _ => i = (i + 1) & mask,
            }
        }
    }

    /// The proposal at the anchor, `out` being every token sent (its last one the anchor).
    fn propose(&mut self, out: &[u32]) -> Option<Vec<u32>> {
        if let Some(new) = out.get(self.seq.len() - self.p0..) {
            self.seq.extend_from_slice(new);
        }
        let (n, end) = (self.n, self.seq.len());
        if end <= n {
            return None;
        }
        // The occurrences that end before the anchor.
        while self.built + n < end {
            self.insert(self.built);
            self.built += 1;
        }
        let tail = &self.seq[end - n..];
        let at = self.find(Self::hash(tail)).filter(|&p| self.seq[p..p + n] == *tail)?;
        let (from, to) = (at + n, (at + n + self.cap).min(end));
        (to - from >= self.min).then(|| self.seq[from..to].to_vec())
    }
}


fn main() {
    let mut s = 1u64;
    let mut rnd = || { s ^= s << 13; s ^= s >> 7; s ^= s << 17; s };
    for p in [8_000usize, 50_000, 100_000, 200_000] {
        // Half the text repeats an earlier stretch, as tool output in a coding conversation does.
        let mut v: Vec<u32> = Vec::new();
        while v.len() < p {
            let l = 20 + (rnd() % 200) as usize;
            if v.len() > 1000 && rnd() % 2 == 0 { let a = rnd() as usize % (v.len() - l.min(900)); let c = v[a..a + l.min(900)].to_vec(); v.extend(c); }
            else { for _ in 0..l { let z = rnd() % 1000; v.push(if z < 700 { (rnd() % 3000) as u32 } else { (rnd() % 150_000) as u32 }); } }
        }
        v.truncate(p);
        let (mut a, mut b, mut c) = (vec![], vec![], vec![]);
        for _ in 0..40 {
            let t0 = std::time::Instant::now();
            let mut l = Lookup::new(8, 1, 7, &v, 204_800);
            let t1 = std::time::Instant::now();
            std::hint::black_box(l.propose(&[5]));
            let t2 = std::time::Instant::now();
            for k in 2..102usize { let out: Vec<u32> = (0..k as u32).map(|i| i + 5).collect(); std::hint::black_box(l.propose(&out)); }
            c.push(t2.elapsed().as_secs_f64() * 1e4);
            drop(l);
            a.push((t1 - t0).as_secs_f64() * 1e3); b.push((t2 - t1).as_secs_f64() * 1e3);
        }
        for v in [&mut a, &mut b, &mut c] { v.sort_by(f64::total_cmp); }
        println!("prompt {p}: new {:.3} ms, first propose {:.3} ms (p90 {:.3}), later propose {:.2} us", a[20], b[20], b[36], c[20]);
    }
}
