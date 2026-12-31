"""Orbit writes the contract, then runs the swarm: scouts, builders, breakers, the judge.

It keeps no state of its own. What has happened is read from the job each time.
"""

import json
import re
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path
from typing import NamedTuple, cast

from pydantic import BaseModel

from orbit.brain.brain import Brain
from orbit.brain.settings import Who
from orbit.contract import Contract, Field
from orbit.data import as_data
from orbit.gate import Write
from orbit.github import Skill
from orbit.helpers.breaker import Written, usable
from orbit.helpers.common import instructions
from orbit.helpers.files import OWNER_ONLY, Answered
from orbit.helpers.repos import Errand, Proposed, Shelf
from orbit.helpers.results import Built, Cases, Facts, Judged, Scored
from orbit.memory.memory import Memory
from orbit.models import (
    Brief,
    Decision,
    Finding,
    FindingKind,
    JobView,
    Next,
    Question,
    Role,
    TaskSpec,
    TaskView,
)
from orbit.numbers import built_in, untraced
from orbit.plain import answer as lines
from orbit.plain import plain
from orbit.search import Page
from orbit.settle import (
    LOOK_AGAIN,
    Settling,
    decide_value,
    kind_of,
    on_the_page,
    question,
    sourced,
    told,
    typed,
)
from orbit.skills import CHOOSE, KEEP, Kept, Search, keep_skill, kept_skills
from orbit.states import TaskState
from orbit.store import name_of
from orbit.think import MOST_QUESTIONS, Move, cited, composed, pasted, shown, unwritten
from orbit.tools import Tool, find_tool
from orbit.tries import PICK, TRIES, Tried
from orbit.visitor import VISITOR

FIX_ROUNDS = 3
QUESTIONS = (
    "The usual rules and conventions",
    "Edge cases and common mistakes",
    "Worked examples with exact numbers",
    "Official or legal requirements",
    "How existing programs do it",
    "What people dispute about it",
)
# The program runs sealed, so a rule saying it fetches a value means a number baked into the code.
FETCHED = re.compile(r"\b(retriev|fetch|look(s|ed)? up)", re.I)
NUMBERED = re.compile(r"^\s*\d+\s*[.)]\s+")
ANGLES = (
    "rounding and leftover cents",
    "nobody or one person",
    "huge and repeated values",
    "rules that interact",
    "wrong or missing input",
    "negative and zero",
)


class Input(BaseModel):
    name: str
    type: str
    meaning: str


class Part(BaseModel):
    name: str
    what: str


class Plan(BaseModel):
    # People, places and things named in this request alone. Listed first, then kept out of rules.
    names: list[str] = []
    # The owner's own words for kinds of thing, such as "meat". The rules must use them.
    words: list[str] = []
    # The numbers in this request, as keyword arguments in JSON. Empty if it gives none.
    asked: str = ""
    question: str
    needs_web: bool
    # Inputs whose value is a fact to be looked up, such as a current version or a closing date.
    looked_up: list[str] = []
    # Set from Orbit's move, not by the contract's writer.
    program_only: bool = False
    questions: list[str]
    function: str
    inputs: list[Input]
    output: str
    rules: list[str]
    chosen: list[int]
    examples: list[Written]
    parts: list[Part]
    builders: int
    approaches: list[str]

    def named_in_rules(self) -> list[str]:
        text = self._said()
        return [n for n in self.names if n and re.search(rf"\b{re.escape(n)}\b", text, re.I)]

    def words_lost(self) -> list[str]:
        """Words of the owner's that no rule or input uses, so something else took their place."""
        text = self._said().replace("_", " ")
        kept = {w: rf"\b{re.escape(w.lower().removesuffix('s'))}" for w in self.words if w}
        return [w for w, start in kept.items() if not re.search(start, text, re.I)]

    def _said(self) -> str:
        return " ".join([*self.rules, *(f.name + " " + f.meaning for f in self.inputs)])

    def _asked(self) -> str:
        """Only arguments the function takes are run."""
        try:
            given = json.loads(self.asked)
        except ValueError:
            return ""
        names = {field.name for field in self.inputs}
        if (
            not isinstance(given, dict)
            or not given
            or not set(cast("dict[str, object]", given)) <= names
        ):
            return ""
        return json.dumps(given)

    def contract(self) -> Contract:
        bare = Contract(
            function=self.function,
            inputs=tuple(Field(**field.model_dump()) for field in self.inputs),
            output=self.output,
            # The contract numbers them itself.
            rules=tuple(NUMBERED.sub("", rule) for rule in self.rules),
            examples=(),
            asked=self._asked(),
            chosen=tuple(n for n in self.chosen if 1 <= n <= len(self.rules)),
            looked_up=tuple(self.looked_up),
            program_only=self.program_only,
        )
        return bare.model_copy(update={"examples": usable(self.examples, bare)})


def _done(job: JobView, task: TaskView) -> Finding | None:
    if task.state != TaskState.DONE:
        return None
    return next(f for f in job.findings if f.task_id == task.id and f.kind == FindingKind.RESULT)


