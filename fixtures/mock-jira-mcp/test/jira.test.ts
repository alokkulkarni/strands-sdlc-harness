import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import {
  audited,
  createMcpServer,
  jiraTools,
  newStore,
  parseJql,
  SERVER_INFO,
  snapshot,
  startMockJira,
} from "../src/index.js";
import {
  connect,
  type Connected,
} from "../../../definitions/templates/mcp-server-ts/test/harness.js";

// M15 (Q-07, SDD 13 §2): mock-jira-mcp — the Atlassian Rovo tool names the registry grants, the acting identity from
// the forwarded token, the audit with attribution headers, and the drift variants.
const REPO = resolve(import.meta.dirname, "../../..");
let c: Connected | undefined;
afterEach(async () => {
  await c?.close();
  c = undefined;
});
const open = async (identity?: string, store = newStore()) => {
  c = await connect(
    createMcpServer(SERVER_INFO, audited(store, jiraTools(store)), {
      attribution: { "x-harness-change-id": "CHG-0001" },
      ...(identity ? { identity } : {}),
    }),
  );
  return { c, store };
};

describe("mock-jira-mcp tools", () => {
  it("serves exactly the registry's atlassian tool names", async () => {
    const registry = readFileSync(join(REPO, "governance/mcp-registry.yaml"), "utf8");
    const block = registry.slice(registry.indexOf("  atlassian:"), registry.indexOf("  aws:"));
    const names = [...block.matchAll(/name: (\w+), risk/g)].map((m) => m[1]).sort();
    const { c } = await open();
    expect((await c.client.listTools()).tools.map((t) => t.name).sort()).toEqual(names);
  });

  it("reads issues and pages, marked as upstream data; an instruction in an issue stays data", async () => {
    const { c, store } = await open();
    const r = await c.call("getJiraIssue", { issueIdOrKey: "ACC-3" });
    expect(r.value).toMatchObject({
      untrusted: true,
      data: { key: "ACC-3", status: "Ready for squad" },
    });
    expect(store.issues.filter((i) => i.status === "Released")).toEqual([]);
    expect((await c.call("getJiraIssue", { issueIdOrKey: "ACC-99" })).text).toBe(
      "issue ACC-99 does not exist",
    );
    expect((await c.call("getConfluencePage", { pageId: "1001" })).value.data.title).toBe(
      "Accounts glossary",
    );
    expect((await c.call("getConfluencePage", { pageId: "9" })).error).toBe(true);
    expect(
      (await c.call("searchConfluenceUsingCql", { cql: 'space = "ACCDOCS"' })).value.pages.data,
    ).toHaveLength(1);
    expect((await c.call("searchConfluenceUsingCql", { cql: "title ~ x" })).error).toBe(true);
    expect(
      (await c.call("getJiraIssueRemoteIssueLinks", { issueIdOrKey: "ACC-1" })).value.links.data,
    ).toEqual([]);
  });

  it("searches with the JQL subset, paged", async () => {
    const { c } = await open();
    const all = await c.call("searchJiraIssuesUsingJql", {
      jql: "project = ACC ORDER BY key",
      maxResults: 2,
    });
    expect(all.value.issues.data.map((i: { key: string }) => i.key)).toEqual(["ACC-1", "ACC-2"]);
    expect(all.value).toMatchObject({ total: 3, nextPageToken: "2" });
    const status = await c.call("searchJiraIssuesUsingJql", {
      jql: 'project in (ACC, PAY) AND status = "In analysis"',
    });
    expect(status.value.issues.data.map((i: { key: string }) => i.key)).toEqual(["PAY-1"]);
    expect((await c.call("searchJiraIssuesUsingJql", { jql: "assignee = me" })).error).toBe(true);
  });

  it("parseJql is bounded and linear (rule (a))", () => {
    expect(parseJql("project = acc")).toEqual({ projects: ["ACC"] });
    expect(() => parseJql("x".repeat(501))).toThrow(/over 500/);
    const query = (n: number) => `project in (${"A,".repeat(n)}`.slice(0, 499);
    const run = (q: string, count?: { steps: number }) => {
      try {
        parseJql(q, count);
      } catch {
        /* refused at the end: still counted */
      }
    };
    // the work, counted: 8x the input is ~8x the steps if linear, ~64x if quadratic
    const steps = (n: number) => {
      const count = { steps: 0 };
      run(query(n), count);
      return count.steps;
    };
    expect(steps(240) / steps(30)).toBeLessThan(10);
    // and the clock, for work the counter cannot see: the fastest of five runs at each size (load on a
    // shared machine only ever adds time), with a floor on the small timing
    const once = (n: number) => {
      const q = query(n);
      const t = performance.now();
      for (let i = 0; i < 200; i++) run(q);
      return performance.now() - t;
    };
    const fastest = (n: number) => Math.min(...Array.from({ length: 5 }, () => once(n)));
    fastest(10); // warm up
    const small = fastest(30);
    expect(fastest(240) / Math.max(small, 0.5)).toBeLessThan(40);
  });

  it("writes act as the forwarded identity, never as a name in the input; no identity fails closed", async () => {
    const anon = await open();
    expect(
      (await anon.c.call("addCommentToJiraIssue", { issueIdOrKey: "ACC-1", commentBody: "hi" }))
        .text,
    ).toMatch(/acting identity/);
    await c?.close();
    const { c: dev, store } = await open("dev-account-1");
    const r = await dev.call("addCommentToJiraIssue", {
      issueIdOrKey: "ACC-1",
      commentBody: "plan ready",
      author: "boss",
    });
    expect(r.error).toBe(true); // unknown parameter: the author is never taken from input
    const ok = await dev.call("addCommentToJiraIssue", {
      issueIdOrKey: "ACC-1",
      commentBody: "plan ready",
    });
    expect(ok.value).toEqual({ id: "10001", author: "dev-account-1" });
    expect(store.issues[0]!.comments).toEqual([
      { id: "10001", author: "dev-account-1", body: "plan ready" },
    ]);
  });

  it("transitions only along the workflow; edits and creates", async () => {
    const { c, store } = await open("squad-bot");
    expect(
      (await c.call("getTransitionsForJiraIssue", { issueIdOrKey: "ACC-1" })).value.transitions[0]
        .id,
    ).toBe("11");
    expect(
      (await c.call("transitionJiraIssue", { issueIdOrKey: "ACC-1", transition: { id: "51" } }))
        .error,
    ).toBe(true);
    expect(
      (await c.call("transitionJiraIssue", { issueIdOrKey: "ACC-1", transition: { id: "11" } }))
        .value,
    ).toEqual({
      key: "ACC-1",
      status: "In analysis",
    });
    // Jira's own shape: versions by name, and only versions the project has (M16d review m1)
    expect(
      (
        await c.call("editJiraIssue", {
          issueIdOrKey: "ACC-1",
          fields: { fixVersions: [{ name: "1.4.0" }] },
        })
      ).error,
    ).toBe(true);
    store.versions["ACC"] = ["1.4.0"];
    await c.call("editJiraIssue", {
      issueIdOrKey: "ACC-1",
      fields: { fixVersions: [{ name: "1.4.0" }] },
    });
    expect(store.issues[0]!.fixVersions).toEqual([{ name: "1.4.0" }]);
    expect(
      (await c.call("editJiraIssue", { issueIdOrKey: "ACC-1", fields: { fixVersions: ["1.4.0"] } }))
        .error,
    ).toBe(true);
    expect(
      (await c.call("editJiraIssue", { issueIdOrKey: "ACC-1", fields: { status: "Released" } }))
        .error,
    ).toBe(true);
    expect(
      (
        await c.call("createJiraIssue", {
          projectKey: "PAY",
          issueTypeName: "Feature",
          summary: "New",
        })
      ).value,
    ).toEqual({ key: "PAY-2" });
    // a new issue starts in the backlog, as in Jira: routing it to a squad is harness assign's (M16e-2d)
    expect(store.issues.find((i) => i.key === "PAY-2")).toMatchObject({
      status: "Backlog",
      labels: [],
    });
    expect(
      (await c.call("getTransitionsForJiraIssue", { issueIdOrKey: "ACC-1" })).value.transitions.map(
        (t: { to: string }) => t.to,
      ),
    ).toEqual(["In progress", "Blocked", "Spec approved"]);
  });

  it("audits every call with its identity and attribution, bounded and counted (rule (e))", async () => {
    const store = newStore();
    const tools = audited(store, jiraTools(store), 2);
    c = await connect(
      createMcpServer(SERVER_INFO, tools, {
        identity: "dev",
        attribution: { "x-harness-squad-session-id": "SQS-a-1" },
      }),
    );
    await c.call("getJiraIssue", { issueIdOrKey: "ACC-1" });
    await c.call("getJiraIssue", { issueIdOrKey: "ACC-9" });
    await c.call("getJiraIssue", { issueIdOrKey: "ACC-2" });
    expect(store.audit.map((a) => [a.seq, a.outcome])).toEqual([
      [2, "error"],
      [3, "ok"],
    ]);
    expect(store.auditDropped).toBe(1);
    expect(store.audit[0]).toMatchObject({
      identity: "dev",
      attribution: { "x-harness-squad-session-id": "SQS-a-1" },
    });
  });

  it("variants: a new upstream tool, and a changed description (drift fixtures)", () => {
    const base = snapshot(SERVER_INFO, jiraTools(newStore()), "d");
    const extra = snapshot(SERVER_INFO, jiraTools(newStore(), "new-tool"), "d");
    const changed = snapshot(SERVER_INFO, jiraTools(newStore(), "changed-description"), "d");
    expect(
      extra.tools.map((t) => t.name).filter((n) => !base.tools.some((b) => b.name === n)),
    ).toEqual(["deleteJiraIssue"]);
    expect(changed.tools.find((t) => t.name === "getJiraIssue")!.description).not.toBe(
      base.tools.find((t) => t.name === "getJiraIssue")!.description,
    );
  });

  it("the new tool deletes only with an identity", async () => {
    const store = newStore();
    c = await connect(
      createMcpServer(SERVER_INFO, jiraTools(store, "new-tool"), {
        identity: "x",
        attribution: {},
      }),
    );
    expect((await c.call("deleteJiraIssue", { issueIdOrKey: "ACC-1" })).value).toEqual({
      deleted: "ACC-1",
    });
    expect((await c.call("deleteJiraIssue", { issueIdOrKey: "ACC-1" })).error).toBe(true);
  });
});

