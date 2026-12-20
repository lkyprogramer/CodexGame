"""v3.0.484: parser cases seen in the runs, streamed token by token like the server does. usage: add_test2.py <llama.cpp source dir>"""
import sys
p = sys.argv[1] + "/tests/test-chat.cpp"; s = open(p).read()
a = "        // Parallel calls, one message per call\n        tst.test(\" to=special_function<|message|>\" + call_markup + \"<|eom|>\"\n"
assert s.count(a) == 1
new = r'''        // Malformed calls reach the client. Not run through peg_tester: the strict grammar rejects these texts by design
        {
            auto tm = read_templates("models/templates/muse-glimmer.jinja");
            common_peg_tokens sp; llama_token id = FAKE_TEXT_TOKEN + 1;
            for (const std::string piece : { "<|start|>", "<|message|>", "<|eom|>", "<|eot|>" }) { sp.ids.emplace(piece, id); sp.tokens.emplace(id, common_peg_token{ piece, LLAMA_TOKEN_ATTR_CONTROL }); id++; }
            common_chat_templates_set_specials(tm.get(), sp);
            common_chat_templates_inputs in; common_chat_msg u; u.role = "user"; u.content = "hi"; in.messages = { u }; in.add_generation_prompt = true;
            in.tools = { { "edit", "", R"({"type":"object","required":["path","edits"],"properties":{"path":{"type":"string"},"edits":{"type":"array","items":{"type":"object"}}}})" } };
            in.reasoning_format = COMMON_REASONING_FORMAT_AUTO;
            auto check = [&](const std::string & what, const std::string & text, const std::string & name, const std::string & args, const std::string & content = "") {
                common_chat_session_params ps; ps.tokenize = [&](const std::string & t) { return fake_input(fake_tokenize(sp, t)); };
                common_chat_session ses(tm.get(), nullptr, in, ps); common_chat_msg prev; prev.role = "assistant"; std::string got_args, got_name, got_content;
                const auto toks = fake_tokenize(sp, text);
                for (size_t i = 0; i < toks.size(); i++) {
                    const common_chat_msg cur = i + 1 < toks.size() ? ses.feed(fake_input({ toks[i] })) : ses.finish(fake_input({ toks[i] }));
                    for (const auto & d : common_chat_msg_diff::compute_diffs(prev, cur)) { got_content += d.content_delta; if (!d.tool_call_delta.name.empty()) { got_name = d.tool_call_delta.name; } got_args += d.tool_call_delta.arguments; }
                    prev = cur;
                }
                printf("LOOSE %s: name=%s args=%s content=%s\n", what.c_str(), got_name.c_str(), got_args.c_str(), got_content.c_str());
                if (got_name != name || got_args != args || got_content != content || (!name.empty() && (prev.tool_calls.size() != 1 || prev.tool_calls[0].arguments != args))) { throw std::runtime_error("loose reader: " + what); }
            };
            const std::string open = " to=edit<|message|><atem:function_calls>\n<atem:invoke name=\"edit\">\n<atem:parameter name=\"path\">a.txt</atem:parameter>\n";
            const std::string close = "\n</atem:invoke>\n</atem:function_calls><|eot|>";
            check("valid", open + R"(<atem:parameter name="edits">[{"oldText": "a", "newText": "b"}]</atem:parameter>)" + close, "edit", R"({"path":"a.txt","edits":[{"oldText": "a", "newText": "b"}]})");
            check("invalid JSON", open + R"(<atem:parameter name="edits">[{"oldText": "a rel>;".replace(" rel>","}>"), "newText": "b"}]</atem:parameter>)" + close, "edit", R"({"path":"a.txt","edits":[{"oldText": "a rel>;".replace(" rel>","}>"), "newText": "b"}]})");
            check("no closing tags", open + R"(<atem:parameter name="edits">[{"oldText": "a", "newText": "b"}]<|eot|>)", "edit", R"({"path":"a.txt","edits":[{"oldText": "a", "newText": "b"}]})");
            check("undeclared parameters", open + "<atem:parameter name=\"oldText\">x \"q\"\n</atem:parameter>\n<atem:parameter name=\"newText\">y</atem:parameter>" + close, "edit", R"({"path":"a.txt","oldText":"x \"q\"\n","newText":"y"})");
            check("undeclared tool", " to=grep<|message|><atem:function_calls>\n<atem:invoke name=\"grep\">\n<atem:parameter name=\"q\">x</atem:parameter>" + close, "grep", R"({"q":"x"})");
            check("answer", " to=user<|message|>Hello <atem:invoke name=\"x\"> there<|eot|>", "", "", "Hello <atem:invoke name=\"x\"> there<|eot|>");
        }

'''
open(p, "w").write(s.replace(a, new + a)); print("tests 2 added")
