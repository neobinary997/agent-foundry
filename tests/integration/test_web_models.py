from typing import ClassVar
from unittest.mock import patch

from tests.mock_accounts import login
from tests.web_client import WebHttpCase


class WebModelsTest(WebHttpCase):
    config: ClassVar[dict[str, str]] = {
        "name": "报告模型",
        "protocol": "responses",
        "model": "model-one",
        "endpoint": "https://model.invalid/v1",
        "credential_ref": "env:MODEL_TEST_KEY",
    }

    def test_save_read_update_and_reject_stale_without_inference(self) -> None:
        self.request("/api/login", {"account": "admin"})
        with patch.object(self.app.runtimes, "resolve", side_effect=AssertionError("推理未获授权")):
            status, result = self.request("/api/models/save", self.config)
            self.assertEqual(status, 200)
            first = result["service"]
            assert isinstance(first, dict)
            key = {"resource_id": first["resource_id"], "revision": first["revision"]}
            self.assertEqual(first["revision"], 1)
            self.assertEqual(first["credential_ref"], self.config["credential_ref"])
            self.assertEqual(self.request("/api/models/detail", key)[1]["service"], first)
            update = {**self.config, "base": key, "model": "model-two"}
            status, result = self.request("/api/models/save", update)
            self.assertEqual(status, 200)
            second = result["service"]
            assert isinstance(second, dict)
            self.assertEqual(second["revision"], 2)
            self.assertEqual(second["resource_id"], first["resource_id"])
            self.assertEqual(self.request("/api/models/save", update)[0], 409)
            self.assertEqual(self.request("/api/models/detail", key)[1]["service"], first)
            status, catalog = self.request("/api/models")
            self.assertEqual(status, 200)
            models = catalog["models"]
            assert isinstance(models, list)
            self.assertEqual(len(models), 2)

    def test_denied_and_invalid_configuration_are_safe(self) -> None:
        self.request("/api/login", {"account": "admin"})
        self.assertEqual(self.request("/api/models/save", self.config)[0], 200)
        status, error = self.request("/api/models/save", {**self.config, "endpoint": "not-a-url"})
        self.assertIn(status, (400, 409))
        status, invalid = self.request(
            "/api/models/save", {**self.config, "credential_ref": "synthetic-plaintext"}
        )
        self.assertEqual(status, 400)
        self.assertNotIn("synthetic-plaintext", str(invalid))
        self.request("/api/login", {"account": "tester"})
        self.assertEqual(self.request("/api/models")[0], 403)
        status, denied = self.request("/api/models/save", self.config)
        self.assertEqual(status, 403)
        events = self.app.storage.query_audit(
            login(self.app, "auditor"), request_id=str(denied["request_id"])
        )
        self.assertTrue(events)
        self.assertNotIn(self.config["credential_ref"], str(events))
        self.assertNotIn("synthetic-plaintext", str((error, invalid, events)))