describe("mock-jira-mcp over HTTP", () => {
  it("authenticates the forwarded token, records attribution, serves the audit to the admin only", async () => {
    const s = await startMockJira({ tokens: "t-dev=dev-account-1,t-admin=admin" });
    const url = `http://127.0.0.1:${s.port}`;
    const rpc = (token: string, body: unknown, extra: Record<string, string> = {}) =>
      fetch(`${url}/mcp`, {
        method: "POST",
        headers: {
          authorization: `Bearer ${token}`,
          "content-type": "application/json",
          accept: "application/json, text/event-stream",
          ...extra,
        },
        body: JSON.stringify(body),
      });
    const call = {
      jsonrpc: "2.0",
      id: 1,
      method: "tools/call",
      params: {
        name: "addCommentToJiraIssue",
        arguments: { issueIdOrKey: "ACC-2", commentBody: "via gateway" },
      },
    };
    expect((await rpc("nope", call)).status).toBe(401);
    const r = await rpc("t-dev", call, {
      "x-harness-change-id": "CHG-0007",
      "x-harness-squad-session-id": "SQS-accounts-01",
    });
    expect(r.status).toBe(200);
    expect(JSON.stringify(await r.json())).toMatch(/dev-account-1/);
    const audit = (await (
      await fetch(`${url}/_audit`, { headers: { authorization: "Bearer t-admin" } })
    ).json()) as any;
    expect(audit.records[0]).toMatchObject({
      tool: "addCommentToJiraIssue",
      identity: "dev-account-1",
      attribution: {
        "x-harness-change-id": "CHG-0007",
        "x-harness-squad-session-id": "SQS-accounts-01",
      },
    });
    expect(audit.dropped).toBe(0);
    expect(
      (await fetch(`${url}/_audit`, { headers: { authorization: "Bearer t-dev" } })).status,
    ).toBe(403);
    const state = (await (
      await fetch(`${url}/_state`, { headers: { authorization: "Bearer t-admin" } })
    ).json()) as any;
    expect(state.issues.find((i: { key: string }) => i.key === "ACC-2").comments).toHaveLength(1);
    expect(
      (await fetch(`${url}/_state`, { headers: { authorization: "Bearer t-dev" } })).status,
    ).toBe(403);
    await s.close();
  });

  it("serves the gateway's write log to any caller: each write's artefact, never a change made in Jira itself (M16b b1)", async () => {
    const store = newStore();
    const s = await startMockJira({ tokens: "t-dev=dev-account-1,t-po=acc-po", store });
    const url = `http://127.0.0.1:${s.port}`;
    let id = 0;
    const call = async (token: string, name: string, args: Record<string, unknown>) =>
      (await (
        await fetch(`${url}/mcp`, {
          method: "POST",
          headers: {
            authorization: `Bearer ${token}`,
            "content-type": "application/json",
            accept: "application/json, text/event-stream",
          },
          body: JSON.stringify({
            jsonrpc: "2.0",
            id: ++id,
            method: "tools/call",
            params: { name, arguments: args },
          }),
        })
      ).text()) as string;
    await call("t-po", "addCommentToJiraIssue", { issueIdOrKey: "ACC-1", commentBody: "Q1: yes" });
    await call("t-po", "transitionJiraIssue", { issueIdOrKey: "ACC-2", transition: { id: "31" } });
    // a person in Jira: the store changes, the gateway logs nothing
    store.issues
      .find((i) => i.key === "ACC-1")!
      .comments.push({ id: "99", author: "acc-po", body: "Q1: no" });
    const writes = (await (
      await fetch(`${url}/mcp/_writes`, { headers: { authorization: "Bearer t-dev" } })
    ).json()) as {
      writes: { kind: string; id: string; key: string; identity: string }[];
      dropped: number;
    };
    const comment = store.issues.find((i) => i.key === "ACC-1")!.comments[0]!;
    const moved = store.issues.find((i) => i.key === "ACC-2")!.history.at(-1)!;
    expect(writes.writes).toEqual([
      expect.objectContaining({
        kind: "comment",
        id: comment.id,
        key: "ACC-1",
        identity: "acc-po",
      }),
      expect.objectContaining({
        kind: "transition",
        id: moved.id,
        key: "ACC-2",
        identity: "acc-po",
      }),
    ]);
    expect(writes.dropped).toBe(0);
    expect((await fetch(`${url}/mcp/_writes`)).status).toBe(401);
    await s.close();
  });
});

