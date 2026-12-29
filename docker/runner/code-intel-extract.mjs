// code-intel-extract: builds <root>/.harness/re/graph.sqlite for the code-intel MCP server (SDD §6.8), what
// `harness re extract` does in sdlc-harness. The root is the argument, else the current directory (the worktree).
import { extract } from "/opt/code-intel/dist/index.js";

const result = await extract(process.argv[2] ?? process.cwd(), { full: true });
console.log(JSON.stringify({ files: result.files ?? null }));
