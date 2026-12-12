// Vitest globalSetup (in each package's config): the run works in a temp root of its own, removed when the run ends.
// The per-file roots (vitest-tmp-root.mjs) sit inside it, so it also takes what a file's afterAll leaves (afterAll
// does not run in a file whose tests are all skipped).
import { enterTmpRoot } from "./tmp-root.mjs";

export default function setup() {
  return enterTmpRoot("vitest-run-");
}
