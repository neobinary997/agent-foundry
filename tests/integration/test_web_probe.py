from tests.contracts.test_sdk import Loopback
from tests.web_client import WebHttpCase


class WebProbeTests(WebHttpCase):
    def setUp(self) -> None:
        self.loopback = Loopback(self, "codex")
        config = self.loopback.config
        self.provider_credentials = {config.endpoint: config.credential_ref}
        super().setUp()

    def test_probe_is_explicit_and_never_switches_to_latest_revision(self) -> None:
        self.request("/api/login", {"account": "admin"})
        config = self.loopback.config
        body = {
            "name": "开发模型",
            "model": config.model,
            "protocol": config.protocol,
            "credential_ref": config.credential_ref,
            "endpoint": config.endpoint,
        }
        status, first = self.request("/api/models/save", body)
        self.assertEqual(status, 200)
        original = first["service"]
        assert isinstance(original, dict)
        key = {"resource_id": original["resource_id"], "revision": 1}
        status, _ = self.request(
            "/api/models/save", {**body, "base": key, "credential_ref": "env:UNTRUSTED"}
        )
        self.assertEqual(status, 200)
        self.request("/api/models")
        self.assertEqual(self.request("/api/models/detail", key)[1]["service"], original)
        self.assertEqual(self.loopback.requests, [])
        self.assertEqual(
            self.request("/api/models/test", {**key, "endpoint": config.endpoint})[0], 400
        )
        status, failed = self.request("/api/models/test", {**key, "revision": 2})
        self.assertEqual(status, 200)
        self.assertFalse(failed["success"])
        self.assertEqual(failed["reason"], "model_unavailable")
        self.assertNotIn("UNTRUSTED", str(failed))
        self.assertEqual(self.loopback.requests, [])
        status, result = self.request("/api/models/test", key)
        self.assertEqual(status, 200)
        self.assertTrue(result["success"])
        self.assertEqual(result["resource_id"], key["resource_id"])
        self.assertEqual(result["revision"], 1)
        self.assertIsNone(result["reason"])
        self.assertNotEqual(result["request_id"], failed["request_id"])
        self.assertEqual(len(self.loopback.requests), 1)
        self.assertEqual(self.loopback.requests[0][1], config.model)
        self.request("/api/login", {"account": "tester"})
        status, denied = self.request("/api/models/test", key)
        self.assertEqual(status, 403)
        self.assertEqual(len(self.loopback.requests), 1)
        self.request("/api/login", {"account": "admin"})
        self.assertEqual(self.request("/api/models/detail", key)[1]["service"], original)
        for private in (config.endpoint, config.credential_ref, "synthetic"):
            self.assertNotIn(private, str((result, failed, denied)))
