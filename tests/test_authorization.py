import unittest

from agent_foundry.authorization import Authorization, CallContext


class AuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.user = CallContext("user", "alice", "group-a")
        self.service = CallContext("service", "alerts", "group-a")
        self.grants = {
            (self.user, "assistant"): {"one": {"read", "list", "delete"}, "two": {"read"}},
            (self.service, "assistant"): {"one": {"list"}},
        }
        self.policy = Authorization(lambda ctx, agent: self.grants.get((ctx, agent)))
        self.platform = {"one": {"read", "list"}, "two": {"read"}}
        self.definition = {"one": {"read", "delete"}, "two": {"list"}}

    def test_tool_intersection_is_scoped_to_each_service_and_principal(self):
        user = self.policy.authorize(self.user, "assistant", self.platform, self.definition)
        service = self.policy.authorize(self.service, "assistant", self.platform, self.definition)
        self.assertEqual(user.tools, {"one": {"read"}})
        self.assertEqual(service.tools, {})
        for platform, definition in (({}, self.definition), (self.platform, {})):
            self.assertEqual(
                self.policy.authorize(self.user, "assistant", platform, definition).tools, {}
            )

    def test_unknown_or_unverified_identity_never_grants_access(self):
        for ctx, agent in (
            (self.user, "different"),
            (CallContext("user", "alice", "group-b"), "assistant"),
            (CallContext("service", "alice", "group-a"), "assistant"),
        ):
            with self.assertRaises(PermissionError):
                self.policy.authorize(ctx, agent, self.platform, self.definition)
        for invalid in (("user", "", "g"), ("service", "id", " "), ("other", "id", "g")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                CallContext(*invalid)

    def test_existing_access_cannot_retain_revoked_tools_or_gain_new_ones(self):
        access = self.policy.authorize(self.user, "assistant", self.platform, self.platform)
        self.assertEqual(access.tools["one"], {"read", "list"})
        self.grants[self.user, "assistant"]["one"] = {"list"}
        self.assertEqual(access.tools["one"], {"list"})
        self.grants[self.user, "assistant"] = {}
        self.assertEqual(access.tools, {})
        limited = self.policy.authorize(self.user, "assistant", self.platform, self.platform)
        self.grants[self.user, "assistant"] = {"one": {"read"}}
        self.assertEqual(limited.tools, {})
        del self.grants[self.user, "assistant"]
        with self.assertRaises(PermissionError):
            _ = access.tools

    def test_controlled_read_rechecks_tool_and_object_scope(self):
        access = self.policy.authorize(self.user, "assistant", self.platform, self.definition)
        objects = {"a": ("alice", "group-a"), "b": ("bob", "group-a"), "c": ("alice", "group-b")}

        def read(context, target):
            if objects[target] != (context.principal_id, context.scope):
                raise PermissionError("越界")
            return "allowed"

        self.assertEqual(access.invoke("one", "read", read, "a"), "allowed")
        for service, target in [("one", "b"), ("one", "c"), ("two", "a")]:
            with self.assertRaises(PermissionError):
                access.invoke(service, "read", read, target)
        self.grants[self.user, "assistant"] = {}
        with self.assertRaises(PermissionError):
            access.invoke("one", "read", read, "a")

    def test_untrusted_message_fields_cannot_grant_access(self):
        message = {"principal_id": "alice", "scope": "group-a", "session_id": "known"}
        with self.assertRaises(PermissionError):
            self.policy.authorize(message, "assistant", self.platform, self.definition)
        access = self.policy.authorize(self.service, "assistant", self.platform, self.definition)
        with self.assertRaises(PermissionError):
            access.invoke("one", "read", lambda context, payload: payload, message)
