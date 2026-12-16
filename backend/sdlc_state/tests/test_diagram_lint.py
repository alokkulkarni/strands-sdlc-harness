"""The draw.io layout lint (carried SDD 07 §6, D-44 (12); REQ-AGT-010, REQ-DOC-004).

Ported from sdlc-harness `21adf8c` `packages/cli/test/diagram-lint.test.ts`: every case that exercises the lint itself
(the XML reader, the label lines, the segment test, each rule, compressed pages, lintDrawio), named after upstream's
titles, plus the `contentBounds` case of `packages/cli/test/diagram.test.ts`. The cases of the `harness docs diagram
lint` command (its output, exit codes and directory walk) are not ported: the command is not in D-51's `sdlc` command
list. The cases of `harness plan complete`'s lint of a drawio-architect node are not ported either: they test plan
complete, not the lint. Upstream's growth tests compare the time of a small and a large input (8 times the input under
24 times the time); its one wall-clock limit (an unterminated attribute failing within 500 ms) is a growth check here.
"""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from sdlc_state import diagram_lint
from sdlc_state.diagram_lint import (
    MAX_BYTES,
    MAX_LAYOUT,
    MAX_VERTICES,
    Box,
    Element,
    LintFinding,
    Point,
    content_bounds,
    decode_xml,
    find,
    label_lines,
    lint_drawio,
    lint_drawio_file,
    lint_line,
    parse_style,
    parse_xml,
    segment_enters,
)
from sdlc_state.errors import UsageError

# --- upstream's fixtures -------------------------------------------------------------------------------------------


def vertex(
    id: str,
    x: float | str,
    y: float | str,
    w: float | str,
    h: float | str,
    value: str = "",
    style: str = "rounded=1;whiteSpace=wrap;html=1;",
    parent: str = "1",
) -> str:
    return (
        f'<mxCell id="{id}" value="{value}" style="{style}" vertex="1" parent="{parent}">'
        f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>'
    )


def edge(
    id: str,
    source: str | None,
    target: str | None,
    style: str = "html=1;endArrow=block;",
    points: list[tuple[float, float]] | None = None,
) -> str:
    ends = (f' source="{source}"' if source else "") + (f' target="{target}"' if target else "")
    inner = (
        '<Array as="points">' + "".join(f'<mxPoint x="{x}" y="{y}"/>' for x, y in points) + "</Array>" if points else ""
    )
    return (
        f'<mxCell id="{id}" value="Calls [HTTPS]" style="{style}" edge="1" parent="1"{ends}>'
        f'<mxGeometry relative="1" as="geometry">{inner}</mxGeometry></mxCell>'
    )


TITLE = vertex(
    "title",
    0,
    0,
    400,
    60,
    value="&lt;b&gt;Accounts · C4 container view&lt;/b&gt;&lt;br&gt;CHG-0007 · 2026-11-06",
    style="text;harness=title;whiteSpace=wrap;html=1;",
)
LEGEND = vertex(
    "legend",
    0,
    900,
    300,
    90,
    value="Legend",
    style="harness=legend;container=1;whiteSpace=wrap;verticalAlign=top;",
) + vertex("legend-1", 10, 30, 120, 40, value="Container", parent="legend")


def page(cells: str, name: str = "Containers") -> str:
    return (
        f'<diagram id="p" name="{name}"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
        f"{cells}</root></mxGraphModel></diagram>"
    )


def doc(*pages: str) -> str:
    return f'<mxfile host="sdlc-harness">{"".join(pages)}</mxfile>'


def rules(text: str) -> list[str]:
    return [f.rule for f in lint_drawio(text)]


ORTHO = "edgeStyle=orthogonalEdgeStyle;html=1;"
GOOD = doc(
    page(
        TITLE
        + LEGEND
        + vertex("web", 100, 200, 200, 80, value="&lt;b&gt;Web app&lt;/b&gt;&lt;br&gt;[React]")
        + vertex("api", 500, 200, 200, 80, value="&lt;b&gt;Accounts API&lt;/b&gt;&lt;br&gt;[Java 21]")
        + vertex("db", 500, 500, 200, 80, value="Accounts DB", style="shape=cylinder3;whiteSpace=wrap;html=1;")
        + edge("e1", "web", "api", style=ORTHO)
        + edge("e2", "api", "db", style=ORTHO)
    )
)

# upstream's floor under the small time, 0.05 ms, in seconds
FLOOR = 0.05e-3


def best_of(runs: int, work: Callable[[], object]) -> float:
    best = math.inf
    for _ in range(runs):
        started = time.perf_counter()
        work()
        best = min(best, time.perf_counter() - started)
    return best


def why(text: str) -> str:
    try:
        parse_xml(text)
    except UsageError as err:
        return str(err)
    return "parsed"


# --- diagram-lint.test.ts: the rules (SDD 07 §6) -------------------------------------------------------------------


def test_passes_a_clean_view_with_a_title_block_and_a_legend() -> None:
    assert lint_drawio(GOOD) == []


def test_finds_overlapping_shapes_but_not_a_containers_children_wholly_inside_it() -> None:
    boundary = (
        vertex("sys", 80, 150, 700, 500, value="Accounts", style="container=1;dashed=1;verticalAlign=top;")
        + vertex("web", 20, 50, 200, 80, value="Web", parent="sys")
        + vertex("api", 400, 50, 200, 80, value="API", parent="sys")
    )
    assert lint_drawio(doc(page(TITLE + LEGEND + boundary))) == []
    spill = boundary.replace('x="400" y="50"', 'x="600" y="50"', 1)  # api sticks out of sys
    assert rules(doc(page(TITLE + LEGEND + spill))) == ["overlap"]
    siblings = vertex("a", 100, 100, 200, 100, value="A") + vertex("b", 250, 150, 200, 100, value="B")
    found = lint_drawio(doc(page(TITLE + LEGEND + siblings)))
    assert [(f.rule, f.cells) for f in found] == [("overlap", ("a", "b"))]
    assert re.search(r"a and b overlap", found[0].message)
    # touching edges do not overlap
    touching = siblings.replace('x="250" y="150"', 'x="300" y="100"', 1)
    assert rules(doc(page(TITLE + LEGEND + touching))) == []


