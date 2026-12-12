"""The JSON Schema formats the carried schemas use, with ajv-formats semantics."""

import json
from pathlib import Path

import pytest
from sdlc_core.formats import is_date, is_date_time, is_uri


@pytest.mark.parametrize("value", ["2026-12-11", "2024-02-29", "2026-01-31"])
def test_valid_dates(value: str) -> None:
    assert is_date(value)


@pytest.mark.parametrize(
    "value", ["2026-02-30", "2025-02-29", "2026-13-01", "2026-1-1", "20261211", "", "2026-12-11T00:00:00Z"]
)
def test_invalid_dates(value: str) -> None:
    assert not is_date(value)


@pytest.mark.parametrize(
    "value",
    [
        "2026-12-11T10:00:00Z",
        "2026-12-11T10:00:00.123Z",
        "2026-12-11T10:00:00+01:00",
        "2026-12-11t10:00:00z",
        "2026-12-11 10:00:00Z",  # ajv-formats accepts a space separator
        "2026-12-31T23:59:60Z",  # a leap second at 23:59 UTC
    ],
)
def test_valid_date_times(value: str) -> None:
    assert is_date_time(value)


@pytest.mark.parametrize(
    "value",
    [
        "2026-12-11T10:00:00",
        "2026-12-11",
        "2026-02-30T10:00:00Z",
        "2026-12-11T25:00:00Z",
        "2026-12-11Tnoon",
        "2026-12-31T23:59:60+05:00",
        "",
    ],
)
def test_invalid_date_times(value: str) -> None:
    assert not is_date_time(value)


@pytest.mark.parametrize(
    "value", ["http://gateway:4000", "https://example.com/a?b=c#d", "urn:isbn:0451450523"]
)
def test_valid_uris(value: str) -> None:
    assert is_uri(value)


@pytest.mark.parametrize(
    "value", ["not a uri", "/relative/path", "example.com", "http://exa mple.com", ""]
)
def test_invalid_uris(value: str) -> None:
    assert not is_uri(value)


def test_formats_agree_with_ajv_formats() -> None:
    """Every string of the golden file, as ajv-formats 3.0.1 judged it (fuzzed, plus every space as
    the date-time separator)."""
    golden = json.loads((Path(__file__).parent / "data" / "golden" / "ajv-formats.json").read_text(encoding="utf-8"))
    checks = {"date": is_date, "date-time": is_date_time, "uri": is_uri}
    for name, check in checks.items():
        wrong = [s for s, bit in zip(golden["strings"], golden[name], strict=True) if check(s) != (bit == "1")]
        assert wrong == [], name
