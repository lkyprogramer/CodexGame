// SPDX-License-Identifier: Apache-2.0
// tok MODEL.gguf TEXTFILE OUT : llama.cpp's tokens of a file as little-endian u32 (special tokens are parsed). Without OUT: the chat template.
#include "llama.h"
#include <cstdio>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>
int main(int c, char ** v) {
    llama_backend_init();
    auto p = llama_model_default_params(); p.vocab_only = true;
    llama_model * m = llama_model_load_from_file(v[1], p);
    if (!m) return 1;
    if (c < 4) { const char * t = llama_model_chat_template(m, nullptr); puts(t ? t : "none"); return 0; }
    if (std::string(v[2]) == "-d") { // tok MODEL -d TOKENS : the text
        std::ifstream f(v[3], std::ios::binary); llama_token t; char b[512];
        while (f.read((char *) &t, 4)) { const int n = llama_token_to_piece(llama_model_get_vocab(m), t, b, sizeof b, 0, true); if (n > 0) fwrite(b, 1, n, stdout); }
        return 0;
    }
    std::ifstream f(v[2], std::ios::binary);
    std::string s((std::istreambuf_iterator<char>(f)), {});
    std::vector<llama_token> t(s.size() + 16);
    const int n = llama_tokenize(llama_model_get_vocab(m), s.data(), (int) s.size(), t.data(), (int) t.size(), false, true);
    if (n < 0) return 2;
    FILE * o = fopen(v[3], "wb"); fwrite(t.data(), 4, n, o); fclose(o);
    printf("%d tokens of %zu bytes\n", n, s.size());
}
