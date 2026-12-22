from tests.mock_accounts import login
from tests.web_client import WebHttpCase


class WebManagementTest(WebHttpCase):
    def test_empty_management_lists(self) -> None:
        self.request("/api/login", {"account": "admin"})
        for path, key in (("/api/models", "models"), ("/api/agents", "agents")):
            with self.subTest(path=path):
                status, data = self.request(path)
                self.assertEqual(status, 200)
                self.assertEqual(data[key], [])

    def test_incomplete_draft_is_private_and_addressable(self) -> None:
        self.request("/api/login", {"account": "admin"})
        status, created = self.request("/api/agents", {"name": "验收助手"})
        self.assertEqual(status, 200)
        key = {"agent_id": created["agent_id"], "version": 1}
        data = {**key, "instructions": "仅使用提供的材料", "engine": "simulated"}
        status, saved = self.request("/api/agents/save", data)
        self.assertEqual(status, 200)
        self.assertEqual(saved["version"], 2)
        self.assertEqual(self.request("/api/agents/save", data)[0], 409)
        self.request("/api/login", {"account": "developer"})
        self.assertIsNone(self.request("/api/agents/draft", key)[1]["instructions"])
        new_key = {**key, "version": 2}
        self.assertEqual(
            self.request("/api/agents/draft", new_key)[1]["instructions"], data["instructions"]
        )
        self.assertEqual(self.request("/api/agents/draft", {**key, "version": 77})[0], 404)
        self.assertFalse(self.app.list_agents(login(self.app, "admin")))
        self.assertIsNone(
            self.app.grants.current_grant(login(self.app, "tester"), str(key["agent_id"]))
        )
        self.request("/api/login", {"account": "tester"})
        self.assertEqual(self.request("/api/agents")[0], 403)
        self.assertEqual(self.request("/api/agents/draft", new_key)[0], 403)
        self.assertEqual(self.request("/api/agents/save", {**data, "version": 2})[0], 403)
