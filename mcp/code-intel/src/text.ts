// Helpers for scanning repository content in linear time (REQ-SEC-006: a hostile file must not hang extraction).

/** index → 1-based line, by binary search over the newline offsets (computed once per text). */
export function lineIndex(text: string): (index: number) => number {
  const breaks: number[] = [];
  for (let i = text.indexOf("\n"); i >= 0; i = text.indexOf("\n", i + 1)) breaks.push(i);
  return (index) => {
    let lo = 0;
    let hi = breaks.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if ((breaks[mid] as number) < index) lo = mid + 1;
      else hi = mid;
    }
    return lo + 1;
  };
}

/** A node's text when it is short (receivers, names); undefined for long expressions, which are never typed anyway. */
export const MAX_RECEIVER = 200;

/** Whether `text` shows the number `n` whole: 100 is in `x > 100` and `100;` but not in `1000`, `2100` or `100.5`. */
export function showsNumber(text: string, n: string): boolean {
  for (let at = text.indexOf(n); at >= 0; at = text.indexOf(n, at + 1)) {
    const before = text[at - 1] ?? "";
    const after = text.slice(at + n.length, at + n.length + 2);
    if (/[\d.]/.test(before)) continue;
    if (/^\d/.test(after) || /^\.\d/.test(after)) continue;
    return true;
  }
  return false;
}

/** `s` without trailing characters from `chars`, in linear time (a regex like /[.:]+$/ is quadratic on a long run of
 * them that does not end the string). */
export function trimEnd(s: string, chars: string): string {
  let end = s.length;
  while (end > 0 && chars.includes(s[end - 1] as string)) end--;
  return end === s.length ? s : s.slice(0, end);
}

/** The part of a URL or path before its first `?` or `#`, in linear time. */
export function beforeQuery(s: string): string {
  const q = s.indexOf("?");
  const h = s.indexOf("#");
  const at = q < 0 ? h : h < 0 ? q : Math.min(q, h);
  return at < 0 ? s : s.slice(0, at);
}
