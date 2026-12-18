import pathlib, sys, unittest

try:
    import torch, transformers  # noqa: F401
except ImportError:
    torch = None
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools" / "m1"))


@unittest.skipIf(torch is None, "torch / transformers not available")
class M1Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import m1_data, m1_model
        cls.D, cls.M = m1_data, m1_model
        torch.manual_seed(0)
        cls.cfg = m1_model.config(hidden=64, experts=8, ffn=32, heads=2, kv=1, head_dim=32, gate_rank=4, d_rel=4)
        cls.ids = torch.randint(0, 256, (2, 40))

    def build(self, arm="none", cfg=None):
        torch.manual_seed(1)
        m = self.M.M1(cfg or self.cfg, arm).eval()
        for n, p in m.named_parameters():  # zero-initialised queries / gates would hide mistakes
            if n.startswith("lm.") and p.abs().sum() == 0:
                torch.nn.init.normal_(p, std=0.1, generator=torch.Generator().manual_seed(len(n)))
        return m

    def test_grouped_experts_equal_hf_loop(self):
        m = self.build()
        hf = self.M.Inkling2LoopForCausalLM(self.cfg).eval()
        hf.load_state_dict({k[3:]: v for k, v in m.state_dict().items() if k.startswith("lm.")})
        with torch.no_grad():
            a, b = m(self.ids).logits, hf(input_ids=self.ids).logits
        self.assertLess((a - b).abs().max().item(), 1e-4)

    def test_cached_equals_full(self):
        m = self.build()
        with torch.no_grad():
            full = m(self.ids).logits
            out, cache, step = None, None, []
            for t in range(self.ids.shape[1]):
                out = m(self.ids[:, t:t + 1], cache=cache, use_cache=True)
                cache = out.cache
                step.append(out.logits)
        self.assertLess((torch.cat(step, 1) - full).abs().max().item(), 1e-3)

    def test_causal(self):
        m = self.build()
        x = self.ids.clone(); x[:, 30:] = (x[:, 30:] + 7) % 256
        with torch.no_grad():
            a, b = m(self.ids).logits, m(x).logits
        self.assertLess((a[:, :30] - b[:, :30]).abs().max().item(), 1e-4)
        self.assertGreater((a[:, 30:] - b[:, 30:]).abs().max().item(), 1e-3)

    def test_arms_start_identical_and_b_gets_gradient(self):
        base = self.build()
        with torch.no_grad():
            ref = base(self.ids).logits
        for arm in self.M.ARMS[1:]:
            m = self.build(arm)
            with torch.no_grad():
                self.assertTrue(torch.equal(m(self.ids).logits, ref), arm)  # B = 0: bit-identical
            m(self.ids).logits.square().mean().backward()
            self.assertTrue(all(l.B.grad.abs().sum() > 0 for l in m.ledgers.values()), arm)

    def ledger(self, arm):
        l = self.M.Ledger(4, 2, arm, 3)
        with torch.no_grad():
            l.B.copy_(torch.eye(4, 2))
        l.reset()
        return l

    def test_ledger_semantics(self):
        y = [torch.randn(1, 2, 4, generator=torch.Generator().manual_seed(s)) for s in range(3)]
        w, idx = torch.tensor([[0.5, 1.5]]), [torch.tensor([[0, 1]]), torch.tensor([[1, 2]]), torch.tensor([[3, 4]])]
        for arm in ("t37", "append", "stateless", "mismatch"):
            l = self.ledger(arm)
            msg = [w[..., None] * (v @ l.P.T) for v in y]
            out = [l(v, w, i, 6) for v, i in zip(y, idx)]
            self.assertIsNone(out[0])
            s0, s1 = msg[0].sum(1), msg[1].sum(1)
            # visit 1 reads the state before its own commit (all arms but stateless see the same sum)
            exp1 = s1 if arm == "stateless" else s0
            self.assertTrue(torch.allclose(out[1], exp1 @ l.B.T, atol=1e-6), arm)
            if arm == "append":      # expert 1's first message is kept
                self.assertTrue(torch.allclose(out[2], (s0 + s1) @ l.B.T, atol=1e-6))
            if arm == "t37":         # expert 1's first message is replaced
                self.assertTrue(torch.allclose(out[2], (s0 - msg[0][:, 1] + s1) @ l.B.T, atol=1e-6))

    def test_mismatch_keeps_sum_and_ids(self):
        l = self.ledger("mismatch")
        y, w, idx = torch.randn(50, 2, 4), torch.ones(50, 2), torch.randint(0, 3, (50, 1)) * 2 + torch.tensor([[0, 1]])
        l(y, w, idx, 6)
        before = l.m.clone()
        out = l(y * 0, w, idx, 6)
        self.assertTrue(torch.allclose(out, before.sum(1) @ l.B.T, atol=1e-5))
        self.assertTrue(torch.equal(l.occ, (torch.nn.functional.one_hot(idx, 6).sum(1) > 0)))

    def test_mismatch_actually_moves_messages(self):
        l = self.ledger("mismatch")
        y, w = torch.randn(200, 2, 4), torch.ones(200, 2)
        l(y, w, torch.tensor([[0, 1]]).expand(200, 2), 6)
        first = l.m.clone()
        l(torch.zeros(200, 2, 4), w, torch.tensor([[2, 3]]).expand(200, 2), 6)  # commits elsewhere
        moved = (l.m[:, :2] - first[:, :2]).abs().flatten(1).max(1).values > 1e-6
        self.assertTrue(0.3 < moved.float().mean().item() < 0.7)  # two occupied slots: half swap
        self.assertTrue(torch.allclose(l.m[:, :2].sum(1), first.sum(1), atol=1e-5))

    def test_gradient_crosses_passes(self):
        l = self.ledger("t37")
        y = torch.randn(1, 2, 4, requires_grad=True)
        w, idx = torch.ones(1, 2), torch.tensor([[0, 1]])
        l(y, w, idx, 6)
        l(torch.randn(1, 2, 4), w, torch.tensor([[2, 3]]), 6).sum().backward()
        self.assertGreater(y.grad.abs().sum().item(), 0)

    def test_data(self):
        ids, pos, look, k, ans = self.D.batch("train", 0, 0, 64, "cpu")
        self.assertEqual(ids.shape, (64, self.D.LEN))
        self.assertTrue(torch.equal(ids[:, pos + 1], ans) and torch.equal(ids[:, pos] - self.D.HOP0, k))
        for b in range(8):
            e = {int(ids[b, p]): int(ids[b, p + 1]) for p in range(1, 1 + 4 * self.D.N, 2)}
            self.assertEqual(len(e), self.D.N)
            self.assertTrue(all(int(ids[b, l + 1]) == e[int(ids[b, l])] for l in look.tolist()))
        for b in range(64):  # brute force
            nxt = {int(ids[b, i]): int(ids[b, i + 1]) for i in range(1, 1 + 4 * self.D.N, 2)}
            self.assertEqual(len(nxt), self.D.N)
            for q in range(self.D.Q):
                v = int(ids[b, pos[q] - 1])
                for _ in range(int(k[b, q])):
                    v = nxt[v]
                self.assertEqual(v, int(ans[b, q]))
        a = self.D.batch("train", 0, 1, 4, "cpu")[0]
        self.assertTrue(torch.equal(a, self.D.batch("train", 0, 1, 4, "cpu")[0]))
        for other in (("train", 0, 2), ("train", 1, 1), ("dev", 0, 1), ("test", 0, 1)):
            self.assertFalse(torch.equal(a, self.D.batch(*other, 4, "cpu")[0]), other)

    def test_shared_gradient_finite_difference(self):
        """Finite difference of the loss in a shared core weight against autograd (FP32 model, FP64 loss; not the M0 FP64 oracle)."""
        m = self.build()
        p = m.lm.model.layers[3].self_attn.o_proj.linear.weight
        f = lambda: torch.nn.functional.cross_entropy(m(self.ids).logits[:, :-1].flatten(0, 1).double(), self.ids[:, 1:].flatten())
        f().backward()
        d = p.grad / p.grad.norm()
        eps = 2e-2
        with torch.no_grad():
            p.add_(eps * d); hi = f(); p.sub_(2 * eps * d); lo = f(); p.add_(eps * d)
        self.assertAlmostEqual(((hi - lo) / (2 * eps)).item() / p.grad.norm().item(), 1.0, delta=0.05)


