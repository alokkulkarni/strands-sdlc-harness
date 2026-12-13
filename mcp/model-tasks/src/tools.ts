/** The tools this server lists: the governed snapshot governance/mcp-tools/model-tasks.json (a test keeps them equal). */
export const TOOLS = [
  {
    name: "summarise",
    description:
      "Summarise files (read by the server from repo paths; lines arrive numbered N|; secrets and .harness files are refused, pass their JSON as text) or text (give one of them) with a bounded-task model through the gateway, keeping path:line citations. One call per module: do not batch modules.",
    inputSchema: {
      type: "object",
      additionalProperties: false,
      properties: {
        paths: {
          type: "array",
          items: {
            type: "string",
          },
          minItems: 1,
          maxItems: 50,
        },
        text: {
          type: "string",
        },
        maxWords: {
          type: "integer",
          minimum: 10,
          maximum: 2000,
        },
        alias: {
          type: "string",
          pattern: "^tasks/[a-z0-9-]+$",
        },
      },
    },
  },
  {
    name: "classify",
    description:
      "Label each item with one of the given labels and a confidence from 0 to 1, with a bounded-task model through the gateway; answers list each item by its index.",
    inputSchema: {
      type: "object",
      additionalProperties: false,
      required: ["items", "labels"],
      properties: {
        items: {
          type: "array",
          items: {
            type: "string",
          },
          minItems: 1,
          maxItems: 120,
        },
        labels: {
          type: "array",
          items: {
            type: "string",
          },
          minItems: 2,
          maxItems: 50,
        },
        alias: {
          type: "string",
          pattern: "^tasks/[a-z0-9-]+$",
        },
      },
    },
  },
  {
    name: "extract_structured",
    description:
      "Extract JSON matching a JSON Schema from files (repo paths) or text (give one of them), with a bounded-task model through the gateway; the output is validated against the schema. One call per module or file.",
    inputSchema: {
      type: "object",
      additionalProperties: false,
      required: ["schema"],
      properties: {
        paths: {
          type: "array",
          items: {
            type: "string",
          },
          minItems: 1,
          maxItems: 50,
        },
        text: {
          type: "string",
        },
        schema: {
          type: "object",
        },
        alias: {
          type: "string",
          pattern: "^tasks/[a-z0-9-]+$",
        },
      },
    },
  },
  {
    name: "compare",
    description:
      "List the differences between two files (repo paths) or texts against a rubric, with a bounded-task model through the gateway.",
    inputSchema: {
      type: "object",
      additionalProperties: false,
      required: ["a", "b", "rubric"],
      properties: {
        a: {
          $ref: "#/$defs/source",
        },
        b: {
          $ref: "#/$defs/source",
        },
        rubric: {
          type: "string",
        },
        alias: {
          type: "string",
          pattern: "^tasks/[a-z0-9-]+$",
        },
      },
      $defs: {
        source: {
          type: "object",
          additionalProperties: false,
          anyOf: [
            {
              required: ["path"],
            },
            {
              required: ["text"],
            },
          ],
          properties: {
            path: {
              type: "string",
            },
            text: {
              type: "string",
            },
          },
        },
      },
    },
  },
] as const satisfies readonly { name: string; description: string; inputSchema: object }[];
