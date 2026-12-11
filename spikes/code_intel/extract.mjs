// Builds <root>/.harness/re/graph.sqlite (what `harness re extract` does in sdlc-harness).
import { extract } from "/opt/code-intel/dist/index.js";
const r = await extract(process.argv[2] ?? process.cwd(), { full: true });
console.log(JSON.stringify({ files: r.files ?? null }));
