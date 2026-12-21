import unittest

from agent_foundry.authorization import Authorization, CallContext, ToolPolicy


class AuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.user = CallContext("user", "alice", "group-a")
        self.service = CallContext("service", "alerts", "group-a")
        self.grants = {
            (self.user, "assistant"): {"one": {"read", "list", "delete"}, "two": {"read"}},
            (self.service, "assistant"): {"one": {"list"}},
        }

        def resolve(ctx, agent):
            grants = self.grants.get((ctx, agent))
            return (
                ToolPolicy(self.platform, self.definition, grants) if grants is not None else None
            )

        self.policy = Authorization(resolve)
        self.platform = {"one": {"read", "list"}, "two": {"read"}}
        self.definition = {"one": {"read", "delete"}, "two": {"list"}}

    def test_tool_intersection_is_scoped_to_each_service_and_principal(self):
        user = self.policy.authorize(self.user, "assistant")
        service = self.policy.authorize(self.service, "assistant")
        self.assertEqual(user.tools, {"one": {"read"}})
        self.assertEqual(service.tools, {})
        for platform, definition in (({}, self.definition), (self.platform, {})):
            self.platform, self.definition = platform, definition
            self.assertEqual(self.policy.authorize(self.user, "assistant").tools, {})

    def test_unknown_or_unverified_identity_never_grants_access(self):
        for ctx, agent in (
            (self.user, "different"),
            (CallContext("user", "alice", "group-b"), "assistant"),
            (CallContext("service", "alice", "group-a"), "assistant"),
        ):
            with self.assertRaises(PermissionError):
                self.policy.authorize(ctx, agent)
        for invalid in (("user", "", "g"), ("service", "id", " "), ("other", "id", "g")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                CallContext(*invalid)

    def test_existing_access_cannot_retain_revoked_tools_or_gain_new_ones(self):
        self.definition = self.platform
        access = self.policy.authorize(self.user, "assistant")
        self.assertEqual(access.tools["one"], {"read", "list"})
        self.grants[self.user, "assistant"]["one"] = {"list"}
        self.assertEqual(access.tools["one"], {"list"})
        self.grants[self.user, "assistant"] = {}
        self.assertEqual(access.tools, {})
        limited = self.policy.authorize(self.user, "assistant")
        self.grants[self.user, "assistant"] = {"one": {"read"}}
        self.assertEqual(limited.tools, {})
        del self.grants[self.user, "assistant"]
        with self.assertRaises(PermissionError):
            _ = access.tools

    def test_controlled_read_rechecks_tool_and_object_scope(self):
        access = self.policy.authorize(self.user, "assistant")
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
            self.policy.authorize(message, "assistant")
        access = self.policy.authorize(self.service, "assistant")
        with self.assertRaises(PermissionError):
            access.invoke("one", "read", lambda context, payload: payload, message)

    def test_platform_and_agent_revocations_apply_to_existing_access(self):
        for revoked in ("platform", "agent"):
            platform = {"one": {"read"}}
            definition = {"one": {"read"}}
            self.platform, self.definition = platform, definition
            access = self.policy.authorize(self.user, "assistant")
            if revoked == "platform":
                platform["one"].clear()
            else:
                definition.clear()
            with self.subTest(revoked=revoked), self.assertRaises(PermissionError):
                access.invoke("one", "read", lambda ctx, obj: "allowed", "a")

    def test_replacing_policy_snapshots_takes_effect_for_existing_access(self):
        access = self.policy.authorize(self.user, "assistant")
        self.platform = {}
        self.assertEqual(access.tools, {})
        self.platform = {"one": {"read"}}
        self.definition = {"two": {"read"}}
        self.assertEqual(access.tools, {})
