// xm-llama-score: the XM scorer of tools/xm/xm_run.py on llama.cpp, for models the lab's engine does not run yet.
// Same command line, jobs and output rows as "astral xm-score" (fork crates/cli/src/main.rs cmd_xm_score):
//
//   xm-llama-score xm-score MODEL JOBS OUT
//
// E1 jobs (kind e1s / e1l): teacher-forced loss.  The logits after ids[..k] give -ln softmax(logits)[ids[k]] for
//   every k >= first, in f64 over the whole vocabulary with the formula of astral's token_nll.  Unlike astral (a
//   prefill up to first, then one decode step per scored token) llama.cpp runs every position of the window in
//   batches of n_batch, i.e. with its prefill kernels; phases are "prefill" (the batched forward passes) and
//   "score" (the log-softmax on the host).
// E3 jobs (kind e3): prefill, then greedy decoding of decode_tokens tokens (the first comes from the prefill);
//   phases "prefill" = "ttft" and "decode", as astral.
//
// Engine options come only from XM_LLAMA_ARGS (llama.cpp common arguments, whitespace-separated), which the
// contract profile sets; xm_run.py drops every inherited XM_* variable.  The scorer refuses LLAMA_ARG_* and GGML_*
// variables (llama.cpp reads them), sets the model and the context size itself (the longest job plus its decode,
// rounded up to 256) and turns memory fitting off, so the configuration of a run is the profile's.
#include "arg.h"
#include "common.h"
#include "llama.h"

#include <nlohmann/json.hpp>

#include <algorithm>
#include <chrono>
#include <clocale>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <thread>
#include <utility>
#include <vector>

extern char ** environ;

