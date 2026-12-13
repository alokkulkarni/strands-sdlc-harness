import type { Node } from "web-tree-sitter";
import {
  type Siblings,
  type Spec,
  type SymbolDecl,
  field,
  firstOfType,
  namedAt,
  ofType,
} from "../spec.js";
import { MAX_RECEIVER } from "../../text.js";
import { stringValue } from "../strings.js";

const text = (n: Node | null | undefined): string => n?.text ?? "";
const CLASSES: Record<string, SymbolDecl["subkind"]> = {
  class_definition: "class",
  mixin_declaration: "class",
  enum_declaration: "enum",
  extension_declaration: "class",
};
const SIGNATURES = ["function_signature", "getter_signature", "setter_signature"];

/** The body of a Dart method or function is the signature's next sibling. */
const body = (ctx: Siblings | undefined): Node | undefined => {
  const k = ctx ? namedAt(ctx, ctx.i, 1) : -1;
  const next = k < 0 ? undefined : (ctx as Siblings).kids[k];
  return next?.type === "function_body" ? next : undefined;
};

export const dart: Spec = {
  lang: "dart",
  symbol(node, ctx) {
    const cls = CLASSES[node.type];
    if (cls)
      return { subkind: cls, name: text(field(node, "name") ?? firstOfType(node, "identifier")) };
    if (node.type === "method_signature") {
      const sig = node.namedChildren.find((c) => SIGNATURES.includes(c.type));
      if (!sig) return null;
      const end = body(ctx);
      return { subkind: "method", name: text(field(sig, "name")), ...(end ? { end } : {}) };
    }
    if (node.type === "function_signature" && node.parent?.type === "program") {
      const end = body(ctx);
      return { subkind: "function", name: text(field(node, "name")), ...(end ? { end } : {}) };
    }
    if (node.type === "function_signature" && node.parent?.type === "declaration")
      return { subkind: "method", name: text(field(node, "name")) };
    return null;
  },
  call(node, ctx) {
    if (node.type !== "selector" || !ctx || !firstOfType(node, "argument_part")) return null;
    const args = firstOfType(firstOfType(node, "argument_part") ?? node, "arguments") ?? null;
    const kids = ctx.kids;
    const p = namedAt(ctx, ctx.i, -1);
    const prev = kids[p];
    if (!prev) return null;
    if (prev.type === "identifier") return { name: prev.text, args };
    const sel =
      prev.type === "selector"
        ? firstOfType(prev, "unconditional_assignable_selector", "conditional_assignable_selector")
        : undefined;
    const name = sel && firstOfType(sel, "identifier");
    if (!name) return null;
    // The receiver: the chain before `.name(`, e.g. `repository` in `repository.fetch(1)`; "…" when longer than
    // MAX_RECEIVER (never typed), so a long chain stays linear.
    let first = p;
    for (let k = namedAt(ctx, p, -1); k >= 0; k = namedAt(ctx, k, -1)) {
      const s = kids[k] as Node;
      if (prev.startIndex - s.startIndex > MAX_RECEIVER)
        return { name: name.text, receiver: "…", args };
      first = k;
      if (s.type !== "selector") break;
    }
    if (first === p) return { name: name.text, args };
    const chain = kids
      .slice(first, p)
      .filter((k) => k.isNamed)
      .map((k) => k.text);
    return { name: name.text, receiver: chain.join(""), args };
  },
  imports(node) {
    if (node.type !== "library_import" && node.type !== "library_export") return null;
    const uri = node.descendantsOfType("uri")[0];
    const s = uri && firstOfType(uri, "string_literal");
    if (!s) return null;
    const target = stringValue(s.text, "dart");
    return [{ target, ...(/^(package|dart):/.test(target) ? {} : { relative: true }) }];
  },
  heritage(node) {
    const sup = field(node, "superclass");
    const ext = sup ? ofType(sup, "type_identifier").map((t) => t.text) : [];
    const impl = ofType(field(node, "interfaces") ?? node, "type_identifier").map((t) => t.text);
    return { extends: ext, implements: node.type === "class_definition" ? impl : [] };
  },
  typed(node) {
    if (node.type === "declaration") {
      const t = firstOfType(node, "type_identifier");
      const ids = firstOfType(node, "initialized_identifier_list");
      if (!t || !ids) return null;
      return ofType(ids, "initialized_identifier").map((i) => [
        text(firstOfType(i, "identifier")),
        t.text,
      ]);
    }
    if (node.type === "formal_parameter") {
      const t = firstOfType(node, "type_identifier");
      const n = field(node, "name");
      return t && n ? [[n.text, t.text]] : null;
    }
    return null;
  },
  entry(_node, decl) {
    return decl.subkind === "function" && decl.name === "main";
  },
  strings: new Set(["string_literal"]),
  comments: new Set(["comment", "documentation_comment"]),
  decisions: new Set([
    "if_statement",
    "for_statement",
    "while_statement",
    "do_statement",
    "switch_statement_case",
    "catch_clause",
    "conditional_expression",
    "logical_and_expression",
    "logical_or_expression",
  ]),
};
