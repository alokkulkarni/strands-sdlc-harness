// Vitest setup file (first in each package's setupFiles): each test file runs in a temp root of its own (TMPDIR),
// removed after the file's tests. Entered at load time, so the other setup files' temp dirs land inside it too.
// The removal gets two minutes: a cli file's scratch repositories can take longer than vitest's 10 s hook default to
// delete on a loaded machine, and a slow delete must not fail a file whose tests passed.
import { afterAll } from "vitest";
import { enterTmpRoot } from "./tmp-root.mjs";

afterAll(enterTmpRoot("vitest-"), 120_000);