namespace {

using json = nlohmann::ordered_json;

struct fail : std::runtime_error {
    using std::runtime_error::runtime_error;
};

std::string env_str(const char * k) {
    const char * v = std::getenv(k);
    return v ? v : "";
}

bool is_hex(const std::string & s, size_t lo, size_t hi) {
    if (s.size() < lo || s.size() > hi) {
        return false;
    }
    return std::all_of(s.begin(), s.end(), [](char c) { return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'); });
}

// -ln softmax(l)[t] in f64; false when a logit is NaN or +inf, or the target logit is not finite (astral token_nll).
bool token_nll(const float * l, int32_t n, llama_token t, double & out) {
    if (t < 0 || t >= n || !std::isfinite(l[t])) {
        return false;
    }
    float mx = -INFINITY;
    for (int32_t i = 0; i < n; ++i) {
        if (std::isnan(l[i]) || l[i] == INFINITY) {
            return false;
        }
        mx = std::max(mx, l[i]);
    }
    const double m = mx;
    double sum = 0.0;
    for (int32_t i = 0; i < n; ++i) {
        sum += std::exp((double) l[i] - m);
    }
    out = m + std::log(sum) - (double) l[t];
    return true;
}

// The first index of the largest finite logit.
llama_token argmax(const float * l, int32_t n, const std::string & item) {
    int32_t best = -1;
    for (int32_t i = 0; i < n; ++i) {
        if (std::isfinite(l[i]) && (best < 0 || l[i] > l[best])) {
            best = i;
        }
    }
    if (best < 0) {
        throw fail(item + ": no finite logit");
    }
    return best;
}

struct identity {
    std::string commit, binary, model, asset, profile, tokenizer;
};

struct job {
    std::string item;
    bool e3 = false;
    std::vector<llama_token> ids;
    size_t first = 0;
    size_t decode = 0;
    uint64_t prompt_bytes = 0;
    uint64_t scored_bytes = 0;
    json row;
};

uint64_t need_u64(const json & v, const char * k, const std::string & at) {
    if (!v.contains(k) || !v[k].is_number_unsigned()) {
        throw fail(at + ": " + k + ": expected an unsigned integer");
    }
    return v[k].get<uint64_t>();
}

std::vector<job> read_jobs(const std::string & path) {
    std::ifstream f(path);
    if (!f) {
        throw fail(path + ": cannot open");
    }
    std::vector<job> jobs;
    std::string line;
    for (size_t n = 1; std::getline(f, line); ++n) {
        if (line.find_first_not_of(" \t\r") == std::string::npos) {
            continue;
        }
        const std::string at = path + ":" + std::to_string(n);
        json v;
        try {
            v = json::parse(line);
        } catch (const std::exception & e) {
            throw fail(at + ": " + e.what());
        }
        job j;
        if (!v.contains("item") || !v["item"].is_string()) {
            throw fail(at + ": item");
        }
        j.item = v["item"].get<std::string>();
        if (!v.contains("kind") || !v["kind"].is_string()) {
            throw fail(at + ": kind");
        }
        const std::string kind = v["kind"].get<std::string>();
        if (!v.contains("ids") || !v["ids"].is_array()) {
            throw fail(at + ": ids");
        }
        for (const auto & x : v["ids"]) {
            if (!x.is_number_unsigned() || x.get<uint64_t>() > (uint64_t) INT32_MAX) {
                throw fail(at + ": ids: expected token ids");
            }
            j.ids.push_back((llama_token) x.get<uint64_t>());
        }
        if (!v.contains("row") || !v["row"].is_object()) {
            throw fail(at + ": row");
        }
        j.row = v["row"];
        if (kind == "e3") {
            j.e3 = true;
            j.decode = need_u64(v, "decode_tokens", at);
        } else if (kind == "e1s" || kind == "e1l") {
            j.first = need_u64(v, "first", at);
            j.scored_bytes = need_u64(v, "scored_bytes", at);
        } else {
            throw fail(at + ": kind " + kind);
        }
        if (j.ids.empty() || (!j.e3 && !(j.first >= 1 && j.first < j.ids.size())) || (j.e3 && j.decode == 0)) {
            throw fail(at + ": needs ids, 1 <= first < len(ids) for E1, decode_tokens >= 1 for E3");
        }
        j.prompt_bytes = need_u64(v, "prompt_bytes", at);
        jobs.push_back(std::move(j));
    }
    if (jobs.empty()) {
        throw fail(path + ": no jobs");
    }
    return jobs;
}

// The JSON form of astral-obs RunReceipt (schema astral.run_receipt.v1), checked as RunReceipt::problems.
json receipt(const identity & id, const char * suite, const job & j, uint64_t output_tokens,
             const std::vector<std::pair<std::string, double>> & phases, const json & quality) {
    for (const auto & p : phases) {
        if (!std::isfinite(p.second) || p.second < 0.0) {
            throw fail(j.item + ": receipt rejected: phase " + p.first);
        }
    }
    if (!quality.is_null()) {
        const double nll = quality["nll_nats"].get<double>();
        if (!std::isfinite(nll) || nll < 0.0 || quality["scored_tokens"].get<uint64_t>() == 0 || quality["scored_bytes"].get<uint64_t>() == 0) {
            throw fail(j.item + ": receipt rejected: quality needs a finite non-negative loss over at least one token and byte");
        }
    }
    json r = json::object();
    r["schema"] = "astral.run_receipt.v1";
    json i = json::object();
    i["engine_commit"] = id.commit;
    i["binary_sha256"] = id.binary;
    i["model_id"] = id.model;
    i["asset_manifest_sha256"] = id.asset;
    i["numerics_profile"] = id.profile;
    i["tokenizer_sha256"] = id.tokenizer;
    i["template_sha256"] = nullptr;
    i["sampling"] = "greedy";
    i["effort"] = nullptr;
    r["identity"] = i;
    json w = json::object();
    w["suite"] = suite;
    w["case_id"] = j.item;
    w["prompt_bytes"] = j.prompt_bytes;
    w["prompt_tokens"] = (uint64_t) j.ids.size();
    w["output_tokens"] = output_tokens;
    r["workload"] = w;
    json ph = json::array();
    for (const auto & p : phases) {
        json e = json::object();
        e["phase"] = p.first;
        e["ms"] = p.second;
        ph.push_back(e);
    }
    r["phases"] = ph;
    json m = json::object();
    m["ledger"] = json::array();
    m["device_peak_bytes"] = nullptr;
    m["host_rss_bytes"] = nullptr;
    r["memory"] = m;
    r["spec"] = nullptr;
    r["quality"] = quality;
    return r;
}

void process(llama_context * ctx, common_batch & b, const std::string & item) {
    const int32_t rc = llama_process(ctx, LLAMA_PROCESS_TYPE_DECODE, b.get());
    if (rc != 0) {
        throw fail(item + ": llama_process returned " + std::to_string(rc));
    }
}

double ms_since(std::chrono::steady_clock::time_point t) {
    return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t).count();
}

int run(int argc, char ** argv) {
    if (argc != 5 || std::string(argv[1]) != "xm-score") {
        std::fprintf(stderr, "usage: %s xm-score MODEL JOBS OUT\n", argv[0]);
        return 2;
    }
    const std::string model_path = argv[2], jobs_path = argv[3], out_path = argv[4];
    for (char ** e = environ; *e != nullptr; ++e) {
        const std::string kv = *e;
        if (kv.rfind("LLAMA_ARG_", 0) == 0 || kv.rfind("GGML_", 0) == 0) {
            throw fail("unset " + kv.substr(0, kv.find('=')) + ": engine options come only from XM_LLAMA_ARGS");
        }
    }
    const identity id{env_str("XM_ENGINE_COMMIT"), env_str("XM_BINARY_SHA256"), env_str("XM_MODEL_ID"),
                      env_str("XM_ASSET_SHA256"), env_str("XM_PROFILE"), env_str("XM_TOKENIZER_SHA256")};
    std::string bad;
    if (!is_hex(id.commit, 7, 40)) {
        bad += " engine_commit";
    }
    for (const auto & [k, v] : {std::pair<const char *, const std::string *>{"binary_sha256", &id.binary},
                                {"asset_manifest_sha256", &id.asset}, {"tokenizer_sha256", &id.tokenizer}}) {
        if (!is_hex(*v, 64, 64)) {
            bad += std::string(" ") + k;
        }
    }
    if (id.model.find_first_not_of(" \t") == std::string::npos) {
        bad += " model_id";
    }
    if (id.profile.find_first_not_of(" \t") == std::string::npos) {
        bad += " numerics_profile";
    }
    if (!bad.empty()) {
        throw fail("incomplete identity:" + bad);
    }
    std::vector<job> jobs = read_jobs(jobs_path);
    size_t cap = 1;
    for (const auto & j : jobs) {
        cap = std::max(cap, j.ids.size() + j.decode + 1);
    }
    cap = (cap + 255) / 256 * 256;
    if (cap > (size_t) INT32_MAX) {
        throw fail("capacity " + std::to_string(cap));
    }

    std::vector<std::string> words = {argv[0], "-m", model_path};
    std::istringstream extra(env_str("XM_LLAMA_ARGS"));
    for (std::string w; extra >> w;) {
        if (w == "-m" || w == "--model" || w == "-c" || w == "--ctx-size" || w == "-fit" || w == "--fit" || w == "-np" || w == "--parallel") {
            throw fail("XM_LLAMA_ARGS: " + w + " is set by the scorer");
        }
        words.push_back(w);
    }
    std::vector<char *> av;
    for (auto & w : words) {
        av.push_back(w.data());
    }
    av.push_back(nullptr);
    common_params params;
    common_init();
    if (!common_params_parse((int) words.size(), av.data(), params, LLAMA_EXAMPLE_PERPLEXITY)) {
        return 2;
    }
    params.n_ctx = (int32_t) cap;
    params.n_parallel = 1;
    params.fit_params = false;
    params.n_batch = std::min(params.n_batch, params.n_ctx);
    params.n_ubatch = std::min(params.n_ubatch, params.n_batch);

    llama_backend_init();
    llama_numa_init(params.numa);
    common_init_result_ptr init = common_init_from_params(params);
    llama_model * model = init->model();
    llama_context * ctx = init->context();
    if (model == nullptr || ctx == nullptr) {
        throw fail("cannot load the model or create the context");
    }
    const int32_t n_vocab = llama_vocab_n_tokens(llama_model_get_vocab(model));
    std::fprintf(stderr, "xm-llama-score: n_ctx %u n_batch %d n_ubatch %d n_vocab %d args [%s]\n%s\n", llama_n_ctx(ctx), params.n_batch,
                 params.n_ubatch, n_vocab, env_str("XM_LLAMA_ARGS").c_str(), common_params_get_system_info(params).c_str());

    std::ofstream out(out_path, std::ios::trunc);
    if (!out) {
        throw fail(out_path + ": cannot create");
    }
    common_batch batch(ctx);
    const int32_t nb = params.n_batch;
    const unsigned nth = std::max(1u, std::min(16u, std::thread::hardware_concurrency() / 2));
    const auto t_all = std::chrono::steady_clock::now();
    for (size_t n = 0; n < jobs.size(); ++n) {
        const job & j = jobs[n];
        for (llama_token t : j.ids) {
            if (t >= n_vocab) {
                throw fail(j.item + ": token id " + std::to_string(t) + " outside the vocabulary");
            }
        }
        llama_memory_clear(llama_get_memory(ctx), true);
        const int32_t len = (int32_t) j.ids.size();
        json row = j.row;
        json r;
        if (j.e3) {
            const auto t0 = std::chrono::steady_clock::now();
            int32_t last = 0;
            for (int32_t s = 0; s < len; s += nb) {
                const int32_t e = std::min(len, s + nb);
                batch.clear();
                for (int32_t p = s; p < e; ++p) {
                    last = batch.add(j.ids[p], p, 0, p == len - 1);
                }
                process(ctx, batch, j.item);
            }
            llama_token next = argmax(llama_get_logits_ith(ctx, last), n_vocab, j.item);
            const double tp = ms_since(t0);
            std::vector<llama_token> ids = {next};
            const auto t1 = std::chrono::steady_clock::now();
            for (size_t i = 1; i < j.decode; ++i) {
                batch.clear();
                const int32_t bi = batch.add(next, len + (int32_t) i - 1, 0, true);
                process(ctx, batch, j.item);
                next = argmax(llama_get_logits_ith(ctx, bi), n_vocab, j.item);
                ids.push_back(next);
            }
            const double td = ms_since(t1);
            row["output_ids"] = ids;
            r = receipt(id, "xm-e3", j, j.decode, {{"prefill", tp}, {"ttft", tp}, {"decode", td}}, nullptr);
        } else {
            // positions first-1 .. len-2 give the logits for ids[first .. len-1]; the last token is never an input
            std::vector<double> nll(len - j.first, -1.0);
            std::vector<char> ok(nll.size(), 0);
            double t_fwd = 0.0, t_nll = 0.0;
            for (int32_t s = 0; s < len - 1; s += nb) {
                const int32_t e = std::min(len - 1, s + nb);
                batch.clear();
                std::vector<std::pair<int32_t, int32_t>> outs;  // (batch index, k)
                for (int32_t p = s; p < e; ++p) {
                    const bool o = p >= (int32_t) j.first - 1;
                    const int32_t bi = batch.add(j.ids[p], p, 0, o);
                    if (o) {
                        outs.emplace_back(bi, p + 1);
                    }
                }
                const auto ta = std::chrono::steady_clock::now();
                process(ctx, batch, j.item);
                llama_synchronize(ctx);
                t_fwd += ms_since(ta);
                if (outs.empty()) {
                    continue;
                }
                const auto tb = std::chrono::steady_clock::now();
                std::vector<const float *> rows(outs.size());
                for (size_t q = 0; q < outs.size(); ++q) {
                    rows[q] = llama_get_logits_ith(ctx, outs[q].first);
                    if (rows[q] == nullptr) {
                        throw fail(j.item + ": no logits at position " + std::to_string(outs[q].second - 1));
                    }
                }
                std::vector<std::thread> th;
                for (unsigned w = 0; w < nth; ++w) {
                    th.emplace_back([&, w] {
                        for (size_t q = w; q < outs.size(); q += nth) {
                            const size_t k = (size_t) outs[q].second;
                            ok[k - j.first] = token_nll(rows[q], n_vocab, j.ids[k], nll[k - j.first]) ? 1 : 0;
                        }
                    });
                }
                for (auto & t : th) {
                    t.join();
                }
                t_nll += ms_since(tb);
            }
            double sum = 0.0;
            for (size_t q = 0; q < nll.size(); ++q) {
                if (!ok[q]) {
                    throw fail(j.item + ": token " + std::to_string(j.first + q) + " (id " + std::to_string(j.ids[j.first + q]) +
                               "): non-finite logits or id outside the vocabulary");
                }
                sum += nll[q];
            }
            json q = json::object();
            q["nll_nats"] = sum;
            q["scored_tokens"] = (uint64_t) nll.size();
            q["scored_bytes"] = j.scored_bytes;
            q["bits_per_byte"] = j.scored_bytes > 0 ? json(sum / std::log(2.0) / (double) j.scored_bytes) : json(nullptr);
            row["token_nll"] = nll;
            r = receipt(id, "xm-e1", j, 0, {{"prefill", t_fwd}, {"score", t_nll}}, q);
        }
        row["receipt"] = r;
        out << row.dump() << '\n';
        if (!out) {
            throw fail(out_path + ": write failed");
        }
        std::fprintf(stderr, "xm-score %zu/%zu %s (%.0f s)\n", n + 1, jobs.size(), j.item.c_str(), ms_since(t_all) / 1e3);
    }
    out.flush();
    if (!out) {
        throw fail(out_path + ": write failed");
    }
    llama_backend_free();
    return 0;
}

}  // namespace

int main(int argc, char ** argv) {
    std::setlocale(LC_NUMERIC, "C");
    try {
        return run(argc, argv);
    } catch (const std::exception & e) {
        std::fprintf(stderr, "xm-llama-score: %s\n", e.what());
        return 1;
    }
}
