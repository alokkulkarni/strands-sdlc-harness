// The SQL scanner (SDD 05 §3; built in TypeScript instead of sqlglot, docs/spikes/M11.md): tables read and written,
// CREATE TABLE definitions with their columns, line offsets for citations.
import { describe, expect, it } from "vitest";
import { looksLikeSql, scanDdl, scanSql } from "../src/extract/sql.js";

const uses = (sql: string): string[] => scanSql(sql).map((u) => `${u.op} ${u.table} +${u.line}`);

describe("scanSql", () => {
  it("reads FROM and JOIN tables, a comma list, schemas and quoted names", () => {
    expect(uses("SELECT a FROM orders o JOIN customers c ON o.c = c.id")).toEqual([
      "READS orders +0",
      "READS customers +0",
    ]);
    expect(uses('select * from "Sales"."Orders", items i, `Stock`')).toEqual([
      "READS sales.orders +0",
      "READS items +0",
      "READS stock +0",
    ]);
    expect(uses("SELECT x\nFROM\n  [dbo].[Accounts]")).toEqual(["READS dbo.accounts +2"]);
  });

  it("writes INSERT, UPDATE, DELETE, MERGE, TRUNCATE and REPLACE targets", () => {
    expect(uses("INSERT INTO orders (a) SELECT a FROM staging")).toEqual([
      "WRITES orders +0",
      "READS staging +0",
    ]);
    expect(uses("UPDATE accounts SET balance = 0")).toEqual(["WRITES accounts +0"]);
    expect(uses("DELETE FROM sessions WHERE stale")).toEqual(["WRITES sessions +0"]);
    expect(uses("MERGE INTO target t USING source s ON t.id = s.id")).toEqual([
      "WRITES target +0",
      "READS source +0",
    ]);
    expect(uses("TRUNCATE TABLE audit")).toEqual(["WRITES audit +0"]);
    expect(uses("REPLACE INTO kv VALUES (1)")).toEqual(["WRITES kv +0"]);
  });

  it("skips subqueries, CTE names, placeholders, comments, string contents and FOR UPDATE", () => {
    expect(uses("WITH recent AS (SELECT * FROM orders) SELECT * FROM recent")).toEqual([
      "READS orders +0",
    ]);
    expect(uses("SELECT * FROM (SELECT 1) x")).toEqual([]);
    expect(uses("SELECT * FROM {} WHERE a = 1")).toEqual([]);
    expect(uses("-- FROM ghosts\nSELECT 'FROM nowhere' FROM real /* JOIN hidden */")).toEqual([
      "READS real +1",
    ]);
    expect(uses("SELECT * FROM accounts FOR UPDATE")).toEqual(["READS accounts +0"]);
    expect(uses("SELECT '--' AS dashes FROM real")).toEqual(["READS real +0"]); // -- inside a string is not a comment
    expect(uses("INSERT INTO t VALUES (1) ON CONFLICT DO UPDATE SET a = 1")).toEqual([
      "WRITES t +0",
    ]);
  });

  it("recognises SQL in a string", () => {
    expect(looksLikeSql("SELECT id FROM account WHERE id = :id")).toBe(true);
    expect(looksLikeSql("  update x set y = 1")).toBe(true);
    expect(looksLikeSql("Select a product from the list")).toBe(true); // English that reads as SQL: scanned, harmless
    expect(looksLikeSql("selected items")).toBe(false);
    expect(looksLikeSql("/api/accounts")).toBe(false);
  });
});

describe("scanDdl", () => {
  it("finds CREATE TABLE with its columns, skipping constraints", () => {
    const sql = [
      "-- schema",
      "CREATE TABLE IF NOT EXISTS account (",
      "  id BIGINT PRIMARY KEY,",
      "  balance NUMERIC(19, 2) NOT NULL,",
      "  CONSTRAINT positive CHECK (balance >= 0),",
      "  PRIMARY KEY (id)",
      ");",
      "create temporary table tmp (x int);",
    ].join("\n");
    expect(scanDdl(sql)).toEqual([
      {
        table: "account",
        columns: [
          { name: "id", line: 2 },
          { name: "balance", line: 3 },
        ],
        line: 1,
        endLine: 6,
      },
      { table: "tmp", columns: [{ name: "x", line: 7 }], line: 7, endLine: 7 },
    ]);
  });

  it("ignores a CREATE TABLE without a column list", () => {
    expect(scanDdl("CREATE TABLE copy AS SELECT * FROM t")).toEqual([]);
    expect(scanDdl("CREATE TABLE totals AS SELECT count(*) AS n FROM t")).toEqual([]);
    expect(scanDdl("CREATE TABLE")).toEqual([]);
  });
});
