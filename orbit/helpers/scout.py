"""Scout searches the web and returns facts with their links. It writes no code."""

from collections.abc import Sequence

from orbit.brain.brain import Brain
from orbit.brain.settings import Who
from orbit.helpers.common import instructions
from orbit.helpers.results import Facts
from orbit.interfaces import Tools
from orbit.models import Done, Failed, Finding, Outcome, Task


class Scout:
    def __init__(self, brain: Brain) -> None:
        self.brain = brain

    async def run(self, task: Task, notes: Sequence[Finding], tools: Tools) -> Outcome:
        await tools.progress("searching the web")
        model = self.brain.model(task.job_id, Who.SCOUT)
        reply = await model.search(task.brief.goal, system=instructions("scout"))
        if not reply.sources:
            return Failed(why="the search gave no links, so nothing can be trusted")
        facts = Facts(facts=reply.value, sources=reply.sources)
        links = "\n".join(source.url for source in reply.sources)
        return Done(result=facts.model_dump_json(), evidence=links)
