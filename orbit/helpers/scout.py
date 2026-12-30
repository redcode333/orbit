"""Scout searches the web for one question and returns facts with their links."""

from collections.abc import Sequence

from orbit.board import Board
from orbit.brain.brain import Brain
from orbit.brain.settings import Who
from orbit.data import as_data
from orbit.helpers.common import instructions
from orbit.helpers.results import Facts
from orbit.interfaces import Tools
from orbit.models import Done, Failed, Finding, Outcome, Role, Task
from orbit.store import name_of


class Scout:
    def __init__(self, brain: Brain, board: Board | None = None) -> None:
        self.brain = brain
        self.board = board or Board(brain)

    async def run(self, task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        model = self.brain.model(task.job_id, Who.SCOUT, name_of(task.key))
        question = task.brief.approach or task.brief.goal
        name = name_of(task.key)
        shared = await self.board.ask(task.job_id, name, Role.SCOUT, question)
        if shared:
            question += "\n\n" + as_data("already known", "\n".join(shared))
        async with tools.copy("search"):
            await tools.progress(f"searching the web: {question.splitlines()[0]}")
            reply = await model.search(question, system=instructions("scout"))
        if not reply.sources:
            return Failed(why="the search gave no links, so nothing can be trusted")
        facts = Facts(facts=reply.value, sources=reply.sources)
        links = "\n".join(source.url for source in reply.sources)
        return Done(result=facts.model_dump_json(), evidence=links)