def test_finds_a_label_that_overflows_its_shape_wrapping_outside_labels_and_the_default_font_size_count() -> None:
    long = "A very long label that will not fit on one line at all"
    nowrap = vertex("n", 100, 100, 120, 60, value=long, style="rounded=1;")
    found = lint_drawio(doc(page(TITLE + LEGEND + nowrap)))
    assert [f.rule for f in found] == ["label-overflow"]
    assert re.search(r"add whiteSpace=wrap", found[0].message)
    # wrapped into 112 px: 15 characters a line, 4 lines of 14.4 px need 58 px (52 available at h=60)
    wrapped = vertex("w", 100, 100, 120, 60, value=long)
    assert rules(doc(page(TITLE + LEGEND + wrapped))) == ["label-overflow"]
    assert rules(doc(page(TITLE + LEGEND + wrapped.replace('height="60"', 'height="90"', 1)))) == []
    person = vertex("p", 100, 100, 30, 60, value=long, style="shape=umlActor;verticalLabelPosition=bottom;")
    assert rules(doc(page(TITLE + LEGEND + person))) == []
    big = vertex("b", 100, 100, 120, 30, value="Title", style="fontSize=24;")
    assert rules(doc(page(TITLE + LEGEND + big))) == ["label-overflow"]
    assert label_lines("&lt;b&gt;A&lt;/b&gt;", False) == ["&lt;b&gt;A&lt;/b&gt;"]
    assert label_lines("<b>A</b><br/>B&amp;C\nD", True) == ["A", "B&C", "D"]


def test_finds_an_edge_without_both_ends_and_one_routed_through_another_shape() -> None:
    shapes = (
        vertex("a", 100, 200, 100, 60, value="A")
        + vertex("m", 300, 200, 100, 60, value="M")
        + vertex("z", 500, 200, 100, 60, value="Z")
    )
    assert rules(doc(page(TITLE + LEGEND + shapes + edge("e", "a", None)))) == ["edge-ends"]
    through = lint_drawio(doc(page(TITLE + LEGEND + shapes + edge("e", "a", "z"))))
    assert [(f.rule, f.cells) for f in through] == [("edge-through", ("e", "m"))]
    assert re.search(r"passes through m", through[0].message)
    around = edge("e", "a", "z", points=[(150, 150), (550, 150)])
    assert rules(doc(page(TITLE + LEGEND + shapes + around))) == []


def test_finds_an_orthogonal_edge_with_a_diagonal_leg_waypoints_or_exit_and_entry_points_fix_it() -> None:
    shapes = vertex("a", 100, 100, 100, 60, value="A") + vertex("b", 400, 400, 100, 60, value="B")
    assert rules(doc(page(TITLE + LEGEND + shapes + edge("e", "a", "b", style=ORTHO)))) == ["edge-route"]
    corner = edge("e", "a", "b", style=ORTHO, points=[(150, 430)])
    assert rules(doc(page(TITLE + LEGEND + shapes + corner))) == []
    ports = edge("e", "a", "b", style=f"{ORTHO}exitX=0.5;exitY=1;entryX=0;entryY=0.5;", points=[(150, 430)])
    assert rules(doc(page(TITLE + LEGEND + shapes + ports))) == []


