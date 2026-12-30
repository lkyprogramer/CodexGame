// qx2-kl: how far a GGUF's next-token distribution is from a reference file's, on given token sequences.
//   qx2-kl ref  MODEL JOBS OUT.bin          writes, per scored position, the K most likely tokens and their log-probabilities
//   qx2-kl test MODEL JOBS REF.bin OUT.jsonl  KL(ref || model) per position over those K tokens plus one bucket for the rest
// JOBS: one JSON a line, {"item","ids","first"}: logits after ids[..k] are scored for every k >= first (as xm_llama_score).
// Engine options come from QX2_ARGS (llama.cpp common arguments).
#include "arg.h"
#include "common.h"
#include "llama.h"
#include <nlohmann/json.hpp>
#include <algorithm>
#include <clocale>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <numeric>
#include <sstream>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>
using json = nlohmann::ordered_json;
static const int K = 2048;
struct Row { std::vector<int32_t> id; std::vector<float> lp; };
struct Job { std::string item; std::vector<llama_token> ids; size_t first; };

static double logz(const float * l, int n) {
    float mx = -INFINITY;
    for (int i = 0; i < n; ++i) {
        if (!std::isfinite(l[i])) throw std::runtime_error("non-finite logit");
        mx = std::max(mx, l[i]);
    }
    double s = 0;
    for (int i = 0; i < n; ++i) s += std::exp((double) l[i] - mx);
    return mx + std::log(s);
}

