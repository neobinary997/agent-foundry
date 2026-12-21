import asyncio
import tempfile
import unittest
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_foundry.applications import Handler
from agent_foundry.bootstrap import Application, StorageBackend, start
from agent_foundry.framework.agents import Draft
from agent_foundry.framework.audit import AuditEvent
from agent_foundry.framework.authorization import AgentAction, CallContext
from agent_foundry.framework.execution.submission import RunHandle
from agent_foundry.framework.interfaces.storage import Transaction
from agent_foundry.framework.interfaces.submission import Message, Run, RunEvent, Session
from agent_foundry.runtimes.simulated import SimulatedRuntime
from tests.contracts.audit_contract import context
from tests.contracts.provider_contract import CONFIG


def configure(app: Application[object]) -> Draft:
    draft = app.create_agent("助手", context("agent.create"))
    user = context("debug")
    app.grants.grant(
        context("grant.manage"),
        draft.agent_id,
        user.principal_kind,
        user.principal_id,
        frozenset({AgentAction.EDIT, AgentAction.DEBUG, AgentAction.READ_OWN_HISTORY}),
    )
    app.resources.save_provider(context("resource.manage"), "model", "模型", CONFIG)
    return app.save_draft(
        draft,
        {"instructions": "汇总报告", "engine": "simulated", "resources": (("model", 1),)},
        user,
    )


@dataclass(frozen=True)
class Snapshot:
    sessions: tuple[Session, ...]
    messages: tuple[Message, ...]
    runs: tuple[Run, ...]
    events: tuple[RunEvent, ...]
    calls: int


class SubmissionFixture(unittest.IsolatedAsyncioTestCase):
    retain_native_history = False
    backend = StorageBackend.MEMORY

    def setUp(self) -> None:
        path = None
        if self.backend == StorageBackend.SQLITE:
            path = Path(self.enterContext(TemporaryDirectory())) / "submission.sqlite"
        self.app = start(
            self.backend,
            sqlite_path=path,
            retain_messages=True,
            retain_native_history=self.retain_native_history,
        )
        self.addCleanup(self.app.close)
        self.draft = configure(self.app)
        self.user = context("debug")
        self.entry = self.app.get_draft_agent(self.draft, self.user)
        runtime = self.app.runtimes.resolve("simulated")
        assert isinstance(runtime, SimulatedRuntime)
        self.runtime = runtime

    def snapshot(self) -> Snapshot:
        with self.app.storage.transaction() as tx:
            return Snapshot(
                tx.sessions.list_sessions(),
                tx.sessions.list_messages(),
                tx.runs.list_runs(),
                tx.runs.list_events(),
                self.runtime.call_count,
            )

    async def assert_rollback(
        self, submit: Callable[[str, CallContext], Awaitable[RunHandle]], fault: str
    ) -> None:
        before = self.snapshot()
        user = context("debug")
        transaction = self.app.storage.transaction

        @contextmanager
        def inject() -> Iterator[Transaction]:
            with transaction() as tx:
                if fault == "commit":
                    commit = False
                    append = tx.audit.append

                    def intercept(event: AuditEvent) -> None:
                        nonlocal commit
                        append(event)
                        commit = event.action == "run.submit" and event.result == "success"

                    with patch.object(tx.audit, "append", intercept):
                        yield tx
                    if commit:
                        raise OSError(fault)
                    return
                store = tx.sessions if fault == "append_message" else tx.runs
                with patch.object(store, fault, side_effect=OSError(fault)):
                    yield tx

        directory = self.enterContext(TemporaryDirectory())
        with (
            patch.object(tempfile, "tempdir", directory),
            patch.object(self.app.storage, "transaction", inject),
            self.assertRaisesRegex(OSError, fault),
        ):
            await submit("失败材料", user)
        self.assertFalse(await asyncio.to_thread(lambda: tuple(Path(directory).iterdir())))
        self.assertEqual(self.snapshot(), before)
        self.assert_failure(user)

    def assert_failure(self, user: CallContext, reason: str = "storage_failure") -> None:
        decision, failure = self.app.storage.query_audit(
            context("audit.read"), request_id=user.request_id
        )
        self.assertEqual(
            (decision.decision, failure.result, failure.reason_code), ("allow", "failure", reason)
        )
        self.assertEqual((decision.action, failure.action), ("run.submit", "run.submit"))
        self.assertIsNone(failure.session_id)
        self.assertIsNone(failure.run_id)
        self.assertNotIn("失败材料", repr((decision, failure)))


