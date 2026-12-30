"""Ordinary tests never touch the real data folder."""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def own_data_folder(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not request.node.get_closest_marker("live"):
        monkeypatch.setenv("ORBIT_HOME", str(tmp_path / "home"))
