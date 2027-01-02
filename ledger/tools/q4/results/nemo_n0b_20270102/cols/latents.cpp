// Writes the inputs and routes of NemoChonk's routed experts for a text (llama.cpp graph), for expert_bench --replay.
// latents MODEL TEXTFILE N_TOKENS N_THREADS OUT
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
struct L { std::vector<float> x; std::vector<int32_t> id; int64_t k = 0, used = 0; };
static std::map<int, L> ls;
static void die(const char * m) { fprintf(stderr, "%s\n", m); exit(1); }
static bool cb(struct ggml_tensor * t, bool ask, void *) {
    if (strncmp(t->name, "ffn_moe_up-", 11) != 0) return false;
    if (ask) return true;
    if (t->op != GGML_OP_MUL_MAT_ID) die("ffn_moe_up is not MUL_MAT_ID");
    const ggml_tensor * x = t->src[1], * id = t->src[2];
    if (x->type != GGML_TYPE_F32 || id->type != GGML_TYPE_I32 || x->ne[1] != 1 || x->ne[2] != id->ne[1]) die("unexpected shapes");
    L & l = ls[atoi(t->name + 11)]; l.k = x->ne[0]; l.used = id->ne[0];
    for (int64_t r = 0; r < x->ne[2]; ++r) {
        const float * p = (const float *) ((const char *) x->data + r * x->nb[2]); l.x.insert(l.x.end(), p, p + l.k);
        for (int64_t i = 0; i < l.used; ++i) l.id.push_back(*(const int32_t *) ((const char *) id->data + r * id->nb[1] + i * id->nb[0]));
    }
    return true;
}
int main(int argc, char ** argv) {
    if (argc < 6) return 2;
    std::ifstream f(argv[2]); std::stringstream ss; ss << f.rdbuf(); const std::string text = ss.str();
    const int want = atoi(argv[3]), th = atoi(argv[4]);
    llama_backend_init();
    auto mp = llama_model_default_params(); mp.n_gpu_layers = 0;
    llama_model * m = llama_model_load_from_file(argv[1], mp); if (!m) return 1;
    std::vector<llama_token> tok(text.size() + 16);
    const int n = llama_tokenize(llama_model_get_vocab(m), text.c_str(), (int) text.size(), tok.data(), (int) tok.size(), true, false);
    if (n < 512 + want) die("text too short");
    auto cp = llama_context_default_params(); cp.n_ctx = 512 + want + 64; cp.n_batch = cp.n_ubatch = 256; cp.n_threads = cp.n_threads_batch = th; cp.cb_eval = cb;
    llama_context * c = llama_init_from_model(m, cp); if (!c) return 1;
    for (int i = 0; i < 512; i += 256) if (llama_decode(c, llama_batch_get_one(tok.data() + i, 256))) return 1;
    ls.clear(); // the tokens after a context of 512
    if (want > 256 || llama_decode(c, llama_batch_get_one(tok.data() + 512, want))) return 1;
    if (ls.empty()) die("no tensor seen");
    FILE * o = fopen(argv[5], "wb"); if (!o) die("output");
    const uint32_t h[4] = {(uint32_t) ls.size(), (uint32_t) want, (uint32_t) ls.begin()->second.used, (uint32_t) ls.begin()->second.k};
    fwrite(h, 4, 4, o);
    for (auto & [i, l] : ls) {
        if (l.k != h[3] || l.used != h[2] || l.x.size() != (size_t) want * l.k || l.id.size() != (size_t) want * l.used) die("layers differ");
        fwrite(l.x.data(), 4, l.x.size(), o); fwrite(l.id.data(), 4, l.id.size(), o);
    }
    fclose(o); printf("layers %u tokens %u used %u dim %u\n", h[0], h[1], h[2], h[3]);
}
