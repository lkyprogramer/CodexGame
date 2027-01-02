// Writes NemoChonk activations of llama.cpp for the reference tests in astral-model (nemochonk/ref_weights/tests.rs).
// acts MODEL TEXTFILE N_TOKENS KEEP N_THREADS OUT: streams and routes of the last KEEP tokens; for N > KEEP also the sparse blocks' inputs of all tokens.
#include "llama.h"
#include "ggml.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <map>
#include <sstream>
#include <string>
#include <vector>
struct T { uint32_t ne[4] = {1, 1, 1, 1}; std::vector<uint32_t> d; };
static std::map<std::string, T> out;
static int keep, total;
static bool last; // the batch that holds the kept tokens
static void die(const std::string & m) { fprintf(stderr, "%s\n", m.c_str()); exit(1); }
static bool starts(const char * s, const char * p) { return strncmp(s, p, strlen(p)) == 0; }
// Appends the rows of the last `n` of `count` tokens; `ne0` values a token, strides from the tensor.
static void add(const std::string & name, const ggml_tensor * t, int dim, int64_t n) {
    if (t->type != GGML_TYPE_F32 && t->type != GGML_TYPE_I32) die(name + ": type");
    for (int i = 0; i < 4; ++i) if (i != 0 && i != dim && t->ne[i] != 1) die(name + ": shape");
    const int64_t count = t->ne[dim]; if (count < n) die(name + ": tokens");
    T & o = out[name]; o.ne[0] = t->ne[0]; if (o.d.empty()) o.ne[1] = 0; o.ne[1] += n;
    for (int64_t r = count - n; r < count; ++r) for (int64_t i = 0; i < t->ne[0]; ++i)
        o.d.push_back(*(const uint32_t *) ((const char *) t->data + r * t->nb[dim] + i * t->nb[0]));
}
static bool cb(struct ggml_tensor * t, bool ask, void *) {
    const char * n = t->name;
    const bool norm = starts(n, "attn_norm-"), lout = starts(n, "l_out-"), up = starts(n, "ffn_moe_up-"), top = starts(n, "indexer_top_k-"), res = !strcmp(n, "result_norm");
    const bool want = (norm && total > keep) || (last && (lout || up || top || res));
    if (ask || !want) return want;
    if (norm) add(n, t, 1, t->ne[1]);
    else if (lout) { // {streams, hidden * tokens}
        if (t->type != GGML_TYPE_F32 || t->ne[2] != 1 || !ggml_is_contiguous(t)) die("l_out: shape");
        const int64_t per = 3 * 3072, have = ggml_nelements(t); if (have % per || have < per * keep) die("l_out: size");
        T & o = out[n]; o.ne[0] = per; o.ne[1] = keep; const uint32_t * p = (const uint32_t *) t->data + have - per * keep; o.d.assign(p, p + per * keep);
    } else if (up) {
        if (t->op != GGML_OP_MUL_MAT_ID) die("ffn_moe_up is not MUL_MAT_ID");
        add(std::string("routes-") + (n + 11), t->src[2], 1, keep);
    } else if (top) add(n, t, t->ne[1] > 1 ? 1 : 2, keep);
    else add(n, t, 1, 1);
    return true;
}
int main(int argc, char ** argv) {
    if (argc < 7) return 2;
    std::ifstream f(argv[2]); std::stringstream ss; ss << f.rdbuf(); const std::string text = ss.str();
    total = atoi(argv[3]); keep = atoi(argv[4]); const int th = atoi(argv[5]), ub = 256;
    llama_backend_init();
    auto mp = llama_model_default_params(); mp.n_gpu_layers = 0;
    llama_model * m = llama_model_load_from_file(argv[1], mp); if (!m) return 1;
    std::vector<llama_token> tok(text.size() + 16);
    const int n = llama_tokenize(llama_model_get_vocab(m), text.c_str(), (int) text.size(), tok.data(), (int) tok.size(), true, false);
    if (n < total) die("text too short");
    auto cp = llama_context_default_params(); cp.n_ctx = total + 64; cp.n_batch = cp.n_ubatch = ub; cp.n_threads = cp.n_threads_batch = th; cp.cb_eval = cb;
    llama_context * c = llama_init_from_model(m, cp); if (!c) return 1;
    for (int i = 0; i < total - keep; ) { const int k = std::min(ub, total - keep - i); if (llama_decode(c, llama_batch_get_one(tok.data() + i, k))) return 1; i += k; }
    last = true;
    if (keep > ub || llama_decode(c, llama_batch_get_one(tok.data() + total - keep, keep))) return 1;
    T & k = out["tokens"]; k.ne[0] = keep; k.d.assign(tok.begin() + total - keep, tok.begin() + total);
    FILE * o = fopen(argv[6], "wb"); if (!o) die("output");
    for (auto & [name, t] : out) {
        uint64_t e = 1; for (uint32_t v : t.ne) e *= v; if (e != t.d.size()) die(name + ": count");
        const uint32_t len = name.size(); char pad[64] = {0}; if (len >= sizeof pad) die("name"); memcpy(pad, name.data(), len);
        fwrite(&len, 4, 1, o); fwrite(pad, 1, (len + 3) / 4 * 4, o); fwrite(t.ne, 4, 4, o); fwrite(t.d.data(), 4, t.d.size(), o);
    }
    fclose(o); printf("%zu tensors, %d tokens, kept %d\n", out.size(), total, keep);
}
