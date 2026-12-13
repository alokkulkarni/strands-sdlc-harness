// The tools code-intel lists: the governed snapshot governance/mcp-tools/code-intel.json, verbatim (a test keeps them
// equal; the registry pins its hash). Bounds the snapshot does not state are enforced in code (server/index.ts).
export const TOOLS = [
  {
    name: "search_symbols",
    description: "Find symbols by name or text in the code graph.",
    inputSchema: {
      type: "object",
      required: ["query"],
      properties: {
        query: {
          type: "string",
        },
        kind: {
          enum: ["class", "function", "method"],
        },
      },
    },
  },
  {
    name: "get_symbol",
    description: "Return a symbol's definition with its source span.",
    inputSchema: {
      type: "object",
      required: ["id"],
      properties: {
        id: {
          type: "string",
        },
      },
    },
  },
  {
    name: "callers",
    description: "Walk the call graph upwards: callers of a symbol with file and line citations.",
    inputSchema: {
      type: "object",
      required: ["id", "depth"],
      properties: {
        id: {
          type: "string",
        },
        depth: {
          type: "integer",
          minimum: 1,
          maximum: 5,
        },
      },
    },
  },
  {
    name: "callees",
    description: "Walk the call graph downwards: symbols a symbol calls, with citations.",
    inputSchema: {
      type: "object",
      required: ["id", "depth"],
      properties: {
        id: {
          type: "string",
        },
        depth: {
          type: "integer",
          minimum: 1,
          maximum: 5,
        },
      },
    },
  },
  {
    name: "dependents",
    description: "List modules that depend on a module.",
    inputSchema: {
      type: "object",
      required: ["module"],
      properties: {
        module: {
          type: "string",
        },
      },
    },
  },
  {
    name: "dependencies",
    description: "List modules and libraries a module depends on.",
    inputSchema: {
      type: "object",
      required: ["module"],
      properties: {
        module: {
          type: "string",
        },
      },
    },
  },
  {
    name: "data_access",
    description: "List code that reads or writes a table.",
    inputSchema: {
      type: "object",
      required: ["table"],
      properties: {
        table: {
          type: "string",
        },
      },
    },
  },
  {
    name: "endpoints",
    description: "List exposed API endpoints, optionally filtered.",
    inputSchema: {
      type: "object",
      properties: {
        filter: {
          type: "string",
        },
      },
    },
  },
  {
    name: "remote_calls",
    description: "List outbound calls (HTTP clients, topics, queues), optionally filtered.",
    inputSchema: {
      type: "object",
      properties: {
        filter: {
          type: "string",
        },
      },
    },
  },
  {
    name: "screens",
    description: "List the UI screens inventory.",
    inputSchema: {
      type: "object",
      properties: {},
    },
  },
  {
    name: "screen",
    description: "Return one screen with its components, tokens and navigation.",
    inputSchema: {
      type: "object",
      required: ["id"],
      properties: {
        id: {
          type: "string",
        },
      },
    },
  },
  {
    name: "rules",
    description: "List business rules from the rule register, optionally filtered.",
    inputSchema: {
      type: "object",
      properties: {
        filter: {
          type: "string",
        },
      },
    },
  },
  {
    name: "rule",
    description: "Return one business rule with its sources.",
    inputSchema: {
      type: "object",
      required: ["id"],
      properties: {
        id: {
          type: "string",
        },
      },
    },
  },
  {
    name: "hotspots",
    description: "List the top change hotspots.",
    inputSchema: {
      type: "object",
      required: ["top"],
      properties: {
        top: {
          type: "integer",
          minimum: 1,
          maximum: 200,
        },
      },
    },
  },
  {
    name: "cite",
    description: "Return the exact source text for a file and line range (used by the validator).",
    inputSchema: {
      type: "object",
      required: ["file", "start", "end"],
      properties: {
        file: {
          type: "string",
        },
        start: {
          type: "integer",
          minimum: 1,
        },
        end: {
          type: "integer",
          minimum: 1,
        },
      },
    },
  },
] as const;

export type ToolName = (typeof TOOLS)[number]["name"];

/** What the registry's serverJson names (governance/mcp-registry.yaml). */
export const SERVER_INFO = { name: "dev.sdlc-harness/code-intel", version: "0.1.0" };
