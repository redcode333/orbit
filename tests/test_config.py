from pathlib import Path

import pytest
from pydantic import ValidationError

from orbit.config import Limits, load_limits

ROOT = Path(__file__).parent.parent


def test_the_shipped_config_file_loads() -> None:
    limits = load_limits(ROOT / "orbit.toml")
    assert limits.max_running_helpers >= limits.max_running_per_job >= 1


def test_a_misspelt_limit_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "orbit.toml"
    path.write_text("max_runing_helpers = 2\n")
    with pytest.raises(ValidationError):
        load_limits(path)


def test_a_limit_of_zero_is_an_error() -> None:
    with pytest.raises(ValidationError):
        Limits(max_running_helpers=0)
