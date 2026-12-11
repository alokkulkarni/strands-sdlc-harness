"""Reading definition, governance and state files (port of sdlc-harness core `load.ts` and its tests).

sdlc-harness parses YAML as YAML 1.2 (the `yaml` package), so `on`, `yes` and `off` stay strings and unquoted dates
stay strings; a duplicate key is an error there and here (it would otherwise let a later entry hide an earlier one).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sdlc_core.load import DataError, parse_frontmatter, parse_yaml, read_data


def test_yaml_is_read_as_yaml_1_2() -> None:
    text = "on: push\nanswer: yes\nmode: off\nday: 2026-10-30\nwhen: 2026-10-30T12:00:00Z\nn: 010\no: 0o10\nt: true\n"
    assert parse_yaml(text) == {
        "on": "push",
        "answer": "yes",
        "mode": "off",
        "day": "2026-10-30",
        "when": "2026-10-30T12:00:00Z",
        "n": 10,
        "o": 8,
        "t": True,
    }


@pytest.mark.parametrize("text", ["a: 1\na: 2\n", "x:\n  b: 1\n  b: 2\n", "- {k: 1, k: 2}\n"])
def test_a_duplicate_yaml_key_is_an_error(text: str) -> None:
    with pytest.raises(DataError, match="duplicate"):
        parse_yaml(text)


def test_invalid_yaml_is_a_data_error() -> None:
    with pytest.raises(DataError):
        parse_yaml("description: a plain scalar: with a colon\n")


def test_read_data_chooses_the_parser_by_extension(tmp_path: Path) -> None:
    (tmp_path / "a.json").write_text('{"on": 1}')
    (tmp_path / "a.yaml").write_text("on: 1\n")
    (tmp_path / "a.yml").write_text("on: 2\n")
    assert read_data(tmp_path / "a.json") == {"on": 1}
    assert read_data(tmp_path / "a.yaml") == {"on": 1}
    assert read_data(tmp_path / "a.yml") == {"on": 2}


def test_a_duplicate_json_key_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "a.json").write_text('{"a": 1, "a": 2}')
    with pytest.raises(DataError, match="duplicate"):
        read_data(tmp_path / "a.json")


def test_invalid_json_is_a_data_error(tmp_path: Path) -> None:
    (tmp_path / "a.json").write_text("{")
    with pytest.raises(DataError):
        read_data(tmp_path / "a.json")


def test_frontmatter_and_body_are_split() -> None:
    assert parse_frontmatter("---\nname: x\n---\n\n# Title\nText\n") == ({"name": "x"}, "# Title\nText\n")


def test_frontmatter_handles_crlf_line_endings() -> None:
    assert parse_frontmatter("---\r\nname: x\r\n---\r\nBody\r\n") == ({"name": "x"}, "Body\r\n")


def test_frontmatter_accepts_an_empty_body() -> None:
    assert parse_frontmatter("---\nname: x\n---\n") == ({"name": "x"}, "")


def test_text_without_frontmatter_is_a_data_error() -> None:
    with pytest.raises(DataError, match="frontmatter"):
        parse_frontmatter("# no frontmatter\n")
