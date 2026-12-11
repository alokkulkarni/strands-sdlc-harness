"""The workspace holds the eight backend packages of SDD §5, each importable and typed."""

from __future__ import annotations

import importlib
from importlib import resources

import pytest

PACKAGES = [
    "sdlc_core", "sdlc_state", "sdlc_policy", "sdlc_runtime", "sdlc_tools", "sdlc_worker", "sdlc_api", "sdlc_cli",
]  # fmt: skip


@pytest.mark.parametrize("name", PACKAGES)
def test_package_imports_and_ships_its_type_marker(name: str) -> None:
    module = importlib.import_module(name)
    assert module.__doc__ and "SDD §5" in module.__doc__
    assert resources.files(name).joinpath("py.typed").is_file()
