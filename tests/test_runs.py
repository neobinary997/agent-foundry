import unittest

from agent_foundry.runs import MemoryRunStore, RunStatus
from agent_foundry.runtime import Event, Result, Usage


class RunTests(unittest.TestCase):
    def test_failure_retains_observed_usage(self):
        store = MemoryRunStore()
        run = store.create("session", "question")
        store.start(run.id)
        store.observe(run.id, Event("usage", usage=Usage(7, None)))
        store.finish(run.id, RunStatus.FAILED, error="failed")
        self.assertEqual(store.get(run.id).usage, Usage(7, None))

    def test_interleaved_runs_have_independent_sequences_and_final_results(self):
        store = MemoryRunStore()
        a, b = [store.create("session", "question") for _ in range(2)]
        self.assertNotEqual(a.id, b.id)
        self.assertEqual(a.status, RunStatus.PENDING)
        self.assertIsNone(a.started_at)
        for run in (a, b):
            store.start(run.id)
            self.assertEqual(store.get(run.id).status, RunStatus.RUNNING)
        for run, text in [(a, "A"), (b, "B"), (a, "C")]:
            store.observe(run.id, Event("message", text))
        store.finish(a.id, RunStatus.COMPLETED, result=Result("answer", usage=Usage(2, 3)))
        record = store.get(a.id)
        self.assertEqual(record.session_id, "session")
        self.assertLessEqual(record.created_at, record.started_at)
        self.assertLessEqual(record.started_at, record.ended_at)
        self.assertEqual(record.output, "answer")
        self.assertEqual(record.usage, Usage(2, 3))
        self.assertIsNone(record.tool_count)
        self.assertEqual([e.sequence for e in record.events], [1, 2, 3, 4, 5])
        self.assertEqual(
            [e.kind for e in record.events],
            ["pending", "started", "message", "message", "completed"],
        )
        self.assertTrue(all(e.run_id == a.id for e in record.events))
        self.assertEqual([e.text for e in record.events if e.kind == "message"], ["A", "C"])
        self.assertEqual(store.get(b.id).events[-1].text, "B")
        self.assertIsNone(store.get(b.id).ended_at)

    def test_only_valid_transitions_and_late_callbacks_are_ignored(self):
        store = MemoryRunStore()
        for status in (RunStatus.CANCELLED, RunStatus.TIMEOUT, RunStatus.FAILED):
            for queued in (True, False):
                run = store.create("session", "question")
                with self.assertRaises(ValueError):
                    store.finish(run.id, RunStatus.COMPLETED, result=Result("early"))
                if not queued:
                    store.start(run.id)
                    with self.assertRaises(ValueError):
                        store.finish(run.id, RunStatus.PENDING)
                    with self.assertRaises(ValueError):
                        store.finish(run.id, RunStatus.COMPLETED)
                elif status == RunStatus.FAILED:
                    with self.assertRaises(ValueError):
                        store.finish(run.id, status)
                    continue
                self.assertTrue(store.finish(run.id, status, error="reason"))
                final = store.get(run.id)
                self.assertEqual(final.status, status)
                self.assertEqual(final.error, "reason")
                self.assertEqual(final.started_at is None, queued)
                with self.assertRaises(ValueError):
                    store.start(run.id)
                store.observe(run.id, Event("message", "late"))
                self.assertFalse(store.finish(run.id, RunStatus.COMPLETED, result=Result("late")))
                self.assertEqual(store.get(run.id), final)

    def test_terminal_race_has_one_winner_even_with_sdk_notifications(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        store = MemoryRunStore()
        run = store.create("session", "question")
        store.start(run.id)
        for kind in ("started", "completed", "error"):
            store.observe(run.id, Event(kind, "provisional"))
        barrier = Barrier(3)

        def finish(status):
            barrier.wait(timeout=3)
            result = Result("done") if status == RunStatus.COMPLETED else None
            return store.finish(run.id, status, result=result)

        with ThreadPoolExecutor(max_workers=3) as pool:
            winners = list(
                pool.map(finish, (RunStatus.COMPLETED, RunStatus.CANCELLED, RunStatus.TIMEOUT))
            )
        self.assertEqual(sum(winners), 1)
        record = store.get(run.id)
        self.assertEqual(
            [event.kind for event in record.events], ["pending", "started", record.status.lower()]
        )

    def test_records_redact_messages_and_do_not_keep_native_ids(self):
        store = MemoryRunStore()
        run = store.create("session", "Authorization: Bearer private-input")
        store.start(run.id)
        store.observe(run.id, Event("message", '{"password": "private-value"}'))
        store.finish(
            run.id, RunStatus.COMPLETED, result=Result("ok token=private-output", "native-id")
        )
        record = store.get(run.id)
        self.assertNotIn("private", repr(record))
        self.assertNotIn("native-id", repr(record))
        self.assertEqual(record.output, "ok token=[redacted]")

    def test_credentials_split_across_events_do_not_reappear_in_history(self):
        store = MemoryRunStore()
        run = store.create("session", "question")
        store.start(run.id)
        for text in ("Authorization: Bearer ", "synthetic-value", "-continuation"):
            store.observe(run.id, Event("message", text))
        record = store.get(run.id)
        self.assertNotIn("synthetic-value", repr(record))
        self.assertNotIn("continuation", repr(record))
