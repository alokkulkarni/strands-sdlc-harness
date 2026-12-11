"""The JSON Schema formats the carried schemas use (`date`, `date-time`, `uri`), checked as sdlc-harness's
ajv-formats checks them: a real calendar date, an RFC 3339 date-time with its time zone, an absolute URI."""

from __future__ import annotations

import pytest

from sdlc_core.formats import is_date, is_date_time, is_uri


@pytest.mark.parametrize("value", ["2026-10-30", "2024-02-29", "2026-12-31"])
def test_valid_dates(value: str) -> None:
    assert is_date(value)


@pytest.mark.parametrize("value", ["2026-02-30", "2025-02-29", "2026-1-1", "2026-13-01", "next sprint", "20261030", ""])
def test_invalid_dates(value: str) -> None:
    assert not is_date(value)


@pytest.mark.parametrize(
    "value", ["2026-10-30T12:00:00Z", "2026-10-30T12:00:00.123Z", "2026-10-30T12:00:00+01:00", "2026-10-30t12:00:00z"]
)
def test_valid_date_times(value: str) -> None:
    assert is_date_time(value)


@pytest.mark.parametrize(
    "value", ["2026-10-30T12:00:00", "2026-10-30", "2026-10-30T25:00:00Z", "2026-02-30T12:00:00Z", "now", ""]
)
def test_invalid_date_times(value: str) -> None:
    assert not is_date_time(value)


@pytest.mark.parametrize("value", ["https://example.com/x?y=1#z", "http://gateway:4000", "urn:isbn:0451450523", "mailto:a@b"])
def test_valid_uris(value: str) -> None:
    assert is_uri(value)


@pytest.mark.parametrize("value", ["not a uri", "/relative/path", "example.com", "http://exa mple.com", ""])
def test_invalid_uris(value: str) -> None:
    assert not is_uri(value)
