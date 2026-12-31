"""Nothing is written outside Orbit until the owner says Yes to exactly that write.

The write is saved with the job before the owner is asked, and the same saved one is shown and
then carried out, so what is written is what was agreed to.
"""

from orbit.box import Box, BoxError
from orbit.github import GitHub, GitHubError, Proposal
from orbit.memory.secrets import looks_secret
from orbit.models import Frozen
from orbit.sheet import excel


class Write(Frozen):
    """One new file: the folder inside Orbit, its name and the whole of it."""

    folder: str
    name: str
    content: str
    # An Excel sheet instead of text: its rows. `content` then says what is in it, to be read.
    rows: tuple[tuple[str | float, ...], ...] = ()

    def shown(self) -> str:
        return (
            f"Press Yes and I will write the file {self.name} into Box, folder "
            f"Orbit/{self.folder}. It will say:\n\n{self.content}"
        )


async def carry_out(write: Write, box: Box) -> str:
    """Say what happened, in words for the owner."""
    if looks_secret(write.content) or looks_secret(write.name):
        return "I did not write it: it looks like it holds a key."
    try:
        data = excel(write.rows) if write.rows else write.content.encode()
        name = await box.upload(write.folder, write.name, data)
    except BoxError as error:
        return f"I could not write it: {error}."
    return f"Saved {name} in Box, folder Orbit/{write.folder}."


async def open_pull_request(proposal: Proposal, github: GitHub) -> str:
    """Say what happened, in words for the owner."""
    try:
        url = await github.open(proposal)
    except GitHubError as error:
        return f"I could not open the pull request: {error}."
    return f"Opened a pull request: {url} I have not merged it."