def test_counts_at_most_25_shapes_besides_the_title_block_the_legend_and_their_children() -> None:
    many = "".join(vertex(f"v{i}", (i % 6) * 150, 100 + (i // 6) * 120, 100, 60, value=f"S{i}") for i in range(26))
    assert rules(doc(page(TITLE + LEGEND + many))) == ["too-many"]
    fine = re.sub(r'<mxCell id="v25"[\s\S]*?</mxCell>', "", many, count=1)
    assert rules(doc(page(TITLE + LEGEND + fine))) == []


def test_needs_a_title_block_with_a_version_or_change_id_and_a_date_and_a_legend_on_every_page() -> None:
    body = vertex("a", 100, 200, 100, 60, value="A")
    assert rules(doc(page(body))) == ["title", "legend"]
    undated = TITLE.replace(" · 2026-11-06", "", 1)
    found = lint_drawio(doc(page(undated + LEGEND + body)))
    assert [f.rule for f in found] == ["title"]
    assert re.search(r"needs a version v<major>\.<minor> or a change ID", found[0].message)
    versioned = TITLE.replace("CHG-0007", "v1.2", 1)
    assert rules(doc(page(versioned + LEGEND + body))) == []
    two = lint_drawio(doc(page(TITLE + LEGEND + body, "One"), page(body, "Two")))
    assert [(f.page, f.rule) for f in two] == [("Two", "title"), ("Two", "legend")]


def test_refuses_a_compressed_page_and_malformed_xml_and_reads_a_bare_mxgraphmodel() -> None:
    compressed = lint_drawio(
        doc(
            '<diagram id="p" name="Page-1">'
            "7VdLc5swEP41HJMBBDYcbZM2h3SamU4nyVG2ZFAiI0eWg51fH60QmIedpjN5JSVwkgfnEsUAJ2HwA4ESbXI7pE7oIcXJAw5VHgP0bL/"
            "</diagram>",
            "",
        )
    )
    assert [f.rule for f in compressed] == ["compressed"]
    assert re.search(r"save it uncompressed", compressed[0].message)
    assert rules("<mxfile><diagram>") == ["xml"]
    assert rules("<mxfile a=b></mxfile>") == ["xml"]
    assert rules("<mxfile></other>") == ["xml"]
    assert rules("<mxfile/>") == ["xml"]
    bare = (
        '<?xml version="1.0"?><!-- a comment --><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
        f"{TITLE}{LEGEND}</root></mxGraphModel>"
    )
    assert lint_drawio(bare) == []


def test_reads_xml_in_one_pass_the_work_grows_linearly_with_the_file_growth_test() -> None:
    cell = (
        '<mxCell id="x" value="&amp;&lt;" vertex="1" parent="1">'
        '<mxGeometry x="1" y="2" width="3" height="4" as="geometry"/></mxCell>'
    )

    def timed(n: int) -> float:
        text = f"<mxfile><diagram><mxGraphModel><root>{cell * n}</root></mxGraphModel></diagram></mxfile>"
        return best_of(3, lambda: parse_xml(text))

    timed(2000)  # warm up
    small = timed(4000)
    large = timed(32000)
    assert large / max(small, FLOOR) < 8 * 3
    # an unterminated attribute of a large file fails fast, without backtracking (upstream: within 500 ms; here the
    # growth from 25,000 to 200,000 characters, not a wall-clock limit)
    bad = f'<mxfile a="{"x" * 200000}'
    assert rules(bad) == ["xml"]
    short = f'<mxfile a="{"x" * 25000}'
    best_of(3, lambda: rules(bad))  # warm up
    assert best_of(3, lambda: rules(bad)) / max(best_of(3, lambda: rules(short)), FLOOR) < 8 * 3


def test_a_large_view_is_reported_as_too_many_shapes_without_the_pairwise_checks_linear_work_growth_test() -> None:
    def view(n: int) -> str:
        return doc(
            page(
                TITLE
                + LEGEND
                + "".join(vertex(f"v{i}", i * 5, 100, 100, 60, value=f"S{i}") for i in range(n))
                + "".join(edge(f"e{i}", f"v{i}", f"v{i + 1}") for i in range(n - 1))
            )
        )

    big = lint_drawio(view(2000))
    assert [f.rule for f in big] == ["too-many"]
    assert re.search(r"2000 vertices .*the layout rules run up to 200", big[0].message)

    def timed(n: int) -> float:
        text = view(n)
        return best_of(3, lambda: lint_drawio(text))

    timed(1000)
    assert timed(16000) / max(timed(2000), FLOOR) < 8 * 3


def test_stays_linear_for_a_large_legend_many_title_blocks_and_a_label_full_of_angle_brackets_growth_tests() -> None:
    def best(text: str) -> float:
        return best_of(5, lambda: lint_drawio(text))

    def legend(n: int) -> str:
        return doc(
            page(
                TITLE
                + vertex("legend", 0, 0, 10, 10, style="harness=legend;container=1;")
                + "".join(vertex(f"l{i}", i, 0, 5, 5, value="", parent="legend") for i in range(n))
            )
        )

    best(legend(32000))  # warm up at the large size
    assert best(legend(32000)) / max(best(legend(4000)), FLOOR) < 8 * 3

    def titles(n: int) -> str:
        return doc(
            page(LEGEND + "".join(vertex(f"t{i}", i, 0, 5, 5, value="", style="harness=title;") for i in range(n)))
        )

    best(titles(32000))
    assert best(titles(32000)) / max(best(titles(4000)), FLOOR) < 8 * 3

    def label(n: int) -> str:
        return doc(page(TITLE + LEGEND + vertex("a", 0, 200, 10, 10, value="&lt;" * n)))

    best(label(160000))
    assert best(label(160000)) / max(best(label(20000)), FLOOR) < 8 * 3


def test_reports_hostile_labels_as_findings_not_crashes() -> None:
    bad = vertex("a", 0, 200, 10, 10, value="&amp;#9999999;")
    lint_drawio(doc(page(TITLE + LEGEND + bad)))  # does not raise
    lines = vertex("b", 0, 200, 10, 10, value="x&#10;" * 500000, style="rounded=1;")
    assert rules(doc(page(TITLE + LEGEND + lines))) == ["label-overflow"]


def test_reports_a_deeply_nested_file_as_a_finding_not_a_crash() -> None:
    deep = f"<mxfile>{'<a>' * 100000}{'</a>' * 100000}</mxfile>"
    assert rules(deep) == ["xml"]
    # read whole, with no recursion: the finding is that it has no page, not that it could not be read
    assert lint_drawio(deep) == [LintFinding(rule="xml", message="no <diagram> page and no <mxGraphModel>", cells=())]


def test_tests_a_segment_against_a_boxs_open_interior() -> None:
    box = Box(x=100, y=100, w=100, h=100)
    assert segment_enters(Point(0, 150), Point(300, 150), box) is True
    assert segment_enters(Point(0, 100), Point(300, 100), box) is False  # along the border
    assert segment_enters(Point(0, 0), Point(50, 50), box) is False
    assert segment_enters(Point(150, 150), Point(150, 150), box) is True  # a waypoint inside
    assert segment_enters(Point(50, 50), Point(50, 50), box) is False
    assert segment_enters(Point(150, 0), Point(150, 300), Box(x=100, y=100, w=0.5, h=100)) is False


# --- diagram-lint.test.ts: the XML reader refuses what is not well-formed (round 4, P2-3) ---------------------------

LINE22 = (
    '<mxCell id="sessions"value="sessions" style="rounded=0;" vertex="1" parent="1">'
    '<mxGeometry x="10" y="10" width="120" height="40" as="geometry"/></mxCell>'
)


def test_two_attributes_with_no_whitespace_between_them_as_in_the_owners_diagram_line_22() -> None:
    findings = lint_drawio(doc(page(f"{TITLE}{LEGEND}\n{LINE22}")))
    assert len(findings) == 1
    assert (findings[0].page, findings[0].rule, findings[0].cells) == (None, "xml", ())
    assert re.fullmatch(
        r"not well-formed XML at line 2, column \d+: attributes id and value are not separated by whitespace",
        findings[0].message,
    )
    assert why('<a x="1"y="2"/>') == (
        "not well-formed XML at line 1, column 9: attributes x and y are not separated by whitespace"
    )
    # XML's whitespace is space, tab, CR and LF only
    for sep in ["\u00a0", "\f", "\v", "\u2028", "\u3000"]:
        assert re.match(r"not well-formed XML", why(f'<a x="1"{sep}y="2"/>')), json.dumps(sep)
    for sep in [" ", "\t", "\r\n", "\n"]:
        assert parse_xml(f'<a x="1"{sep}y="2"/>').children[0].attrs == {"x": "1", "y": "2"}
    # a name from the file is cut in the message
    long = why(f'<a {"n" * 3000}="1" {"n" * 3000}="2"/>')
    assert re.search(r"attribute n{80}… is given twice", long)
    assert len(long) < 300
    assert re.search(r"attribute n{80}… without a value$", why(f"<a {'n' * 3000}/>"))
    end = why("<a></" + "b\n" * 3000 + ">")
    assert re.search(r'unexpected </"b\\nb\\n.*…">$', end)
    assert len(end) < 300
    assert re.search(r"not separated by whitespace", why("<a x='1'y='2'/>"))


def test_a_duplicate_attribute_an_unquoted_value_a_stray_lt_or_amp_in_a_value_an_unknown_entity() -> None:
    assert re.search(r"attribute x is given twice", why('<a x="1" x="2"/>'))
    assert re.search(r"attribute __proto__ is given twice", why('<a __proto__="1" __proto__="2"/>'))
    assert re.search(r"attribute x's value is not quoted", why("<a x=1/>"))
    assert re.search(r"attribute x's value holds a < \(write &lt;\)", why('<a x="a<b"/>'))
    assert re.search(
        r"attribute x's value holds a & that is no entity reference \(write &amp;\)", why('<a x="a & b"/>')
    )
    assert re.search(r"no entity reference", why('<a x="&nbsp;"/>'))
    assert re.search(r"no entity reference", why('<a x="&#;"/>'))
    assert re.search(r"no entity reference", why('<a x="&#x;"/>'))
    # what draw.io writes is read as before
    fine = parse_xml("""<a x="&amp; &lt;b&gt; &quot;q&quot; &apos;s&apos; &#10;&#xa;&#x41;" y='"' z="'" w=""/>""")
    assert fine.children[0].attrs == {"x": "& <b> \"q\" 's' \n\nA", "y": '"', "z": "'", "w": ""}
    assert re.search(r"no entity reference", why('<a x="&#XA;"/>'))


def test_stays_linear_for_one_tag_with_very_many_attributes_and_a_value_full_of_entities_growth_test() -> None:
    def best(text: str) -> float:
        return best_of(5, lambda: parse_xml(text))

    def attrs(n: int) -> str:
        return "<a " + " ".join(f'a{i}="&amp;&#10;"' for i in range(n)) + "/>"

    best(attrs(64000))
    assert best(attrs(64000)) / max(best(attrs(8000)), FLOOR) < 8 * 3

    def value(n: int) -> str:
        return f'<a x="{"&#1" * n}0;"/>'

    assert re.search(r"no entity reference", why(value(10)))

    def ampersands(n: int) -> str:
        return f'<a x="{"&amp;&#x41;&#10;" * n}"/>'

    best(ampersands(80000))
    assert best(ampersands(80000)) / max(best(ampersands(10000)), FLOOR) < 8 * 3


# --- diagram.test.ts: contentBounds ---------------------------------------------------------------------------------


def model(cells: str) -> Element:
    return parse_xml(
        f'<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>{cells}</root></mxGraphModel>'
    ).children[0]


def test_covers_shapes_through_their_groups_edge_waypoints_and_end_points_and_labels_placed_outside() -> None:
    assert content_bounds(
        model(
            '<mxCell id="g" vertex="1" parent="1"><mxGeometry x="100" y="100" width="300" height="200" as="geometry"/>'
            "</mxCell>"
            '<mxCell id="c" vertex="1" parent="g"><mxGeometry x="250" y="150" width="100" height="100" as="geometry"/>'
            "</mxCell>"
            '<mxCell id="e" edge="1" parent="1"><mxGeometry relative="1" as="geometry">'
            '<mxPoint x="20" y="40" as="sourcePoint"/><Array as="points"><mxPoint x="50" y="600"/></Array>'
            "</mxGeometry></mxCell>"
            '<mxCell id="l" value="x" vertex="1" parent="e"><mxGeometry x="-0.5" relative="1" as="geometry"/></mxCell>'
        )
    ) == Box(x=20, y=40, w=430, h=560)
    # a person's label below its shape: 1.2 x the font size a line plus 4 px, 0.6 x the font size a character plus
    # 4 px each side, centred under the shape
    assert content_bounds(
        model(
            '<mxCell id="p" value="Customer" style="shape=umlActor;verticalLabelPosition=bottom;fontSize=10;" '
            'vertex="1" parent="1"><mxGeometry x="0" y="0" width="30" height="60" as="geometry"/></mxCell>'
        )
    ) == Box(x=-13, y=0, w=56, h=76)
    assert content_bounds(model("")) is None
    # a connected edge's stale end points (draw.io keeps them after a move) are not counted; loose ends are
    assert content_bounds(
        model(
            '<mxCell id="a" vertex="1" parent="1"><mxGeometry x="0" y="0" width="10" height="10" as="geometry"/>'
            "</mxCell>"
            '<mxCell id="b" vertex="1" parent="1"><mxGeometry x="50" y="0" width="10" height="10" as="geometry"/>'
            "</mxCell>"
            '<mxCell id="e" edge="1" parent="1" source="a" target="b"><mxGeometry relative="1" as="geometry">'
            '<mxPoint x="-900" y="-900" as="sourcePoint"/><mxPoint x="900" y="900" as="targetPoint"/>'
            "</mxGeometry></mxCell>"
            '<mxCell id="f" edge="1" parent="1" source="a"><mxGeometry relative="1" as="geometry">'
            '<mxPoint x="-900" y="-900" as="sourcePoint"/><mxPoint x="70" y="30" as="targetPoint"/>'
            "</mxGeometry></mxCell>"
        )
    ) == Box(x=0, y=0, w=70, h=30)


# --- beyond upstream's cases -----------------------------------------------------------------------------------------
# Upstream reaches lintLine and lintDrawioFile only through `harness plan complete` and the command, and the rest of
# these through the cases above. Each case here holds a behaviour of upstream's code that its own cases leave open.


def test_the_limits_are_upstreams() -> None:
    assert (MAX_VERTICES, MAX_LAYOUT, MAX_BYTES) == (25, 200, 8 * 1024 * 1024)


def test_lint_line_names_the_page_when_there_is_one() -> None:
    # upstream's plan complete prints `<file>: <lintLine>`, as in "ctx.drawio: title: no title block..."
    finding = LintFinding(rule="title", message="no title block: add one", cells=())
    assert lint_line(finding) == "title: no title block: add one"
    assert (
        lint_line(LintFinding(rule="legend", message="no legend", cells=(), page="Two"))
        == "page Two: legend: no legend"
    )
    assert lint_line(LintFinding(rule="legend", message="no legend", cells=(), page="")) == "legend: no legend"


def test_lint_drawio_file_reads_the_file_and_checks_its_size_first(tmp_path: Path) -> None:
    good = tmp_path / "good.drawio"
    good.write_text(GOOD, encoding="utf-8")
    assert lint_drawio_file(good) == []
    assert lint_drawio_file(str(good)) == []
    # bytes that are not UTF-8 are replaced, as Node's readFileSync(path, "utf8") does; CR LF is kept as written
    odd = tmp_path / "odd.drawio"
    text = doc(page(TITLE + LEGEND + vertex("a", 100, 200, 100, 60, value="cafe")))
    odd.write_bytes(text.encode("utf-8").replace(b"cafe", b"caf\xe9"))
    assert lint_drawio_file(odd) == []
    cr = tmp_path / "cr.drawio"
    cr.write_bytes(b'<mxfile>\r<a x="1"y="2"/></mxfile>')
    assert [f.message for f in lint_drawio_file(cr)] == [
        "not well-formed XML at line 1, column 18: attributes x and y are not separated by whitespace"
    ]
    big = tmp_path / "big.drawio"
    with big.open("wb") as handle:
        handle.truncate(MAX_BYTES + 1)
    assert lint_drawio_file(big) == [LintFinding(rule="file", message="the file is over 8388608 bytes", cells=())]
    with pytest.raises(FileNotFoundError):
        lint_drawio_file(tmp_path / "nope.drawio")


def test_lint_drawio_refuses_text_over_the_size_bound_counted_as_upstream_counts_it() -> None:
    over = LintFinding(rule="file", message="the file is over 8388608 bytes", cells=())
    assert lint_drawio(" " * (MAX_BYTES + 1)) == [over]
    assert rules(" " * MAX_BYTES) == ["xml"]
    # JavaScript counts a character outside the BMP as two
    assert lint_drawio("\U0001f600" * (MAX_BYTES // 2 + 1)) == [over]


def test_the_reader_names_every_way_a_file_is_not_well_formed() -> None:
    cases = {
        "<!-- open": "unterminated comment",
        "<?xml open": "unterminated declaration",
        "<a><![CDATA[ open</a>": "unterminated CDATA",
        "<!DOCTYPE open": "unterminated declaration",
        "<a></a": "unterminated end tag",
        "</a>": 'unexpected </"a">',
        "<a></b>": 'unexpected </"b">',
        "<": "a tag without a name",
        "< a/>": "a tag without a name",
        "<a": "unterminated start tag",
        "<a ": "unterminated start tag",
        "<a =": "an attribute without a name",
        "<a x": "attribute x without a value",
        "<a x=": "attribute x's value is not quoted",
        '<a x="1': "attribute x's value is not closed",
        "<a><b>": "<b> is not closed",
    }
    for text, reason in cases.items():
        assert why(text).endswith(f": {reason}"), (text, why(text))
    assert why("<a>\n<b>\n</c>") == 'not well-formed XML at line 3, column 1: unexpected </"c">'
    assert why("<a></a>") == "parsed"


def test_the_reader_counts_columns_and_cuts_names_in_utf16_code_units_as_javascript_does() -> None:
    assert why("\U0001f600<a x=1/>") == "not well-formed XML at line 1, column 8: attribute x's value is not quoted"
    # 80 code units end inside the pair of the 80th character; JSON.stringify escapes the lone half
    end = why(f"<a></{'n' * 79}\U0001f600>")
    assert end.endswith('unexpected </"' + "n" * 79 + '\\ud83d…">'), end
    # JSON.stringify escapes control characters, a quote and a backslash, and keeps the rest
    assert why('<a></x"\\\t\x01é>').endswith('unexpected </"x\\"\\\\\\t\\u0001é">')


def test_the_reader_keeps_text_cdata_comments_and_declarations_as_upstream_does() -> None:
    root = parse_xml('<?xml version="1.0"?><!DOCTYPE x><a>one<!-- c --><![CDATA[<two>]]><b/>three</a>after')
    assert root.name == "#root"
    assert root.text == "after"
    a = root.children[0]
    assert (a.name, a.text, [c.name for c in a.children]) == ("a", "one<two>three", ["b"])
    assert parse_xml("no tags").text == "no tags"
    assert [e.attrs["n"] for e in find(parse_xml('<r><d n="1"><d n="2"/></d><x><d n="3"/></x></r>'), "d")] == [
        "1",
        "2",
        "3",
    ]


def test_decode_xml_decodes_named_decimal_and_hex_entities_and_keeps_the_rest() -> None:
    assert decode_xml("&lt;&gt;&amp;&quot;&apos;&#65;&#x42;&#X43;&nbsp;&#1114111;&#x110000;&#99999999;&") == (
        "<>&\"'AB&#X43;&nbsp;\U0010ffff&#x110000;&#99999999;&"
    )
    assert decode_xml("&#0;&#xD800;") == "\x00\ud800"
    # the port's one departure: upstream decodes these two to the source text of Object.prototype's functions
    assert decode_xml("&toString;&valueOf;") == "&toString;&valueOf;"


def test_parse_style_keeps_a_bare_word_and_trims_keys_and_values() -> None:
    assert parse_style(" rounded = 1 ;;ellipse; html=1;a=b=c;=x") == {
        "rounded": "1",
        "ellipse": "1",
        "html": "1",
        "a": "b=c",
        "": "x",
    }
    assert parse_style("\u00a0shape\u3000=\ufeffcloud\u00a0") == {"shape": "cloud"}
    assert parse_style("__proto__=x;__proto__;toString;a=1") == {"toString": "1", "a": "1"}


def test_label_lines_strip_tags_once_and_keep_an_unclosed_one() -> None:
    assert label_lines("a<BR >b<br\t/>c<br/ >d", True) == ["a", "b", "cd"]
    assert label_lines("a<b c", True) == ["a<b c"]
    assert label_lines("a&nbsp;b\r\nc\rd", True) == ["a b", "c\rd"]
    assert label_lines("a\r\nb", False) == ["a", "b"]


def test_a_cell_in_a_userobject_or_object_takes_its_id_and_label_from_the_wrapper() -> None:
    wrapped = (
        '<UserObject id="u" label="A very long label indeed"><mxCell style="rounded=1;" vertex="1" parent="1">'
        '<mxGeometry x="100" y="200" width="40" height="40" as="geometry"/></mxCell></UserObject>'
        '<object id="o" label=""><mxCell id="inner" value="ignored label that is long" style="rounded=1;" '
        'vertex="1" parent="1"><mxGeometry x="300" y="200" width="40" height="40" as="geometry"/></mxCell></object>'
        '<object id="empty"></object><other id="x"/>'
    )
    found = lint_drawio(doc(page(TITLE + LEGEND + wrapped)))
    assert [(f.rule, f.cells) for f in found] == [("label-overflow", ("u",))]


def test_label_overflow_messages_print_numbers_as_javascript_does() -> None:
    long = "A very long label that will not fit on one line at all"

    def message(cell: str) -> str:
        found = lint_drawio(doc(page(TITLE + LEGEND + cell)))
        assert [f.rule for f in found] == ["label-overflow"], found
        return found[0].message

    assert message(vertex("n", 100, 100, 120, 60, value=long, style="rounded=1;")) == (
        "n's label needs 389 px at font size 12 but the shape is 120\u00d760: enlarge the shape, shorten the label "
        "or add whiteSpace=wrap"
    )
    assert message(vertex("w", 100, 100, 120, 60, value=long)) == (
        "w's label needs 4 lines at font size 12 but the shape is 120\u00d760: enlarge the shape, shorten the label"
    )
    assert message(vertex("b", 100, 100, 120, 30, value="Title", style="fontSize=24;")) == (
        "b's label needs 72 px at font size 24 but the shape is 120\u00d730: enlarge the shape, shorten the label "
        "or add whiteSpace=wrap"
    )
    wrap = "whiteSpace=wrap;fontSize=12.5;"
    shapes = {
        ("1e21", "1e-7"): "1e+21\u00d71e-7",
        ("123456789012345678901", "0.0000015"): "123456789012345680000\u00d70.0000015",
        ("100.25", "0.001"): "100.25\u00d70.001",
        ("1e300", "-1.5e300"): "1e+300\u00d7-1.5e+300",
    }
    for (w, h), shown in shapes.items():
        cell = (
            f'<mxCell id="s" value="A" style="{wrap}" vertex="1" parent="1">'
            f'<mxGeometry x="100" y="200" width="{w}" height="{h}" as="geometry"/></mxCell>'
        )
        assert message(cell) == (
            f"s's label needs 1 lines at font size 12.5 but the shape is {shown}: enlarge the shape, shorten the label"
        )
    # a font size of 0 (or none that is a number) is the default 12
    assert message(vertex("z", 100, 200, 120, 10, value="Title", style="fontSize=0;")) == (
        "z's label needs 36 px at font size 12 but the shape is 120\u00d710: enlarge the shape, shorten the label "
        "or add whiteSpace=wrap"
    )
    assert "at font size 12 " in message(vertex("z", 100, 200, 120, 10, value="Title", style="fontSize=big;"))
    # a font so large that the width is infinite still reads (JavaScript's Math.ceil(Infinity) is Infinity)
    huge = message(vertex("h", 100, 200, 120, 30, value="Title", style="rounded=1;fontSize=1e308;"))
    assert huge.startswith("h's label needs Infinity px at font size 1e+308 ")
    # a word longer than a line takes several; a line with no room at all cannot hold one
    assert message(vertex("l", 100, 200, 40, 30, value="abcdefghijkl x y")).startswith("l's label needs 4 lines")
    assert message(vertex("l", 100, 200, 40, 30, value=" abcdefghijkl\tx y ")).startswith("l's label needs 4 lines")
    # a shape of no width (or -0) is printed as JavaScript prints 0
    for w in ("0", "-0"):
        assert message(vertex("o", 100, 200, w, 60, value="A", style="rounded=1;")) == (
            "o's label needs 8 px at font size 12 but the shape is 0\u00d760: enlarge the shape, shorten the label "
            "or add whiteSpace=wrap"
        )
    assert message(vertex("t", 100, 200, 10, 300, value="a")).startswith("t's label needs Infinity lines")
    assert message(vertex("t", 100, 200, 10, 300, value="a&#10;")).startswith("t's label needs Infinity lines")


def test_label_widths_count_utf16_code_units_as_javascript_does() -> None:
    emoji = vertex("e", 100, 200, 30, 60, value="\U0001f600\U0001f600", style="rounded=1;")
    found = lint_drawio(doc(page(TITLE + LEGEND + emoji)))
    assert [f.message for f in found] == [
        "e's label needs 29 px at font size 12 but the shape is 30\u00d760: enlarge the shape, shorten the label "
        "or add whiteSpace=wrap"
    ]


def test_labels_placed_outside_are_not_measured_and_blank_labels_are_skipped() -> None:
    long = "A very long label that will not fit on one line at all"
    outside = [
        "labelPosition=right;",
        "labelPosition=left;",
        "verticalLabelPosition=top;",
        "verticalLabelPosition=bottom;",
    ]
    for style in outside:
        assert rules(doc(page(TITLE + LEGEND + vertex("o", 100, 200, 20, 20, value=long, style=style)))) == []
    centred = "labelPosition=center;verticalLabelPosition=middle;"
    assert rules(doc(page(TITLE + LEGEND + vertex("c", 100, 200, 20, 20, value=long, style=centred)))) == [
        "label-overflow"
    ]
    assert rules(doc(page(TITLE + LEGEND + vertex("b", 100, 200, 1, 1, value=" &#10; ", style="rounded=1;")))) == []


def test_edge_messages_name_the_route_and_number_it_as_javascript_does() -> None:
    shapes = vertex("a", 100.5, 100, 100, 60, value="A") + vertex("b", 400, 400, 100, 60, value="B")
    found = lint_drawio(doc(page(TITLE + LEGEND + shapes + edge("e", "a", "b", style=ORTHO))))
    assert [f.message for f in found] == [
        "orthogonal edge e (a \u2192 b) has a diagonal leg from (150.5, 130) to (450, 430): add waypoints "
        "(or exitX/exitY, entryX/entryY) so every leg is horizontal or vertical"
    ]
    # in the order the route meets them: n on the first leg, m on the second, though m is listed first
    line = (
        vertex("a", 100, 200, 100, 60, value="A")
        + vertex("m", 300, 300, 100, 60, value="M")
        + vertex("n", 300, 100, 100, 60, value="N")
        + vertex("z", 700, 200, 100, 60, value="Z")
    )
    through = lint_drawio(doc(page(TITLE + LEGEND + line + edge("e", "a", "z", points=[(350, 130), (350, 330)]))))
    assert [(f.message, f.cells) for f in through] == [
        (
            "edge e (a \u2192 z) passes through n, m: add waypoints that route it around them",
            ("e", "n", "m"),
        )
    ]
    assert lint_drawio(doc(page(TITLE + LEGEND + line + edge("e", "a", None)))) == [
        LintFinding(
            rule="edge-ends",
            message="edge e needs both a source and a target vertex: connect each end to a shape",
            cells=("e",),
        )
    ]


def test_an_edge_needs_vertices_at_both_ends_and_may_pass_through_their_containers() -> None:
    shapes = (
        vertex("sys", 50, 150, 700, 300, value="", style="container=1;")
        + vertex("a", 50, 50, 100, 60, value="A", parent="sys")
        + vertex("z", 450, 50, 100, 60, value="Z", parent="sys")
    )
    assert rules(doc(page(TITLE + LEGEND + shapes + edge("e", "a", "z")))) == []
    # an end that is an edge, an unknown cell, or a layer is no vertex
    for target in ["e0", "nope", "1"]:
        cells = shapes + edge("e0", "a", "z") + edge("e", "a", target)
        assert rules(doc(page(TITLE + LEGEND + cells))) == ["edge-ends"], target
    # an edge's label is not a vertex: it overlaps nothing and is not counted
    label = '<mxCell id="lbl" value="Calls" vertex="1" parent="e"><mxGeometry x="200" y="200" as="geometry"/></mxCell>'
    assert rules(doc(page(TITLE + LEGEND + shapes + edge("e", "a", "z") + label))) == []


def test_exit_and_entry_points_offsets_and_waypoints_inside_a_container_are_made_absolute() -> None:
    shapes = (
        vertex("sys", 100, 100, 600, 400, value="", style="container=1;")
        + vertex("a", 50, 50, 100, 60, value="A", parent="sys")
        + vertex("b", 350, 250, 100, 60, value="B", parent="sys")
    )
    # an edge drawn inside the container: its waypoint is relative to it
    cell = (
        '<mxCell id="e" style="edgeStyle=orthogonalEdgeStyle;exitX=1;exitY=0.5;exitDx=0;entryX=0.5;entryY=0;'
        'entryDy=-0;" '
        'edge="1" parent="sys" source="a" target="b"><mxGeometry relative="1" as="geometry"><Array as="points">'
        '<mxPoint x="400" y="80"/></Array></mxGeometry></mxCell>'
    )
    assert rules(doc(page(TITLE + LEGEND + shapes + cell))) == []
    offset = cell.replace("exitDx=0", "exitDx=0;exitDy=7", 1)
    found = lint_drawio(doc(page(TITLE + LEGEND + shapes + offset)))
    assert [f.message for f in found] == [
        "orthogonal edge e (a \u2192 b) has a diagonal leg from (250, 187) to (500, 180): add waypoints "
        "(or exitX/exitY, entryX/entryY) so every leg is horizontal or vertical"
    ]
    # exitY without exitX leaves the exit at the shape's centre, (200, 180), level with the waypoint
    half = cell.replace("exitX=1;exitY=0.5;", "exitY=0;", 1)
    assert rules(doc(page(TITLE + LEGEND + shapes + half))) == []


def test_overlaps_cover_containers_by_style_or_by_children_and_descendants_wholly_inside() -> None:
    # a container by its children, not its style
    group = vertex("g", 100, 100, 400, 300, value="", style="rounded=1;") + vertex(
        "in", 10, 10, 100, 60, value="", parent="g"
    )
    assert rules(doc(page(TITLE + LEGEND + group))) == []
    # the inner one listed first
    inner_first = vertex("in", 10, 10, 100, 60, value="", parent="g") + vertex("g", 100, 100, 400, 300, value="")
    assert rules(doc(page(TITLE + LEGEND + inner_first))) == []
    # a container holding another vertex that is not its descendant overlaps it
    other = vertex("g", 100, 100, 400, 300, value="", style="container=1;") + vertex("x", 150, 150, 50, 50, value="")
    assert rules(doc(page(TITLE + LEGEND + other))) == ["overlap"]
    # a grandchild wholly inside counts as nested
    deep = group + vertex("gc", 5, 5, 20, 20, value="", parent="in")
    assert rules(doc(page(TITLE + LEGEND + deep))) == []


def test_parent_chains_that_loop_or_run_deep_are_cut_at_64_levels() -> None:
    cycle = vertex("p", 100, 200, 50, 50, value="", parent="q") + vertex("q", 300, 200, 50, 50, value="", parent="p")
    assert rules(doc(page(TITLE + LEGEND + cycle))) == []
    # 80 shapes each wholly inside its parent: a shape more than 64 levels above another is not its ancestor
    chain = vertex("c0", 100, 200, 10, 10, value="") + "".join(
        vertex(f"c{i}", 0, 0, 10, 10, value="", parent=f"c{i - 1}") for i in range(1, 80)
    )
    found = lint_drawio(doc(page(TITLE + LEGEND + chain)))
    assert [f.rule for f in found] == ["overlap"] * 120 + ["too-many"]
    assert found[0].cells == ("c0", "c65")
    assert content_bounds(model(chain)) == Box(x=100, y=200, w=10, h=10)


def test_furniture_is_the_title_the_legend_and_their_descendants_whatever_the_order() -> None:
    children_first = vertex("leaf", 1, 1, 2, 2, value="", parent="mid") + vertex(
        "mid", 1, 1, 5, 5, value="", parent="legend2"
    )
    legend2 = vertex("legend2", 0, 900, 300, 90, value="", style="harness=legend;container=1;")
    many = "".join(vertex(f"v{i}", (i % 6) * 150, 100 + (i // 6) * 120, 100, 60, value="") for i in range(25))
    assert rules(doc(page(TITLE + children_first + legend2 + many))) == []
    loop = vertex("l1", 1000, 0, 5, 5, value="", parent="l2") + vertex("l2", 1100, 0, 5, 5, value="", parent="l1")
    assert rules(doc(page(TITLE + LEGEND + many + loop))) == ["too-many"]


def test_the_title_block_reads_ascii_digits_and_word_boundaries_only() -> None:
    body = vertex("a", 100, 200, 100, 60, value="A")

    def title(value: str, id: str = "title", y: float = 0) -> str:
        return vertex(id, 0, y, 400, 60, value=value, style="text;harness=title;whiteSpace=wrap;html=1;")

    assert rules(doc(page(title("Accounts v1.2 2026-11-06") + LEGEND + body))) == []
    assert rules(doc(page(title("Accounts xv1.2 2026-11-06") + LEGEND + body))) == ["title"]
    assert rules(doc(page(title("Accounts v1.\u0662 2026-11-06") + LEGEND + body))) == ["title"]
    assert rules(doc(page(title("Accounts CHG-7 \u0662026-11-06") + LEGEND + body))) == ["title"]
    assert rules(doc(page(title("Accounts éCHG-7 2026-11-06") + LEGEND + body))) == []
    found = lint_drawio(doc(page(title("Accounts") + title("Other", "t2", 100) + LEGEND)))
    assert [(f.rule, f.cells) for f in found] == [("title", ("title", "t2"))]


def test_several_pages_are_named_or_numbered_and_a_compressed_one_among_them_is_named() -> None:
    unnamed = page("").replace(' name="Containers"', "", 1)
    compressed = '<diagram id="c">abc</diagram>'
    found = lint_drawio(doc(unnamed, compressed, page(TITLE + LEGEND), page("")))
    assert [(f.page, f.rule) for f in found] == [
        ("1", "title"),
        ("1", "legend"),
        ("2", "compressed"),
        ("Containers", "title"),
        ("Containers", "legend"),
    ]
    assert lint_drawio(doc(compressed))[0].page is None
    assert lint_drawio(doc(page("", name=""), compressed))[0].page == ""
    # a page with no <root> has no cells
    assert rules(doc('<diagram name="x"><mxGraphModel/></diagram>')) == ["title", "legend"]
    assert rules("<mxfile><nothing/></mxfile>") == ["xml"]


def test_a_page_the_rules_cannot_read_is_a_finding_never_a_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(model: Element, page: str | None) -> list[LintFinding]:
        raise ValueError("broken")

    monkeypatch.setattr(diagram_lint, "_lint_page", broken)
    assert lint_drawio(doc(page(""), page("", name="Two"))) == [
        LintFinding(rule="xml", message="the page cannot be read: broken", cells=(), page="Containers"),
        LintFinding(rule="xml", message="the page cannot be read: broken", cells=(), page="Two"),
    ]
    assert lint_drawio("<mxGraphModel/>") == [
        LintFinding(rule="xml", message="the page cannot be read: broken", cells=())
    ]


def test_numbers_are_read_as_javascripts_number_reads_them() -> None:
    def x_of(value: str) -> float:
        bounds = content_bounds(
            model(
                f'<mxCell id="a" vertex="1" parent="1"><mxGeometry x="{value}" y="0" width="10" height="10" '
                'as="geometry"/></mxCell>'
            )
        )
        assert bounds is not None
        return bounds.x

    cases = {
        "12": 12,
        " 5 ": 5,
        "\u00a05\ufeff": 5,
        "": 0,
        "  ": 0,
        "0x10": 16,
        "0X1f": 31,
        "0b11": 3,
        "0o17": 15,
        "+.5": 0.5,
        "-.5e1": -5,
        "1.": 1,
        "5.e1": 50,
        "007": 7,
        "-12.5": -12.5,
        "Infinity": 0,
        "-Infinity": 0,
        "1e999": 0,
        "0x" + "f" * 300: 0,
        "1_0": 0,
        "inf": 0,
        "nan": 0,
        "-0x1": 0,
        "0x": 0,
        "0b12": 0,
        "0o9": 0,
        ".": 0,
        "1e": 0,
        "\u0663": 0,
        "\x1c5": 0,
        "1" * 5000 + "x": 0,
    }
    for value, expected in cases.items():
        assert x_of(value) == expected, value


def test_content_bounds_places_labels_on_every_side_and_skips_relative_vertices() -> None:
    def bounds(style: str, value: str = "ab") -> Box | None:
        return content_bounds(
            model(
                f'<mxCell id="a" value="{value}" style="{style}" vertex="1" parent="1">'
                '<mxGeometry x="100" y="100" width="20" height="20" as="geometry"/></mxCell>'
            )
        )

    # a label of 2 characters at font size 10: 20 px wide (12 + 8) and 16 px high (12 + 4)
    assert bounds("fontSize=10;verticalLabelPosition=top;") == Box(x=100, y=84, w=20, h=36)
    assert bounds("fontSize=10;labelPosition=right;") == Box(x=100, y=100, w=40, h=20)
    assert bounds("fontSize=10;labelPosition=left;") == Box(x=80, y=100, w=40, h=20)
    assert bounds("fontSize=10;", value="&lt;b&gt;&lt;/b&gt;") == Box(x=100, y=100, w=20, h=20)
    assert bounds("html=1;fontSize=10;verticalLabelPosition=bottom;", value="&lt;b&gt;&lt;/b&gt;") == Box(
        x=100, y=100, w=20, h=20
    )
    assert bounds("fontSize=0;labelPosition=right;") == Box(x=100, y=100, w=28, h=20)
    # a relative vertex is not a shape of the page
    assert (
        content_bounds(
            model('<mxCell id="r" vertex="1" parent="1"><mxGeometry x="5" y="5" relative="1" as="geometry"/></mxCell>')
        )
        is None
    )
    # an edge inside a group is placed through the group; a relative group adds nothing
    grouped = (
        '<mxCell id="g" vertex="1" parent="1"><mxGeometry x="100" y="100" width="10" height="10" as="geometry"/>'
        "</mxCell>"
        '<mxCell id="rg" vertex="1" parent="1"><mxGeometry x="500" y="500" relative="1" as="geometry"/></mxCell>'
        '<mxCell id="e" edge="1" parent="g"><mxGeometry relative="1" as="geometry"><Array as="points">'
        '<mxPoint x="50" y="50"/></Array></mxGeometry></mxCell>'
        '<mxCell id="f" edge="1" parent="rg" source="g"><mxGeometry relative="1" as="geometry">'
        '<mxPoint x="0" y="0" as="targetPoint"/></mxGeometry></mxCell>'
    )
    assert content_bounds(model(grouped)) == Box(x=0, y=0, w=150, h=150)


def test_numbers_are_printed_as_javascripts_number_to_string_prints_them() -> None:
    # the lint never prints NaN (each printed number is finite or a width past the largest double), but the printer
    # is JavaScript's for every number
    shown = [
        (0.0, "0"),
        (-0.0, "0"),
        (120.0, "120"),
        (-12.5, "-12.5"),
        (14.399999999999999, "14.399999999999999"),
        (0.1 + 0.2, "0.30000000000000004"),
        (1e21, "1e+21"),
        (1e20, "100000000000000000000"),
        (123456789012345678901, "123456789012345680000"),
        (1e-6, "0.000001"),
        (1e-7, "1e-7"),
        (1.5e-7, "1.5e-7"),
        (-2.5e-300, "-2.5e-300"),
        (5e-324, "5e-324"),
        (1.7976931348623157e308, "1.7976931348623157e+308"),
        (math.inf, "Infinity"),
        (-math.inf, "-Infinity"),
        (math.nan, "NaN"),
    ]
    for value, text in shown:
        assert diagram_lint._js_str(value) == text, value
