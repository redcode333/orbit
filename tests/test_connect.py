from pathlib import Path

import pytest

from orbit.lab.connect import NoToken, read_token


def test_the_token_comes_from_the_environment_or_the_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SPRITES_TOKEN", raising=False)
    env = tmp_path / ".env"
    with pytest.raises(NoToken):
        read_token(env)
    env.write_text("OTHER=1\nSPRITES_TOKEN='fm2_abc=='\n")
    assert read_token(env) == "fm2_abc=="
    monkeypatch.setenv("SPRITES_TOKEN", "fm2_env")
    assert read_token(env) == "fm2_env"