def _latest(job: JobView, role: Role) -> list[TaskView]:
    """The tasks of the newest round that had this kind of helper."""
    mine = [task for task in job.tasks if task.helper == role]
    return [task for task in mine if task.round == mine[-1].round] if mine else []


def _results(job: JobView, role: Role) -> list[Finding]:
    return [found for task in _latest(job, role) if (found := _done(job, task))]


def _every(job: JobView, role: Role) -> list[Finding]:
    """What this kind of helper handed on, in every round."""
    mine = [task for task in job.tasks if task.helper == role]
    return [found for task in mine if (found := _done(job, task))]


def _unknown(plan: Plan, job: JobView) -> dict[str, Field]:
    """Inputs holding something the request did not say, so that it has to be settled."""
    contract = plan.contract()
    asking = plan.needs_web and not plan.program_only
    if not (contract.asked or plan.looked_up or asking):
        return {}
    given: dict[str, object] = json.loads(contract.asked or "{}")
    numbers = {f.name for f in contract.numbers()}
    found: dict[str, Field] = {}
    for field in contract.inputs:
        value = given.get(field.name)
        if field.name in numbers:
            unsaid = field.name not in given or bool(untraced(json.dumps(value), job.request))
        elif field.name in plan.looked_up and kind_of(field.type):
            said = isinstance(value, str) and value.lower() in job.request.lower()
            unsaid = not (value and said)
        else:
            continue
        if unsaid:
            found[field.name] = field
    return found


def _judged(job: JobView) -> Judged | None:
    """The newest ranking there is."""
    for task in reversed(job.tasks):
        if task.helper == Role.JUDGE and not task.brief.script and (found := _done(job, task)):
            return Judged.model_validate_json(found.text)
    return None


def _brief(job: JobView, contract: Contract, bring_back: str, **more: object) -> Brief:
    return Brief.model_validate(
        {
            "goal": job.request,
            "bring_back": bring_back,
            "stop_when": "you have it or your tries run out",
            "contract": contract.model_dump_json(),
            **more,
        }
    )


def _spec(kind: str, number: int, round_: int, brief: Brief, notes: Sequence[int] = ()) -> TaskSpec:
    role = Role(kind)
    key = f"{kind}-{number}-r{round_}"
    return TaskSpec(key=key, helper=role, brief=brief, notes=tuple(notes))


class Settled(NamedTuple):
    plan: Plan
    sources: tuple[str, ...] = ()
    words: tuple[str, ...] = ()


def _pages(facts: Sequence[Finding]) -> list[Page]:
    return [page for f in facts for page in Facts.model_validate_json(f.text).pages]


def _from_files(job: JobView) -> Sequence[TaskSpec] | Decision:
    found = _results(job, Role.SCOUT)
    if not found:
        return ()
    answered = Answered.model_validate_json(found[0].text)
    write = answered.write
    said = [answered.text, write.shown() if write else ""]
    summary = "\n\n".join(part for part in said if part)
    return Decision(next=Next.ASK_OWNER if write else Next.DONE, summary=summary)


def _unanswered(why: str) -> Decision:
    return Decision(next=Next.FAILED, summary=f"I have no answer for you: {why}")


