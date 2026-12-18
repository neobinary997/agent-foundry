import asyncio
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime, timedelta
from time import monotonic

from .checkpoint import CheckpointStore, MemoryStore
from .executor import RegisteredTool, invoke
from .state import (
    Context,
    Decision,
    Event,
    Limits,
    ModelError,
    Result,
    State,
    Task,
    TokenLimit,
    Verdict,
)

type Model = Callable[[Context, int], Awaitable[Decision]]
type Policy = Callable[[Context, tuple[Result, ...]], Verdict]


class Runtime:
    def __init__(
        self,
        model: Model,
        tools: Mapping[str, RegisteredTool],
        policy: Policy,
        *,
        limits: Limits | None = None,
        store: CheckpointStore | None = None,
    ) -> None:
        self.model = model
        self.tools = dict(tools)
        self.policy = policy
        self.limits = limits or Limits()
        self.store = store if store is not None else MemoryStore()

    async def run(self, task: Task) -> State:
        state = await self.store.load(task.diagnosis_id)
        if state is None:
            state = State(
                task=task,
                limits=self.limits,
                deadline=datetime.now(UTC) + timedelta(seconds=self.limits.deadline_seconds),
            )
            await self.store.save(state)
        elif state.task != task:
            raise ValueError("diagnosis_id already belongs to a different task")
        if state.stop_reason:
            return state
        if state.active_since is not None:
            # No heartbeat in the test store. Charge an interrupted batch once, up to its timeout.
            gap = (datetime.now(UTC) - state.active_since).total_seconds()
            cap = state.limits.tool_timeout if state.phase == "execute" else state.limits.seconds
            state.elapsed += min(cap, max(0.0, gap))
            state.active_since = None
        run = _Run(self, state)
        try:
            async with asyncio.timeout(max(0, run.remaining())):
                reason = await run.advance()
        except TimeoutError:
            reason = (
                "deadline_exceeded" if datetime.now(UTC) >= state.deadline else "budget_exhausted"
            )
        except asyncio.CancelledError:
            await run.stop("cancelled")
            raise
        await run.stop(reason)
        return state


