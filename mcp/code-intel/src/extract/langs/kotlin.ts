import type { Node } from "web-tree-sitter";
import {
  type Annotation,
  type AnnValue,
  type Siblings,
  type Spec,
  field,
  firstOfType,
  namedAt,
  ofType,
  receiverText,
} from "../spec.js";
import { stringValue } from "../strings.js";

const text = (n: Node | null | undefined): string => n?.text ?? "";
const value = (n: Node | undefined): string => {
  if (!n) return "";
  if (n.type === "string_literal") return stringValue(n.text, "kotlin");
  if (n.type === "collection_literal") return value(n.namedChildren[0]);
  return n.text;
};

const literal = (n: Node): boolean =>
  n.type === "string_literal" && !n.namedChildren.some((c) => c.type === "interpolation");
/** An argument as an AnnValue list: `[...]` flattened, plain strings as literals, names as references. */
function annValues(n: Node | undefined): AnnValue[] {
  if (!n) return [];
  if (n.type === "collection_literal") return n.namedChildren.flatMap(annValues);
  if (literal(n)) return [{ s: stringValue(n.text, "kotlin") }];
  if (n.type === "identifier" || n.type === "navigation_expression") return [{ ref: n.text }];
  return [{ expr: true }];
}

function annotation(a: Node, extraArgs?: Node): Annotation {
  const inv = firstOfType(a, "constructor_invocation");
  const name =
    text(firstOfType(inv ?? a, "user_type"))
      .split(".")
      .pop() ?? "";
  const args: string[] = [];
  const pairs: Record<string, string> = {};
  const values: Record<string, AnnValue[]> = {};
  for (const arg of ofType(firstOfType(inv ?? a, "value_arguments") ?? a, "value_argument")) {
    const kids = arg.namedChildren;
    if (
      kids.length === 2 &&
      kids[0]?.type === "identifier" &&
      arg.children.some((c) => c.type === "=")
    ) {
      pairs[kids[0].text] = value(kids[1]);
      values[kids[0].text] = annValues(kids[1]);
    } else {
      args.push(value(kids[0]));
      for (const v of annValues(kids[0])) (values[""] ??= []).push(v);
    }
  }
  // A leading annotation the grammar reads as an expression: `@A` then `("x")` as a sibling.
  if (extraArgs) {
    const strs = ofType(extraArgs, "string_literal");
    args.push(...strs.map((s) => value(s)));
    for (const s of strs) for (const v of annValues(s)) (values[""] ??= []).push(v);
  }
  return { name, args, pairs, line: a.startPosition.row + 1, values };
}

/** Annotations on separate lines above a top-level class parse as an annotated expression before it. */
function leading(node: Node, ctx?: Siblings): Annotation[] {
  const p = ctx ? namedAt(ctx, ctx.i, -1) : -1;
  const prev = p < 0 ? undefined : (ctx as Siblings).kids[p];
  if (
    !prev ||
    prev.type !== "annotated_expression" ||
    prev.endPosition.row + 1 < node.startPosition.row
  )
    return [];
  const out: Annotation[] = [];
  for (let e: Node | undefined = prev; e?.type === "annotated_expression";) {
    const kids: Node[] = e.namedChildren;
    const a = kids[0];
    const next = kids[1];
    if (a?.type === "annotation")
      out.push(annotation(a, next?.type === "parenthesized_expression" ? next : undefined));
    e = next?.type === "annotated_expression" ? next : undefined;
  }
  return out;
}

const inClass = (n: Node): boolean =>
  ["class_body", "enum_class_body"].includes(n.parent?.type ?? "");

export const kotlin: Spec = {
  lang: "kotlin",
  symbol(node) {
    switch (node.type) {
      case "class_declaration": {
        const kw = node.children.some((c) => c.type === "interface");
        const isEnum = /\benum\b/.test(text(firstOfType(node, "modifiers")));
        return {
          subkind: kw ? "interface" : isEnum ? "enum" : "class",
          name: text(field(node, "name")),
        };
      }
      case "object_declaration":
        return { subkind: "object", name: text(field(node, "name")) };
      case "companion_object":
        return { subkind: "object", name: text(field(node, "name")) || "Companion" };
      case "function_declaration":
        return { subkind: inClass(node) ? "method" : "function", name: text(field(node, "name")) };
      case "secondary_constructor":
        return { subkind: "constructor", name: "constructor" };
      default:
        return null;
    }
  },
  call(node) {
    if (node.type !== "call_expression") return null;
    const callee = node.namedChildren[0];
    const args = firstOfType(node, "value_arguments") ?? null;
    if (callee?.type === "identifier") return { name: callee.text, args };
    if (callee?.type === "navigation_expression") {
      const kids = callee.namedChildren;
      const last = kids[kids.length - 1];
      if (last?.type !== "identifier") return null;
      return { name: last.text, receiver: receiverText(kids[0]), args };
    }
    return null;
  },
  imports(node) {
    if (node.type !== "import") return null;
    const q = firstOfType(node, "qualified_identifier", "identifier");
    if (!q) return null;
    return [{ target: q.text, ...(/\*\s*$/.test(node.text) ? { wildcard: true } : {}) }];
  },
  pkg(node) {
    return node.type === "package_header"
      ? text(firstOfType(node, "qualified_identifier", "identifier"))
      : null;
  },
  heritage(node) {
    const ext: string[] = [];
    const impl: string[] = [];
    for (const d of ofType(
      firstOfType(node, "delegation_specifiers") ?? node,
      "delegation_specifier",
    )) {
      const inv = firstOfType(d, "constructor_invocation");
      if (inv) ext.push(text(firstOfType(inv, "user_type")));
      else {
        const t = firstOfType(d, "user_type");
        if (t) impl.push(t.text);
      }
    }
    return { extends: ext, implements: impl };
  },
  annotations(node, ctx) {
    const own = ofType(firstOfType(node, "modifiers") ?? node, "annotation").map((a) =>
      annotation(a),
    );
    return node.type === "class_declaration" ? [...leading(node, ctx), ...own] : own;
  },
  typed(node) {
    if (node.type === "class_parameter" || node.type === "parameter") {
      const n = firstOfType(node, "identifier");
      const t = firstOfType(node, "user_type", "nullable_type");
      return n && t ? [[n.text, t.text]] : null;
    }
    if (node.type === "variable_declaration") {
      const n = firstOfType(node, "identifier");
      const t = firstOfType(node, "user_type", "nullable_type");
      return n && t ? [[n.text, t.text]] : null;
    }
    return null;
  },
  stringConstant(node) {
    if (node.type !== "property_declaration") return null;
    const mods = firstOfType(node, "modifiers");
    if (!mods || !ofType(mods, "property_modifier").some((m) => m.text === "const")) return null;
    const name = firstOfType(firstOfType(node, "variable_declaration") ?? node, "identifier");
    const v = firstOfType(node, "string_literal");
    return name && v && literal(v) ? [[name.text, stringValue(v.text, "kotlin")]] : null;
  },
  entry(node, decl, anns) {
    if (anns.some((a) => a.name === "SpringBootApplication")) return true;
    return (
      decl.name === "main" && decl.subkind === "function" && node.parent?.type === "source_file"
    );
  },
  strings: new Set(["string_literal", "multiline_string_literal"]),
  comments: new Set(["line_comment", "block_comment", "multiline_comment"]),
  decisions: new Set([
    "if_expression",
    "for_statement",
    "while_statement",
    "do_while_statement",
    "when_entry",
    "catch_block",
    "binary_expression",
    "conjunction_expression",
    "disjunction_expression",
  ]),
};
