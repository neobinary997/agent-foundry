import unittest
from datetime import UTC, datetime

import httpx
from fastapi import FastAPI
from opspilot.alerts import Lifecycle, Rule
from opspilot.alerts.webhook import install


class WebhookTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = FastAPI()
        self.life = Lifecycle({("orders", "latency", "critical"): Rule("orders")})
        self.actions = []

        async def receive(alerts):
            self.actions.extend(self.life.receive(alerts, datetime(2026, 1, 1, 0, 1, tzinfo=UTC)))

        install(
            app,
            source="lab",
            token="test-only",
            routes={"orders": "orders-oncall"},
            receive=receive,
        )
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer test-only"},
        )
        self.addAsyncCleanup(self.client.aclose)
        self.path = "/webhooks/alertmanager"
        self.alert = {
            "fingerprint": "a",
            "status": "firing",
            "startsAt": "2026-01-01T00:00:00Z",
            "endsAt": "0001-01-01T00:00:00Z",
            "labels": {"service": "orders", "severity": "critical", "alertname": "latency"},
        }
        self.group = {
            "version": "4",
            "receiver": "orders-oncall",
            "alerts": [self.alert],
            "status": "firing",
            "externalURL": "http://ignored.invalid",
        }

    async def test_routing_dedup_and_recovery(self):
        for field in ("service", "alertname", "severity"):
            self.group["alerts"].append(
                dict(self.alert, fingerprint=field, labels=self.alert["labels"] | {field: "other"})
            )
        for _ in range(2):
            response = await self.client.post(self.path, json=self.group)
            self.assertEqual(response.status_code, 202)
        self.assertEqual([a.action for a in self.actions], ["enqueue"])
        self.assertEqual(self.actions[0].events[0][:2], ("lab", "a"))
        self.life.rules.clear()
        self.alert.update(status="resolved", endsAt="2026-01-01T00:01:00Z")
        await self.client.post(self.path, json=self.group)
        self.assertEqual([a.action for a in self.actions], ["enqueue", "cancel"])

    async def test_reject_untrusted_and_incomplete(self):
        response = await self.client.post(
            self.path, json=self.group, headers={"Authorization": "Bearer invalid"}
        )
        self.assertEqual(response.status_code, 401)
        for override, code in (
            ({"receiver": "other"}, 403),
            ({"truncatedAlerts": 1}, 422),
            ({"version": "3"}, 422),
            ({"alerts": [self.alert | {"status": "resolved"}]}, 422),
        ):
            response = await self.client.post(self.path, json=self.group | override)
            self.assertEqual(response.status_code, code)
        self.assertFalse(self.actions)
