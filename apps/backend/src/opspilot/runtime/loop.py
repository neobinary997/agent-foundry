import asyncio
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime, timedelta
from time import monotonic

from .checkpoint import CheckpointStore, IncompatibleCheckpoint, MemoryStore
from .executor import RegisteredTool, invoke
from .state import (
    Call,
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
        fallback: Callable[[Context], tuple[Call, ...]] | None = None,
    ) -> None:
        self.model = model
        self.fallback = fallback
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
            raise IncompatibleCheckpoint("diagnosis_id already belongs to a different task")
        if state.stop_reason:
            return state
        if state.active_since is not None:
            # No heartbeat in the test store. Charge an interrupted batch once, up to its timeout.
            gap = (datetime.now(UTC) - state.active_since).total_seconds()
            cap = state.limits.tool_timeout if state.phase == "execute" else state.limits.seconds
            state.elapsed += min(cap, max(0.0, gap))
            state.active_since = None
        run = _Run(self, state)
        # Do not send prior observations back to the model after a tool was revoked.
        if any(
            r.observation and r.name not in self.tools
            for r in (*state.history, *state.results.values())
        ):
            await run.stop("tool_access_changed")
            return state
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
        assessment: str = "",
    ) -> None:
        s = self.s
        s.events.append(
            Event(
                diagnosis_id=s.task.diagnosis_id,
                round=s.round,
                kind=kind,
                status=status,
                assessment=str(result.observation.data.get("purpose", ""))
                if result and result.observation
                else assessment,
                pending_checks=s.pending_checks,
                no_progress=s.no_progress,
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

    def context(self, *, policy: bool = False) -> Context:
        s = self.s
        recent = []
        size = s.limits.context_chars
        for result in reversed(s.history):
            if size <= 0:
                break
            obs = result.observation
            if obs:
                result = result.model_copy(
                    update={
                        "observation": obs.model_copy(
                            update={"summary": obs.summary[:size], "data": {}}
                        )
                    }
                )
                size -= len(obs.summary)
            recent.append(result)
        return Context(
            task=s.task,
            log_samples=s.limits.log_samples,
            tools={n: t.schema() for n, t in self.runtime.tools.items()},
            results=tuple(s.history) if policy else tuple(reversed(recent)),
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
                if s.calls_used >= s.limits.calls or (
                    not s.fallback and s.tokens_used + s.reserved_tokens >= s.limits.tokens
                ):
                    return "budget_exhausted"
                if s.fallback:
                    assert self.runtime.fallback is not None
                    s.round += 1
                    ctx = self.context(policy=True)
                    pending = tuple(k for k in ctx.pending_checks if k not in s.fallback_attempts)
                    calls = self.runtime.fallback(
                        ctx.model_copy(update={"pending_checks": pending})
                    )
                    if not calls:
                        return "fallback_finished"
                    s.fallback_attempts += tuple(c.id for c in calls)
                    reason = await self.schedule(calls)
                else:
                    reason = await self.decide()
                    if reason == "model_unavailable" and self.begin_fallback(reason):
                        await self.save()
                        continue
                if reason:
                    return reason
            if s.phase == "execute":
                await self.execute()
                s.phase = "evaluate"
                await self.save()
            results = tuple(s.results[c.id] for c in s.plan)
            verdict = self.runtime.policy(self.context(policy=True), results)
            s.history.extend(results)
            s.pending_checks = verdict.pending_checks
            s.no_progress = 0 if verdict.progress else s.no_progress + 1
            self.event(
                "policy",
                "progress" if verdict.progress else "no_progress",
                assessment=verdict.assessment,
            )
            if verdict.sufficient:
                return "evidence_sufficient"
            if verdict.exhausted:
                return "checks_exhausted"
            if s.no_progress >= 2 and not s.fallback and not self.begin_fallback("no_progress"):
                return "no_progress"
            s.phase = "decide"
            await self.save()

    def begin_fallback(self, reason: str) -> bool:
        s = self.s
        if not (
            self.runtime.fallback
            and s.pending_checks
            and s.calls_used < s.limits.calls
            and self.remaining() > 0
        ):
            return False
        s.fallback = True
        s.active_since = None
        self.event("fallback", reason)
        return True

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
        except TimeoutError:
            # The provider timed out before the outer run deadline. Its charge is unknown.
            self.event("model", "timeout", duration=int((monotonic() - start) * 1000))
            return "model_unavailable"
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
        if not decision.calls and not (s.pending_checks and self.runtime.fallback):
            return "model_finished"
        return await self.schedule(decision.calls)

    async def schedule(self, calls: tuple[Call, ...]) -> str | None:
        s = self.s
        if len({c.id for c in calls}) != len(calls):
            return "invalid_decision"
        s.plan = calls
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
