import unittest

from agent_foundry.framework.execution import RuntimeRegistry
from agent_foundry.runtimes.simulated import SimulatedRuntime


class RuntimeRegistryTest(unittest.TestCase):
    def test_resolves_registered_runtime_by_name(self) -> None:
        registry = RuntimeRegistry()
        simulated = SimulatedRuntime()
        other = SimulatedRuntime()
        registry.register("simulated", simulated)
        registry.register("other", other)

        self.assertIs(registry.resolve("simulated"), simulated)
        self.assertIs(registry.resolve("other"), other)

    def test_rejects_unknown_name_without_a_fallback(self) -> None:
        registry = RuntimeRegistry()
        registry.register("simulated", SimulatedRuntime())

        with self.assertRaisesRegex(KeyError, "missing"):
            registry.resolve("missing")

    def test_duplicate_registration_preserves_original_runtime(self) -> None:
        registry = RuntimeRegistry()
        simulated = SimulatedRuntime()
        registry.register("simulated", simulated)

        with self.assertRaisesRegex(ValueError, "simulated"):
            registry.register("simulated", SimulatedRuntime())

        self.assertIs(registry.resolve("simulated"), simulated)
