import { afterEach, describe, expect, it } from "vitest";
import {
  audited,
  createMcpServer,
  jiraTools,
  newStore,
  parseJql,
  SERVER_INFO,
} from "../src/index.js";
import {
  connect,
  type Connected,
} from "../../../definitions/templates/mcp-server-ts/test/harness.js";

// M16 (spike M16 a10, a11; SDD 12 §3): what intake reads from Jira — the squad's JQL (projects, feature issue types,
// ready status, label, rank order), each issue's rank, labels and status history (who moved it, and when).
let c: Connected | undefined;
afterEach(async () => {
  await c?.close();
  c = undefined;
});
const open = async (identity?: string, store = newStore()) => {
  c = await connect(
    createMcpServer(SERVER_INFO, audited(store, jiraTools(store)), {
      attribution: {},
      ...(identity ? { identity } : {}),
    }),
  );
  return { c, store };
};
const INTAKE =
  'project in (ACC) AND issuetype in ("Feature", "Epic") AND status = "Ready for squad" AND labels = harness ORDER BY rank';

describe("mock-jira-mcp for intake (M16)", () => {
  it("parses the intake JQL: projects, issue types, status, label and rank order", () => {
    expect(parseJql(INTAKE)).toEqual({
      projects: ["ACC"],
      types: ["Feature", "Epic"],
      status: "Ready for squad",
      label: "harness",
      order: { field: "rank", dir: "asc" },
    });
    expect(
      parseJql('project = CARDS AND issuetype = Feature AND labels = "harness" ORDER BY key DESC'),
    ).toEqual({
      projects: ["CARDS"],
      types: ["Feature"],
      label: "harness",
      order: { field: "key", dir: "desc" },
    });
  });

  it.each([
    ["no project", 'status = "Ready for squad"'],
    ["an unknown field", "project = ACC AND assignee = me"],
    ["OR", "project = ACC OR project = PAY"],
    ["an open list", "project in (ACC"],
    ["an open string", 'project = ACC AND status = "Ready'],
    ["a stray character", "project = ACC; DROP"],
    ["two orders", "project = ACC ORDER BY rank ORDER BY key"],
    ["an unknown order field", "project = ACC ORDER BY summary"],
    ["a repeated clause", 'project = ACC AND status = "A" AND status = "B"'],
  ])("refuses %s", (_name, jql) => {
    expect(() => parseJql(jql)).toThrow();
  });

  it("parses in work proportional to the query's length (rule (a))", () => {
    const steps = (n: number): number => {
      const count = { steps: 0 };
      try {
        parseJql(`project in (${Array.from({ length: n }, (_, i) => `P${i}`).join(", ")})`, count);
      } catch {
        /* refused past the bound: still counted */
      }
      return count.steps;
    };
    expect(steps(40) / steps(20)).toBeLessThan(2.5);
  });

  it("searches ready, labelled features of the types asked for, in rank order, with rank and type", async () => {
    const store = newStore();
    const add = (key: string, rank: string, o: Partial<(typeof store.issues)[number]> = {}) =>
      store.issues.push({
        key,
        project: "ACC",
        type: "Feature",
        summary: key,
        description: "",
        status: "Ready for squad",
        fixVersions: [],
        comments: [],
        links: [],
        rank,
        labels: ["harness"],
        history: [],
        ...o,
      });
    add("ACC-10", "0|i0003:");
    add("ACC-11", "0|i0000:");
    add("ACC-12", "0|i0002:", { labels: [] });
    add("ACC-13", "0|i0001:", { type: "Bug" });
    const { c } = await open(undefined, store);
    const r = await c.call("searchJiraIssuesUsingJql", { jql: INTAKE });
    const hits = r.value.issues.data as { key: string; rank: string; type: string }[];
    expect(hits.map((h) => h.key)).toEqual(["ACC-11", "ACC-1", "ACC-3", "ACC-10"]);
    expect(hits[0]).toMatchObject({ rank: "0|i0000:", type: "Feature", status: "Ready for squad" });
    const desc = await c.call("searchJiraIssuesUsingJql", {
      jql: 'project = ACC AND status = "Ready for squad" ORDER BY rank DESC',
    });
    expect((desc.value.issues.data as { key: string }[])[0]?.key).toBe("ACC-10");
  });

  it("an issue carries its rank, labels and status history; a transition records who made it", async () => {
    const { c } = await open("acc-dev");
    const before = await c.call("getJiraIssue", { issueIdOrKey: "ACC-1" });
    expect(before.value.data).toMatchObject({
      rank: expect.stringMatching(/^0\|/),
      labels: ["harness"],
      history: [{ author: "acc-po", from: "In analysis", to: "Ready for squad" }],
    });
    await c.call("transitionJiraIssue", { issueIdOrKey: "ACC-1", transition: { id: "11" } });
    const after = await c.call("getJiraIssue", { issueIdOrKey: "ACC-1" });
    const history = after.value.data.history as {
      id: string;
      author: string;
      to: string;
      at: string;
    }[];
    expect(history.at(-1)).toMatchObject({
      author: "acc-dev",
      from: "Ready for squad",
      to: "In analysis",
    });
    expect(new Date(history.at(-1)!.at).toString()).not.toBe("Invalid Date");
    expect(new Set(history.map((h) => h.id)).size).toBe(history.length);
  });
});
