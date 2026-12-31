"""Why a job failed, in words for the owner.

Made from the whole job, the Builder's failures included, which the coordinator is never shown.
"""

from orbit.models import JobView, Role
from orbit.states import TaskState
from orbit.store import name_of

FOLLOWED = "a task it depends on failed"


def why_failed(job: JobView, judged: str) -> str:
    """What stopped it first, then what the ranking said, then a search that also failed."""
    newest = max((task.round for task in job.tasks), default=0)
    last = [t for t in job.tasks if t.round == newest and t.helper != Role.SCOUT]
    stopped: dict[str, list[str]] = {}
    # A round in which something succeeded did not stop the job.
    if not any(task.state == TaskState.DONE for task in last):
        for task in last:
            if task.why and task.why != FOLLOWED:
                stopped.setdefault(task.why, []).append(name_of(task.key) or task.key)
    said = [f"{', '.join(names)} failed: {why}" for why, names in stopped.items()]
    if judged:
        said.append(judged)
    scouts = [task for task in job.tasks if task.helper == Role.SCOUT]
    searches = dict.fromkeys(task.why for task in scouts if task.why)
    if searches and not any(task.state == TaskState.DONE for task in scouts):
        what = "The web search"
        if any(task.brief.github for task in scouts):
            what = "GitHub"
        elif any(task.brief.files for task in scouts):
            what = "Reading your files"
        also = f"{what} also failed" if said else f"{what} failed"
        said.append(f"{also}: {'; '.join(searches)}")
    return "\n".join(said) or "nothing was built"
