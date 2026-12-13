// cite (SDD 05 §4, §9) — the part of M11 test 4 the extractors need: a citation returns exactly the cited lines, and
// the graph's own citations support their claims, so a validator sampling them (REQ-RE-007) can tell a false one.
import { symlinkSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { beforeAll, describe, expect, it } from "vitest";
import { CiteError, cite, formatCitation, parseCitation } from "../src/cite.js";
import { extract } from "../src/pipeline.js";
import { FIXTURES, git, jsonl, put, scratch } from "./helpers.js";

let dir = "";
beforeAll(async () => {
  dir = scratch(join(FIXTURES, "java"), { git: true });
  await extract(dir);
});

describe("parseCitation", () => {
  it("reads path:L<start>-L<end> and path:L<line>", () => {
    expect(parseCitation("a/B.java:L120-L148")).toEqual({ file: "a/B.java", start: 120, end: 148 });
    expect(parseCitation(" a.ts:L7 ")).toEqual({ file: "a.ts", start: 7, end: 7 });
    expect(formatCitation({ file: "a.ts", start: 7, end: 7 })).toBe("a.ts:L7");
    expect(formatCitation({ file: "a.ts", start: 1, end: 2 })).toBe("a.ts:L1-L2");
    expect(() => parseCitation("a.ts:7")).toThrow(CiteError);
    expect(() => parseCitation("a.ts")).toThrow(/expected path:L<start>-L<end>/);
  });
});

describe("cite", () => {
  it("returns exactly the cited lines", () => {
    expect(cite(dir, parseCitation("src/main/resources/schema.sql:L1-L2"))).toEqual({
      file: "src/main/resources/schema.sql",
      start: 1,
      end: 2,
      text: "CREATE TABLE orders (\n  id BIGINT PRIMARY KEY,",
    });
    expect(cite(dir, { file: "./pom.xml", start: 13, end: 13 }).text).toBe("</project>");
  });

  it("refuses anything that is not the repository's own source, or lines that do not exist", () => {
    put(dir, ".gitignore", ".env\n*.log\n");
    writeFileSync(join(dir, "build.log"), "log\n");
    writeFileSync(join(dir, ".env"), "TOKEN=placeholder\n");
    symlinkSync(join(dir, "pom.xml"), join(dir, "link.xml"));
    writeFileSync(join(dir, "blob.bin"), Buffer.from([0, 1, 2, 10]));
    const refused: [string, RegExp][] = [
      ["/etc/passwd:L1", /not a relative path/],
      ["../x:L1", /not a relative path/],
      ["a//b:L1", /not a relative path/],
      [".git/config:L1", /never cited/],
      [".harness/re/graph.jsonl:L1", /never cited/],
      [".env:L1", /looks like a secret/], // ignored too, but the name is refused first
      ["build.log:L1", /ignored or not part of the repository/],
      ["link.xml:L1", /a symlink/],
      ["missing.txt:L1", /does not exist/],
      ["blob.bin:L1", /binary/],
      ["pom.xml:L14", /has 13 lines, the citation ends at 14/],
    ];
    for (const [c, re] of refused) expect(() => cite(dir, parseCitation(c)), c).toThrow(re);
    expect(() => cite(dir, { file: "pom.xml", start: 3, end: 2 })).toThrow(/not a range from 1/);
    expect(() => cite(dir, { file: "pom.xml", start: 0, end: 1 })).toThrow(/not a range from 1/);
  });

  it("outside a git repository, cites only what extraction would read", () => {
    const plain = scratch(join(FIXTURES, "dart"));
    expect(cite(plain, parseCitation("pubspec.yaml:L1")).text).toBe("name: orders_app");
    put(plain, "node_modules/x/index.js", "secret()\n");
    expect(() => cite(plain, parseCitation("node_modules/x/index.js:L1"))).toThrow(
      /not part of the repository/,
    );
  });

  it("every READS, WRITES, CALLS and EXPOSES row of the graph cites lines that support it", () => {
    const g = jsonl(dir).filter((r) => r.type === "edge");
    const checked = { READS: 0, WRITES: 0, CALLS: 0, EXPOSES: 0 };
    for (const e of g) {
      const s = e.source as { file: string; startLine: number; endLine: number };
      const text = cite(dir, { file: s.file, start: s.startLine, end: s.endLine }).text;
      if (e.kind === "READS" || e.kind === "WRITES") {
        expect(text.toLowerCase(), JSON.stringify(e)).toContain(String(e.to).replace("table:", ""));
        expect(text, JSON.stringify(e)).toMatch(
          e.kind === "READS" ? /SELECT|FROM|JOIN/i : /INSERT|UPDATE|DELETE/i,
        );
      } else if (e.kind === "CALLS")
        expect(text, JSON.stringify(e)).toContain(`${String(e.to).split(".").pop()}(`);
      else if (e.kind === "EXPOSES") expect(text, JSON.stringify(e)).toMatch(/@(Get|Post)Mapping/);
      else continue;
      checked[e.kind]++;
    }
    expect(checked).toEqual({ READS: 2, WRITES: 1, CALLS: 3, EXPOSES: 2 });
    // A seeded false citation: the WRITES claim pointed at find() instead of save() does not hold.
    const wrong = cite(
      dir,
      parseCitation("src/main/java/com/acme/orders/store/OrderStore.java:L4-L9"),
    ).text;
    expect(wrong).not.toMatch(/INSERT|UPDATE|DELETE/i);
  });

  it("refuses secret-looking files, with what to cite instead", () => {
    const repo = scratch(join(FIXTURES, "dart"));
    const secrets = [
      ".env.example",
      "deploy/server.pem",
      "keys/app.p12",
      "id_rsa.pub",
      ".npmrc",
      ".netrc",
      "aws/credentials",
      "config/secrets.yaml",
      "secret.json",
      ".pgpass",
      "web/.htpasswd",
      "vault.kdbx",
      "release.keystore",
      "infra/terraform.tfstate",
      "infra/terraform.tfstate.backup",
      "gcp/service-account-prod.json",
      // case variants
      ".ENV",
      "Server.PEM",
      "AWS/Credentials",
      "Secrets.yml",
      "ID_RSA",
    ];
    for (const f of secrets) put(repo, f, "placeholder\n");
    put(repo, "src/CredentialsProvider.java", "class CredentialsProvider {}\n");
    git(repo, "init", "-q", "-b", "main");
    git(repo, "add", "-A");
    for (const f of secrets)
      expect(() => cite(repo, { file: f, start: 1, end: 1 }), f).toThrow(
        `refused: ${f} looks like a secret or credential file; cite the code that reads it instead`,
      );
    expect(cite(repo, { file: "src/CredentialsProvider.java", start: 1, end: 1 }).text).toBe(
      "class CredentialsProvider {}",
    );
  });
});
