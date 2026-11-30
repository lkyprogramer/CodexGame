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
        self.assertTrue(torch.equal(ids[:, pos + 1], ans) and torch.equal(ids[:, pos] - self.M.HOP0, k))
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


if __name__ == "__main__":
    unittest.main()
