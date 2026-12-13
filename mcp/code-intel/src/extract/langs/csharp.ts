import type { Node } from "web-tree-sitter";
import {
  type Annotation,
  type AnnValue,
  type Spec,
  type SymbolDecl,
  field,
  firstOfType,
  ofType,
  receiverText,
} from "../spec.js";
import { stringValue } from "../strings.js";

const SYMBOLS: Record<string, SymbolDecl["subkind"]> = {
  class_declaration: "class",
  interface_declaration: "interface",
  struct_declaration: "struct",
  record_declaration: "record",
  record_struct_declaration: "record",
  enum_declaration: "enum",
  method_declaration: "method",
  constructor_declaration: "constructor",
  local_function_statement: "function",
};
const STRINGS = [
  "string_literal",
  "verbatim_string_literal",
  "raw_string_literal",
  "interpolated_string_expression",
];

const text = (n: Node | null | undefined): string => n?.text ?? "";
const value = (n: Node | undefined): string =>
  n && STRINGS.includes(n.type) ? stringValue(n.text, "csharp") : text(n);
const annValue = (n: Node | undefined): AnnValue =>
  n && STRINGS.includes(n.type) && !n.namedChildren.some((c) => c.type === "interpolation")
    ? { s: stringValue(n.text, "csharp") }
    : n?.type === "identifier" || n?.type === "member_access_expression"
      ? { ref: n.text }
      : { expr: true };

export const csharp: Spec = {
  lang: "csharp",
  symbol(node) {
    const subkind = SYMBOLS[node.type];
    if (!subkind) return null;
    const name = text(field(node, "name"));
    return name ? { subkind, name } : null;
  },
  call(node) {
    if (node.type !== "invocation_expression") return null;
    const fn = field(node, "function");
    const args = field(node, "arguments");
    if (fn?.type === "identifier") return { name: fn.text, args };
    if (fn?.type === "generic_name") return { name: text(firstOfType(fn, "identifier")), args };
    if (fn?.type === "member_access_expression") {
      const name = field(fn, "name");
      return {
        name: name?.type === "generic_name" ? text(firstOfType(name, "identifier")) : text(name),
        receiver: receiverText(field(fn, "expression")),
        args,
      };
    }
    return null;
  },
  imports(node) {
    if (node.type !== "using_directive") return null;
    const kids = ofType(node, "qualified_name", "identifier");
    const target = kids[kids.length - 1];
    // `using Accounts;` imports a namespace (every file in it), like a Java wildcard.
    return target ? [{ target: target.text, wildcard: true }] : null;
  },
  pkg(node) {
    return node.type === "namespace_declaration" ||
      node.type === "file_scoped_namespace_declaration"
      ? text(field(node, "name"))
      : null;
  },
  heritage(node) {
    const ext: string[] = [];
    const impl: string[] = [];
    for (const t of firstOfType(node, "base_list")?.namedChildren ?? []) {
      if (t.type === "argument_list") continue;
      const name = t.text.replace(/<.*$/s, "");
      // C# does not mark interfaces syntactically; by convention their names are I + capital.
      (/^(.*\.)?I[A-Z]/.test(name) || node.type === "interface_declaration" ? impl : ext).push(
        t.text,
      );
    }
    return node.type === "interface_declaration"
      ? { extends: impl, implements: [] }
      : { extends: ext, implements: impl };
  },
  annotations(node) {
    const out: Annotation[] = [];
    for (const list of ofType(node, "attribute_list"))
      for (const a of ofType(list, "attribute")) {
        const args: string[] = [];
        const pairs: Record<string, string> = {};
        const values: Record<string, AnnValue[]> = {};
        for (const arg of ofType(
          firstOfType(a, "attribute_argument_list") ?? a,
          "attribute_argument",
        )) {
          const ne = firstOfType(arg, "name_equals");
          let v = arg.namedChildren.find((c) => c.type !== "name_equals");
          // `Name = "x"` parses as an assignment in this grammar: a named argument, not a positional one.
          const assigned = v?.type === "assignment_expression" ? v.namedChildren : undefined;
          const key = ne
            ? text(firstOfType(ne, "identifier"))
            : assigned?.[0]?.type === "identifier"
              ? assigned[0].text
              : undefined;
          if (assigned && key !== undefined) v = assigned[assigned.length - 1];
          if (key !== undefined) {
            pairs[key] = value(v);
            values[key] = [annValue(v)];
          } else {
            args.push(value(v));
            (values[""] ??= []).push(annValue(v));
          }
        }
        const name = text(field(a, "name")).split(".").pop() ?? "";
        out.push({
          name: name.replace(/Attribute$/, ""),
          args,
          pairs,
          line: a.startPosition.row + 1,
          values,
        });
      }
    return out;
  },
  typed(node) {
    if (node.type === "variable_declaration") {
      const t = text(field(node, "type"));
      return t === "var"
        ? null
        : ofType(node, "variable_declarator").map((d) => [text(field(d, "name")), t]);
    }
    if (node.type === "parameter") {
      const t = field(node, "type");
      return t ? [[text(field(node, "name")), t.text]] : null;
    }
    return null;
  },
  stringConstant(node) {
    if (node.type !== "field_declaration") return null;
    const mods = ofType(node, "modifier").map((m) => m.text);
    if (!mods.includes("const") && !(mods.includes("static") && mods.includes("readonly")))
      return null;
    return ofType(firstOfType(node, "variable_declaration") ?? node, "variable_declarator").flatMap(
      (d): [string, string][] => {
        const v = d.namedChildren.find((c) => STRINGS.includes(c.type));
        const lit = v ? annValue(v) : undefined;
        const name = firstOfType(d, "identifier");
        return name && lit && "s" in lit ? [[name.text, lit.s]] : [];
      },
    );
  },
  entry(node, decl) {
    return (
      decl.name === "Main" &&
      decl.subkind === "method" &&
      ofType(node, "modifier").some((m) => m.text === "static")
    );
  },
  strings: new Set(STRINGS),
  comments: new Set(["comment"]),
  decisions: new Set([
    "if_statement",
    "for_statement",
    "foreach_statement",
    "while_statement",
    "do_statement",
    "catch_clause",
    "conditional_expression",
    "switch_section",
    "switch_expression_arm",
    "binary_expression",
  ]),
};
