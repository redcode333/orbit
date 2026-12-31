"""The GitHub side of a Scout's work: looking for skills, and working out a change to one file."""

import asyncio

from pydantic import BaseModel

from orbit.brain.brain import Brain
from orbit.brain.settings import Who
from orbit.check import check_scripts
from orbit.data import as_data
from orbit.github import LONGEST_SHOWN, GitHub, GitHubError, Proposal, Skill, may_change
from orbit.helpers.common import instructions
from orbit.interfaces import Tools
from orbit.lab.fly import FlyError
from orbit.lab.lab import LabError
from orbit.memory.secrets import looks_secret
from orbit.models import Done, Failed, Frozen, JobView, Outcome, Role, Task
from orbit.outside_reading.reading import OutsideError, clean_pages
from orbit.search import Page
from orbit.store import name_of

# How much of a skill is read and handed to a Builder.
MOST_GUIDE = 6000


class Errand(Frozen):
    """What a Scout is sent to GitHub for."""

    do: str
    query: str = ""
    # skills: the small task to try one on.
    sample: str = ""
    kind: str = "words"
    # pr: the repository the owner named, the file, and the change.
    repo: str = ""
    path: str = ""
    change: str = ""


class Shelf(Frozen):
    """Skills found, for the owner to pick from."""

    skills: tuple[Skill, ...]


class Proposed(Frozen):
    proposal: Proposal


class Rewrite(BaseModel):
    title: str
    content: str


def proposed(job: JobView) -> Proposal | None:
    """The pull request this job is waiting to be told Yes or No about."""
    for task in reversed(job.tasks):
        if task.helper == Role.SCOUT and task.brief.github and task.result:
            errand = Errand.model_validate_json(task.brief.github)
            if errand.do == "pr":
                return Proposed.model_validate_json(task.result).proposal
    return None


class Repos:
    def __init__(self, brain: Brain, github: GitHub | None) -> None:
        self.brain = brain
        self.github = github

    async def run(self, task: Task, tools: Tools) -> Outcome:
        if self.github is None:
            return Failed(why="GitHub is not connected.")
        errand = Errand.model_validate_json(task.brief.github)
        try:
            if errand.do == "find":
                return await self._find(self.github, errand, tools)
            return await self._change(self.github, task, errand, tools)
        except GitHubError as error:
            return Failed(why=str(error))

    async def _find(self, github: GitHub, errand: Errand, tools: Tools) -> Outcome:
        await tools.progress(f"looking for skills: {errand.query}")
        skills = await github.skills(errand.query)
        if not skills:
            return Failed(why="I found no skill for that on GitHub")
        # What a skill says was written by a stranger, so what cannot be seen is taken out.
        pages = [Page(url=s.url, title=s.about or s.title, content=s.text) for s in skills]
        try:
            async with tools.copy("outside_reading") as copy:
                clean = await clean_pages(copy, pages, most=MOST_GUIDE)
        except OutsideError as error:
            return Failed(why=f"the skills could not be read safely: {error}")
        read = {page.url: page for page in clean}
        kept = tuple(
            s.model_copy(update={"text": read[s.url].content, "about": read[s.url].title})
            for s in skills
            if s.url in read
        )
        await tools.progress(f"running their code in {len(kept)} sealed copies")
        said = await asyncio.gather(*(self._ran(github, skill, tools) for skill in kept))
        kept = tuple(s.model_copy(update={"checked": c}) for s, c in zip(kept, said, strict=True))
        return Done(result=Shelf(skills=kept).model_dump_json(), evidence="from GitHub search")

    async def _ran(self, github: GitHub, skill: Skill, tools: Tools) -> str:
        """Each skill in a copy of its own, so that none can touch another."""
        scripts, total = await github.scripts(skill.repo, skill.path)
        if not scripts:
            return "I could not read its code." if total else "It has no code, only instructions."
        try:
            async with tools.copy("skill check") as copy:
                return await check_scripts(copy, scripts, total)
        except (LabError, FlyError, OSError):
            return "Its code could not be checked. Read it before you use it."

    async def _change(self, github: GitHub, task: Task, errand: Errand, tools: Tools) -> Outcome:
        if why := may_change(errand.repo, errand.path):
            return Failed(why=why)
        await tools.progress(f"reading {errand.path} in {errand.repo}")
        base = await github.default_branch(errand.repo)
        old, sha = await github.file(errand.repo, errand.path)
        if looks_secret(old):
            return Failed(why="that file seems to hold a key, so I will not pass it to the model")
        model = self.brain.model(task.job_id, Who.BUILDER, name_of(task.key))
        asked = (
            f"The change the owner wants: {errand.change}\nThe file: {errand.path}\n\n"
            f"{as_data('the file as it is now', old or '(there is no such file yet)')}"
        )
        made = (await model.ask(asked, Rewrite, system=instructions("rewrite"))).value
        new = made.content if made.content.endswith("\n") else made.content + "\n"
        proposal = Proposal(
            repo=errand.repo,
            path=errand.path,
            base=base,
            title=" ".join(made.title.split())[:70] or f"Change {errand.path}",
            old=old,
            new=new,
            sha=sha,
        )
        if new == old:
            return Failed(why="nothing would change")
        if looks_secret(new):
            return Failed(why="the new file looked like it held a key")
        if len(proposal.diff()) > LONGEST_SHOWN:
            return Failed(why="the change is too long to show you before you say Yes")
        return Done(
            result=Proposed(proposal=proposal).model_dump_json(), evidence="not yet written"
        )
