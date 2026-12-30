from pathlib import Path

import pytest

from orbit.paths import data_dir, move_data


def test_the_data_folder_is_outside_the_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ORBIT_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert data_dir() == tmp_path / "Orbit" and data_dir().is_dir()


def test_old_files_are_moved_once_and_never_overwrite(tmp_path: Path) -> None:
    project, data = tmp_path / "p", tmp_path / "d"
    project.mkdir()
    data.mkdir()
    (project / ".env").write_text("A=1")
    (project / "orbit.db").write_text("old")
    assert move_data(project, data) == [".env", "orbit.db"]
    assert not (project / ".env").exists() and (data / "orbit.db").read_text() == "old"
    (project / "orbit.db").write_text("another")
    assert move_data(project, data) == []
    assert (data / "orbit.db").read_text() == "old"
