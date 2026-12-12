// @sdlc-harness/code-intel-mcp: the code graph store (SDD §4, SDD 05 §3–§5). The deterministic extractors, graph.sqlite
// and its JSONL export; the MCP server over it follows (M11-graph-mcp).
export const PACKAGE_NAME = "@sdlc-harness/code-intel-mcp";

export * from "./types.js";
export { GRAMMAR_SOURCES, LANGS, languageOf } from "./grammars.js";
export { extractFile, type FileFacts, type Ref } from "./extract/index.js";
export { scanDdl, scanSql } from "./extract/sql.js";
export { scanInjection } from "./extract/injection.js";
export { GraphStore, SCHEMA_VERSION, words, type FileRow } from "./graph.js";
export {
  EXTRACTOR_VERSION,
  RE_DIR,
  extract,
  graphPath,
  jsonlPath,
  openGraph,
  type RunResult,
} from "./pipeline.js";
export {
  findModules,
  GENERATED_REASON,
  HARNESS_PATHS,
  listPaths,
  moduleIndex,
  type Module,
  type Skipped,
} from "./repo.js";
export { CiteError, cite, formatCitation, parseCitation, type Citation } from "./cite.js";
export { SAFE_GIT } from "./repo.js";
export { history, type History, type HistoryOptions } from "./history.js";
export { runHistory, runInventory, writeHistory, type Inventory } from "./inventory.js";
export {
  computeDeps,
  decomposition,
  pathMatches,
  runDeps,
  type Decomposition,
  type Deps,
  type ModuleEdge,
} from "./deps.js";
export { libraries, type Library } from "./manifests.js";
export {
  callTool,
  createServer,
  LIMITS,
  SERVER_INFO,
  TOOLS,
  type ServerOptions,
} from "./server/index.js";
export { MAX_BODY_BYTES, startHttp, type HttpOptions, type HttpServer } from "./server/http.js";
export { PRODUCT_BYTES, ProductError, readProduct } from "./products.js";
export {
  REGISTER,
  confirmRules,
  readRegister,
  ruleCandidates,
  runRuleCandidates,
  sourceProblem,
  validateRegister,
  type Candidates,
  type Inconsistency,
  type Register,
  type Rule,
  type RuleCandidate,
} from "./rules.js";
export { checkCitations, collectCitations, type CitationReport, type Cited } from "./citations.js";
export { runCoverage, type Coverage } from "./coverage.js";
export { mxfile, type Box, type Link } from "./drawio.js";
export { depsDiagrams } from "./deps.js";
export {
  enrichLibraries,
  manifestsSha256,
  scanDependencies,
  scanStatus,
  type Enrichment,
  type LibraryRow,
  type ScanStatus,
} from "./sbom.js";
export { uiCapture, uiCatalogue, uiInventory, type UiInventory, type UiScreen } from "./ui.js";
export {
  plainFile,
  readJsonFile,
  safeDir,
  safeRemove,
  safeWrite,
  writeProduct,
} from "./products.js";
export { covered, MAX_RULES, reviewRules, smeProblems, type Confirmation } from "./rules.js";
export { MAX_PER_DOCUMENT, MAX_SAMPLE } from "./citations.js";
