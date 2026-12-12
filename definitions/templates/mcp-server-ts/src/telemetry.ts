// OpenTelemetry for the template (SDD 13 §7, NFR-002): one span per tool call over OTLP/HTTP in its JSON encoding, to
// `<OTEL_EXPORTER_OTLP_ENDPOINT>/v1/traces`, only when an endpoint is set. No SDK dependency: the span is small and
// fixed. Attributes are the tool, its risk, the outcome and the attribution headers (change, squad session) — never
// the tool's input, its result or a credential. Export is best effort: it never throws and waits at most 500 ms.
// Keep this file as the template ships it.
import { randomBytes } from "node:crypto";

export interface CallSpan {
  service: string;
  tool: string;
  risk: string;
  outcome: "ok" | "error";
  startMs: number;
  endMs: number;
  attribution: Record<string, string>;
}

const hex = (bytes: number): string => randomBytes(bytes).toString("hex");

/** Where spans go, or undefined when no endpoint is set. */
export function tracesUrl(env: Record<string, string | undefined>): string | undefined {
  const traces = env["OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"];
  if (traces) return traces;
  const base = env["OTEL_EXPORTER_OTLP_ENDPOINT"];
  return base ? `${base.replace(/\/+$/, "")}/v1/traces` : undefined;
}

/** The OTLP/JSON body for one span. */
export function spanBody(s: CallSpan): unknown {
  const attrs: Record<string, string> = {
    "mcp.tool": s.tool,
    "mcp.risk": s.risk,
    "mcp.outcome": s.outcome,
    ...Object.fromEntries(
      Object.entries(s.attribution).map(([k, v]) => [`harness.${k.replace(/^x-harness-/, "")}`, v]),
    ),
  };
  return {
    resourceSpans: [
      {
        resource: { attributes: [{ key: "service.name", value: { stringValue: s.service } }] },
        scopeSpans: [
          {
            scope: { name: "mcp-server-ts" },
            spans: [
              {
                traceId: hex(16),
                spanId: hex(8),
                name: `mcp.tool ${s.tool}`,
                kind: 2,
                startTimeUnixNano: `${s.startMs}000000`,
                endTimeUnixNano: `${s.endMs}000000`,
                status: { code: s.outcome === "ok" ? 1 : 2 },
                attributes: Object.entries(attrs).map(([key, v]) => ({
                  key,
                  value: { stringValue: v },
                })),
              },
            ],
          },
        ],
      },
    ],
  };
}

/** Sends one span when an endpoint is set; resolves when sent, failed or timed out. */
export async function exportSpan(
  s: CallSpan,
  env: Record<string, string | undefined> = process.env,
  send: typeof fetch = fetch,
): Promise<boolean> {
  const url = tracesUrl(env);
  if (!url) return false;
  try {
    const res = await send(url, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(spanBody(s)),
      signal: AbortSignal.timeout(500),
    });
    return res.ok;
  } catch {
    return false;
  }
}
