"""Data loading: YAML 1.2 as sdlc-harness parses it, JSON, and markdown frontmatter."""

import math
import time
from pathlib import Path

import pytest
from sdlc_core.load import DataError, parse_frontmatter, parse_json, parse_yaml, read_data


def test_yaml_follows_yaml_1_2_like_the_carried_parser() -> None:
    text = (
        "on: push\n"
        "answer: yes\n"
        "mode: off\n"
        "day: 2026-12-11\n"
        "when: 2026-12-11T10:00:00Z\n"
        "n: 010\n"
        "o: 0o10\n"
        "t: true\n"
    )
    assert parse_yaml(text) == {
        "on": "push",
        "answer": "yes",
        "mode": "off",
        "day": "2026-12-11",
        "when": "2026-12-11T10:00:00Z",
        "n": 10,
        "o": 8,
        "t": True,
    }


@pytest.mark.parametrize(
    "text",
    [
        "a: 1\na: 2\n",
        "outer:\n  b: 1\n  b: 2\n",
        "- x: 1\n  x: 2\n",
    ],
)
def test_yaml_refuses_duplicate_keys(text: str) -> None:
    with pytest.raises(DataError, match="duplicate"):
        parse_yaml(text)


def test_yaml_refuses_invalid_yaml() -> None:
    with pytest.raises(DataError):
        parse_yaml("key: [unclosed\n")


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("data.json", '{"a": 1}'),
        ("data.yaml", "a: 1\n"),
        ("data.yml", "a: 1\n"),
    ],
)
def test_read_data_picks_the_parser_by_extension(tmp_path: Path, name: str, text: str) -> None:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    assert read_data(path) == {"a": 1}


def test_read_data_refuses_other_extensions(tmp_path: Path) -> None:
    path = tmp_path / "data.toml"
    path.write_text("a = 1\n", encoding="utf-8")
    with pytest.raises(DataError, match=r"not a \.json"):
        read_data(path)


def test_json_refuses_duplicate_keys(tmp_path: Path) -> None:
    path = tmp_path / "dup.json"
    path.write_text('{"a": 1, "a": 2}', encoding="utf-8")
    with pytest.raises(DataError, match="duplicate"):
        read_data(path)


def test_json_refuses_invalid_json(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text('{"a": ', encoding="utf-8")
    with pytest.raises(DataError):
        read_data(path)


def test_frontmatter_splits_data_and_body() -> None:
    assert parse_frontmatter("---\nname: x\n---\n\n# Title\nText\n") == (
        {"name": "x"},
        "# Title\nText\n",
    )


def test_frontmatter_accepts_crlf() -> None:
    assert parse_frontmatter("---\r\nname: x\r\n---\r\nBody\r\n") == ({"name": "x"}, "Body\r\n")


def test_frontmatter_allows_an_empty_body() -> None:
    assert parse_frontmatter("---\nname: x\n---\n") == ({"name": "x"}, "")


def test_frontmatter_is_required() -> None:
    with pytest.raises(DataError, match="frontmatter"):
        parse_frontmatter("# No frontmatter\n")


# Parity with sdlc-harness's `yaml` package (2.x, `YAML.parse`, YAML 1.2 core schema), each case as
# that parser reads it.
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a: &x {p: 1}\nb:\n  <<: *x\n  q: 2\n", {"a": {"p": 1}, "b": {"<<": {"p": 1}, "q": 2}}),
        ("v: 1_000\nw: 0b11\nx: 1:30\n", {"v": "1_000", "w": "0b11", "x": "1:30"}),
        ("v: 0o17\nw: 0x1F\nx: 012\ny: +12\n", {"v": 15, "w": 31, "x": 12, "y": 12}),
        ("v: .5\nw: 1e3\nx: 1.\n", {"v": 0.5, "w": 1000.0, "x": 1.0}),
        ("v: yes\nw: on\nx: y\n", {"v": "yes", "w": "on", "x": "y"}),
        ("v: Null\nw: NULL\nx:\ny: ~\n", {"v": None, "w": None, "x": None, "y": None}),
        ("v: TRUE\nw: False\n", {"v": True, "w": False}),
        ("v: !!str 12\n", {"v": "12"}),
        ("1: a\n", {"1": "a"}),
        ("true: a\n", {"true": "a"}),
        ("null: a\n", {"": "a"}),
        ("1: a\ntrue: b\n", {"1": "a", "true": "b"}),
        (
            "1e3: a\n0.1: b\n1e-7: c\n-0.0: d\n0x1F: e\n.inf: f\n1.0: g\n0.000001: h\n1.5e300: i\n",
            {
                "1000": "a",
                "0.1": "b",
                "1e-7": "c",
                "0": "d",
                "31": "e",
                "Infinity": "f",
                "1": "g",
                "0.000001": "h",
                "1.5e+300": "i",
            },
        ),
        ("a: &a [1]\nb: [*a, *a]\n", {"a": [1], "b": [[1], [1]]}),
        ("", None),
    ],
)
def test_yaml_reads_as_the_carried_parser_does(text: str, expected: object) -> None:
    assert parse_yaml(text) == expected


