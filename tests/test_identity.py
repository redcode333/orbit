from pathlib import Path

from orbit.identity import owner_id


def test_the_owner_id_is_random_and_stays_with_the_database(tmp_path: Path) -> None:
    first = owner_id(tmp_path / "a.db")
    assert owner_id(tmp_path / "a.db") == first
    assert owner_id(tmp_path / "b.db") != first
    assert len(first) == 8 and int(first, 16) >= 0
