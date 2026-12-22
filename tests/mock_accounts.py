"""通过开发身份入口准备联调数据，每次操作使用独立请求身份。"""

from agent_foundry.bootstrap import Application
from agent_foundry.channels import ExternalIdentity
from agent_foundry.channels.mock_identity import Account
from agent_foundry.framework.agents import Draft
from agent_foundry.framework.authorization import AgentAction, CallContext
from agent_foundry.framework.interfaces.resources import ProviderConfig

WEB_TESTER = ExternalIdentity("web", "console", "tester")
FEISHU_TESTER = ExternalIdentity("feishu", "test-app", "ou_tester")
TESTER_BINDINGS = ((WEB_TESTER, Account.TESTER), (FEISHU_TESTER, Account.TESTER))


def login(app: Application[object], identity: str | ExternalIdentity) -> CallContext:
    return app.dispatch(identity, None, lambda caller, _: caller)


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
