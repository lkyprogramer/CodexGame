// Gives every bash call without a timeout a default of 600 s; a timeout set by the model is kept.
// PI_BASH_DEFAULT_TIMEOUT (seconds) overrides the default.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const fromEnv = Number(process.env.PI_BASH_DEFAULT_TIMEOUT);
const DEFAULT_TIMEOUT_S = fromEnv > 0 ? fromEnv : 600;

export default function (pi: ExtensionAPI) {
	pi.on("tool_call", (event) => {
		if (event.toolName !== "bash") return;
		const input = event.input as { command: string; timeout?: number };
		input.timeout ??= DEFAULT_TIMEOUT_S;
	});
}
