// Deterministic draw.io sources (REQ-RE-003 dependency levels, REQ-RE-005 screen flow): boxes on a grid and edges
// between them, every label escaped (module directories, table and library names, routes are repository text). The
// draw.io desktop CLI exports them (`harness docs diagram export`, SDD 07 §6); drawio-architect restyles them.

export interface Box {
  id: string;
  label: string;
}
export interface Link {
  from: string;
  to: string;
  label?: string;
}

/** Boxes per diagram; past this the rest are summarised in one box (a diagram of thousands helps nobody). */
export const MAX_BOXES = 400;

/** XML-escaped, without what XML 1.0 cannot carry: control characters, lone surrogates (Array.from yields them as
 * one-unit strings; a real pair stays whole), U+FFFE and U+FFFF. */
const escape = (s: string): string =>
  Array.from(s, (ch) => {
    const c = ch.charCodeAt(0);
    if (c < 32 && c !== 9 && c !== 10 && c !== 13) return "";
    if (ch.length === 1 && ((c >= 0xd800 && c <= 0xdfff) || c === 0xfffe || c === 0xffff))
      return "";
    return ch;
  })
    .join("")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

/** An mxfile with one page: `name` boxes laid out on a grid, links between boxes that are drawn. */
export function mxfile(name: string, boxes: Box[], links: Link[]): string {
  const shown = boxes.slice(0, MAX_BOXES);
  if (boxes.length > MAX_BOXES)
    shown.push({ id: "more", label: `… ${boxes.length - MAX_BOXES} more (see the JSON)` });
  const ids = new Set(shown.map((b) => b.id));
  const cols = Math.max(1, Math.ceil(Math.sqrt(shown.length)));
  const cells = shown.map((b, i) => {
    const x = (i % cols) * 240;
    const y = Math.floor(i / cols) * 120;
    return `        <mxCell id="${escape(b.id)}" value="${escape(b.label)}" style="rounded=1;whiteSpace=wrap;html=0;" vertex="1" parent="1">\n          <mxGeometry x="${x}" y="${y}" width="200" height="60" as="geometry" />\n        </mxCell>`;
  });
  const seen = new Set<string>();
  const edges = links
    .filter((l) => ids.has(l.from) && ids.has(l.to))
    .filter((l) => {
      const k = `${l.from}\0${l.to}\0${l.label ?? ""}`;
      return seen.has(k) ? false : (seen.add(k), true);
    })
    .map(
      (l, i) =>
        `        <mxCell id="e${i + 1}" value="${escape(l.label ?? "")}" style="endArrow=classic;html=0;" edge="1" source="${escape(l.from)}" target="${escape(l.to)}" parent="1">\n          <mxGeometry relative="1" as="geometry" />\n        </mxCell>`,
    );
  return [
    `<mxfile host="sdlc-harness">`,
    `  <diagram name="${escape(name)}" id="${escape(name.replace(/\s+/g, "-"))}">`,
    `    <mxGraphModel grid="1" gridSize="10" page="0">`,
    `      <root>`,
    `        <mxCell id="0" />`,
    `        <mxCell id="1" parent="0" />`,
    ...cells,
    ...edges,
    `      </root>`,
    `    </mxGraphModel>`,
    `  </diagram>`,
    `</mxfile>`,
    "",
  ].join("\n");
}
