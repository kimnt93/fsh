// The extension with which Pi gets the tools of fsh: it takes the place of the tool server (relay.py). It passes each call to the socket of fsh, one
// after the other, and does nothing else. fsh starts Pi with `-e pi.ts --fsh-socket=<path>`.
import { createConnection } from "node:net";
import { createInterface } from "node:readline";

export default async function (pi: any) {
  pi.registerFlag("fsh-socket", { type: "string", description: "the socket of the session" });
  const given = process.argv.find((a) => a.startsWith("--fsh-socket="));
  if (!given) throw new Error("this extension is started by fsh");
  const there = createConnection(given.slice("--fsh-socket=".length));
  const waiting = new Map<number, (m: any) => void>();
  createInterface({ input: there }).on("line", (line) => {
    const m = JSON.parse(line);
    waiting.get(m.id)?.(m);
    waiting.delete(m.id);
  });
  const end = () => {
    for (const w of waiting.values()) w({ error: { message: "the session is over" } });
    waiting.clear();
  };
  there.on("error", end).on("close", end);
  let number = 0;
  const ask = (method: string, params: object): Promise<any> =>
    new Promise((answer) => {
      if (there.destroyed) return answer({ error: { message: "the session is over" } });
      waiting.set(++number, answer);
      there.write(JSON.stringify({ jsonrpc: "2.0", id: number, method, params }) + "\n");
    });
  const listed = await ask("tools/list", {});
  for (const tool of listed.result.tools) {
    pi.registerTool({
      name: `fsh_${tool.name}`,
      label: tool.name,
      description: tool.description,
      parameters: tool.inputSchema,
      executionMode: "sequential",
      async execute(_id: string, args: object) {
        const m = await ask("tools/call", { name: tool.name, arguments: args });
        return { content: [{ type: "text", text: m.result ? m.result.content[0].text : m.error.message }], details: {} };
      },
    });
  }
}
