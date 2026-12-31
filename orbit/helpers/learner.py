"""After a job, keep what a real run proved: the program as a tool, and a note of the job.

Lessons are written while the job runs, by whoever learns them. Nothing here comes from a web page
or from anybody's say-so.
"""

from orbit.brain.brain import Brain
from orbit.contract import Contract
from orbit.helpers.results import Judged
from orbit.memory.memory import Memory, SecretRefused
from orbit.memory.record import Kind, Record
from orbit.models import JobView, Role
from orbit.states import JobState, TaskState
from orbit.tools import Tool, baked_in, keep_tool


class Learner:
    def __init__(self, brain: Brain, memory: Memory) -> None:
        self.brain = brain
        self.memory = memory

    async def learn(self, job: JobView) -> None:
        if job.state not in (JobState.DONE, JobState.FAILED):
            return
        store = self.brain.store
        await self._save(job, Kind.WORK, f"{job.request} (ended {job.state})")
        for answer in job.answers:
            # Only the owner's own words: a question may quote a page.
            liked = f"For '{job.request[:300]}', the owner said: {answer.answer}"
            await self._save(job, Kind.LIKES, liked)
        judged = next(
            (
                (task, Judged.model_validate_json(task.result))
                for task in reversed(job.tasks)
                if task.helper == Role.JUDGE
                and not task.brief.script
                and task.state == TaskState.DONE
                and task.result
            ),
            None,
        )
        if job.state != JobState.DONE or judged is None:
            return
        task, ranking = judged
        best = ranking.ranked[0]
        tool = Tool(
            contract=Contract.model_validate_json(task.brief.contract),
            program=best.program,
            cases=ranking.cases,
        )
        if numbers := baked_in(tool):
            why = f"the program has {', '.join(numbers)} written into it, not passed in"
            store.job_event(job.id, "not_kept", why=why)
        elif record := await keep_tool(self.memory, job.id, job.request, tool):
            text = f"{tool.contract.signature()} with {len(tool.cases)} test cases"
            store.job_event(job.id, "memory_saved", memory=record.id, type=Kind.TOOLS, text=text)

    async def _save(self, job: JobView, kind: Kind, text: str) -> None:
        record = Record.new(
            text=text[:900],
            kind=kind,
            job_id=job.id,
            source="the job",
            proven=job.state == JobState.DONE,
        )
        try:
            saved = await self.memory.save(record)
        except SecretRefused:
            self.brain.store.job_event(job.id, "memory_refused", type=kind)
            return
        if saved:
            self.brain.store.job_event(
                job.id, "memory_saved", memory=record.id, type=kind, text=record.text
            )
        else:
            self.brain.store.job_event(job.id, "memory_off")