class Swarm:
    def __init__(
        self,
        brain: Brain,
        memory: Memory | None = None,
        keep: Path | None = None,
        box: bool = False,
        github: bool = False,
    ) -> None:
        # True if Box is connected. Only the owner's jobs may use it.
        self.box = box
        self.github = github
        self.brain = brain
        self.memory = memory
        # Where the best programs are written, so that the owner can pick one.
        self.keep = keep

    async def plan(self, job: JobView) -> Sequence[TaskSpec] | Question | Decision:
        return await self._think(job)

    async def after_round(
        self, job: JobView, findings: Sequence[Finding]
    ) -> Sequence[TaskSpec] | Question | Decision:
        last = {task.helper for task in job.tasks if task.round == job.round}
        if Role.JUDGE in last and _latest(job, Role.JUDGE)[0].brief.script:
            if found := _results(job, Role.JUDGE):
                return Decision(next=Next.DONE, summary=found[0].text)
            return ()
        if Role.SCOUT in last:
            brief = _latest(job, Role.SCOUT)[0].brief
            if brief.github:
                return self._from_github(job, Errand.model_validate_json(brief.github))
            if brief.files:
                return _from_files(job)
            # A search Orbit made for itself, with no contract yet: it decides again.
            if not brief.contract:
                return await self._think(job)
            facts = _every(job, Role.SCOUT)
            tool = Tool.model_validate_json(brief.tool) if brief.tool else None
            kept = Plan.model_validate_json(brief.contract)
            plan = await self._write_contract(job, facts, tool) if facts else kept
            # A rewrite that forgets to name one does not make it known.
            named = list(dict.fromkeys([*kept.looked_up, *plan.looked_up]))
            update = {"looked_up": named, "program_only": kept.program_only}
            return await self._searched(job, plan.model_copy(update=update), facts, brief)
        if Role.BUILDER in last and _latest(job, Role.BUILDER)[0].brief.tries:
            if _latest(job, Role.BUILDER)[0].brief.trial:
                return self._compare(job)
            return self._offer(job)
        builders = _results(job, Role.BUILDER)
        if Role.BUILDER in last:
            if not builders:
                return ()
            if any(task.brief.part for task in _latest(job, Role.BUILDER)):
                return self._join(job, builders)
            fixing = any(task.brief.faults for task in _latest(job, Role.BUILDER))
            return self._judge(job) if fixing else self._breakers(job, builders)
        if Role.BREAKER in last:
            return self._judge(job)
        return self._fix(job)

    # Deciding what is needed

    async def _think(self, job: JobView) -> Sequence[TaskSpec] | Question | Decision:
        facts = _every(job, Role.SCOUT)
        pages = _pages(facts)
        looked = len({t.round for t in job.tasks if t.helper == Role.SCOUT})
        may_search = looked <= LOOK_AGAIN and self.brain.count(Who.SCOUT) > 0
        parts = [f"Today is {date.today().isoformat()}.", f"The request: {job.request}"]
        if job.given:
            parts.append(as_data("what the owner circled", job.given))
        if kept := self._kept():
            names = "\n".join(f"- {s.name}: {s.about}" for s in kept)
            parts.append(
                "Skills the owner kept. For a request one fits, choose tries and name it in "
                f"skill:\n{names}"
            )
        parts += [f"You asked: {a.question}\nThe owner said: {a.answer}" for a in job.answers]
        if looked:
            parts.append(f"You have searched {looked} times.")
            failed = dict.fromkeys(t.why for t in job.tasks if t.helper == Role.SCOUT and t.why)
            parts += [f"A search failed: {why}" for why in failed]
        if not may_search:
            parts.append("No more searches can be made.")
        if pages:
            text = "\n\n".join(f"{p.title}\n{p.url}\n{p.content}" for p in pages)
            parts.append(as_data("pages you found", text))
        # A job spoken to the app has someone waiting on it, so it is decided quickly.
        model = self.brain.model(job.id, Who.ORBIT, quick=bool(job.given))
        system = instructions("think")
        move = (await model.ask("\n\n".join(parts), Move, system=system)).value
        said = [job.request, *(a.answer for a in job.answers)]
        # A figure nobody wrote was worked out or remembered. Orbit gets one chance to do better.
        if move.action == "reply" and (numbers := unwritten(move.reply, pages, [*said, job.given])):
            parts.append(
                f"You were about to reply with {', '.join(numbers)}, which neither the owner nor "
                "any page wrote. If you worked them out, choose build so that a tested program "
                "does it. If you remember them, choose research."
            )
            move = (await model.ask("\n\n".join(parts), Move, system=system)).value
        self.brain.store.job_event(job.id, "decided", action=move.action, why=move.why[:300])
        may_ask = len(job.answers) < MOST_QUESTIONS
        if move.action == "check":
            script = pasted(job.request, move.begins, move.ends)
            if not script:
                return _unanswered("I could not tell where the program starts and ends.")
            brief = Brief(
                goal=job.request,
                bring_back="what it tried to do",
                stop_when="it has run",
                script=script,
                language=move.language,
            )
            return (_spec("judge", 1, job.round + 1, brief),)
        if move.action in ("files", "note", "saved", "inspect"):
            return self._box(job, move)
        if move.action == "build":
            return await self._start(job, move, facts)
        if move.action == "tries":
            guide = next((s.text for s in self._kept() if s.name == move.skill), "")
            goal = job.request
            if job.given:
                goal += "\n" + as_data("what the owner circled", job.given)
            return self._tries(job, move.kind, move.ways, goal, guide)
        if move.action == "skills":
            query = move.query.strip() or await self._suits(job)
            errand = Errand(do="find", query=query, sample=move.sample, kind=move.kind)
            return self._errand(job, errand)
        if move.action == "pr":
            # Only a repository the owner named, never one the model came up with.
            said = " ".join([job.request, *(a.answer for a in job.answers)]).lower()
            if not move.repo.strip() or move.repo.strip().lower() not in said:
                ask = "Which repository? I only use one you name yourself, as owner/name."
                if may_ask:
                    return Question(text=ask)
                return _unanswered(ask)
            errand = Errand(do="pr", repo=move.repo.strip(), path=move.path, change=move.change)
            return self._errand(job, errand)
        if move.action == "research":
            if may_search:
                return self._research(job, move)
            if not may_ask:
                return _unanswered(f"{looked} searches did not settle it.")
            found = [f"- {p.url}: {p.title}" for p in pages[:8]]
            said = [f"I searched {looked} times and could not settle it.", *found]
            return Question(text="\n".join([*said, "What should I go on?"]))
        if move.action == "ask":
            if not (may_ask and move.question.strip()):
                return _unanswered("I still could not tell what was needed.")
            found = cited(shown(move.sources, pages))
            return Question(text="\n".join([move.question.strip()[:500], *found]))
        if not move.reply.strip():
            return _unanswered("the model gave none.")
        return Decision(next=Next.DONE, summary=composed(move, pages, bool(looked), said))

    # Several answers, and the owner picks

    def _tries(
        self, job: JobView, kind: str, ways: Sequence[str], goal: str, guide: str = ""
    ) -> Sequence[TaskSpec]:
        ways = [w.strip()[:200] for w in ways if w.strip()] or ["plain and simple"]
        count = 1 if VISITOR.get() else TRIES
        return tuple(
            _spec(
                "builder",
                n,
                job.round + 1,
                Brief(
                    goal=goal,
                    bring_back="one answer",
                    stop_when="you have it",
                    tries=kind,
                    guide=guide,
                    approach=ways[(n - 1) % len(ways)],
                ),
            )
            for n in range(1, count + 1)
        )

    def _offer(self, job: JobView) -> Sequence[TaskSpec] | Question | Decision:
        """Show what passed, and act on what the owner says about it."""
        made = [Tried.model_validate_json(f.text) for f in _results(job, Role.BUILDER)]
        tasks = _latest(job, Role.BUILDER)
        if not made:
            why = next((t.why for t in tasks if t.why), "nothing usable was made")
            return _unanswered(why)
        said = [a.answer.strip() for a in job.answers if a.question == PICK]
        # A reply given to this round of tries: each round asks at most once.
        rounds = len({t.round for t in job.tasks if t.helper == Role.BUILDER})
        if VISITOR.get() or (len(made) == 1 and not said):
            # A design is looked at on its card, not read as code.
            only = made[0]
            said = only.body if only.kind == "words" else "Here is your design."
            return Decision(next=Next.DONE, summary=said)
        if len(said) < rounds:
            return Question(text=PICK)
        reply = said[rounds - 1]
        # Keep sends the Builder's name; anything else is a change that is wanted.
        if kept := next((t for t in made if t.name == reply), None):
            said = f"You picked {kept.title}."
            if kept.kind == "words":
                said += f"\n\n{kept.body}"
            return Decision(next=Next.DONE, summary=said)
        if rounds > MOST_QUESTIONS:
            return Decision(next=Next.DONE, summary="I have made all the rounds I can.")
        goal = f"{job.request}\nThe owner then asked for this change: {reply[:1000]}"
        ways = [t.brief.approach for t in tasks]
        return self._tries(job, tasks[0].brief.tries, ways, goal, tasks[0].brief.guide)

    # GitHub: skills to try, and pull requests. The owner's only.

    def _errand(self, job: JobView, errand: Errand) -> Sequence[TaskSpec] | Decision:
        if VISITOR.get():
            return _unanswered("Only the owner can use GitHub and skills.")
        if not self.github:
            return _unanswered("GitHub is not connected.")
        brief = Brief(
            goal=job.request,
            bring_back="what was found",
            stop_when="you have it",
            github=errand.model_dump_json(),
        )
        return (_spec("scout", 1, job.round + 1, brief),)

    def _kept(self) -> tuple[Kept, ...]:
        return () if VISITOR.get() else kept_skills(self.brain)

    async def _suits(self, job: JobView) -> str:
        """Search words for what would help this owner, from what they have asked lately."""
        asked = [j.request[:200] for j in self.brain.store.jobs_of("") if j.id != job.id][:10]
        model = self.brain.model(job.id, Who.ORBIT)
        prompt = as_data("what the owner asked lately", "\n".join(asked) or "nothing yet")
        return (await model.ask(prompt, Search, system=instructions("suits"))).value.query

    def _from_github(
        self, job: JobView, errand: Errand
    ) -> Sequence[TaskSpec] | Question | Decision:
        found = _results(job, Role.SCOUT)
        if not found:
            tasks = _latest(job, Role.SCOUT)
            return _unanswered(next((t.why for t in tasks if t.why), "GitHub gave nothing"))
        if errand.do == "pr":
            proposal = Proposed.model_validate_json(found[0].text).proposal
            return Decision(next=Next.ASK_OWNER, summary=proposal.shown())
        skills = Shelf.model_validate_json(found[0].text).skills
        said = [a.answer.strip() for a in job.answers if a.question == CHOOSE]
        rounds = len({t.round for t in job.tasks if t.helper == Role.SCOUT and t.brief.github})
        if len(said) < rounds:
            return Question(text=CHOOSE)
        reply = said[rounds - 1]
        # Try sends the skill's repository; anything else is a new search.
        if skill := next((s for s in skills if s.repo == reply), None):
            return self._trial(job, errand, skill)
        if rounds > MOST_QUESTIONS:
            return Decision(next=Next.DONE, summary="I have searched all I can for now.")
        return self._errand(job, errand.model_copy(update={"query": reply[:200]}))

    def _trial(self, job: JobView, errand: Errand, skill: Skill) -> Sequence[TaskSpec]:
        """The same small task, without the skill and with it."""
        sample = errand.sample.strip() or job.request
        return tuple(
            _spec(
                "builder",
                n,
                job.round + 1,
                Brief(
                    goal=sample[:1000],
                    bring_back="one answer",
                    stop_when="you have it",
                    tries=errand.kind,
                    approach="do it as well as you can",
                    trial=trial,
                    guide=skill.text if trial == "with" else "",
                ),
            )
            for n, trial in enumerate(("without", "with"), 1)
        )

    def _compare(self, job: JobView) -> Question | Decision:
        made = [Tried.model_validate_json(f.text) for f in _results(job, Role.BUILDER)]
        if not any(t.trial == "with" for t in made):
            why = next((t.why for t in _latest(job, Role.BUILDER) if t.why), "it made nothing")
            return _unanswered(f"with the skill, {why}")
        said = [a.answer.strip() for a in job.answers if a.question == KEEP]
        if not said:
            return Question(text=KEEP)
        if said[-1] != "keep":
            return Decision(next=Next.DONE, summary="I did not keep it.")
        skill = self._tried_skill(job)
        keep_skill(self.brain, skill)
        said_ = f"I kept the skill {skill.name}. I will use it when it fits."
        return Decision(next=Next.DONE, summary=said_)

    def _tried_skill(self, job: JobView) -> Kept:
        """The skill whose words the Builder was given."""
        guide = next(t.brief.guide for t in _latest(job, Role.BUILDER) if t.brief.trial == "with")
        for found in reversed(_every(job, Role.SCOUT)):
            for skill in Shelf.model_validate_json(found.text).skills:
                if skill.text == guide:
                    name = f"{skill.title} ({skill.repo})"
                    return Kept(name=name, about=skill.about, text=guide)
        raise ValueError("the tried skill is not on the job")

    def _box(self, job: JobView, move: Move) -> Sequence[TaskSpec] | Decision:
        """The owner's Box. Plain code, not the model, decides who may reach it."""
        if VISITOR.get():
            return _unanswered(OWNER_ONLY)
        if not self.box:
            return _unanswered("Box is not connected.")
        files = move.action if move.action in ("saved", "inspect") else "read"
        if move.action == "note":
            body = move.note_body.strip()[:4000]
            if not body:
                return _unanswered("there was nothing to put in the note.")
            title = "".join(c for c in move.note_title if c.isalnum() or c in " -").strip()[:60]
            name = f"{title or 'Note'} {datetime.now():%Y-%m-%d %H%M}.md"
            files = Write(folder="Notes", name=name, content=body + "\n").model_dump_json()
        brief = Brief(
            goal=job.request,
            bring_back="the answer from the owner's files",
            stop_when="you have it",
            files=files,
        )
        return (_spec("scout", 1, job.round + 1, brief),)

    def _research(self, job: JobView, move: Move) -> Sequence[TaskSpec]:
        asked = [q for q in dict.fromkeys(move.questions) if q.strip()] or [job.request]
        scouts = self._how_many(job, Who.SCOUT, len(asked))
        return tuple(
            _spec(
                "scout",
                n,
                job.round + 1,
                Brief(
                    goal=job.request,
                    bring_back="the facts, with links",
                    stop_when="you have them",
                    approach=asked[n - 1],
                ),
            )
            for n in range(1, min(scouts, len(asked)) + 1)
        )

    async def _start(
        self, job: JobView, move: Move, facts: Sequence[Finding]
    ) -> Sequence[TaskSpec] | Question:
        """Write the contract for something to be built and tested."""
        tool = await self._tool(job)
        plan = await self._write_contract(job, facts, tool)
        plan = plan.model_copy(update={"program_only": move.program_only})
        if plan.question.strip() and not job.answers:
            return Question(text=plan.question.strip()[:500])
        # A number nobody wrote came from the model's memory, so a Scout looks it up.
        contract = plan.contract()
        unsure = bool(
            untraced(contract.asked, job.request)
            or built_in(contract.rules, job.request)
            or contract.numbers_missing()
            or (plan.looked_up and _unknown(plan, job))
        )
        wanted = max(len(plan.questions), 1) if plan.needs_web or unsure else 0
        brief = Brief(
            goal=job.request,
            bring_back="the facts, with links",
            stop_when="you have them",
            contract=plan.model_dump_json(),
            tool=tool.model_dump_json() if tool else "",
        )
        # What was already looked up is weighed before anything is searched again.
        if facts:
            return await self._searched(job, plan, facts, brief)
        scouts = self._how_many(job, Who.SCOUT, wanted)
        if not scouts:
            return self._builders(job, plan, tool=brief.tool)
        # Each Scout gets its own question, even when too few were written.
        spare = (f"{angle}: {job.request}" for angle in QUESTIONS)
        asked = [*dict.fromkeys(plan.questions), *spare]
        return tuple(
            _spec("scout", n, job.round + 1, brief.model_copy(update={"approach": asked[n - 1]}))
            for n in range(1, scouts + 1)
        )

    async def _searched(
        self, job: JobView, plan: Plan, facts: Sequence[Finding], brief: Brief
    ) -> Sequence[TaskSpec] | Question:
        """Settle what was looked up, then build."""
        settled = await self._settle(job, plan, facts, brief)
        if not isinstance(settled, Settled):
            return settled
        if not facts:
            self.brain.store.job_event(job.id, "no_search")
        ids = [fact.id for fact in facts]
        return self._builders(job, settled.plan, ids, brief.tool, settled.sources, settled.words)

    async def _settle(
        self, job: JobView, plan: Plan, facts: Sequence[Finding], brief: Brief
    ) -> "Settled | Question | Sequence[TaskSpec]":
        """Settle every fact the request did not give: look again, and only then ask."""
        unknown = _unknown(plan, job)
        if not unknown:
            return Settled(plan)
        kinds = {name: kind_of(field.type) for name, field in unknown.items()}
        said = told(job.answers)
        values: dict[str, object] = {}
        sources: list[str] = []
        for name in unknown:
            if name in said and (value := typed(said[name], kinds[name])) is not None:
                values[name] = value
                sources.append(f"{name} = {said[name]}, as you told me.")
        open_ = {name: field for name, field in unknown.items() if name not in said}
        if open_:
            pages = [p for f in facts for p in Facts.model_validate_json(f.text).pages]
            meanings = {name: field.meaning for name, field in open_.items()}
            ruling = await self._weigh(job, meanings, pages)
            found = {value.input: value for value in ruling.values}
            shown = {
                name: on_the_page(found[name].seen, pages, kinds[name]) if name in found else []
                for name in open_
            }
            unsettled: list[str] = []
            looked = len({t.round for t in job.tasks if t.helper == Role.SCOUT})
            may_search = self.brain.count(Who.SCOUT) > 0
            for name in open_:
                pick = decide_value(shown[name], date.today(), kinds[name])
                # Agreement among others is worth one search for the official page.
                weak = pick and not pick.official and found[name].from_the_web
                if weak and looked <= 1 and may_search:
                    unsettled.append(name)
                elif pick:
                    values[name] = typed(pick.value, kinds[name])
                    why = found[name].why
                    sources.append(sourced(name, pick, shown[name], why, kinds[name]))
                else:
                    unsettled.append(name)
            # What a page gives can be searched for, whatever the model says about who knows it.
            online = [n for n in unsettled if n not in found or found[n].from_the_web or shown[n]]
            if online and looked <= LOOK_AGAIN and may_search:
                name = online[0]
                sharper = (found[name].search.strip() if name in found else "") or (
                    f"{meanings[name]}: the official body's own page, with the newest date"
                )
                again = brief.model_copy(update={"approach": sharper})
                return (_spec("scout", 1, job.round + 1, again),)
            if unsettled and len(job.answers) <= len(unknown):
                name = unsettled[0]
                return Question(text=question(name, meanings[name], shown[name]))
        given: dict[str, object] = json.loads(plan.contract().asked or "{}")
        # What was not settled is left out, so that nothing guessed is run.
        kept = {k: v for k, v in given.items() if k not in unknown} | values
        words = tuple(str(v) for name, v in values.items() if kinds[name] == "text")
        asked = plan.model_copy(update={"asked": json.dumps(kept)})
        return Settled(asked, tuple(sources), words)

    async def _weigh(
        self, job: JobView, unknown: dict[str, str], pages: Sequence[Page]
    ) -> Settling:
        shown = "\n\n".join(f"{p.title}\n{p.url}\n{p.content}" for p in pages)
        wanted = "\n".join(f"- {name}: {meaning}" for name, meaning in unknown.items())
        prompt = (
            f"Today is {date.today().isoformat()}.\nThe job: {job.request}\n"
            f"Values needed:\n{wanted}\n\n{as_data('pages', shown or 'no page was found')}"
        )
        model = self.brain.model(job.id, Who.ORBIT)
        return (await model.ask(prompt, Settling, system=instructions("settle"))).value

    async def decide(self, job: JobView) -> Decision:
        judged = _judged(job)
        if judged is None:
            # The engine says why, from the parts of the job that are not shown here.
            return Decision(next=Next.FAILED, summary="")
        best = judged.ranked[0]
        contract = Contract.model_validate_json(_latest(job, Role.JUDGE)[0].brief.contract)
        passed = best.passed == best.total and best.total > 0
        said: list[str] = []
        answered = False
        if passed:
            text, answered = self._answered(contract, judged.answer)
            # A request for a program alone is answered by the program.
            answered = answered or (contract.program_only and not contract.asked)
            said = [text, *contract.sources]
        said.append(
            f"{best.name} passed {best.passed} of {best.total} cases: {contract.signature()}."
        )
        if self.keep:
            said.append(f"The best programs are in {self._save(job.id, contract, judged)}")
        said += [f"I chose: {contract.rules[n - 1]}" for n in contract.chosen]
        # A passing answer is read with these first. A failed one leads with what failed.
        first = 0 if passed else len(said)
        searched = [t for t in job.tasks if t.helper == Role.SCOUT]
        found = [Facts.model_validate_json(f.text).facts for f in _every(job, Role.SCOUT)]
        found += [a.answer for a in job.answers]
        if searched and not found and not contract.sources:
            # First, so that nobody takes a number from memory for one that was looked up.
            said.insert(
                first,
                "I could not search the web, so any rate, price or law used here comes from the "
                "model's memory and is not checked.",
            )
        elif unsure := [
            *untraced(contract.asked, job.request, *found),
            *built_in(contract.rules, job.request, *found),
        ]:
            said.insert(
                first,
                f"Not checked: {', '.join(unsure)} is not in your request or on any page I read, "
                "so it may be wrong.",
            )
        if passed:
            if not answered:
                return Decision(next=Next.FAILED, summary="\n".join(said))
            return Decision(next=Next.DONE, summary="\n".join(said))
        said += [f"Still wrong: {f.case.given} gave {f.got}" for f in best.faults[:3]]
        return Decision(next=Next.FAILED, summary="\n".join(said))

    def _answered(self, contract: Contract, answer: str) -> tuple[str, bool]:
        """What to say about the request's own numbers, and whether that answers it."""
        if not contract.asked:
            return "I found no numbers in your request, so I did not run the program on any.", False
        given = plain(json.loads(contract.asked))
        # A program may fill a gap with a number of its own, so its result is not shown.
        if missing := contract.unfilled():
            wanted = ", ".join(name.replace("_", " ") for name in missing)
            said = f"I could not work out your answer ({given}): I have no value for {wanted}."
            return said, False
        if not answer:
            return f"I could not run the program on your numbers ({given}).", False
        got = json.loads(answer)
        if "raised" in got:
            return f"The program refused your numbers ({given}): {got['raised']}.", False
        return f"For your numbers:{lines(got['value'])}\n(I used {given}.)", True

    # The rounds

    def _builders(
        self,
        job: JobView,
        plan: Plan,
        facts: Sequence[int] = (),
        tool: str = "",
        sources: tuple[str, ...] = (),
        words: tuple[str, ...] = (),
    ) -> Sequence[TaskSpec]:
        contract = plan.contract().model_copy(update={"sources": sources, "values": words})
        for line in sources:
            self.brain.store.job_event(job.id, "settled", text=line)
        self.brain.store.job_event(job.id, "contract", text=contract.text())
        for number in contract.chosen:
            self.brain.store.job_event(
                job.id, "chose", rule=number, text=contract.rules[number - 1]
            )
        allowed = self.brain.count(Who.BUILDER)
        # Asked to use everyone, everyone works on the whole, not on a part each.
        if 2 <= len(plan.parts) <= allowed and not self.brain.always_all():
            return tuple(
                _spec(
                    "builder",
                    n,
                    job.round + 1,
                    _brief(
                        job,
                        contract,
                        "one part",
                        part=part.name,
                        approach=f"Write only this part, to be joined with the others: {part.what}",
                    ),
                    facts,
                )
                for n, part in enumerate(plan.parts, 1)
            )
        count = self._how_many(job, Who.BUILDER, max(plan.builders, 1))
        approaches = plan.approaches or [""]
        return tuple(
            _spec(
                "builder",
                n,
                job.round + 1,
                _brief(
                    job,
                    contract,
                    "the function",
                    approach=approaches[(n - 1) % len(approaches)],
                    tool=tool,
                ),
                facts,
            )
            for n in range(1, count + 1)
        )

    def _join(self, job: JobView, parts: Sequence[Finding]) -> Sequence[TaskSpec]:
        brief = _brief(job, self._contract(job), "the function", approach="Join the parts.")
        return (_spec("builder", 1, job.round + 1, brief, [part.id for part in parts]),)

    def _breakers(self, job: JobView, builders: Sequence[Finding]) -> Sequence[TaskSpec]:
        contract = self._contract(job)
        count = self._how_many(job, Who.BREAKER, 1)
        best = sorted(builders, key=lambda f: -Built.model_validate_json(f.text).passed)
        return tuple(
            _spec(
                "breaker",
                n,
                job.round + 1,
                _brief(
                    job,
                    contract,
                    "cases",
                    approach=ANGLES[(n - 1) % len(ANGLES)] if count > 1 else "",
                ),
                # Each starts from a different program, so that all of them get read.
                [f.id for f in best[n - 1 :] + best[: n - 1]],
            )
            for n in range(1, count + 1)
        )

    def _judge(self, job: JobView) -> Sequence[TaskSpec]:
        judged = _judged(job)
        carried: dict[str, object] = {}
        if judged:
            carried = {
                "cases": Cases(cases=judged.cases).model_dump_json(),
                "checked": judged.checked,
            }
        tool = next((t.brief.tool for t in job.tasks if t.brief.tool), "")
        brief = _brief(job, self._contract(job), "a ranking", tool=tool, **carried)
        # Breakers' cases from before a fix are already among the carried ones, less those dropped.
        roles = (Role.BUILDER,) if judged else (Role.BUILDER, Role.BREAKER)
        notes = [f.id for role in roles for f in _results(job, role)]
        return (_spec("judge", 1, job.round + 1, brief, notes),)

    def _fix(self, job: JobView) -> Sequence[TaskSpec]:
        judged = _judged(job)
        if judged is None or _latest(job, Role.JUDGE)[0].state != TaskState.DONE:
            return ()
        best = judged.ranked[0]
        rounds = {t.round for t in job.tasks if t.helper == Role.BUILDER and t.brief.faults}
        if best.passed == best.total or len(rounds) >= FIX_ROUNDS:
            return ()
        self.brain.store.job_event(job.id, "fixing", round=len(rounds) + 1, faults=len(best.faults))
        contract = self._contract(job)
        mine = {scored.name: scored for scored in judged.ranked}
        first = [
            t
            for t in job.tasks
            if t.helper == Role.BUILDER and not t.brief.faults and not t.brief.part
        ]
        specs: list[TaskSpec] = []
        for n, task in enumerate(first, 1):
            own: Scored = mine.get(name_of(task.key), best)
            if not own.faults:
                own = best
            faults = "\n".join(
                f"{contract.function}(**{f.case.given}) should {f.case.wanted()}, "
                f"but gave {f.got} (rule {f.case.rule})"
                for f in own.faults[:6]
            )
            brief = _brief(
                job,
                contract,
                "the function",
                approach=task.brief.approach,
                start=own.program,
                faults=faults,
                cases=Cases(cases=tuple(f.case for f in own.faults[:6])).model_dump_json(),
            )
            specs.append(_spec("builder", n, job.round + 1, brief))
        return tuple(specs)

    # Parts

    def _save(self, job_id: str, contract: Contract, judged: Judged) -> Path:
        assert self.keep
        folder = self.keep / job_id
        for place, scored in enumerate(judged.ranked[:3], 1):
            own = folder / f"{place}-{scored.name.lower().replace(' ', '-')}"
            own.mkdir(parents=True, exist_ok=True)
            (own / "main.py").write_text(scored.program, encoding="utf-8")
        (folder / "contract.txt").write_text(contract.text(), encoding="utf-8")
        cases = [case.model_dump() for case in judged.cases]
        (folder / "cases.json").write_text(json.dumps(cases, indent=1), encoding="utf-8")
        return folder

    def _contract(self, job: JobView) -> Contract:
        task = next(t for t in reversed(job.tasks) if t.helper == Role.BUILDER)
        return Contract.model_validate_json(task.brief.contract)

    def _how_many(self, job: JobView, who: Who, wanted: int) -> int:
        allowed = self.brain.count(who)
        if self.brain.always_all():
            return allowed
        using = min(wanted, allowed)
        if 0 < using < allowed:
            self.brain.store.job_event(job.id, "fewer", role=who, using=using, allowed=allowed)
        return using

    async def _tool(self, job: JobView) -> Tool | None:
        """Look in memory first for a program that did something like this."""
        if self.memory is None:
            return None
        found = await find_tool(self.memory, job.request)
        if found is None:
            return None
        record, tool = found
        self.brain.store.job_event(
            job.id,
            "tool_found",
            memory=record.id,
            text=f"{tool.contract.signature()}, from job {record.job_id}",
        )
        return tool

    async def _write_contract(
        self, job: JobView, facts: Sequence[Finding], tool: Tool | None = None
    ) -> Plan:
        parts = [f"The job: {job.request}"]
        parts += [f"You asked: {a.question}\nThe owner said: {a.answer}" for a in job.answers]
        for fact in facts:
            parts.append(as_data("found by Scout", Facts.model_validate_json(fact.text).facts))
        if tool:
            parts.append(
                "An earlier program passed this contract. If it fits, keep its function name and "
                "inputs, so that it and its tests still work; make any new input optional. Money "
                "is as the request writes it, never cents, so rename inputs such as price_cents. "
                "Change "
                "any rule that names a particular person or amount, and add rules and inputs for "
                "what this job needs and it does not cover. It was written for another request: "
                "where this job's words are broader than its rules or input names, rename and "
                "widen them so that both requests are served.\n"
                + as_data("earlier contract", tool.contract.text())
            )
        parts.append(
            f"Scouts allowed: {self.brain.count(Who.SCOUT)}. "
            f"Builders allowed: {self.brain.count(Who.BUILDER)}."
        )
        if self.brain.always_all():
            parts.append("All of them will be used: give that many questions and approaches.")
        model = self.brain.model(job.id, Who.ORBIT)
        system = instructions("orbit")
        plan = (await model.ask("\n\n".join(parts), Plan, system=system)).value
        wrong: list[str] = []
        if named := plan.named_in_rules():
            wrong.append(
                f"Your rules named {', '.join(named)}. Those belong to this request only. Make "
                "them inputs, and name them only in examples."
            )
        if lost := plan.words_lost():
            quoted = ", ".join(f'"{word}"' for word in lost)
            wrong.append(
                f"No rule or input uses the owner's word {quoted}. You put something narrower or "
                "different in its place. Use the owner's word at its full width."
            )
        if any(map(FETCHED.search, plan.rules)):
            wrong.append(
                "The program runs sealed and cannot look anything up. Make each such value a "
                "required input, with no default, and put the value a page showed in asked."
            )
        if numbers := built_in(plan.rules, job.request):
            wrong.append(
                f"A rule of yours uses {', '.join(numbers)} when the caller gives nothing. Make "
                "that a required input with no default."
            )
        if not plan.contract().asked and any(map(str.isdigit, job.request)):
            wrong.append("The request gives numbers. Put every one it gives in asked.")
        if wrong:
            parts += [*wrong, "Write the contract again."]
            plan = (await model.ask("\n\n".join(parts), Plan, system=system)).value
        return plan
