import io
import json
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from pydantic import SecretStr

from agent_foundry import __main__ as cli
from agent_foundry.channels.http import create_password_file
from agent_foundry.channels.http.passwords import hash_password, load_hashes, verify_password
from agent_foundry.channels.mock_identity import Account
from agent_foundry.framework.audit import AuditDecision
from tests.mock_accounts import login
from tests.web_client import WebHttpCase


class PasswordLoginTest(WebHttpCase):
    dev_login = False

    def test_no_config_never_enables_account_picker_or_passwordless_login(self) -> None:
        self.assertEqual(self.request("/api/session")[1]["accounts"], [])
        self.assertEqual(self.request("/api/login", {"account": "admin"})[0], 401)
        self.assertIsNone(self.request("/api/session")[1]["account"])


class ConfiguredPasswordLoginTest(WebHttpCase):
    dev_login = False
    password = "synthetic-test-password"
    wrong_password = "synthetic-wrong-password"

    def setUp(self) -> None:
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.password_file = Path(directory) / "passwords.json"
        self.password_file.write_text(json.dumps({"admin": hash_password(self.password)}))
        super().setUp()

    def test_password_login_logout_and_hidden_accounts(self) -> None:
        self.assertEqual(self.request("/api/session")[1]["accounts"], [])
        status, session = self.request(
            "/api/login", {"account": "admin", "password": self.password}
        )
        self.assertEqual(status, 200)
        self.assertEqual(session["account"], "admin")
        self.assertEqual(session["accounts"], [])
        self.assertNotIn(self.password, str(session))
        self.assertEqual(self.request("/api/session")[1]["accounts"], [])
        status, session = self.request("/api/logout", {})
        self.assertEqual(status, 200)
        self.assertIsNone(session["account"])
        self.assertEqual(session["accounts"], [])
        self.assertIsNone(self.request("/api/session")[1]["account"])

    def test_rejected_credentials_preserve_session_and_do_not_leak(self) -> None:
        self.assertEqual(
            self.request("/api/login", {"account": "admin", "password": self.password})[0], 200
        )
        auditor = login(self.app, "auditor")
        for body in (
            {"account": "admin", "password": self.wrong_password},
            {"account": "admin"},
            {"account": "developer", "password": self.password},
            {"account": "admin", "dev_login": True},
        ):
            with self.subTest(fields=tuple(body)):
                status, error = self.request("/api/login", body)
                self.assertIn(status, (400, 401))
                events = self.app.storage.query_audit(auditor, request_id=str(error["request_id"]))
                self.assertTrue(events)
                self.assertTrue(any(event.decision == AuditDecision.DENY for event in events))
                for secret in (self.password, self.wrong_password):
                    self.assertNotIn(secret, str((error, events)))
                self.assertEqual(self.request("/api/session")[1]["account"], "admin")


class PasswordFileTest(unittest.TestCase):
    def test_generated_file_has_independent_salts_and_cannot_be_overwritten(self) -> None:
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(directory) / "passwords.json"
        sample = "synthetic-login-test"
        with (
            patch.object(sys, "argv", ["create_password_file", str(path), "admin", "user"]),
            patch.object(create_password_file, "getpass", return_value=sample),
        ):
            create_password_file.main()
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            hashes = load_hashes(path)
            self.assertNotEqual(hashes[Account.ADMIN], hashes[Account.USER])
            self.assertTrue(verify_password(hashes[Account.ADMIN], SecretStr(sample)))
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                create_password_file.main()
            self.assertEqual(load_hashes(path), hashes)

    def test_invalid_password_file_never_enables_debug_access(self) -> None:
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(directory) / "invalid.json"
        path.write_text('{"admin": "invalid-test-value"}')
        with self.assertRaises(ValueError):
            load_hashes(path)
        self.assertFalse(verify_password("$argon2id$invalid", SecretStr("sample")))

    def test_cli_rejects_conflicting_login_modes(self) -> None:
        args = [
            "agent_foundry",
            "--storage",
            "memory",
            "--web",
            "--dev-login",
            "--password-file",
            "unused.json",
        ]
        with (
            patch.object(sys, "argv", args),
            redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as error,
        ):
            cli.main()
        self.assertEqual(error.exception.code, 2)