def test_yaml_reads_non_finite_floats() -> None:
    data = parse_yaml("v: .inf\nw: -.Inf\nx: .nan\n")
    assert data["v"] == math.inf and data["w"] == -math.inf and math.isnan(data["x"])


@pytest.mark.parametrize("text", ["null: a\n~: b\n", "1: a\n1.0: b\n"])
def test_yaml_refuses_keys_the_carried_parser_finds_equal(text: str) -> None:
    with pytest.raises(DataError, match="duplicate"):
        parse_yaml(text)


def test_yaml_refuses_keys_that_collide_as_strings() -> None:
    # sdlc-harness keeps the last of `1` and `"1"`; refusing is the safer reading of a duplicate.
    with pytest.raises(DataError, match="duplicate"):
        parse_yaml('1: a\n"1": b\n')


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("[1, 2]: a\n", "key"),
        ("v: !foo 12\n", "tag"),
        ("v: !!binary aGVsbG8=\n", "tag"),
        ("a: 1\n---\nb: 2\n", "invalid YAML"),
    ],
)
def test_yaml_refuses_what_has_no_plain_data_reading(text: str, match: str) -> None:
    with pytest.raises(DataError, match=match):
        parse_yaml(text)


def test_yaml_refuses_excessive_aliases() -> None:
    # sdlc-harness's parser (yaml 2.9.1, maxAliasCount 100) counts each anchor once plus its aliases,
    # weighted by the aliases inside it, against entity expansion.
    laughs = "a: &a [x, x, x, x, x, x, x, x, x]\n" + "".join(
        f"{chr(98 + i)}: &{chr(98 + i)} [{', '.join(['*' + chr(97 + i)] * 9)}]\n" for i in range(5)
    )
    with pytest.raises(DataError, match="alias"):
        parse_yaml(laughs)
    assert parse_yaml("a: &a 1\nb: [" + ", ".join(["*a"] * 99) + "]\n")["b"] == [1] * 99
    with pytest.raises(DataError, match="alias"):
        parse_yaml("a: &a 1\nb: [" + ", ".join(["*a"] * 100) + "]\n")


def test_yaml_refuses_nesting_too_deep_to_read() -> None:
    with pytest.raises(DataError):
        parse_yaml("[" * 5000 + "]" * 5000)


@pytest.mark.parametrize("text", ['{"v": NaN}', '{"v": Infinity}', '{"v": -Infinity}'])
def test_json_refuses_non_finite_numbers(text: str) -> None:
    with pytest.raises(DataError, match="not JSON"):
        parse_json(text)


def test_yaml_writes_a_nan_key_as_javascript_does() -> None:
    assert parse_yaml(".nan: a\n") == {"NaN": "a"}


@pytest.mark.parametrize("text", ["v: !!float abc\n", "v: !!int 1_000\n", "v: !!bool yes\n"])
def test_yaml_refuses_a_core_tag_its_text_does_not_fit(text: str) -> None:
    # sdlc-harness warns (TAG_RESOLVE_FAILED) and keeps the text; a tag that cannot hold is refused here.
    with pytest.raises(DataError, match="tag"):
        parse_yaml(text)


def test_yaml_refuses_an_alias_inside_its_own_anchor() -> None:
    # sdlc-harness builds a circular list, which no schema and no JSON can hold.
    with pytest.raises(DataError, match="inside its own anchor"):
        parse_yaml("a: &a [*a]\n")


def test_json_refuses_nesting_too_deep_to_read() -> None:
    with pytest.raises(DataError, match="nested"):
        parse_json("[" * 100_000 + "]" * 100_000)


def test_yaml_counts_aliases_against_the_anchor_they_name_when_read() -> None:
    # `y` holds 99 aliases of the first `x`; redefining `x` afterwards must not make `y` light.
    # sdlc-harness refuses this document too.
    text = "a0: &x [s]\na1: &y [" + ", ".join(["*x"] * 99) + "]\nr1: &x [s]\nb1: [*y, *y, *y]\n"
    with pytest.raises(DataError, match="alias"):
        parse_yaml(text)


def test_yaml_counts_aliases_of_empty_collections() -> None:
    # sdlc-harness weighs an empty collection 0, so these aliases are never counted, and anything
    # that walks the result visits 9**5 lists; here an empty collection weighs 1.
    text = "a: &a [[], [], [], [], [], [], [], [], []]\n" + "".join(
        f"{chr(98 + i)}: &{chr(98 + i)} [{', '.join(['*' + chr(97 + i)] * 9)}]\n" for i in range(5)
    )
    with pytest.raises(DataError, match="alias"):
        parse_yaml(text)


