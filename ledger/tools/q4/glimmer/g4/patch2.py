"""v3.0.484, second parser patch on top of patch_llama.py. usage: patch2.py <llama.cpp source dir>
Reading only (the grammar stays strict): a call cut off by the end of the turn, a parameter or a tool the request does not declare go to the client, which answers the model with an error. Before, each ended the whole run with a 500."""
import sys
r = sys.argv[1]; f = r + "/common/parsers/muse-glimmer.cpp"; s = open(f).read()
def sub(a, b):
    global s
    assert s.count(a) == 1, (s.count(a), a[:90]); s = s.replace(a, b)
sub('#include "parsers.h"\n', '#include "parsers.h"\n\n#include "log.h"\n')
sub('''            auto tool_choice = p.choice();
''', '''            // reading only: a value ends at its closing tag, or at the end of the turn when the model left the tags out. The end of
            // the turn is matched as a token, so the same text inside a value does not end it
            auto eot         = p.token("<|eot|>");
            auto arg_end     = p.literal("</atem:parameter>");
            auto cut         = p.peek(eot);
            auto loose_value = [&](bool is_string) {
                auto text = p.until(p.choice({ arg_end, eot }));
                return (is_string ? p.tool_arg_string_value(text) : p.tool_arg_json_value(text)) + p.tool_arg_close(p.choice({ arg_end, cut }));
            };
            auto loose_arg = p.tool_arg(p.tool_arg_open(p.literal("<atem:parameter name=\\"") + p.tool_arg_name(p.until("\\">")) + p.literal("\\">")) + loose_value(true));
            auto call_end  = p.literal("</atem:invoke>") + p.space() + p.literal("</atem:function_calls>");

            auto tool_choice = p.choice();
''')
sub('''                    if (prop.schema->may_be_string()) {
                        value_parser = string_value;
                    } else if (!strict) {
                        // not checked here: the client reports invalid arguments to the model, which can then repeat the call
                        value_parser = p.tool_arg_json_value(p.until("</atem:parameter>")) + p.tool_arg_close(p.literal("</atem:parameter>"));
                    } else {''', '''                    if (!strict) {
                        // not checked here: the client reports invalid arguments to the model, which can then repeat the call
                        value_parser = loose_value(prop.schema->may_be_string());
                    } else if (prop.schema->may_be_string()) {
                        value_parser = string_value;
                    } else {''')
sub('''                auto args = p.eps();
                if (!arg_rules.empty()) {''', '''                if (!strict) {
                    arg_rules.push_back(loose_arg);
                }
                auto args = p.eps();
                if (!arg_rules.empty()) {''')
sub('''<< p.tool_close(p.literal("</atem:invoke>") + p.space() + p.literal("</atem:function_calls>")));
''', '''<< p.tool_close(strict ? call_end : p.choice({ call_end, cut })));
''')
sub('''            auto more       = inputs.parallel_tool_calls''', '''            if (!strict) {
                LOG_DBG("%s: loose tool call reader v2\\n", __func__);
                auto known = p.choice({ p.literal("user"), p.literal("self"), p.literal("commentary") });
                auto open  = p.tool_open(start_token + p.literal("assistant to=") + p.negate(known + message) + p.tool_name(p.until(message)) + message);
                tool_choice |= open + p.rule("tool-undeclared",
                    p.literal("<atem:function_calls>") + p.space() + p.literal("<atem:invoke name=\\"") + p.until("\\">") + p.literal("\\">") + p.space()
                    << p.tool_args(p.zero_or_more(loose_arg + p.space()))
                    << p.tool_close(p.choice({ call_end, cut })));
            }

            auto more       = inputs.parallel_tool_calls''')
open(f, "w").write(s); print("patched 2")