@unittest.skipIf(torch is None, "torch / transformers not available")
class M1TrainTest(unittest.TestCase):
    """A failed run must not look like a full-budget run."""

    @classmethod
    def setUpClass(cls):
        import m1_check, m1_data, m1_train
        cls.C, cls.D, cls.T = m1_check, m1_data, m1_train

    def run_one(self, hook=lambda *a: None, steps=3, stale=False, extra=()):
        import contextlib, io, json, tempfile
        with tempfile.TemporaryDirectory() as d:
            out = self.out = d + "/r.json"
            if stale:
                pathlib.Path(out).write_text('{"status": "ok"}')
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = self.T.main([out, "--shape", "tiny", "--opt", "adamw", "--device", "cpu", "--batch", "2", "--steps", str(steps),
                                  "--eval-every", "2", "--eval-size", "2", "--eval-batches", "1", *extra], hook)
            txt = pathlib.Path(out).read_text()
            r = json.loads(txt, parse_constant=lambda c: self.fail("not strict JSON: " + c))
            with contextlib.redirect_stdout(io.StringIO()):
                chk = self.C.main([out])
        return rc, r, buf.getvalue(), chk

    def poison(self, stage, at, value=float("nan")):
        def hook(s, step, model):
            if s == stage and step == at:
                p = model.lm.lm_head.weight
                with torch.no_grad():
                    (p.grad if stage == "grad" else p).fill_(value)
        return hook

    def failed(self, hook, processed, updates, steps=3, stale=False):
        rc, r, out, chk = self.run_one(hook, steps, stale)
        one = 2 * self.D.LEN
        self.assertEqual(rc, 2)
        self.assertEqual((r["status"], r["planned_tokens"], r["processed_tokens"], r["updates"]), ("failed", steps * one, processed * one, updates))
        self.assertNotIn("DONE", out)
        self.assertIn("FAILED", out)
        self.assertGreater(r["train_seconds"], 0)
        self.assertEqual(chk, 1)
        return r

    def test_complete_run(self):
        rc, r, out, chk = self.run_one()
        self.assertEqual((rc, r["status"], r["updates"], chk), (0, "ok", 3, 0))
        self.assertEqual(r["processed_tokens"], r["planned_tokens"])
        self.assertIn("DONE", out)

    def test_curriculum_and_graph_size(self):
        self.assertEqual([len(self.D.curriculum(s, 1000)) for s in (0, 99, 100, 299, 300, 999)], [1, 1, 2, 3, 4, 4])
        try:
            self.D.setup(16, 16)
            ids, pos, look, k, ans = self.D.batch("train", 0, 0, 4, "cpu", (1,))
            self.assertEqual(int(ids[0, pos[0] - 0]), self.D.HOP0 + 1)
            self.assertEqual(ids.shape, (4, 129))
            self.assertTrue(torch.equal(ids[:, pos + 1], ans) and (k == 1).all())
        finally:
            self.D.setup(32, 16)

    def test_unary_hops_use_only_trained_tokens(self):
        try:
            self.D.setup(16, 8, "unary")
            ids, pos, _, k, ans = self.D.batch("dev", 0, 0, 4, "cpu", (5, 6))
            self.assertEqual(ids.shape, (4, 1 + 64 + 8 * 9))
            self.assertTrue(torch.equal(ids[:, pos + 1], ans) and bool((k >= 5).all()))
            hop = torch.stack([ids[:, pos - 5 + j] for j in range(6)], -1)   # the 6 slots before the answer
            self.assertTrue(bool((hop.eq(self.D.HOP0).sum(-1) == k).all()))
            self.assertTrue(bool(((hop == self.D.HOP0) | (hop == self.D.PAD)).all()))
        finally:
            self.D.setup(32, 16)

    def test_unary_training_never_fills_the_ood_slots(self):
        # documents the confound: slots 5-6 and the read-out position are PAD in every training sequence
        try:
            self.D.setup(16, 8, "unary")
            ids, pos, _, k, _ = self.D.batch("train", 0, 0, 64, "cpu")
            self.assertTrue(bool((k <= 4).all()) and bool((ids[:, pos] == self.D.PAD).all()))
            slots = torch.stack([ids[:, pos - 5 + j] for j in range(6)], -1)
            self.assertTrue(bool((slots[..., 4:] == self.D.PAD).all()))
        finally:
            self.D.setup(32, 16)

    def test_vlen_layout(self):
        try:
            self.D.setup(16, 8, "vlen")
            for split, ks in (("train", self.D.TRAIN_K), ("dev", (5, 6))):
                ids, pos, look, k, ans, names, start = self.D.batch(split, 0, 0, 16, "cpu", ks, meta=True)
                self.assertEqual(ids.shape, (16, 1 + 64 + 8 * (self.D.HOPS + 4)))
                for i in range(16):
                    for q in range(8):
                        b = 1 + 64 + q * (self.D.HOPS + 4)
                        n = int(k[i, q])
                        block = ids[i, b:b + self.D.HOPS + 4].tolist()
                        want = [self.D.SEP, int(names[i, start[i, q]])] + [self.D.HOP0] * n + [self.D.ANS, int(ans[i, q])]
                        self.assertEqual(block, want + [self.D.PAD] * (len(block) - len(want)))
                        self.assertEqual(int(pos[i, q]), b + 2 + n)
                        self.assertEqual(int(names[i, (start[i, q] + n) % 16]), int(ans[i, q]))
        finally:
            self.D.setup(32, 16)

    def test_offsets(self):
        names = torch.tensor([[5, 9, 7, 200]])
        start = torch.tensor([[1]])
        self.assertEqual(self.T.offsets(torch.tensor([[200]]), names, start), [0, 0, 1, 0, 0])
        self.assertEqual(self.T.offsets(torch.tensor([[5]]), names, start), [0, 0, 0, 1, 0])
        self.assertEqual(self.T.offsets(torch.tensor([[8]]), names, start), [0, 0, 0, 0, 1])      # byte, not a node
        self.assertEqual(self.T.offsets(torch.tensor([[260]]), names, start), [0, 0, 0, 0, 1])    # special token

    def test_vlen_run_records_offsets_and_gates(self):
        for enc in ("vlen", "unary"):
            rc, r, out, chk = self.run_one(extra=("--enc", enc, "--nodes", "16", "--queries", "4", "--gate-log", "1"))
            self.D.setup(32, 16)
            self.assertEqual((rc, chk), (0, 0))
            h = r["ood"]["5"]["offset_hist"]
            self.assertEqual((len(h), sum(h)), (17, r["ood"]["5"]["n"]))
            g = r["evals"][-1]["gate"]
            self.assertTrue(set(g) == {"message_gate_proj", "forget_gate_proj"} and all(0 <= x <= 1 for v in g.values() for x in v) and all(g.values()))

    def test_nan_loss_at_step_0(self):
        self.failed(self.poison("forward", 0), 1, 0)

    def test_nan_between_log_steps(self):
        self.assertIn("step 1", self.failed(self.poison("forward", 1), 2, 1)["error"])

    def test_non_finite_gradient_blocks_the_update(self):
        for v in (float("nan"), float("inf")):
            seen = {}
            def hook(s, step, model, inner=self.poison("grad", 1, v)):
                inner(s, step, model)
                if s == "grad" and step == 1:
                    seen["p"], seen["before"] = model.lm.lm_head.weight, model.lm.lm_head.weight.detach().clone()
            self.failed(hook, 2, 1)
            self.assertTrue(torch.equal(seen["p"].detach(), seen["before"]))

    def test_weights_broken_by_the_last_update(self):
        self.failed(self.poison("update", 2), 3, 3)

    def test_broken_weight_no_evaluation_can_see(self):
        def hook(s, step, model):
            if s == "update" and step == 2:
                with torch.no_grad():
                    model.lm.model.embed_tokens.weight[257].fill_(float("inf"))  # EOS never occurs in the task
        self.assertIn("weights", self.failed(hook, 3, 3)["error"])

    def test_exception_is_recorded_and_stale_result_dropped(self):
        def hook(s, step, model):
            if s == "forward" and step == 0:  # a killed process leaves nothing under the name
                self.assertFalse(pathlib.Path(self.out).exists())
            if s == "forward" and step == 1:
                raise RuntimeError("CUDA out of memory (simulated)")
        self.assertIn("out of memory", self.failed(hook, 1, 1, stale=True)["error"])

    def test_check_rejects_old_and_missing_records(self):
        import contextlib, io, json, tempfile
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            pathlib.Path(d + "/old.json").write_text(json.dumps({"tokens": 19763200, "train_seconds": 0.0, "diverged": 0}))
            self.assertEqual([self.C.main([d + "/old.json"]), self.C.main([d + "/none.json"]), self.C.main([])], [1, 1, 1])


if __name__ == "__main__":
    unittest.main()
