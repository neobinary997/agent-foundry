import unittest
from datetime import UTC, datetime, timedelta

from opspilot.alerts import Alert, Lifecycle, Rule

T = datetime(2026, 12, 18, tzinfo=UTC)


def at(seconds):
    return T + timedelta(seconds=seconds)


def alert(fp="a", kind="latency", level="warning", start=0, service="orders", source="am"):
    return Alert(
        source=source, service=service, fingerprint=fp, kind=kind, severity=level, start=at(start)
    )


def resolve(a, n):
    return a.model_copy(update={"resolved": at(n)})


rules = {
    ("orders", "latency", "warning"): Rule("db"),
    ("orders", "pool", "critical"): Rule("db"),
    ("orders", "sql", "warning"): Rule("db", True),
    ("orders", "disk", "warning"): Rule("disk"),
    ("billing", "sql", "warning"): Rule("db"),
}


class AlertTests(unittest.TestCase):
    def test_batch_and_fixed_deadline(self):
        for seconds in (10, 30):
            life = Lifecycle(rules, wait=timedelta(seconds=seconds))
            batch = [
                alert(),
                alert("b", service="billing"),
                alert("c", "memory"),
                alert("d", level="critical"),
            ]
            self.assertEqual(life.receive(batch, T), [])
            self.assertEqual(life.receive(batch, at(1)), [])
            self.assertEqual(life.receive([alert("e")], at(seconds - 1)), [])
            (decision,) = life.tick(at(seconds))
            self.assertEqual(decision.events, (alert().key, alert("e").key))
            self.assertEqual(life.tick(at(60)), [])

    def test_identity_and_out_of_order(self):
        life = Lifecycle(rules, wait=timedelta())
        life.receive([resolve(alert(), 3)], at(4))
        self.assertEqual(life.receive([alert(), resolve(alert(), 7)], at(5)), [])
        self.assertEqual(life.resolutions[alert().key], at(3))
        events = [alert(start=5), alert(source="other")]
        (job,) = life.receive(events, at(6))
        self.assertEqual(job.events, tuple(a.key for a in events))
        life.rules.clear()
        self.assertEqual(life.receive([resolve(events[0], 10)], at(10))[0].action, "update")
        self.assertEqual(life.receive([resolve(events[1], 11)], at(11))[0].action, "cancel")
        self.assertEqual(life.investigations[job.diagnosis_id].phase, "cancelled")

    def test_cancel_and_partially_recovered(self):
        for both in (True, False):
            life = Lifecycle(rules)
            life.receive([alert(), alert("b")], T)
            self.assertEqual(life.receive([resolve(alert(), 15)], at(15)), [])
            if both:
                self.assertEqual(
                    life.receive([resolve(alert("b"), 20)], at(20))[0].action, "cancel"
                )
                self.assertEqual(life.tick(at(30)), [])
                self.assertEqual(len(life.resolutions), 2)
            else:
                self.assertEqual(life.tick(at(30))[0].events, (alert("b").key,))

    def test_severity_and_supplement(self):
        life = Lifecycle(rules)
        life.receive([alert()], T)
        critical = alert("b", "pool", "critical")
        (queued,) = life.receive([critical], at(5))
        self.assertEqual((queued.action, queued.severity), ("enqueue", "critical"))
        self.assertEqual(life.tick(at(30)), [])
        life.started(queued.diagnosis_id, at(-60), T)
        extra = alert("c", "sql")
        (clue,) = life.receive([extra], at(31))
        self.assertEqual((clue.action, clue.diagnosis_id), ("supplement", queued.diagnosis_id))
        recovered = life.receive([resolve(a, 32) for a in [alert(), critical, extra]], at(32))
        self.assertEqual([r.action for r in recovered], ["recover"] * 3)
        life.completed(queued.diagnosis_id, at(40))
        self.assertEqual(life.investigations[queued.diagnosis_id].window, (at(-60), T))

    def test_no_unrelated_merge(self):
        life = Lifecycle(rules)
        life.receive(
            [
                alert(),
                alert("b", "disk"),
                alert("c", "sql", service="billing"),
                alert("d", start=-301),
            ],
            T,
        )
        self.assertEqual(len(life.tick(at(30))), 4)

    def test_cooldown_reuse_and_overrides(self):
        for seconds, extra, action, linked in (
            (300, alert("b", start=241), "reuse", False),
            (300, alert("b", "pool", "critical", 241), "enqueue", True),
            (300, alert("b", "sql", start=241), "enqueue", True),
            (60, alert("b", start=241), "enqueue", False),
        ):
            life = Lifecycle(rules, wait=timedelta(), cooldown=timedelta(seconds=seconds))
            (first,) = life.receive([alert()], T)
            life.started(first.diagnosis_id, at(-60), T)
            life.completed(first.diagnosis_id, at(1))
            (d,) = life.receive([extra], at(241))
            self.assertEqual(d.action, action)
            if action == "reuse":
                self.assertEqual((d.diagnosis_id, d.window), (first.diagnosis_id, (at(-60), T)))
                self.assertEqual(life.receive([extra], at(242)), [])
            else:
                self.assertEqual(d.parent_id, first.diagnosis_id if linked else None)
            self.assertEqual(life.tick(at(700)), [])

    def test_upgrade_of_same_event(self):
        life = Lifecycle({**rules, ("orders", "latency", "critical"): Rule("db")})
        life.receive([alert()], T)
        upgraded = alert(level="critical")
        (first,) = life.receive([upgraded], at(1))
        self.assertEqual(first.events, (alert().key,))
        self.assertEqual(life.receive([upgraded, alert()], at(2)), [])
        self.assertEqual(life.tick(at(30)), [])
        life.started(first.diagnosis_id, at(-60), T)
        life.completed(first.diagnosis_id, at(35))
        second = alert("b", start=40)
        (reuse,) = life.receive([second], at(40))
        self.assertEqual(reuse.action, "reuse")
        self.assertEqual(life.received[second.key], second)

    def test_upgrade_of_completed_warning(self):
        life = Lifecycle({**rules, ("orders", "latency", "critical"): Rule("db")}, wait=timedelta())
        (first,) = life.receive([alert()], T)
        life.started(first.diagnosis_id, at(-60), T)
        life.completed(first.diagnosis_id, at(10))
        (next_job,) = life.receive([alert(level="critical")], at(15))
        self.assertEqual(next_job.parent_id, first.diagnosis_id)
        self.assertEqual(next_job.action, "enqueue")
