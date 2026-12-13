#!/usr/bin/env node
// The model-tasks eval suite (M06 carry): runs evals/model-tasks/cases.json through the real server (in process)
// and scores each tasks/* alias. Against the gateway: --gateway <url> --key-env <VAR> (harness up). Without a gateway
// (no Docker), a local stand-in answers from recorded model answers (--replay answers.json) and records every request
// it has no answer for in <out>/requests.json, to be replayed on the alias's Bedrock model and run again.
// Usage: node packages/model-tasks-mcp/scripts/eval.mjs --out <dir> [--replay answers.json | --gateway URL --key-env VAR]
import { createServer as http } from "node:http";
import { mkdirSync, readFileSync, writeFileSync, existsSync } from "node:fs";
import { join, resolve } from "node:path";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { createServer } from "../dist/index.js";
import { ALIAS, byAlias, refusals, requestKey, score } from "./eval-lib.mjs";

const arg = (name) => {
  const i = process.argv.indexOf(`--${name}`);
  return i > 0 ? process.argv[i + 1] : undefined;
};
const root = resolve(import.meta.dirname, "../../..");
const out = resolve(
  arg("out") ??
    join(root, ".build-logs/evals/model-tasks", new Date().toISOString().replace(/[:.]/g, "")),
);
mkdirSync(out, { recursive: true });
const cases = JSON.parse(readFileSync(join(root, "evals/model-tasks/cases.json"), "utf8")).cases;
const only = arg("case");

let gatewayUrl = arg("gateway");
let key = gatewayUrl ? process.env[arg("key-env") ?? "GATEWAY_KEY"] : "replay";
let stop = () => {};
const wanted = [];
if (!gatewayUrl) {
  const replay = arg("replay");
  const answers = replay && existsSync(replay) ? JSON.parse(readFileSync(replay, "utf8")) : {};
  const server = http((req, res) => {
    let body = "";
    req.on("data", (c) => (body += c));
    req.on("end", () => {
      const b = JSON.parse(body || "{}");
      const k = requestKey(b);
      res.setHeader("content-type", "application/json");
      if (typeof answers[k] === "string") {
        res.end(JSON.stringify({ choices: [{ message: { content: answers[k] } }] }));
        return;
      }
      if (!wanted.some((w) => w.key === k))
        wanted.push({ key: k, model: b.model, max_tokens: b.max_tokens, messages: b.messages });
      res.statusCode = 400;
      res.end(
        JSON.stringify({
          error: { message: "no recorded answer for this request (replay it, then run again)" },
        }),
      );
    });
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  gatewayUrl = `http://127.0.0.1:${server.address().port}`;
  stop = () => server.close();
}
if (!key) throw new Error("no gateway key: --key-env names the variable that holds it");

const results = [];
for (const c of cases.filter((x) => !only || x.id === only)) {
  const [a, b] = InMemoryTransport.createLinkedPair();
  const server = createServer({
    gatewayUrl,
    gatewayKey: key,
    root,
    tags: "eval:model-tasks",
    headers: {},
    retries: 0,
    log: () => {},
  });
  await server.connect(a);
  const client = new Client({ name: "model-tasks-eval", version: "0" });
  await client.connect(b);
  const r = await client.callTool({ name: c.tool, arguments: c.args });
  const text = r.content?.[0]?.text;
  const s = r.isError ? score(c, undefined, text) : score(c, text);
  results.push({
    id: c.id,
    alias: c.args.alias ?? ALIAS[c.tool],
    ...s,
    answer: r.isError ? undefined : text,
  });
  await client.close();
}
stop();
const aliases = byAlias(results);
const refused = refusals(results);
writeFileSync(
  join(out, "results.json"),
  `${JSON.stringify({ aliases, refusals: refused, cases: results }, null, 2)}\n`,
);
if (wanted.length)
  writeFileSync(join(out, "requests.json"), `${JSON.stringify(wanted, null, 2)}\n`);
for (const r of results)
  console.log(`${r.score.toFixed(2)}  ${r.id} (${r.alias}): ${r.detail.join("; ")}`);
console.log(
  Object.entries(aliases)
    .map(([k, v]) => `${k}: ${v}`)
    .join(" · "),
);
if (Object.keys(refused).length) console.log(`content-filter refusals: ${JSON.stringify(refused)}`);
if (wanted.length)
  console.log(`${wanted.length} requests without a recorded answer: ${join(out, "requests.json")}`);
console.log(`results: ${join(out, "results.json")}`);
process.exit(Object.values(aliases).every((v) => v >= 0.8) && !wanted.length ? 0 : 1);
