"""v3.0.484: adds parser cases for tool arguments that are not valid JSON to llama.cpp's tests/test-chat.cpp"""
import sys
p = sys.argv[1] + "/tests/test-chat.cpp"; s = open(p).read()
a = "        // Parallel calls, one message per call\n        tst.test(\" to=special_function<|message|>\" + call_markup + \"<|eom|>\"\n"
assert s.count(a) == 1
new = '''        // Arguments that are not valid JSON reach the client as written
        {
            const std::string bad = R"([{"oldText": "a rel>;".replace(" rel>","}>"), "newText": "b"}])"; // seen in a real run
            common_chat_templates_inputs in; common_chat_msg u; u.role = "user"; u.content = "hi"; in.messages = { u };
            in.tools = { { "edit", "", R"({"type":"object","required":["path","edits"],"properties":{"path":{"type":"string"},"edits":{"type":"array","items":{"type":"object"}}}})" } };
            in.reasoning_format = COMMON_REASONING_FORMAT_AUTO;
            auto tm = read_templates("models/templates/muse-glimmer.jinja");
            common_chat_templates_set_specials(tm.get(), common_peg_tokens{ { "<|start|>", "<|message|>", "<|eom|>" } });
            auto pr = common_chat_templates_apply(tm.get(), in); common_chat_parser_params pp(pr); pp.parser.load(pr.parser);
            auto msg = common_chat_parse(common_chat_input(std::string(" to=edit<|message|><atem:function_calls>\\n<atem:invoke name=\\"edit\\">\\n<atem:parameter name=\\"path\\">a.txt</atem:parameter>\\n<atem:parameter name=\\"edits\\">") + bad + "</atem:parameter>\\n</atem:invoke>\\n</atem:function_calls>"), false, pp);
            printf("BAD_JSON calls=%zu args=%s\\n", msg.tool_calls.size(), msg.tool_calls.empty() ? "-" : msg.tool_calls[0].arguments.c_str());
            if (msg.tool_calls.size() != 1 || msg.tool_calls[0].name != "edit") { throw std::runtime_error("invalid JSON arguments lost the call"); }
        }

'''
open(p, "w").write(s.replace(a, new + a)); print("test added")