class SubmissionContract(SubmissionFixture):
    async def test_only_the_pinned_handlers_prepared_message_is_retained(self) -> None:
        self.app.handlers.register("safe", Handler(lambda _: "已筛选", str))
        draft = self.app.save_draft(self.draft, {"application_revision": "safe"}, context("debug"))
        entry = self.app.get_draft_agent(draft, context("debug"))
        self.app.save_draft(draft, {"application_revision": "generic-v1"}, context("debug"))
        user = context("debug")
        handle = await entry.execute("原始材料", user)
        with self.app.storage.transaction() as tx:
            (session,) = tx.sessions.list_sessions()
            (message,) = tx.sessions.list_messages()
            self.assertEqual(session.version, draft.version)
            self.assertEqual((message.session_id, message.run_id), (handle.session_id, handle.id))
            self.assertEqual((message.role, message.sequence, message.body), ("user", 1, "已筛选"))
            self.assertNotIn(
                "原始材料", repr((session, message, tx.runs.list_runs(), tx.runs.list_events()))
            )
        self.assertNotIn("原始材料", repr(self.app.storage.query_audit(context("audit.read"))))
        self.assertEqual(self.runtime.call_count, 0)

    async def test_each_write_fault_preserves_existing_state_and_allows_retry(self) -> None:
        # 固定本组的观测点在提交之后、取得名额之前。
        self.enterContext(self.app._pending.slot())
        await self.entry.execute("已有材料", context("debug"))
        for fault in ("append_message", "append_event", "commit"):
            with self.subTest(fault=fault):
                await self.assert_rollback(self.entry.execute, fault)
        await self.entry.execute("重试", context("debug"))
        self.assertEqual(len(self.snapshot().runs), 2)
        self.assertEqual(self.runtime.call_count, 0)

    async def test_bad_inputs_and_prepare_errors_use_metadata_only_and_allow_retry(self) -> None:
        for message in ("  ", "\ud800"):
            user = context("debug")
            with self.subTest(message=message), self.assertRaises(ValueError) as error:
                await self.entry.execute(message, user)
            self.assertIsNone(error.exception.__context__)
            self.assert_failure(user, "invalid_input")

        def fail(message: str) -> str:
            raise ValueError(message)

        self.app.handlers.register("bad", Handler(fail, str))
        draft = self.app.save_draft(self.draft, {"application_revision": "bad"}, context("debug"))
        user = context("debug")
        with self.assertRaises(ValueError) as error:
            await self.app.get_draft_agent(draft, context("debug")).execute("失败材料", user)
        self.assertNotIn("失败材料", str(error.exception))
        self.assertIsNone(error.exception.__context__)
        self.assert_failure(user, "invalid_input")
        self.assertEqual(self.snapshot(), Snapshot((), (), (), (), 0))
        await self.entry.execute("有效", context("debug"))
        self.assertEqual(len(self.snapshot().messages), 1)

    async def test_denied_allowed_and_success_audit_outages_are_storage_failures(self) -> None:
        transaction = self.app.storage.transaction

        @contextmanager
        def fail() -> Iterator[Transaction]:
            with transaction() as tx:
                append = tx.audit.append

                def intercept(event: AuditEvent) -> None:
                    if event.decision == decision and event.result == result:
                        raise PermissionError("审计设备拒写")
                    append(event)

                with patch.object(tx.audit, "append", intercept):
                    yield tx

        for user, decision, result in (
            (context("debug"), "allow", None),
            (replace(context("debug"), principal_id="other"), "deny", None),
            (context("debug"), None, "success"),
        ):
            with (
                self.subTest(decision=decision, result=result),
                patch.object(self.app.storage, "transaction", fail),
                self.assertLogs("agent_foundry.framework.audit", level="ERROR") as alert,
                self.assertRaisesRegex(PermissionError, "审计设备拒写"),
            ):
                await self.entry.execute("失败材料", user)
            self.assertNotIn("失败材料", repr(alert.output))
            events = self.app.storage.query_audit(context("audit.read"), request_id=user.request_id)
            self.assertEqual(len(events), 1 if decision else 2)
            self.assertEqual(
                (events[-1].result, events[-1].reason_code), ("failure", "storage_failure")
            )
            self.assertEqual(self.snapshot(), Snapshot((), (), (), (), 0))
        await self.entry.execute("重试", context("debug"))
        self.assertEqual(len(self.snapshot().runs), 1)

    async def test_platform_redacts_credentials_before_retention(self) -> None:
        for value in (
            "Authorization: Bearer DEMO_VALUE",
            "Authorization: Basic DEMO_VALUE",
            "Proxy-Authorization: Digest username=test, response=DEMO_VALUE",
            '{"Authorization": "Basic DEMO_VALUE"}',
            '{"Authorization":\n "Basic DEMO_VALUE"}',
            "password: demo DEMO_VALUE",
            "token: |\n  part\n\n  DEMO_VALUE",
            'token: "demo\\\n DEMO_VALUE"',
            "password=part, more; DEMO_VALUE",
            "token:\n  part\n  DEMO_VALUE",
            "secret: 'part'' DEMO_VALUE'",
            "token: 'unfinished\nDEMO_VALUE",
            "Cookie: lang=zh; session=DEMO_VALUE",
            'Cookie: "lang=zh"; session=DEMO_VALUE',
            "-----BEGIN PRIVATE KEY-----\nDEMO_VALUE\n-----END PRIVATE KEY-----",
            "idToken=DEMO_VALUE",
            "sessionToken=DEMO_VALUE",
            "oauth_client_secret=DEMO_VALUE",
            "X-Api-Key: DEMO_VALUE",
            "API Key: DEMO_VALUE",
            "AWS_SECRET_ACCESS_KEY=DEMO_VALUE",
            "secretAccessKey = DEMO_VALUE",
            "private-key: DEMO_VALUE",
            "access.key.id: DEMO_VALUE",
            "API  Key：DEMO_VALUE",
            "密码：DEMO_VALUE",
            "passphrase=DEMO_VALUE",
            'os.environ["API_KEY"] = "DEMO_VALUE"',
            'headers["Authorization"] = "Basic DEMO_VALUE"',
            'headers["Authorization"][0] = "DEMO_VALUE"',
            "API_KEY_1=DEMO_VALUE",
            'headers[ "X-API-Key" ] = "DEMO_VALUE"',
            r"{\"password\":\"DEMO_VALUE\"}",
            "**API Key**: DEMO_VALUE",
            "token=Bearer DEMO_VALUE",
            "access_token=DEMO_VALUE",
            "accessToken=DEMO_VALUE",
            "refreshToken=DEMO_VALUE",
            "clientSecret=DEMO_VALUE",
            "我的token=DEMO_VALUE",
            "refresh_token=DEMO_VALUE",
            "client_secret=DEMO_VALUE",
            r'{"password":"value\" DEMO_VALUE"}',
            '{"password": "part"\n    "DEMO_VALUE"}',
            '{"password": "part"\n"DEMO_VALUE"}',
        ):
            with self.subTest(value=value):
                await self.entry.execute(f"合成报告 {value}", context("debug"))
                message = self.snapshot().messages[-1]
                self.assertNotIn("DEMO_VALUE", message.body)
                self.assertIn("合成报告", message.body)
        await self.entry.execute("Authorization: Basic DEMO_VALUE\r\n普通报告", context("debug"))
        self.assertEqual(self.snapshot().messages[-1].body, "[已脱敏]\r\n普通报告")

    async def test_multiline_credentials_never_leave_partial_values(self) -> None:
        for fields in (
            'password = r"""首行\nDEMO_VALUE\n"""',
            'password = fr"""首行\nDEMO_VALUE\n"""',
            'token=123; password="""首行\nDEMO_VALUE\n"""',
            'token=123; password="首行\nDEMO_VALUE"',
            "token=123; password=\nDEMO_VALUE",
            "token=123, secret: |\n  DEMO_VALUE",
            'token=123; API Key: [\n"DEMO_VALUE"\n]',
            "token=abc; Bearer\nDEMO_VALUE",
            "token=abc; API Key\n=DEMO_VALUE",
            "token=abc; API Key\n:DEMO_VALUE",
        ):
            with self.subTest(fields=fields):
                await self.entry.execute(f"摘要\n{fields}", context("debug"))
                self.assertEqual(self.snapshot().messages[-1].body, "摘要\n[已脱敏]")
        for quotes in ('"""', "'''", "```"):
            with self.subTest(quotes=quotes):
                value = f"{quotes}首行\nDEMO_VALUE\n{quotes}"
                await self.entry.execute(f"摘要\npassword = {value}\n结尾", context("debug"))
                self.assertEqual(self.snapshot().messages[-1].body, "摘要\n[已脱敏]\n结尾")
        for value in (
            '"""首行\nDEMO_VALUE',
            '"首段" + "DEMO_VALUE"',
            "['DEMO_VALUE']",
            "Bearer\nDEMO_VALUE",
            "首段\\\nDEMO_VALUE",
            "-----BEGIN PRIVATE KEY-----\nDEMO_VALUE\n-----END PRIVATE KEY-----",
        ):
            with self.subTest(value=value):
                await self.entry.execute(f"API Key: {value}", context("debug"))
                self.assertEqual(self.snapshot().messages[-1].body, "[已脱敏]")

    async def test_invalid_request_or_handler_output_never_enters_the_queue(self) -> None:
        with self.assertRaises(ValueError):
            await self.entry.execute("失败材料", replace(context("debug"), request_id=""))
        self.app.handlers.register("blank", Handler(lambda _: " ", str))
        draft = self.app.save_draft(self.draft, {"application_revision": "blank"}, context("debug"))
        user = context("debug")
        with self.assertRaises(ValueError):
            await self.app.get_draft_agent(draft, context("debug")).execute("失败材料", user)
        self.assert_failure(user, "invalid_input")
        self.assertEqual(self.snapshot(), Snapshot((), (), (), (), 0))

    async def test_revoked_after_decision_blocks_preprocessing(self) -> None:
        prepared: list[str] = []

        def prepare(message: str) -> str:
            prepared.append(message)
            return message

        self.app.handlers.register("guarded", Handler(prepare, str))
        draft = self.app.save_draft(
            self.draft, {"application_revision": "guarded"}, context("debug")
        )
        entry = self.app.get_draft_agent(draft, context("debug"))
        transaction = self.app.storage.transaction
        user = context("debug")

        @contextmanager
        def revoke() -> Iterator[Transaction]:
            allowed = False
            with transaction() as tx:
                append = tx.audit.append

                def intercept(event: AuditEvent) -> None:
                    nonlocal allowed
                    append(event)
                    allowed = event.action == "run.submit" and event.decision == "allow"

                with patch.object(tx.audit, "append", intercept):
                    yield tx
            if allowed:
                self.app.grants.revoke(
                    context("grant.manage"), draft.agent_id, user.principal_kind, user.principal_id
                )

        with (
            patch.object(self.app.storage, "transaction", revoke),
            self.assertRaises(PermissionError),
        ):
            await entry.execute("失败材料", user)
        self.assertFalse(prepared)
        self.assert_failure(user, "permission_denied")
        self.assertEqual(self.snapshot(), Snapshot((), (), (), (), 0))
