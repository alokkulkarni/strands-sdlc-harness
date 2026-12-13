// The value of a string literal as written, with interpolations replaced by `{}` (so `/api/accounts/${id}` reads
// `/api/accounts/{}`). Escapes are left as written: the value only feeds SQL and URL patterns.

const PREFIX = /^[@$rRuUbBfF]*/;

export function stringValue(raw: string, lang: string): string {
  const prefix = PREFIX.exec(raw)?.[0] ?? "";
  let s = raw.slice(prefix.length);
  const quote = /^("""|'''|"|'|`)/.exec(s)?.[1];
  if (quote) {
    s = s.slice(quote.length);
    if (s.endsWith(quote)) s = s.slice(0, -quote.length);
  }
  if (lang === "csharp") return prefix.includes("$") ? s.replace(/\{[^{}]*\}/g, "{}") : s;
  if (lang === "swift") return s.replace(/\\\([^)]*\)/g, "{}");
  if (lang === "kotlin" || lang === "dart")
    return s.replace(/\$\{[^}]*\}/g, "{}").replace(/\$[A-Za-z_]\w*/g, "{}");
  if (quote === "`") return s.replace(/\$\{[^}]*\}/g, "{}");
  return s;
}
