import type { Node } from "web-tree-sitter";
import { type Spec, type SymbolDecl, field, firstOfType, ofType, receiverText } from "../spec.js";

const text = (n: Node | null | undefined): string => n?.text ?? "";
const KINDS: Record<string, SymbolDecl["subkind"]> = {
  class: "class",
  struct: "struct",
  enum: "enum",
  actor: "class",
  extension: "class",
};
const TYPE_BODIES = new Set(["class_body", "enum_class_body", "protocol_body"]);
const TYPES = ["user_type", "optional_type", "array_type", "dictionary_type"];

export const swift: Spec = {
  lang: "swift",
  symbol(node) {
    switch (node.type) {
      case "class_declaration": {
        const kind = text(field(node, "declaration_kind"));
        const name = field(node, "name");
        return { subkind: KINDS[kind] ?? "class", name: text(name).replace(/<.*$/s, "") };
      }
      case "protocol_declaration":
        return { subkind: "protocol", name: text(field(node, "name")) };
      case "function_declaration":
      case "protocol_function_declaration":
        return {
          subkind: TYPE_BODIES.has(node.parent?.type ?? "") ? "method" : "function",
          name: text(field(node, "name")),
        };
      case "init_declaration":
        return { subkind: "constructor", name: "init" };
      default:
        return null;
    }
  },
  call(node) {
    if (node.type !== "call_expression") return null;
    const callee = node.namedChildren[0];
    const args = firstOfType(firstOfType(node, "call_suffix") ?? node, "value_arguments") ?? null;
    if (callee?.type === "simple_identifier") return { name: callee.text, args };
    if (callee?.type === "navigation_expression") {
      const suffix = field(field(callee, "suffix") ?? callee, "suffix");
      if (suffix?.type !== "simple_identifier") return null;
      return { name: suffix.text, receiver: receiverText(field(callee, "target")), args };
    }
    return null;
  },
  imports(node) {
    if (node.type !== "import_declaration") return null;
    const id = firstOfType(node, "identifier");
    // `import Accounts` imports a module.
    return id ? [{ target: id.text, wildcard: true }] : null;
  },
  heritage(node) {
    const names = ofType(node, "inheritance_specifier").map((s) => text(field(s, "inherits_from")));
    if (
      node.type === "class_declaration" &&
      text(field(node, "declaration_kind")) === "class" &&
      names.length
    )
      return { extends: names.slice(0, 1), implements: names.slice(1) };
    return node.type === "protocol_declaration"
      ? { extends: names, implements: [] }
      : { extends: [], implements: names };
  },
  typed(node) {
    if (node.type === "property_declaration") {
      const n = field(field(node, "name") ?? node, "bound_identifier");
      const t = firstOfType(firstOfType(node, "type_annotation") ?? node, ...TYPES);
      return n && t ? [[n.text, t.text]] : null;
    }
    if (node.type === "parameter") {
      const kids = node.namedChildren;
      const n = kids.filter((k) => k.type === "simple_identifier").pop();
      const t = kids.find((k) => TYPES.includes(k.type));
      return n && t ? [[n.text, t.text]] : null;
    }
    return null;
  },
  entry(node) {
    return /(^|\s)@main\b/.test(text(firstOfType(node, "modifiers", "attribute")));
  },
  strings: new Set(["line_string_literal", "multi_line_string_literal", "raw_string_literal"]),
  comments: new Set(["comment", "multiline_comment"]),
  decisions: new Set([
    "if_statement",
    "guard_statement",
    "for_statement",
    "while_statement",
    "repeat_while_statement",
    "switch_entry",
    "catch_block",
    "ternary_expression",
    "conjunction_expression",
    "disjunction_expression",
  ]),
};
