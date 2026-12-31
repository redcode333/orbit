"""One event, in plain words, for a person watching a terminal."""

from orbit.models import Event


def _plain(value: object) -> str:
    """Text that came from a model or a program cannot move the cursor or add lines."""
    return _line(value)[:300]


def _line(value: object) -> str:
    text = " ".join(str(value).split())
    return "".join(c for c in text if c.isprintable())[:1000]


def in_words(event: Event) -> str:
    data = {name: _plain(value) for name, value in event.data.items() if value is not None}
    who = data.get("name") or data.get("helper") or data.get("role") or "Orbit"
    who = who[:1].upper() + who[1:]
    if event.kind == "question_asked":
        # Every value and its source has to be read, so lines and length are kept.
        lines = str(event.data.get("text", "")).splitlines()
        return f"{who}: asks you: " + "\n    ".join(_plain(line) for line in lines[:12])
    state, text = data.get("state", ""), data.get("text", "")
    if event.kind == "job_state" and state == "done":
        # The answer itself: its lines and sources are kept.
        lines = str(event.data.get("summary", "")).splitlines()
        return f"{who}: job is now done:\n    " + "\n    ".join(map(_line, lines[:80]))
    match event.kind:
        case "job_created":
            said = f"job received: {data.get('request', '')}"
        case "job_state":
            said = f"job is now {state.replace('_', ' ')}"
            said += f": {data.get('summary') or data.get('why')}" if len(data) > 1 else ""
        case "task_added":
            said = "task added"
        case "task_state":
            said = f"task {state}" + (f": {data['why']}" if "why" in data else "")
        case "progress":
            said = text
        case "finding_posted":
            said = "handed over its result" if data.get("type") == "result" else f"noted: {text}"
        case "finding_passed":
            said = f"was given finding {data.get('finding')} from {data.get('sender')}"
        case "decided":
            said = f"decided to {data.get('action')}: {data.get('why', '')}"
        case "settled":
            said = f"settled: {text}"
        case "question_answered":
            said = f"you answered: {text}"
        case "model_called":
            said = f"asked {data['model']} ({data['tokens']} tokens, {data['seconds']}s)"
        case "waiting_for_ai":
            wait = f" for {data['seconds']}s" if "seconds" in data else ""
            said = f"waiting for the AI{wait}"
        case "no_search":
            said = "no Scout could search the web, so I go on without looking anything up"
        case "paused":
            said = text
        case "model_switched":
            said = f"switched to {data['model']} because {data['instead_of']} is busy"
        case "contract":
            said = f"contract: {text}"
        case "chose":
            said = f"you did not say, so I chose rule {data.get('rule')}: {text}"
        case "fewer":
            said = (
                f"a small job: using {data.get('using')} of {data.get('allowed')} "
                f"{data.get('role')}s"
            )
        case "fixing":
            said = (
                f"{data.get('faults')} cases failed, back to the builders, "
                f"round {data.get('round')}"
            )
        case "finding_shared":
            said = f"shared: {text}"
        case "finding_used":
            said = f"used a finding from {data.get('sender')}: {text}"
        case "lesson_refused":
            said = f"refused a lesson that says nothing exact: {text}"
        case "tool_found":
            said = f"found an earlier tool in memory: {text}"
        case "memory_saved":
            said = f"saved to {data.get('type')}: {text}"
        case "memory_off":
            said = "memory is off, so the job runs without it"
        case "memory_refused":
            said = "refused to save something that looked like a secret"
        case "not_kept":
            said = f"did not save the program: {data.get('why', '')}"
        case "not_learned":
            said = f"could not learn from this job: {data.get('why', '')}"
        case "copy_waiting":
            said = "waiting for a free Sprite"
        case kind if kind.startswith("copy_"):
            step = kind.removeprefix("copy_")
            said = f"copy {data.get('sprite')} {step} ({data.get('seconds')}s)"
        case kind:
            said = f"{kind} {data}"
    return f"{who}: {said}"
