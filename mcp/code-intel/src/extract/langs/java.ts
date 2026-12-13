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
  enum_declaration: "enum",
  record_declaration: "record",
  annotation_type_declaration: "interface",
  method_declaration: "method",
  constructor_declaration: "constructor",
  compact_constructor_declaration: "constructor",
};

const text = (n: Node | null | undefined): string => n?.text ?? "";
/** An annotation argument's value: a string's contents, an array's first string (`{"/a"}`), else as written. */
const value = (n: Node | null): string => {
  const s = n?.type === "element_value_array_initializer" ? firstOfType(n, "string_literal") : n;
  return s?.type === "string_literal" ? stringValue(s.text, "java") : text(n);
};

/** An argument as an AnnValue list: arrays flattened, strings as literals, names as references. */
function annValues(n: Node | null): AnnValue[] {
  if (!n) return [];
  if (n.type === "element_value_array_initializer") return n.namedChildren.flatMap(annValues);
  if (n.type === "string_literal") return [{ s: stringValue(n.text, "java") }];
  if (n.type === "identifier" || n.type === "field_access") return [{ ref: n.text }];
  return [{ expr: true }];
}

/** Java annotations: `@A`, `@A("x")`, `@A(value = "x", method = RequestMethod.GET)`. */
export function javaAnnotations(node: Node): Annotation[] {
  const mods = firstOfType(node, "modifiers");
  if (!mods) return [];
  return ofType(mods, "annotation", "marker_annotation").map((a) => {
    const args: string[] = [];
    const pairs: Record<string, string> = {};
    const values: Record<string, AnnValue[]> = {};
    for (const arg of field(a, "arguments")?.namedChildren ?? []) {
      if (arg.type === "element_value_pair") {
        const key = text(field(arg, "key"));
        pairs[key] = value(field(arg, "value"));
        values[key] = annValues(field(arg, "value"));
      } else if (arg.type !== "line_comment" && arg.type !== "block_comment") {
        if (arg.type === "string_literal" || arg.type === "element_value_array_initializer")
          args.push(value(arg));
        for (const v of annValues(arg)) (values[""] ??= []).push(v);
      }
    }
    return {
      name: text(field(a, "name")).split(".").pop() ?? "",
      args,
      pairs,
      line: a.startPosition.row + 1,
      values,
    };
  });
}

export const java: Spec = {
  lang: "java",
  symbol(node) {
    const subkind = SYMBOLS[node.type];
    if (!subkind) return null;
    const name = text(field(node, "name"));
    return name ? { subkind, name } : null;
  },
  call(node) {
    if (node.type !== "method_invocation") return null;
    const obj = field(node, "object");
    return {
      name: text(field(node, "name")),
      ...(obj ? { receiver: receiverText(obj) } : {}),
      args: field(node, "arguments"),
    };
  },
  imports(node) {
    if (node.type !== "import_declaration") return null;
    const target = node.namedChildren.find(
      (c) => c.type === "scoped_identifier" || c.type === "identifier",
    );
    if (!target) return null;
    const isStatic = node.children.some((c) => c.type === "static");
    const wildcard = node.namedChildren.some((c) => c.type === "asterisk");
    // `import static a.B.c` imports B's member: the file-level dependency is a.B.
    const path =
      isStatic && !wildcard ? target.text.slice(0, target.text.lastIndexOf(".")) : target.text;
    return [{ target: path, ...(wildcard && !isStatic ? { wildcard: true } : {}) }];
  },
  pkg(node) {
    return node.type === "package_declaration"
      ? text(firstOfType(node, "scoped_identifier", "identifier"))
      : null;
  },
  heritage(node) {
    const ext: string[] = [];
    const impl: string[] = [];
    const sup = field(node, "superclass");
    if (sup)
      ext.push(
        ...ofType(sup, "type_identifier", "generic_type", "scoped_type_identifier").map(
          (t) => t.text,
        ),
      );
    const list = (n: Node | null | undefined): string[] =>
      n ? (firstOfType(n, "type_list")?.namedChildren ?? []).map((t) => t.text) : [];
    if (node.type === "interface_declaration")
      ext.push(...list(firstOfType(node, "extends_interfaces")));
    else impl.push(...list(field(node, "interfaces")));
    return { extends: ext, implements: impl };
  },
  annotations: javaAnnotations,
  typed(node) {
    if (node.type === "field_declaration" || node.type === "local_variable_declaration") {
      const t = text(field(node, "type"));
      return t === "var"
        ? null
        : ofType(node, "variable_declarator").map((d) => [text(field(d, "name")), t]);
    }
    if (node.type === "formal_parameter")
      return [[text(field(node, "name")), text(field(node, "type"))]];
    return null;
  },
  stringConstant(node) {
    if (node.type !== "field_declaration" && node.type !== "constant_declaration") return null;
    const mods = text(firstOfType(node, "modifiers"));
    // An interface's fields are implicitly static and final.
    const iface = node.type === "constant_declaration" || node.parent?.type === "interface_body";
    if (!iface && (!/\bstatic\b/.test(mods) || !/\bfinal\b/.test(mods))) return null;
    return ofType(node, "variable_declarator").flatMap((d): [string, string][] => {
      const v = field(d, "value");
      return v?.type === "string_literal"
        ? [[text(field(d, "name")), stringValue(v.text, "java")]]
        : [];
    });
  },
  constant(node) {
    if (node.type !== "field_declaration") return null;
    const mods = text(firstOfType(node, "modifiers"));
    if (!/\bstatic\b/.test(mods) || !/\bfinal\b/.test(mods)) return null;
    return ofType(node, "variable_declarator").flatMap((d): [string, string][] => {
      const v = field(d, "value");
      return v && /literal$/.test(v.type) && !v.type.startsWith("string")
        ? [[text(field(d, "name")), v.text]]
        : [];
    });
  },
  entry(node, decl, anns) {
    if (anns.some((a) => a.name === "SpringBootApplication")) return true;
    return (
      decl.name === "main" &&
      decl.subkind === "method" &&
      /\bstatic\b/.test(text(firstOfType(node, "modifiers")))
    );
  },
  strings: new Set(["string_literal", "text_block"]),
  comments: new Set(["line_comment", "block_comment"]),
  decisions: new Set([
    "if_statement",
    "for_statement",
    "enhanced_for_statement",
    "while_statement",
    "do_statement",
    "catch_clause",
    "ternary_expression",
    "switch_label",
    "binary_expression",
  ]),
};
