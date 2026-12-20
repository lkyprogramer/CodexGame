"""v3.0.484: patches llama.cpp 3e09b63 for Glimmer. usage: patch_llama.py <source dir>
1. tool arguments that are not valid JSON go to the client as written (the grammar stays strict) instead of failing the whole reply with a 500
2. PR 33379: the sampler is cloned only when a checkpoint can be restored, and a restore keeps the rejection rng"""
import sys
r = sys.argv[1]
def sub(f, pairs):
    s = open(r + "/" + f).read()
    for a, b in pairs:
        assert s.count(a) == 1, (f, s.count(a), a[:70]); s = s.replace(a, b)
    open(r + "/" + f, "w").write(s)
sub("common/parsers/muse-glimmer.cpp", [
    ("    data.parser = build_chat_peg_parser(inputs.specials, [&](common_chat_peg_builder & p) {", "    auto build_parser = [&](bool strict) { return build_chat_peg_parser(inputs.specials, [&, strict](common_chat_peg_builder & p) {"),
    ("                    } else {\n                        value_parser = p.tool_arg_json_value(\n", "                    } else if (!strict) {\n                        // not checked here: the client reports invalid arguments to the model, which can then repeat the call\n                        value_parser = p.tool_arg_json_value(p.until(\"</atem:parameter>\")) + p.tool_arg_close(p.literal(\"</atem:parameter>\"));\n                    } else {\n                        value_parser = p.tool_arg_json_value(\n"),
    ("        return p.zero_or_more(start + analysis) + start + final_msg;\n    });\n", "        return p.zero_or_more(start + analysis) + start + final_msg;\n    }); };\n    data.parser = build_parser(false);\n"),
    ("            data.parser.build_grammar(builder);\n", "            build_parser(true).build_grammar(builder);\n")])
sub("common/sampling.cpp", [("    dst->rng        = src->rng;\n", "")])
ck = """                // the recurrent snapshots are only guaranteed for batches of up to n_rs_seq + 1 tokens, so a longer draft uses its checkpoint
                const bool use_ckpt_tgt =
                    ctx_tgt_seq_rm_type == COMMON_CONTEXT_SEQ_RM_TYPE_FULL ||
                    (ctx_tgt_seq_rm_type == COMMON_CONTEXT_SEQ_RM_TYPE_RS && n_draft > llama_n_rs_seq(ctx_tgt));

"""
cl = "                common_sampler_ptr smpl_save(common_sampler_clone(slot.smpl.get()));\n\n                GGML_ASSERT(spec_i_batch.size() == n_draft + 1);"
sub("tools/server/server-context.cpp", [(ck, ""), (cl, ck + cl.replace("common_sampler_clone(slot.smpl.get())", "use_ckpt_tgt ? common_sampler_clone(slot.smpl.get()) : nullptr"))])
print("patched")