int main(int argc, char ** argv) {
    std::setlocale(LC_NUMERIC, "C");
    const std::string mode = argc > 1 ? argv[1] : "";
    const bool ref = mode == "ref";
    if (!((ref && argc == 5) || (mode == "test" && argc == 6))) { std::fprintf(stderr, "usage: see the source\n"); return 2; }
    try {
        std::vector<Job> jobs; size_t cap = 0; std::string line;
        std::ifstream jf(argv[3]);
        while (std::getline(jf, line)) {
            if (line.empty()) continue;
            json v = json::parse(line);
            Job j{v["item"].get<std::string>(), v["ids"].get<std::vector<llama_token>>(), v["first"].get<size_t>()};
            if (j.first < 1 || j.first >= j.ids.size()) throw std::runtime_error("bad job " + j.item);
            cap = std::max(cap, j.ids.size()); jobs.push_back(std::move(j));
        }
        if (jobs.empty()) throw std::runtime_error("no jobs");
        std::vector<std::string> w = {argv[0], "-m", argv[2]};
        std::istringstream ex(std::getenv("QX2_ARGS") ? std::getenv("QX2_ARGS") : "");
        for (std::string s; ex >> s;) w.push_back(s);
        std::vector<char *> av; for (auto & s : w) av.push_back(s.data()); av.push_back(nullptr);
        common_params params; common_init();
        if (!common_params_parse((int) w.size(), av.data(), params, LLAMA_EXAMPLE_PERPLEXITY)) return 2;
        params.n_ctx = (int32_t) ((cap + 256) / 256 * 256); params.n_parallel = 1; params.fit_params = false;
        params.n_batch = std::min(params.n_batch, params.n_ctx); params.n_ubatch = std::min(params.n_ubatch, params.n_batch);
        llama_backend_init(); llama_numa_init(params.numa);
        auto init = common_init_from_params(params);
        llama_model * model = init->model(); llama_context * ctx = init->context();
        if (!model || !ctx) throw std::runtime_error("cannot load");
        const int nv = llama_vocab_n_tokens(llama_model_get_vocab(model));
        std::ofstream out(argv[ref ? 4 : 5], std::ios::trunc | std::ios::binary);
        std::ifstream in; if (!ref) { in.open(argv[4], std::ios::binary); if (!in) throw std::runtime_error("no reference"); }
        const unsigned nth = std::max(1u, std::min(16u, std::thread::hardware_concurrency() / 2));
        for (size_t n = 0; n < jobs.size(); ++n) {
            const Job & j = jobs[n]; const int len = (int) j.ids.size(), m = len - (int) j.first;
            std::vector<Row> rows(m); std::vector<double> kl(m), nll(m), rn(m); std::vector<char> top(m); std::string err;
            if (!ref) for (auto & r : rows) {
                r.id.resize(K); r.lp.resize(K);
                in.read((char *) r.id.data(), K * 4); in.read((char *) r.lp.data(), K * 4);
                if (!in) throw std::runtime_error("reference too short");
            }
            llama_memory_clear(llama_get_memory(ctx), true);
            llama_batch b = llama_batch_init(params.n_batch, 0, 1);
            for (int s = 0; s < len - 1; s += params.n_batch) {
                const int e = std::min(len - 1, s + params.n_batch); std::vector<std::pair<int, int>> outs;
                b.n_tokens = e - s;
                for (int p = s; p < e; ++p) {
                    const int i = p - s; const bool o = p + 1 >= (int) j.first;
                    b.token[i] = j.ids[p]; b.pos[i] = p; b.n_seq_id[i] = 1; b.seq_id[i][0] = 0; b.logits[i] = o;
                    if (o) outs.emplace_back(i, p + 1 - (int) j.first);
                }
                if (llama_decode(ctx, b)) throw std::runtime_error(j.item + ": decode failed");
                llama_synchronize(ctx);
                std::vector<const float *> lg(outs.size());
                for (size_t q = 0; q < outs.size(); ++q) lg[q] = llama_get_logits_ith(ctx, outs[q].first);
                std::vector<std::thread> th; std::vector<std::string> errs(nth);
                for (unsigned t = 0; t < nth; ++t) th.emplace_back([&, t] { try {
                    for (size_t q = t; q < outs.size(); q += nth) {
                        const float * l = lg[q]; const int r = outs[q].second; const double z = logz(l, nv); Row & R = rows[r];
                        const llama_token next = j.ids[j.first + r]; nll[r] = z - l[next];
                        if (ref) {
                            std::vector<int32_t> ix(nv); std::iota(ix.begin(), ix.end(), 0);
                            std::partial_sort(ix.begin(), ix.begin() + K, ix.end(), [&](int a, int c) { return l[a] != l[c] ? l[a] > l[c] : a < c; });
                            R.id.assign(ix.begin(), ix.begin() + K); R.lp.resize(K);
                            for (int i = 0; i < K; ++i) R.lp[i] = (float) (l[R.id[i]] - z);
                        } else {
                            double sp = 0, sq = 0, k = 0;
                            for (int i = 0; i < K; ++i) {
                                const double lp = R.lp[i], lq = l[R.id[i]] - z, p = std::exp(lp);
                                sp += p; sq += std::exp(lq); k += p * (lp - lq);
                                if (R.id[i] == next) rn[r] = -lp;
                            }
                            const double a = 1 - sp, c = std::max(1 - sq, 1e-12);
                            if (a > 1e-9) k += a * std::log(a / c);
                            kl[r] = k; top[r] = std::max_element(l, l + nv) - l == R.id[0];
                        }
                    } } catch (const std::exception & e) { errs[t] = e.what(); } });
                for (auto & t : th) t.join();
                for (auto & s : errs) if (!s.empty()) throw std::runtime_error(j.item + ": " + s);
            }
            llama_batch_free(b);
            if (ref) for (auto & r : rows) { out.write((char *) r.id.data(), K * 4); out.write((char *) r.lp.data(), K * 4); }
            else { std::vector<int> tp(top.begin(), top.end()); out << json{{"item", j.item}, {"kl", kl}, {"nll", nll}, {"ref_nll", rn}, {"top1", tp}}.dump() << '\n'; }
            out.flush(); if (!out) throw std::runtime_error("write failed");
            std::fprintf(stderr, "%zu/%zu %s\n", n + 1, jobs.size(), j.item.c_str());
        }
        llama_backend_free();
    } catch (const std::exception & e) { std::fprintf(stderr, "qx2-kl: %s\n", e.what()); return 1; }
    return 0;
}
