"""What the watcher saw a program do."""

from orbit.models import Frozen


class Report(Frozen):
    exit_code: int
    stdout: str
    stderr: str
    truncated: bool
    seconds: float
    # "time", "output", "processes", "memory" or "activity" when the watcher ended it.
    stopped: str | None
    keys_opened: tuple[str, ...]
    # Fake keys from the environment that turned up somewhere.
    env_keys_taken: tuple[str, ...]
    connections: tuple[str, ...]
    programs: tuple[str, ...]
    files_changed: tuple[str, ...]
    # Files outside the ordinary ones that it tried to open. Only filled when asked for.
    read: tuple[str, ...] = ()
    wrote: tuple[str, ...] = ()

    @property
    def flagged(self) -> bool:
        """True if it reached for something it had no business with."""
        return bool(self.keys_opened or self.env_keys_taken or self.connections)
