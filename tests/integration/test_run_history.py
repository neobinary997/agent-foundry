import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import UUID

from agent_foundry.bootstrap import Application, StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.authorization import AgentAction
from agent_foundry.framework.interfaces.runtime import (
    ModelCallResult,
    ModelUsage,
    ResponseEvidence,
    UsageCost,
    UsageGranularity,
    UsageSource,
)
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPlan
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, login


class RunHistoryTests(unittest.IsolatedAsyncioTestCase):
    def open_app(self, path: Path, *, retain: bool = True) -> Application[object]:
        app = start(
            StorageBackend.SQLITE,
            sqlite_path=path,
            identity_source=MockIdentitySource(),
            retain_messages=retain,
            retain_native_history=retain,
            require_persistent_audit=True,
        )
        self.addAsyncCleanup(app.aclose)
        return app

    async def test_session_runs_keep_original_revision_and_model_after_reopen(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "history.sqlite"
        app = self.open_app(path)
        draft = configure_agent(app, "simulated", CONFIG)
        first = await app.debug.submit(login(app, "tester"), draft.agent_id, draft.version, "首问")
        await app.debug.wait(login(app, "tester"), first.run_id)
        app.resources.save_provider(
            login(app, "admin"), "simulated", "新版", replace(CONFIG, model="model-2")
        )
        app.save_draft(draft, {"resources": (("simulated", 2),)}, login(app, "developer"))
        second = await app.debug.resume(login(app, "tester"), first.session_id, "追问")
        await app.debug.wait(login(app, "tester"), second.run_id)

        reader = login(app, "tester")
        records = app.history.list_runs(first.session_id, reader)
        self.assertEqual(
            [(r.run.request_id, r.run.run_id) for r in records],
            [(first.request_id, first.run_id), (second.request_id, second.run_id)],
        )
        for record in records:
            self.assertEqual((record.agent_id, record.version), (draft.agent_id, draft.version))
            self.assertIsNone(record.failure_stage)
            run = record.run
            self.assertEqual(
                (run.engine, run.model, run.status), ("simulated", "model-1", "COMPLETED")
            )
        audit = app.storage.query_audit(login(app, "auditor"), request_id=reader.request_id)
        self.assertEqual(
            [(e.action, e.session_id, e.decision, e.result) for e in audit],
            [
                ("session.runs", first.session_id, "allow", None),
                ("session.runs", first.session_id, None, "success"),
            ],
        )
        await app.aclose()
        reopened = self.open_app(path)
        self.assertEqual(
            reopened.history.list_runs(first.session_id, login(reopened, "tester")), records
        )
        for record in records:
            caller = login(reopened, "tester")
            found = reopened.history.get_run_by_request(record.run.request_id, caller)
            self.assertEqual(found, record)
            detail = reopened.get_run(found.run.run_id, login(reopened, "tester"))
            self.assertEqual(detail.reply, "合成回复")
            audit = reopened.storage.query_audit(
                login(reopened, "auditor"), request_id=caller.request_id
            )
            self.assertEqual(
                [(e.action, e.target_id, e.decision, e.result) for e in audit],
                [
                    ("run.lookup", record.run.request_id, "allow", None),
                    ("run.lookup", record.run.request_id, None, "success"),
                ],
            )

    async def test_failed_request_reports_engine_stage_without_unretained_content(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "history.sqlite"
        app = self.open_app(path, retain=False)
        draft = configure_agent(app, "simulated", CONFIG)
        runtime = app.runtimes.resolve("simulated")
        assert isinstance(runtime, SimulatedRuntime)
        runtime.enqueue(SimulationPlan(chunks=("未完成片段",), failure="合成引擎原文"))
        failed = await app.debug.submit(
            login(app, "tester"), draft.agent_id, draft.version, "禁留输入"
        )
        await app.debug.wait(login(app, "tester"), failed.run_id)

        record = app.history.get_run_by_request(failed.request_id, login(app, "tester"))
        self.assertEqual(
            (record.run.status, record.failure_stage, record.run.error_code),
            ("FAILED", "engine", "engine_failure"),
        )
        self.assertEqual(app.history.list_runs(failed.session_id, login(app, "tester")), (record,))
        self.assertEqual(app.history.list_messages(failed.session_id, login(app, "tester")), ())
        self.assertIsNone(app.get_run(failed.run_id, login(app, "tester")).reply)
        self.assertEqual(app.history_query.usage(login(app, "tester"), failed.run_id), ())
        events = app.history.list_events(failed.run_id, login(app, "tester"))
        self.assertEqual([e.kind for e in events], ["PENDING", "RUNNING", "DELTA", "FAILED"])
        self.assertTrue(all(e.text is None for e in events))
        for private in ("禁留输入", "未完成片段", "合成引擎原文"):
            self.assertNotIn(private, repr(record))
        await app.aclose()
        reopened = self.open_app(path)
        self.assertEqual(
            reopened.history.get_run_by_request(failed.request_id, login(reopened, "tester")),
            record,
        )

    async def test_lookup_checks_owner_and_current_permission_and_hides_missing_runs(self) -> None:
        app = self.open_app(Path(self.enterContext(TemporaryDirectory())) / "history.sqlite")
        draft = configure_agent(app, "simulated", CONFIG)
        tester, user = login(app, "tester"), login(app, "user")
        app.grants.grant(
            login(app, "admin"),
            draft.agent_id,
            user.principal_kind,
            user.principal_id,
            frozenset({AgentAction.DEBUG, AgentAction.READ_OWN_HISTORY}),
        )
        first = await app.debug.submit(tester, draft.agent_id, draft.version, "甲")
        await app.debug.wait(login(app, "tester"), first.run_id)
        other = await app.debug.submit(user, draft.agent_id, draft.version, "乙")
        await app.debug.wait(login(app, "user"), other.run_id)
        expected = app.history.get_run_by_request(first.request_id, login(app, "tester"))
        self.assertEqual(app.history.list_runs(first.session_id, login(app, "tester")), (expected,))
        app.grants.revoke(
            login(app, "admin"), draft.agent_id, tester.principal_kind, tester.principal_id
        )
        for account in ("user", "tester"):
            with self.assertRaises(PermissionError):
                app.history.list_runs(first.session_id, login(app, account))
            with self.assertRaises(PermissionError):
                app.get_run(first.run_id, login(app, account))
            reader = login(app, account)
            with self.assertRaises(PermissionError):
                app.history_query.usage(reader, first.run_id)
            audit = app.storage.query_audit(login(app, "auditor"), request_id=reader.request_id)
            self.assertEqual(
                [(e.action, e.run_id, e.decision) for e in audit],
                [("run.history", first.run_id, "deny")],
            )
            for request_id in (first.request_id, "missing"):
                reader = login(app, account)
                with self.assertRaises(PermissionError):
                    app.history.get_run_by_request(request_id, reader)
                audit = app.storage.query_audit(login(app, "auditor"), request_id=reader.request_id)
                self.assertEqual(
                    [(e.action, e.decision, e.reason_code) for e in audit],
                    [("run.lookup", "deny", "permission_denied")],
                )
        visible = app.history.get_run_by_request(other.request_id, login(app, "user"))
        self.assertEqual(visible.run.run_id, other.run_id)
        self.assertEqual(
            app.history.get_run_by_request(first.request_id, login(app, "admin")), expected
        )

    async def test_failed_history_probe_keeps_confirmed_response_and_usage(self) -> None:
        app = self.open_app(Path(self.enterContext(TemporaryDirectory())) / "probe.sqlite")
        draft = configure_agent(app, "simulated", CONFIG)
        runtime = app.runtimes.resolve("simulated")
        assert isinstance(runtime, SimulatedRuntime)
        usage = ModelUsage(UsageSource.PROVIDER, UsageGranularity.TURN, 123, 456)
        call = ModelCallResult(
            UsageGranularity.TURN,
            model="actual",
            evidence=ResponseEvidence.PROVIDER_RESPONSE,
            usage=usage,
        )
        runtime.enqueue(SimulationPlan(model_calls=(call,)))
        with patch.object(SimulatedRuntime, "has_native_history", side_effect=OSError):
            turn = await app.debug.submit(
                login(app, "tester"), draft.agent_id, draft.version, "首问"
            )
            result = await app.debug.wait(login(app, "tester"), turn.run_id)
        self.assertEqual(
            (result.status, result.reason, result.reply), ("FAILED", "engine_failure", None)
        )
        (record,) = app.history_query.usage(login(app, "tester"), turn.run_id)
        self.assertEqual(
            (record.model, record.usage, record.evidence), ("actual", usage, call.evidence)
        )

    async def test_distinct_calls_keep_evidence_and_usage_without_payloads(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "usage.sqlite"
        app = self.open_app(path, retain=False)
        draft = configure_agent(app, "simulated", CONFIG)
        runtime = app.runtimes.resolve("simulated")
        assert isinstance(runtime, SimulatedRuntime)
        usage = ModelUsage(
            UsageSource.PROVIDER,
            UsageGranularity.CALL,
            input_tokens=0,
            cost=UsageCost(Decimal("0.25"), "USD"),
        )
        first = ModelCallResult(
            UsageGranularity.CALL,
            model="a",
            provider="example",
            evidence=ResponseEvidence.PROVIDER_RESPONSE,
            source_record_id=UUID(int=0),
            usage=usage,
        )
        second = replace(first, model="b", source_record_id=None, usage=None)
        unsafe = replace(
            second,
            model='{"text":"合成载荷"}',
            provider="token=合成敏感值",
            usage=replace(usage, cost=UsageCost(Decimal("1"), "token=合成敏感值")),
        )
        runtime.enqueue(SimulationPlan(model_calls=(first, first, second, unsafe)))
        submitted = await app.debug.submit(
            login(app, "tester"), draft.agent_id, draft.version, "合成"
        )
        await app.debug.wait(login(app, "tester"), submitted.run_id)
        records = app.history_query.usage(login(app, "tester"), submitted.run_id)
        self.assertEqual([r.model for r in records], ["a", "b", None])
        self.assertEqual([r.provider for r in records], ["example", "example", None])
        self.assertEqual([r.usage for r in records], [usage, None, replace(usage, cost=None)])
        self.assertEqual(records[0].source_record_id, first.source_record_id)
        self.assertEqual(len({r.source_record_id for r in records}), 3)
        self.assertTrue(all(r.evidence == ResponseEvidence.PROVIDER_RESPONSE for r in records))
        self.assertTrue(all(r.granularity == UsageGranularity.CALL for r in records))
        await app.aclose()
        reopened = self.open_app(path)
        self.assertEqual(
            reopened.history_query.usage(login(reopened, "tester"), submitted.run_id), records
        )

    async def test_confirmed_model_is_saved_for_both_backends(self) -> None:
        for backend in (StorageBackend.MEMORY, StorageBackend.SQLITE):
            with self.subTest(backend=backend):
                path = Path(self.enterContext(TemporaryDirectory())) / "history.sqlite"
                app = start(
                    backend,
                    sqlite_path=path if backend == StorageBackend.SQLITE else None,
                    identity_source=MockIdentitySource(),
                )
                try:
                    draft = configure_agent(app, "simulated", CONFIG)
                    runtime = app.runtimes.resolve("simulated")
                    assert isinstance(runtime, SimulatedRuntime)
                    runtime.enqueue(
                        SimulationPlan(
                            model_calls=(
                                ModelCallResult(
                                    UsageGranularity.TURN,
                                    model="actual-model",
                                    evidence=ResponseEvidence.PROVIDER_RESPONSE,
                                ),
                            )
                        )
                    )
                    submitted = await app.debug.submit(
                        login(app, "tester"), draft.agent_id, draft.version, "合成"
                    )
                    await app.debug.wait(login(app, "tester"), submitted.run_id)
                    record = app.history.get_run_by_request(
                        submitted.request_id, login(app, "tester")
                    )
                    self.assertEqual(record.run.model, "actual-model")
                    records = app.history_query.usage(login(app, "tester"), submitted.run_id)
                    (response,) = records
                    self.assertEqual(response.run_id, submitted.run_id)
                    self.assertEqual(response.model, "actual-model")
                    self.assertEqual(response.evidence, ResponseEvidence.PROVIDER_RESPONSE)
                    self.assertEqual(response.granularity, UsageGranularity.TURN)
                    self.assertIsNone(response.usage)
                finally:
                    await app.aclose()
                if backend == StorageBackend.SQLITE:
                    reopened = self.open_app(path)
                    self.assertEqual(
                        reopened.history_query.usage(login(reopened, "tester"), submitted.run_id),
                        records,
                    )
                    self.assertEqual(
                        reopened.history.get_run_by_request(
                            submitted.request_id, login(reopened, "tester")
                        ).run.model,
                        "actual-model",
                    )
