"""Scout searches the web for one question and hands on what the pages say, with their links.

Pages are somebody else's words, so they are cleaned inside a sealed copy before anything else
sees them. It asks no model.
"""

from collections.abc import Sequence

from orbit.helpers.files import Files
from orbit.helpers.repos import Repos
from orbit.helpers.results import Facts
from orbit.interfaces import Tools
from orbit.models import Done, Failed, Finding, Outcome, Task
from orbit.outside_reading.reading import OutsideError, clean_pages
from orbit.search import Search, SearchError


class Scout:
    def __init__(
        self, search: Search, files: Files | None = None, repos: Repos | None = None
    ) -> None:
        self.search = search
        self.files = files
        self.repos = repos

    async def run(self, task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        if task.brief.github:
            if self.repos is None:
                return Failed(why="GitHub is not connected.")
            return await self.repos.run(task, tools)
        if task.brief.files:
            if self.files is None:
                return Failed(why="Box is not connected.")
            return await self.files.run(task, tools)
        question = task.brief.approach or task.brief.goal
        await tools.progress(f"searching the web: {question}")
        try:
            pages = await self.search.find(question)
        except SearchError as error:
            return Failed(why=str(error))
        if not pages:
            return Failed(why="the search gave no links, so nothing can be trusted")
        try:
            async with tools.copy("outside_reading") as copy:
                pages = await clean_pages(copy, pages)
        except OutsideError as error:
            return Failed(why=f"the pages could not be read safely: {error}")
        if not pages:
            return Failed(why="nothing on the pages could be read safely")
        facts = "\n\n".join(f"{p.title} ({p.url})\n{p.content}" for p in pages)
        links = "\n".join(page.url for page in pages)
        return Done(
            result=Facts(facts=facts, links=links, pages=pages).model_dump_json(), evidence=links
        )
