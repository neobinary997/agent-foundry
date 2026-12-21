import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.applications import Handler, HandlerRegistry
from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource, TrustedIdentity
from agent_foundry.framework.agents import Draft, DraftAgent
from agent_foundry.framework.audit import AuditDecision
from agent_foundry.framework.authorization import AgentAction, CallContext, PrincipalKind
from agent_foundry.runtimes.simulated import SimulatedRuntime
from tests.contracts.audit_contract import context
from tests.contracts.provider_contract import CONFIG


class DraftAgentDispatchTests(unittest.TestCase):
    def test_unusable_handler_does_not_reserve_a_revision(self) -> None:
        registry = HandlerRegistry()
        invalid = json.loads("null")
        for handler in (
            Handler(invalid, str),
            Handler(str, invalid),
            Handler(str, str, json.loads('["streaming"]')),
        ):
            with self.subTest(handler=handler), self.assertRaises(ValueError):
                registry.register("report-v1", handler)
            self.assertIsNone(registry.requirements("report-v1"))
        valid = Handler(str, str)
        registry.register("report-v1", valid)
        self.assertIs(registry.resolve("report-v1"), valid)

    def test_only_the_granted_service_can_get_the_configured_entry(self) -> None:
        for backend in (StorageBackend.MEMORY, StorageBackend.SQLITE):
            with self.subTest(backend=backend):
                directory = self.enterContext(TemporaryDirectory())
                path = (
                    Path(directory) / "draft.sqlite" if backend == StorageBackend.SQLITE else None
                )
                self.check_dispatch(backend, path)

    def check_dispatch(self, backend: StorageBackend, path: Path | None) -> None:
        service = TrustedIdentity(PrincipalKind.SERVICE, "svc/reports", "team-a")
        source = MockIdentitySource(
            {
                "service": service,
                "user": replace(service, principal_kind=PrincipalKind.USER),
                "other": replace(service, scope="team-b"),
            }
        )
        app = start(backend, sqlite_path=path, identity_source=source)
        self.addCleanup(app.close)
        draft = app.create_agent("报告助手", context("agent.create"))
        editor = context("editor")
        manager = context("grant.manage")
        app.grants.grant(
            manager,
            draft.agent_id,
            editor.principal_kind,
            editor.principal_id,
            frozenset({AgentAction.EDIT}),
        )
        app.resources.save_provider(context("resource.manage"), "model", "模型", CONFIG)
        configured = app.save_draft(
            draft,
            {"instructions": "汇总报告", "engine": "simulated", "resources": (("model", 1),)},
            editor,
        )
        app.grants.grant(
            manager,
            draft.agent_id,
            service.principal_kind,
            service.principal_id,
            frozenset({AgentAction.DEBUG}),
        )
        calls: list[CallContext] = []

        def select(caller: CallContext, reference: Draft) -> DraftAgent:
            calls.append(caller)
            return app.get_draft_agent(reference, caller)

        entry = app.dispatch("service", configured, select)
        self.assertEqual(entry.version, configured.version)
        self.assertEqual(entry.application_revision, configured.application_revision)
        with self.assertRaises(PermissionError):
            app.get_draft_agent(configured, editor)
        for host in ("user", "other", "service"):
            if host == "service":
                app.grants.revoke(
                    manager, draft.agent_id, service.principal_kind, service.principal_id
                )
            with self.assertRaises(PermissionError):
                app.dispatch(host, configured, select)
            actor = calls[-1]
            (denied,) = app.storage.query_audit(
                context("audit.read", actor.scope), request_id=actor.request_id
            )
            self.assertEqual(denied.decision, AuditDecision.DENY)
            self.assertEqual(denied.principal_kind, actor.principal_kind)
            self.assertEqual(denied.scope, actor.scope)
        runtime = app.runtimes.resolve("simulated")
        assert isinstance(runtime, SimulatedRuntime)
        self.assertEqual(runtime.call_count, 0)