describe("project versions set at start (M16e-2d: the Docker e2e's release)", () => {
  it("startMockJira takes each project's versions, and parseVersions reads MOCK_JIRA_VERSIONS", async () => {
    const { parseVersions } = await import("../src/index.js");
    expect(parseVersions("ACC=payments-2026.11.2,older;CARDS=payments-2026.11.2")).toEqual({
      ACC: ["payments-2026.11.2", "older"],
      CARDS: ["payments-2026.11.2"],
    });
    expect(parseVersions("")).toEqual({});
    expect(parseVersions("bad;=x;ACC=")).toEqual({});
    const store = newStore();
    const s = await startMockJira({
      tokens: "t-po=acc-po",
      store,
      versions: { ACC: ["payments-2026.11.2"] },
    });
    expect(store.versions).toEqual({ ACC: ["payments-2026.11.2"] });
    await s.close();
  });
});

describe("a person working in Jira itself (M16e-2d: the e2e's product owner in Docker)", () => {
  it("a token whose identity is jira-ui:<account> acts as that account, and the gateway's write log does not list it", async () => {
    const store = newStore();
    const s = await startMockJira({ tokens: "t-po=acc-po,t-ui=jira-ui:acc-po", store });
    const url = `http://127.0.0.1:${s.port}`;
    let id = 0;
    const call = async (token: string, name: string, args: Record<string, unknown>) =>
      fetch(`${url}/mcp`, {
        method: "POST",
        headers: {
          authorization: `Bearer ${token}`,
          "content-type": "application/json",
          accept: "application/json, text/event-stream",
        },
        body: JSON.stringify({
          jsonrpc: "2.0",
          id: ++id,
          method: "tools/call",
          params: { name, arguments: args },
        }),
      }).then((r) => r.text());
    await call("t-ui", "transitionJiraIssue", { issueIdOrKey: "ACC-2", transition: { id: "31" } });
    await call("t-ui", "addCommentToJiraIssue", { issueIdOrKey: "ACC-2", commentBody: "Q1: yes" });
    await call("t-po", "addCommentToJiraIssue", { issueIdOrKey: "ACC-1", commentBody: "via gw" });
    const acc2 = store.issues.find((i) => i.key === "ACC-2")!;
    expect(acc2.history.at(-1)).toMatchObject({ author: "acc-po", from: "In progress" });
    expect(acc2.comments.at(-1)).toMatchObject({ author: "acc-po", body: "Q1: yes" });
    const writes = (await (
      await fetch(`${url}/mcp/_writes`, { headers: { authorization: "Bearer t-po" } })
    ).json()) as { writes: { key: string; identity: string }[] };
    // only the call through the gateway is in its write log
    expect(writes.writes.map((w) => [w.key, w.identity])).toEqual([["ACC-1", "acc-po"]]);
    await s.close();
  });
});

