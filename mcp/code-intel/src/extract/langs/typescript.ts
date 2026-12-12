import type { Node } from "web-tree-sitter";
import {
  type Spec,
  type SymbolDecl,
  type UiFact,
  field,
  firstOfType,
  receiverText,
} from "../spec.js";
import { stringValue } from "../strings.js";
import type { Lang } from "../../types.js";

const SYMBOLS: Record<string, SymbolDecl["subkind"]> = {
  class_declaration: "class",
  abstract_class_declaration: "class",
  interface_declaration: "interface",
  enum_declaration: "enum",
  function_declaration: "function",
  generator_function_declaration: "function",
  method_definition: "method",
  abstract_method_signature: "method",
};
const FUNCTION_VALUES = new Set(["arrow_function", "function_expression", "function"]);

const text = (n: Node | null | undefined): string => n?.text ?? "";
const typeOf = (n: Node | null): string => text(n).replace(/^:\s*/, "");

/** A string argument's value (`"./api"`, `` `./x` ``). */
const str = (n: Node | null | undefined): string | undefined =>
  n && (n.type === "string" || n.type === "template_string")
    ? stringValue(n.text, "typescript")
    : undefined;

/** A path the app routes or links to: `/…`, at most 200 characters. */
const appPath = (v: string | undefined): string | undefined =>
  v !== undefined && v.startsWith("/") && v.length <= 200 ? v : undefined;

/** The component a route names: `element={<X />}`, `Component={X}`, `element: <X />`, `Component: X`. */
function componentOf(n: Node | null | undefined): string | undefined {
  const v = n?.type === "jsx_expression" ? n.namedChildren[0] : n;
  if (v?.type === "identifier") return v.text;
  if (v?.type === "jsx_self_closing_element" || v?.type === "jsx_element") {
    const tag = v.type === "jsx_element" ? field(v, "open_tag") : v;
    return tag ? text(field(tag, "name")).split(".").pop() : undefined;
  }
  return undefined;
}

function ui(node: Node): UiFact[] | null {
  if (node.type === "jsx_self_closing_element" || node.type === "jsx_opening_element") {
    const tag = text(field(node, "name")).split(".").pop() ?? "";
    if (!/^[A-Z]/.test(tag)) return null;
    const attr = (name: string): Node | undefined => {
      for (const a of node.namedChildren)
        if (a.type === "jsx_attribute" && text(a.namedChildren[0]) === name)
          return a.namedChildren[1] ?? undefined;
      return undefined;
    };
    const value = (n: Node | undefined): string | undefined =>
      str(n?.type === "jsx_expression" ? n.namedChildren[0] : n);
    if (tag === "Route") {
      const path = appPath(value(attr("path")));
      const component = componentOf(attr("element")) ?? componentOf(attr("Component"));
      return path ? [{ kind: "route", path, ...(component ? { component } : {}) }] : [];
    }
    if (tag === "Link" || tag === "NavLink" || tag === "Navigate") {
      const to = appPath(value(attr("to")));
      return to ? [{ kind: "navigates", to }] : [];
    }
    return [{ kind: "renders", name: tag }];
  }
  if (node.type === "object") {
    let path: string | undefined;
    let component: string | undefined;
    for (const p of node.namedChildren) {
      if (p.type !== "pair") continue;
      const key = text(field(p, "key"));
      if (key === "path") path = appPath(str(field(p, "value")));
      else if (key === "element" || key === "Component") component = componentOf(field(p, "value"));
    }
    return path && component ? [{ kind: "route", path, component }] : null;
  }
  if (node.type === "call_expression") {
    const fn = field(node, "function");
    if (fn?.type !== "identifier" || fn.text !== "navigate") return null;
    const to = appPath(str(field(node, "arguments")?.namedChildren[0]));
    return to ? [{ kind: "navigates", to }] : null;
  }
  return null;
}

