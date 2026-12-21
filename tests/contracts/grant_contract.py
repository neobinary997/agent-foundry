import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from unittest.mock import patch
from zoneinfo import ZoneInfo

from agent_foundry.framework.agents import AgentService
from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
)
from agent_foundry.framework.authorization import AgentAction, CallContext, PrincipalKind
from agent_foundry.framework.authorization.service import GrantService
from agent_foundry.framework.interfaces.storage import Storage, Transaction
from tests.contracts.audit_contract import context


class GrantContract(unittest.TestCase):
    def create_storage(self) -> Storage:
        raise NotImplementedError

    def setUp(self) -> None:
        self.storage = self.create_storage()
        self.addCleanup(self.storage.close)
        self.grants = GrantService(self.storage)
        self.agent_id = (
            AgentService(self.storage).create_agent("报告助手", context("agent.create")).agent_id
        )
        self.manager = context("grant.manage")
        self.alice = CallContext(PrincipalKind.USER, "alice", "team-a", frozenset(), "read")

    def test_creator_cannot_grant_and_denial_is_audited(self) -> None:
        caller = context("agent.create")
        with self.assertRaises(PermissionError):
            self.grants.grant(
                caller, self.agent_id, PrincipalKind.USER, "alice", frozenset({AgentAction.INVOKE})
            )
        self.assertIsNone(self.grants.current_grant(self.alice, self.agent_id))
        (denied,) = self.storage.query_audit(context("audit.read"), request_id=caller.request_id)
        self.assertEqual(denied.decision, AuditDecision.DENY)
        self.assertEqual(denied.reason_code, AuditReason.PERMISSION_DENIED)
        self.assertEqual(denied.target_id, self.agent_id)

    def test_actions_are_independent_and_scoped_to_one_principal_and_agent(self) -> None:
        other_agent = (
            AgentService(self.storage).create_agent("其他助手", context("agent.create")).agent_id
        )
        for action in (
            AgentAction.INVOKE,
            AgentAction.EDIT,
            AgentAction.DEBUG,
            AgentAction.READ_OWN_HISTORY,
        ):
            with self.subTest(action=action):
                actor = replace(self.alice, principal_id=action.name)
                grant = self.grants.grant(
                    context("grant.manage"),
                    self.agent_id,
                    actor.principal_kind,
                    actor.principal_id,
                    frozenset({action}),
                )
                self.assertEqual(grant.actions, {action})
                self.assertEqual(self.grants.current_grant(actor, self.agent_id), grant)
                self.assertIsNone(self.grants.current_grant(actor, other_agent))
                for other in (
                    replace(actor, principal_kind=PrincipalKind.SERVICE),
                    replace(actor, scope="team-b"),
                    self.alice,
                ):
                    self.assertIsNone(self.grants.current_grant(other, self.agent_id))

        service = replace(
            self.alice,
            principal_kind=PrincipalKind.SERVICE,
            principal_id="reports[bot]",
            scope="team-b",
        )
        service_grant = self.grants.grant(
            context("grant.manage", "team-b"),
            self.agent_id,
            service.principal_kind,
            service.principal_id,
            frozenset({AgentAction.READ_OWN_HISTORY}),
        )
        self.assertEqual(self.grants.current_grant(service, self.agent_id), service_grant)
        self.assertIsNone(
            self.grants.current_grant(replace(service, scope="team-a"), self.agent_id)
        )

    def test_grants_accumulate_on_one_id_and_each_change_is_auditable(self) -> None:
        first = self.grants.grant(
            self.manager, self.agent_id, PrincipalKind.USER, "alice", frozenset({AgentAction.EDIT})
        )
        other_manager = replace(context("grant.manage"), principal_id="bob")
        second = self.grants.grant(
            other_manager,
            self.agent_id,
            PrincipalKind.USER,
            "alice",
            frozenset({AgentAction.DEBUG}),
        )
        self.assertEqual(first.grant_id, second.grant_id)
        self.assertEqual(first.actions, {AgentAction.EDIT})
        self.assertEqual(second.actions, {AgentAction.EDIT, AgentAction.DEBUG})
        self.assertEqual(self.grants.current_grant(self.alice, self.agent_id), second)
        for caller, grant in ((self.manager, first), (other_manager, second)):
            decision, result = self.storage.query_audit(
                context("audit.read"), request_id=caller.request_id
            )
            self.assertEqual(decision.decision, AuditDecision.ALLOW)
            self.assertEqual(result.action, AuditAction.AGENT_GRANT)
            self.assertEqual(result.result, AuditResult.SUCCESS)
            self.assertEqual(result.target_id, self.agent_id)
            self.assertEqual(result.principal_id, caller.principal_id)
            self.assertNotIn("alice", repr(result))
            self.assertEqual(result.grant_id, grant.grant_id)
            self.assertEqual(result.granted_actions, grant.actions)
            self.assertEqual(grant.key.principal_id, "alice")

    def test_decision_audit_fault_blocks_grant_and_records_failure_after_recovery(self) -> None:
        transaction = self.storage.transaction

        @contextmanager
        def fail_decision() -> Iterator[Transaction]:
            with transaction() as tx:
                append = tx.audit.append

                def fail(event: AuditEvent) -> None:
                    if event.decision is not None:
                        raise OSError("决定审计故障")
                    append(event)

                with patch.object(tx.audit, "append", fail):
                    yield tx

        for permission in ("grant.manage", "agent.create"):
            caller = context(permission)
            with (
                self.subTest(permission=permission),
                patch.object(self.storage, "transaction", fail_decision),
                self.assertLogs("agent_foundry.framework.audit", level="ERROR") as alerts,
                self.assertRaisesRegex(OSError, "决定审计故障"),
            ):
                self.grants.grant(
                    caller,
                    self.agent_id,
                    PrincipalKind.USER,
                    "alice",
                    frozenset({AgentAction.EDIT}),
                )
            self.assertIn(caller.request_id, alerts.output[0])
            self.assertIsNone(self.grants.current_grant(self.alice, self.agent_id))
            (failure,) = self.storage.query_audit(
                context("audit.read"), request_id=caller.request_id
            )
            self.assertEqual(failure.result, AuditResult.FAILURE)
            self.assertEqual(failure.reason_code, AuditReason.STORAGE_FAILURE)

    def test_success_audit_fault_preserves_previous_grant_and_records_failure(self) -> None:
        previous = self.grants.grant(
            context("grant.manage"),
            self.agent_id,
            PrincipalKind.USER,
            "alice",
            frozenset({AgentAction.EDIT}),
        )
        transaction = self.storage.transaction

        @contextmanager
        def fail_success_audit() -> Iterator[Transaction]:
            with transaction() as tx:
                append = tx.audit.append

                def fail(event: AuditEvent) -> None:
                    append(event)
                    if event.result == AuditResult.SUCCESS:
                        raise OSError("授权成功审计故障")

                with patch.object(tx.audit, "append", fail):
                    yield tx

        with (
            patch.object(self.storage, "transaction", fail_success_audit),
            self.assertRaisesRegex(OSError, "授权成功审计故障"),
        ):
            self.grants.grant(
                self.manager,
                self.agent_id,
                PrincipalKind.USER,
                "alice",
                frozenset({AgentAction.DEBUG}),
            )
        self.assertEqual(self.grants.current_grant(self.alice, self.agent_id), previous)
        decision, result = self.storage.query_audit(
            context("audit.read"), request_id=self.manager.request_id
        )
        self.assertEqual(decision.decision, AuditDecision.ALLOW)
        self.assertEqual(result.result, AuditResult.FAILURE)
        self.assertEqual(result.reason_code, AuditReason.STORAGE_FAILURE)

    def test_nonexistent_agent_has_no_grant_and_audits_failure(self) -> None:
        with self.assertRaises(LookupError):
            self.grants.grant(
                self.manager, "missing", PrincipalKind.USER, "alice", frozenset({AgentAction.DEBUG})
            )
        self.assertIsNone(self.grants.current_grant(self.alice, "missing"))
        _, failure = self.storage.query_audit(
            context("audit.read"), request_id=self.manager.request_id
        )
        self.assertEqual(failure.reason_code, AuditReason.NOT_FOUND)

    def test_invalid_grant_is_rejected_without_payload_in_audit(self) -> None:
        debug = frozenset({AgentAction.DEBUG})
        for agent_id, kind, subject, actions in (
            (self.agent_id, "user", "alice", debug),
            (self.agent_id, PrincipalKind.USER, "alice", {AgentAction.DEBUG}),
            (self.agent_id, PrincipalKind.USER, "alice", frozenset({"grant.manage"})),
            (self.agent_id, PrincipalKind.USER, "alice", frozenset[AgentAction]()),
            (self.agent_id, PrincipalKind.USER, "  ", debug),
            (self.agent_id, PrincipalKind.USER, "\ud800", debug),
            (self.agent_id, PrincipalKind.USER, "alice\nsynthetic", debug),
            (self.agent_id, PrincipalKind.USER, '["synthetic"]', debug),
            (self.agent_id, PrincipalKind.USER, '{"body":"synthetic"}', debug),
            (self.agent_id, PrincipalKind.SERVICE, 'svc/{"body":"synthetic"}', debug),
            ('{"body":"synthetic"}', PrincipalKind.USER, "alice", debug),
        ):
            with self.subTest(agent_id=agent_id, subject=subject):
                caller = context("grant.manage")
                self.assertRaises(
                    ValueError, self.grants.grant, caller, agent_id, kind, subject, actions
                )
                records = self.storage.query_audit(
                    context("audit.read"), request_id=caller.request_id
                )
                self.assertEqual(records[-1].reason_code, AuditReason.INVALID_CONFIG)
                self.assertNotIn("synthetic", repr(records))
        self.assertIsNone(self.grants.current_grant(self.alice, self.agent_id))

    def test_store_preserves_grant_identity_and_rejects_dangling_references(self) -> None:
        grant = self.grants.grant(
            self.manager, self.agent_id, PrincipalKind.USER, "alice", frozenset({AgentAction.EDIT})
        )
        with self.storage.transaction() as tx:
            self.assertEqual(tx.grants.get_grant(grant.key), grant)
        with self.assertRaises(RuntimeError):
            tx.grants.save_grant(grant)
        with self.assertRaises(LookupError), self.storage.transaction() as tx:
            tx.grants.save_grant(
                replace(grant, grant_id="other", key=replace(grant.key, agent_id="missing"))
            )
        for duplicate in (
            replace(grant, grant_id="other"),
            replace(grant, key=replace(grant.key, principal_id="other")),
        ):
            with (
                self.subTest(duplicate=duplicate),
                self.assertRaises(ValueError),
                self.storage.transaction() as tx,
            ):
                tx.grants.save_grant(duplicate)
        self.assertEqual(self.grants.current_grant(self.alice, self.agent_id), grant)

    def test_success_audit_requires_a_stored_grant_for_the_scope_and_agent(self) -> None:
        grant = self.grants.grant(
            self.manager, self.agent_id, PrincipalKind.USER, "alice", frozenset({AgentAction.EDIT})
        )
        for snapshot in (
            replace(grant, grant_id="missing"),
            replace(grant, key=replace(grant.key, scope="team-b")),
            replace(grant, key=replace(grant.key, agent_id="other")),
            replace(grant, actions=frozenset({AgentAction.DEBUG})),
            replace(grant, expires_at=datetime(2030, 1, 1, tzinfo=UTC)),
            replace(grant, revoked=True),
        ):
            caller = context("grant.manage", snapshot.key.scope)
            event = AuditEvent(
                caller,
                AuditAction.AGENT_REVOKE if snapshot.revoked else AuditAction.AGENT_GRANT,
                snapshot.key.agent_id,
                result=AuditResult.SUCCESS,
                grant=snapshot,
            )
            with (
                self.subTest(key=snapshot.key),
                self.assertRaises(ValueError),
                self.storage.transaction() as tx,
            ):
                tx.audit.append(event)
            self.assertEqual(
                self.storage.query_audit(
                    context("audit.read", caller.scope), request_id=caller.request_id
                ),
                (),
            )

    def test_audit_snapshot_must_match_successful_action_scope_and_agent(self) -> None:
        grant = self.grants.grant(
            self.manager, self.agent_id, PrincipalKind.USER, "alice", frozenset({AgentAction.EDIT})
        )
        for caller, action, target, result in (
            (
                context("grant.manage", "team-b"),
                AuditAction.AGENT_GRANT,
                self.agent_id,
                AuditResult.SUCCESS,
            ),
            (self.manager, AuditAction.AGENT_GRANT, "other", AuditResult.SUCCESS),
            (self.manager, AuditAction.AGENT_CREATE, self.agent_id, AuditResult.SUCCESS),
            (self.manager, AuditAction.AGENT_GRANT, self.agent_id, AuditResult.FAILURE),
        ):
            with (
                self.subTest(caller=caller, action=action, target=target, result=result),
                self.assertRaises(ValueError),
            ):
                AuditEvent(caller, action, target, result=result, grant=grant)

    def test_expiry_and_revocation_do_not_restore_old_actions(self) -> None:
        now = datetime(2030, 1, 1, tzinfo=UTC)
        service = GrantService(self.storage, clock=lambda: now)
        expiry = now + timedelta(seconds=10)
        first = service.grant(
            self.manager,
            self.agent_id,
            PrincipalKind.USER,
            "alice",
            frozenset({AgentAction.EDIT}),
            expires_at=expiry,
        )
        self.assertEqual(service.current_grant(self.alice, self.agent_id), first)
        with self.storage.transaction() as tx:
            self.assertEqual(tx.grants.get_grant(first.key, at=now), first)
            self.assertIsNone(tx.grants.get_grant(first.key, at=expiry))
        now = expiry
        self.assertIsNone(service.current_grant(self.alice, self.agent_id))
        now += timedelta(seconds=1)
        self.assertIsNone(service.current_grant(self.alice, self.agent_id))
        second = service.grant(
            self.manager,
            self.agent_id,
            PrincipalKind.USER,
            "alice",
            frozenset({AgentAction.DEBUG}),
        )
        self.assertEqual(second.grant_id, first.grant_id)
        self.assertEqual(second.actions, {AgentAction.DEBUG})
        service.revoke(self.manager, self.agent_id, PrincipalKind.USER, "alice")
        self.assertIsNone(service.current_grant(self.alice, self.agent_id))
        with self.storage.transaction() as tx:
            self.assertIsNone(tx.grants.get_grant(second.key))
            self.assertEqual(tx.grants.get_grant_record(second.key), replace(second, revoked=True))
        third = service.grant(
            self.manager,
            self.agent_id,
            PrincipalKind.USER,
            "alice",
            frozenset({AgentAction.INVOKE}),
        )
        self.assertEqual(third.grant_id, first.grant_id)
        self.assertEqual(third.actions, {AgentAction.INVOKE})
        self.assertEqual(service.current_grant(self.alice, self.agent_id), third)
        results = [
            event
            for event in self.storage.query_audit(context("audit.read"))
            if event.grant_id == first.grant_id
        ]
        self.assertEqual(
            [
                (event.granted_actions, event.grant_expires_at, event.grant_revoked)
                for event in results
            ],
            [
                (first.actions, expiry, False),
                (second.actions, None, False),
                (second.actions, None, True),
                (third.actions, None, False),
            ],
        )

    def test_revoke_audit_failure_rolls_back_and_increment_preserves_expiry(self) -> None:
        now = datetime(2030, 1, 1, tzinfo=UTC)
        service = GrantService(self.storage, clock=lambda: now)
        expiry = now + timedelta(hours=1)
        first = service.grant(
            self.manager,
            self.agent_id,
            PrincipalKind.USER,
            "alice",
            frozenset({AgentAction.EDIT}),
            expires_at=expiry,
        )
        second = service.grant(
            self.manager,
            self.agent_id,
            PrincipalKind.USER,
            "alice",
            frozenset({AgentAction.DEBUG}),
        )
        self.assertEqual(second.expires_at, first.expires_at)
        with self.assertRaises(ValueError):
            service.grant(
                context("grant.manage"),
                self.agent_id,
                PrincipalKind.USER,
                "alice",
                frozenset({AgentAction.INVOKE}),
                expires_at=expiry + timedelta(days=1),
            )
        self.assertEqual(service.current_grant(self.alice, self.agent_id), second)
        transaction = self.storage.transaction

        @contextmanager
        def fail_revoke() -> Iterator[Transaction]:
            with transaction() as tx:
                append = tx.audit.append

                def fail(event: AuditEvent) -> None:
                    append(event)
                    if (
                        event.action == AuditAction.AGENT_REVOKE
                        and event.result == AuditResult.SUCCESS
                    ):
                        raise OSError("撤权审计故障")

                with patch.object(tx.audit, "append", fail):
                    yield tx

        caller = context("grant.manage")
        with patch.object(self.storage, "transaction", fail_revoke), self.assertRaises(OSError):
            service.revoke(caller, self.agent_id, PrincipalKind.USER, "alice")
        self.assertEqual(service.current_grant(self.alice, self.agent_id), second)
        decision, failure = self.storage.query_audit(
            context("audit.read"), request_id=caller.request_id
        )
        self.assertEqual(decision.decision, AuditDecision.ALLOW)
        self.assertEqual(failure.result, AuditResult.FAILURE)
        caller = context("grant.manage")
        service.revoke(caller, self.agent_id, PrincipalKind.USER, "alice")
        _, success = self.storage.query_audit(context("audit.read"), request_id=caller.request_id)
        self.assertEqual(success.action, AuditAction.AGENT_REVOKE)
        self.assertEqual(success.grant_id, second.grant_id)

    def test_revoke_decision_failure_preserves_grant_even_without_permission(self) -> None:
        previous = self.grants.grant(
            self.manager, self.agent_id, PrincipalKind.USER, "alice", frozenset({AgentAction.EDIT})
        )
        transaction = self.storage.transaction
        failed = False

        @contextmanager
        def fail_once() -> Iterator[Transaction]:
            nonlocal failed
            with transaction() as tx:
                append = tx.audit.append

                def fail(event: AuditEvent) -> None:
                    nonlocal failed
                    if event.decision is not None and not failed:
                        failed = True
                        raise PermissionError("决定审计故障")
                    append(event)

                with patch.object(tx.audit, "append", fail):
                    yield tx

        for caller in (context("grant.manage"), context("agent.create")):
            failed = False
            with (
                patch.object(self.storage, "transaction", fail_once),
                self.assertLogs("agent_foundry.framework.audit", level="ERROR"),
                self.assertRaisesRegex(PermissionError, "决定审计故障"),
            ):
                self.grants.revoke(caller, self.agent_id, PrincipalKind.USER, "alice")
            self.assertEqual(self.grants.current_grant(self.alice, self.agent_id), previous)
            (failure,) = self.storage.query_audit(
                context("audit.read"), request_id=caller.request_id
            )
            self.assertEqual(failure.reason_code, AuditReason.STORAGE_FAILURE)

    def test_expiry_audit_excludes_caller_timezone_label(self) -> None:
        now = datetime(2030, 1, 1, tzinfo=UTC)
        service = GrantService(self.storage, clock=lambda: now)
        zone = timezone(timedelta(hours=1), "synthetic-body")
        service.grant(
            self.manager,
            self.agent_id,
            PrincipalKind.USER,
            "alice",
            frozenset({AgentAction.EDIT}),
            expires_at=datetime(2030, 1, 1, 2, tzinfo=zone),
        )
        events = self.storage.query_audit(context("audit.read"), request_id=self.manager.request_id)
        self.assertNotIn("synthetic-body", repr(events))
        self.assertEqual(events[1].grant_expires_at, now + timedelta(hours=1))

    def test_changing_timezone_cannot_reactivate_an_expired_grant(self) -> None:
        class MutableZone(tzinfo):
            offset = timedelta(hours=1)

            def utcoffset(self, dt: datetime | None) -> timedelta:
                return self.offset

            def dst(self, dt: datetime | None) -> timedelta:
                return timedelta(0)

            def tzname(self, dt: datetime | None) -> str:
                return "test-zone"

        zone = MutableZone()
        now = datetime(2030, 1, 1, tzinfo=UTC)
        service = GrantService(self.storage, clock=lambda: now)
        service.grant(
            self.manager,
            self.agent_id,
            PrincipalKind.USER,
            "alice",
            frozenset({AgentAction.EDIT}),
            expires_at=datetime(2030, 1, 1, 2, tzinfo=zone),
        )
        now += timedelta(hours=1)
        self.assertIsNone(service.current_grant(self.alice, self.agent_id))
        zone.offset = timedelta(0)
        self.assertIsNone(service.current_grant(self.alice, self.agent_id))
        _, event = self.storage.query_audit(
            context("audit.read"), request_id=self.manager.request_id
        )
        self.assertEqual(event.grant_expires_at, now)

    def test_expiry_compares_instants_across_dst_fold(self) -> None:
        zone = ZoneInfo("America/New_York")
        now = datetime(2030, 11, 3, 1, 45, tzinfo=zone, fold=0)
        expiry = datetime(2030, 11, 3, 1, 15, tzinfo=zone, fold=1)
        service = GrantService(self.storage, clock=lambda: now)
        grant = service.grant(
            self.manager,
            self.agent_id,
            PrincipalKind.USER,
            "alice",
            frozenset({AgentAction.EDIT}),
            expires_at=expiry,
        )
        self.assertEqual(service.current_grant(self.alice, self.agent_id), grant)
        now = expiry
        self.assertIsNone(service.current_grant(self.alice, self.agent_id))