def test_yaml_refuses_an_alias_with_no_anchor() -> None:
    with pytest.raises(DataError, match="no anchor before it"):
        parse_yaml("a: *x\n")


@pytest.mark.parametrize("text", ["%YAML 1.1\n---\non: yes\n", "%YAML 1.3\n---\na: 1\n"])
def test_yaml_refuses_a_version_other_than_1_2(text: str) -> None:
    # sdlc-harness reads a `%YAML 1.1` document by YAML 1.1 rules (`on: yes` is {"true": true});
    # this reader knows only 1.2, so it refuses rather than read the file differently.
    with pytest.raises(DataError, match="version"):
        parse_yaml(text)


def test_yaml_reads_a_1_2_directive() -> None:
    assert parse_yaml("%YAML 1.2\n---\non: yes\n") == {"on": "yes"}


@pytest.mark.parametrize("text", ["a: x\x85b\n", "a: x\u2028b\n", "a: x\u2029b\n"])
def test_yaml_refuses_characters_read_as_line_breaks_only_here(text: str) -> None:
    # The parser here breaks lines at U+0085, U+2028 and U+2029, as YAML 1.1 does; sdlc-harness keeps them.
    with pytest.raises(DataError, match="line break"):
        parse_yaml(text)


@pytest.mark.parametrize("text", ["v: !!set {a, b}\n", "v: !!omap [a: 1]\n", "v: !foo {a: 1}\n", "v: !!map [a]\n"])
def test_yaml_refuses_a_collection_tag_outside_the_core_schema(text: str) -> None:
    with pytest.raises(DataError, match="tag"):
        parse_yaml(text)


def test_yaml_reads_core_collection_tags() -> None:
    assert parse_yaml("v: !!map {a: !!seq [1]}\n") == {"v": {"a": [1]}}


def test_yaml_refuses_an_explicit_float_tag_on_an_integer() -> None:
    # sdlc-harness's float needs a point or an exponent; it warns and keeps "1".
    with pytest.raises(DataError, match="tag"):
        parse_yaml("v: !!float 1\n")


@pytest.mark.parametrize(
    "text", ["v: 9007199254740992\n", "v: -9007199254740992\n", "123456789012345678901: a\n", "v: " + "9" * 5000 + "\n"]
)
def test_yaml_refuses_integers_javascript_cannot_hold_exactly(text: str) -> None:
    # sdlc-harness rounds them to the nearest double; a value read differently is refused here.
    with pytest.raises(DataError, match="integer"):
        parse_yaml(text)


def test_yaml_reads_the_largest_safe_integers() -> None:
    assert parse_yaml("a: 9007199254740991\nb: -9007199254740991\n") == {"a": 2**53 - 1, "b": -(2**53 - 1)}


def test_yaml_writes_large_whole_float_keys_as_javascript_does() -> None:
    assert parse_yaml("1.2345678901234568e20: a\n9007199254740992.0: b\n") == {
        "123456789012345680000": "a",
        "9007199254740992": "b",
    }


@pytest.mark.parametrize("text", ['{"v": 9007199254740992}', '{"v": ' + "9" * 5000 + "}"])
def test_json_refuses_integers_javascript_cannot_hold_exactly(text: str) -> None:
    with pytest.raises(DataError, match="integer"):
        parse_json(text)


def _parse_seconds(keys: int, runs: int) -> float:
    text = "".join(f"k{i}: {i}\n" for i in range(keys))
    best = math.inf
    for _ in range(runs):
        started = time.perf_counter()
        assert len(parse_yaml(text)) == keys
        best = min(best, time.perf_counter() - started)
    return best


def test_yaml_checks_duplicate_keys_in_linear_time() -> None:
    # Comparing each key with every earlier one took 69 s for 30,000 keys (critic round 2, F-9; REQ-STA-004). Twenty
    # times the keys take about twenty times as long when the check is linear; the limit is twice that growth, which a
    # quadratic check passes (a list scanned with `in` gives about 70 times, even under coverage). The growth, not a
    # wall-clock limit, is checked, so a slow machine does not fail it (owner, 2026-12-15). Each large parse is timed
    # beside its small ones; a second pair is timed only when the first is over the limit and not far past it.
    for _ in range(2):
        small = _parse_seconds(5_000, runs=3)
        large = _parse_seconds(100_000, runs=1)
        if large < 40 * small or large >= 80 * small:
            break
    assert large < 40 * small, f"100,000 keys took {large:.2f} s, 5,000 took {small:.2f} s ({large / small:.1f}x)"
