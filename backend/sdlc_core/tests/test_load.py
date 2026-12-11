"""Data loading: YAML 1.2 as sdlc-harness parses it, JSON, and markdown frontmatter."""

from pathlib import Path

import pytest
from sdlc_core.load import DataError, parse_frontmatter, parse_yaml, read_data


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
