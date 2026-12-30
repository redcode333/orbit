import pytest

from orbit.states import JOB_MOVES, BadMove, JobState, TaskState, check_job_move, check_task_move


def test_every_state_has_a_row_in_the_table() -> None:
    assert set(JOB_MOVES) == set(JobState)


@pytest.mark.parametrize("old", list(JobState))
@pytest.mark.parametrize("new", list(JobState))
def test_only_moves_in_the_table_are_allowed(old: JobState, new: JobState) -> None:
    if new in JOB_MOVES[old]:
        check_job_move(old, new)
    else:
        with pytest.raises(BadMove):
            check_job_move(old, new)


def test_finished_jobs_never_move_again() -> None:
    for state in (JobState.DONE, JobState.FAILED, JobState.STOPPED):
        assert not JOB_MOVES[state]


def test_a_finished_task_cannot_run_again() -> None:
    with pytest.raises(BadMove):
        check_task_move(TaskState.DONE, TaskState.RUNNING)