class _Run:
    def __init__(self, runtime: Runtime, state: State) -> None:
        self.runtime = runtime
        self.s = state
        self.tick = monotonic()

    def remaining(self) -> float:
        s = self.s
        return min(
            s.limits.seconds - s.elapsed - (monotonic() - self.tick),
            (s.deadline - datetime.now(UTC)).total_seconds(),
        )

    async def save(self) -> None:
        now = monotonic()
        self.s.elapsed += now - self.tick
        self.tick = now
        if self.s.active_since is not None:
            self.s.active_since = datetime.now(UTC)
        await self.runtime.store.save(self.s)

    def event(
        self,
        kind: str,
        status: str,
        *,
        result: Result | None = None,
        duration: int = 0,
        decision: Decision | None = None,
    ) -> None:
        s = self.s
        s.events.append(
            Event(
                diagnosis_id=s.task.diagnosis_id,
                round=s.round,
                kind=kind,
                status=status,
                call_id=result.id if result else None,
                tool=result.name if result else None,
                cached=bool(result and result.cached),
                duration_ms=duration,
                evidence_refs=result.observation.evidence_refs
                if result and result.observation
                else (),
                input_tokens=decision.input_tokens if decision else 0,
                output_tokens=decision.output_tokens if decision else 0,
            )
        )

    async def stop(self, reason: str) -> None:
        self.s.stop_reason = reason
        self.s.phase = "stopped"
        self.s.active_since = None
        self.event("stop", reason)
        await self.save()

    def context(self) -> Context:
        s = self.s
        recent = []
        size = s.limits.context_chars
        for result in reversed(s.history):
            if size <= 0:
                break
            obs = result.observation
            if obs:
                result = result.model_copy(
                    update={"observation": obs.model_copy(update={"summary": obs.summary[:size]})}
                )
                size -= len(obs.summary)
            recent.append(result)
        return Context(
            task=s.task,
            tools={n: t.schema() for n, t in self.runtime.tools.items()},
            results=tuple(reversed(recent)),
            evidence_refs=tuple(s.evidence_refs),
            pending_checks=s.pending_checks,
            remaining_calls=s.limits.calls - s.calls_used,
            remaining_tokens=s.limits.tokens - s.tokens_used,
            remaining_seconds=max(0, self.remaining()),
        )

    async def advance(self) -> str:
        s = self.s
        while True:
            if self.remaining() <= 0:
                return (
                    "deadline_exceeded" if datetime.now(UTC) >= s.deadline else "budget_exhausted"
                )
            if s.phase == "decide":
                if (
                    s.calls_used >= s.limits.calls
                    or s.tokens_used + s.reserved_tokens >= s.limits.tokens
                ):
                    return "budget_exhausted"
                reason = await self.decide()
                if reason:
                    return reason
            if s.phase == "execute":
                await self.execute()
                s.phase = "evaluate"
                await self.save()
            results = tuple(s.results[c.id] for c in s.plan)
            verdict = self.runtime.policy(self.context(), results)
            s.history.extend(results)
            s.pending_checks = verdict.pending_checks
            s.no_progress = 0 if verdict.progress else s.no_progress + 1
            self.event("policy", "progress" if verdict.progress else "no_progress")
            if verdict.sufficient:
                return "evidence_sufficient"
            if s.no_progress >= 2:
                return "no_progress"
            s.phase = "decide"
            await self.save()

    async def decide(self) -> str | None:
        s = self.s
        ctx = self.context()
        s.round += 1
        s.reserved_tokens = ctx.remaining_tokens
        s.active_since = datetime.now(UTC)
        await self.save()
        start = monotonic()
        try:
            decision = await self.runtime.model(ctx, ctx.remaining_tokens)
        except ModelError as error:
            reason = "budget_exhausted" if isinstance(error, TokenLimit) else "model_unavailable"
            usage = None
            if error.usage is not None:
                inp, out = error.usage
                usage = Decision(input_tokens=inp, output_tokens=out)
                s.tokens_used += inp + out
            if error.usage is not None or isinstance(error, TokenLimit):
                s.reserved_tokens = 0
            self.event("model", reason, duration=int((monotonic() - start) * 1000), decision=usage)
            return reason
        s.reserved_tokens = 0
        s.active_since = None
        self.event(
            "model", "completed", duration=int((monotonic() - start) * 1000), decision=decision
        )
        s.tokens_used += decision.input_tokens + decision.output_tokens
        if s.tokens_used >= s.limits.tokens:
            return "budget_exhausted"
        if not decision.calls:
            return "model_finished"
        if len({c.id for c in decision.calls}) != len(decision.calls):
            return "invalid_decision"
        s.plan = decision.calls
        s.results = {}
        s.attempts = {}
        s.phase = "execute"
        await self.save()
        return None

    def record(self, result: Result, duration: int = 0) -> None:
        self.event("tool", result.status, result=result, duration=duration)
        self.s.results[result.id] = result
        if result.observation:
            for ref in result.observation.evidence_refs:
                if ref not in self.s.evidence_refs:
                    self.s.evidence_refs.append(ref)

    async def execute(self) -> None:
        s = self.s
        while len(s.results) < len(s.plan):
            batch = {}
            for call in s.plan:
                if call.id in s.results:
                    continue
                tool = self.runtime.tools.get(call.name)
                query = tool.prepare(call) if tool else None
                if not query:
                    self.record(
                        Result(
                            id=call.id,
                            name=call.name,
                            status="invalid_argument" if tool else "denied",
                        )
                    )
                elif query.key in s.cache:
                    self.record(
                        s.cache[query.key].model_copy(update={"id": call.id, "cached": True})
                    )
                elif query.key in batch:
                    continue
                elif s.calls_used >= s.limits.calls or s.attempts.get(query.key, 0) >= 2:
                    self.record(Result(id=call.id, name=call.name, status="budget_exhausted"))
                else:
                    batch[query.key] = (call, query)
                    s.calls_used += 1
                    s.attempts[query.key] = s.attempts.get(query.key, 0) + 1
            s.active_since = datetime.now(UTC) if batch else None
            # Persist reservations before any concurrent request can leave the process.
            await self.save()
            async with asyncio.TaskGroup() as group:
                jobs = {
                    group.create_task(invoke(c, q, s.limits.tool_timeout)): key
                    for key, (c, q) in batch.items()
                }
                while jobs:
                    done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
                    for job in done:
                        key = jobs.pop(job)
                        result, duration, retry = job.result()
                        if retry and s.attempts[key] < 2 and s.calls_used < s.limits.calls:
                            self.event("tool", result.status, result=result, duration=duration)
                        else:
                            s.cache[key] = result
                            self.record(result, duration)
                        if not jobs:
                            s.active_since = None
                        await self.save()
