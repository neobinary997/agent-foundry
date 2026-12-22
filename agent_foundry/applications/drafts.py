from agent_foundry.framework.agents import AgentService, Draft
from agent_foundry.framework.agents.service import DraftOverview
from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.execution import RuntimeRegistry
from agent_foundry.framework.interfaces.agents import DraftConflict


class DraftManagement:
    def __init__(self, agents: AgentService, runtimes: RuntimeRegistry) -> None:
        self._agents = agents
        self._runtimes = runtimes

    def list(self, context: CallContext) -> tuple[tuple[str, str, tuple[int, ...]], ...]:
        return self._agents.list_drafts(context)

    def debuggable(self, context: CallContext) -> tuple[tuple[str, str, tuple[int, ...]], ...]:
        return self._agents.list_debuggable(context)

    def get(self, context: CallContext, agent_id: str, version: int) -> DraftOverview:
        return self._agents.read_draft(context, agent_id, version)

    def engines(self) -> dict[str, tuple[str, ...]]:
        return self._runtimes.protocols()

    def save(
        self,
        context: CallContext,
        agent_id: str,
        version: int,
        instructions: str | None,
        engine: str | None,
        binding: tuple[str, int] | None,
        *,
        replace_binding: bool,
    ) -> Draft:
        overview = self.get(context, agent_id, version)
        draft = overview.draft
        resources = ((binding,) if binding else ()) if replace_binding else draft.resources
        engines = self.engines()
        if engine is not None and engine not in engines:
            raise ValueError("引擎不可用")
        if len(resources) > 1:
            raise ValueError("仅能绑定一个模型服务")
        if resources:
            choice = next(
                (m for m in overview.models if (m.resource_id, m.revision) == resources[0]), None
            )
            if choice is None or not choice.enabled:
                raise LookupError("模型服务版本不可用")
            if not engine or choice.protocol not in engines[engine]:
                raise ValueError("模型协议与引擎不匹配")
        try:
            return self._agents.save_draft(
                draft,
                {"instructions": instructions, "engine": engine, "resources": resources},
                context,
            )
        except DraftConflict as error:
            raise ValueError("草稿版本已变化") from error
