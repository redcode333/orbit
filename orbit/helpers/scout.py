"""Scout searches the web for one question and hands on what the pages say, with their links.

It runs no code, so it takes no sealed copy and asks no model.
"""

from collections.abc import Sequence

from orbit.helpers.results import Facts
from orbit.interfaces import Tools
from orbit.models import Done, Failed, Finding, Outcome, Task
from orbit.search import Search, SearchError


class Scout:
    def __init__(self, search: Search) -> None:
        self.search = search

    async def run(self, task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        question = task.brief.approach or task.brief.goal
        await tools.progress(f"searching the web: {question}")
        try:
            pages = await self.search.find(question)
        except SearchError as error:
            return Failed(why=str(error))
        if not pages:
            return Failed(why="the search gave no links, so nothing can be trusted")
        facts = "\n\n".join(f"{p.title} ({p.url})\n{p.content}" for p in pages)
        links = "\n".join(page.url for page in pages)
        return Done(
            result=Facts(facts=facts, links=links, pages=pages).model_dump_json(), evidence=links
        )