function spec(lang: Lang): Spec {
  return {
    lang,
    symbol(node) {
      const subkind = SYMBOLS[node.type];
      if (subkind) {
        const name = text(field(node, "name"));
        if (!name) return null;
        return {
          subkind: name === "constructor" && subkind === "method" ? "constructor" : subkind,
          name,
        };
      }
      // const handler = () => …, const f = function () {…}
      if (
        node.type === "variable_declarator" &&
        FUNCTION_VALUES.has(field(node, "value")?.type ?? "")
      ) {
        const name = field(node, "name");
        if (name?.type === "identifier") return { subkind: "function", name: name.text };
      }
      return null;
    },
    call(node) {
      if (node.type !== "call_expression") return null;
      const fn = field(node, "function");
      const args = field(node, "arguments");
      if (fn?.type === "identifier") return { name: fn.text, args };
      if (fn?.type === "member_expression") {
        return {
          name: text(field(fn, "property")),
          receiver: receiverText(field(fn, "object")),
          args,
        };
      }
      return null;
    },
    imports(node) {
      if (node.type === "import_statement" || node.type === "export_statement") {
        const target = str(field(node, "source"));
        return target === undefined
          ? null
          : [{ target, ...(target.startsWith(".") ? { relative: true } : {}) }];
      }
      if (node.type === "call_expression") {
        const fn = field(node, "function");
        if (fn?.type !== "identifier" && fn?.type !== "import") return null;
        if (fn.type === "identifier" && fn.text !== "require") return null;
        const target = str(field(node, "arguments")?.namedChildren[0]);
        return target === undefined
          ? null
          : [{ target, ...(target.startsWith(".") ? { relative: true } : {}) }];
      }
      return null;
    },
    heritage(node) {
      const ext: string[] = [];
      const impl: string[] = [];
      const h = firstOfType(node, "class_heritage");
      if (h) {
        const e = firstOfType(h, "extends_clause");
        if (e) ext.push(text(field(e, "value") ?? e.namedChildren[0]));
        else if (!firstOfType(h, "implements_clause") && h.namedChildren[0])
          ext.push(h.namedChildren[0].text);
        const i = firstOfType(h, "implements_clause");
        if (i) impl.push(...i.namedChildren.map((t) => t.text));
      }
      if (node.type === "interface_declaration") {
        const e = firstOfType(node, "extends_type_clause");
        if (e) ext.push(...e.namedChildren.map((t) => t.text));
      }
      return { extends: ext, implements: impl };
    },
    typed(node) {
      if (node.type === "public_field_definition") {
        const t = field(node, "type");
        return t ? [[text(field(node, "name")), typeOf(t)]] : null;
      }
      if (node.type === "required_parameter" || node.type === "optional_parameter") {
        const t = field(node, "type");
        const p = field(node, "pattern");
        if (!t || p?.type !== "identifier") return null;
        // constructor(private repo: Repo): a parameter property is a field of the class.
        return [
          firstOfType(node, "accessibility_modifier")
            ? [p.text, typeOf(t), "class"]
            : [p.text, typeOf(t)],
        ];
      }
      if (node.type === "variable_declarator") {
        const t = field(node, "type");
        const n = field(node, "name");
        return t && n?.type === "identifier" ? [[n.text, typeOf(t)]] : null;
      }
      return null;
    },
    stringConstant(node) {
      // const T = "orders" at the top level (or exported); a template with a substitution is not a constant
      if (node.type !== "lexical_declaration" || !node.text.startsWith("const")) return null;
      const top = node.parent?.type === "program" || node.parent?.parent?.type === "program";
      if (!top) return null;
      return node.namedChildren.flatMap((d): [string, string][] => {
        const v = d.type === "variable_declarator" ? field(d, "value") : null;
        const name = field(d, "name");
        if (!v || name?.type !== "identifier") return [];
        if (v.type !== "string" && v.type !== "template_string") return [];
        if (v.namedChildren.some((c) => c.type === "template_substitution")) return [];
        return [[name.text, stringValue(v.text, lang)]];
      });
    },
    constant(node) {
      // const X = 5 at the top level (or exported)
      if (node.type !== "lexical_declaration" || !node.text.startsWith("const")) return null;
      const top = node.parent?.type === "program" || node.parent?.parent?.type === "program";
      if (!top) return null;
      return node.namedChildren
        .filter((d) => d.type === "variable_declarator" && field(d, "value")?.type === "number")
        .map((d): [string, string] => [text(field(d, "name")), text(field(d, "value"))]);
    },
    ui,
    strings: new Set(["string", "template_string"]),
    comments: new Set(["comment"]),
    decisions: new Set([
      "if_statement",
      "for_statement",
      "for_in_statement",
      "while_statement",
      "do_statement",
      "catch_clause",
      "ternary_expression",
      "switch_case",
      "binary_expression",
    ]),
  };
}

export const typescript = spec("typescript");
export const tsx = spec("tsx");
export const javascript = spec("javascript");