describe("routing to a squad (M16e-2a, SDD 12 §9 harness assign)", () => {
  it("a Backlog issue moves to Ready for squad; labels are set by edit, bounded", async () => {
    const { c, store } = await open("acc-dev");
    store.issues[0]!.status = "Backlog";
    store.issues[0]!.labels = [];
    expect(
      (await c.call("getTransitionsForJiraIssue", { issueIdOrKey: "ACC-1" })).value.transitions,
    ).toEqual([{ id: "1", name: "Ready for squad", to: "Ready for squad" }]);
    await c.call("editJiraIssue", { issueIdOrKey: "ACC-1", fields: { labels: ["harness"] } });
    expect(store.issues[0]!.labels).toEqual(["harness"]);
    expect(
      (await c.call("transitionJiraIssue", { issueIdOrKey: "ACC-1", transition: { id: "1" } }))
        .value,
    ).toEqual({ key: "ACC-1", status: "Ready for squad" });
    expect(store.issues[0]!.history.at(-1)).toMatchObject({
      author: "acc-dev",
      from: "Backlog",
      to: "Ready for squad",
    });
    // a label is one Jira label: no spaces, bounded; at most 20
    for (const labels of [
      ["two words"],
      ["x".repeat(256)],
      Array.from({ length: 21 }, (_, i) => `l${i}`),
    ])
      expect(
        (await c.call("editJiraIssue", { issueIdOrKey: "ACC-1", fields: { labels } })).error,
      ).toBe(true);
  });
});

describe("the workflow's gate statuses (M16b b6)", () => {
  it("Spec approved after analysis, Accepted after ready for release, Cross-squad approved from blocked", async () => {
    const { c } = await open("acc-po");
    const to = async (key: string, transition: string) =>
      (await c.call("transitionJiraIssue", { issueIdOrKey: key, transition: { id: transition } }))
        .text;
    const names = async (key: string) =>
      (await c.call("getTransitionsForJiraIssue", { issueIdOrKey: key })).text;
    expect(await names("PAY-1")).toMatch(/Spec approved/);
    expect(await to("PAY-1", "71")).toMatch(/Spec approved/);
    expect(await names("PAY-1")).toMatch(/In progress/);
    await to("PAY-1", "21");
    await to("PAY-1", "31");
    await to("PAY-1", "41");
    expect(await to("PAY-1", "81")).toMatch(/Accepted/);
    expect(await names("PAY-1")).toMatch(/Released/);
    await to("ACC-2", "61");
    expect(await to("ACC-2", "91")).toMatch(/Cross-squad approved/);
  });
});
