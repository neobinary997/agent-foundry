"""通过开发身份入口准备联调数据，每次操作使用独立请求身份。"""

from agent_foundry.bootstrap import Application
from agent_foundry.framework.agents import Draft
from agent_foundry.framework.authorization import AgentAction, CallContext
from agent_foundry.framework.interfaces.resources import ProviderConfig


def login(app: Application[object], account: str) -> CallContext:
    return app.dispatch(account, None, lambda caller, _: caller)


def grant_tester(app: Application[object], agent_id: str) -> None:
    tester = login(app, "tester")
    app.grants.grant(
        login(app, "admin"),
        agent_id,
        tester.principal_kind,
        tester.principal_id,
        frozenset({AgentAction.DEBUG, AgentAction.READ_OWN_HISTORY}),
    )


def configure_agent(
    app: Application[object], engine: str, config: ProviderConfig, instructions: str = "汇总报告"
) -> Draft:
    app.resources.save_provider(login(app, "admin"), engine, engine, config)
    draft = app.create_agent("报告助手", login(app, "developer"))
    draft = app.save_draft(
        draft,
        {"instructions": instructions, "engine": engine, "resources": ((engine, 1),)},
        login(app, "developer"),
    )
    grant_tester(app, draft.agent_id)
    return draft
