import unittest
from decimal import Decimal
from uuid import UUID

from agent_foundry.framework.interfaces.runtime import (
    ModelCallResult,
    ModelUsage,
    ResponseEvidence,
    Result,
    UsageCost,
    UsageGranularity,
    UsageSource,
)
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPlan
from tests.contracts.runtime_contract import report_request


class RuntimeUsageTest(unittest.IsolatedAsyncioTestCase):
    async def test_reported_usage_reaches_public_result(self) -> None:
        usage = ModelUsage(
            source=UsageSource.PROVIDER,
            granularity=UsageGranularity.TURN,
            input_tokens=0,
            output_tokens=12,
        )
        call = ModelCallResult(
            granularity=UsageGranularity.TURN,
            model="synthetic-model",
            provider="synthetic-provider",
            evidence=ResponseEvidence.PROVIDER_RESPONSE,
            source_record_id=UUID(int=1),
            usage=usage,
        )
        runtime = SimulatedRuntime(SimulationPlan(model_calls=(call,)))

        async def emit(event: object) -> None:
            pass

        result = await runtime.for_turn().execute(report_request(), emit)
        self.assertEqual(result.model_calls, (call,))
        self.assertEqual(usage.input_tokens, 0)
        self.assertIsNone(usage.call_count)
        self.assertIsNone(usage.cost)

    async def test_missing_usage_remains_unknown(self) -> None:
        call = ModelCallResult(
            granularity=UsageGranularity.CALL,
            model="synthetic-model",
            evidence=ResponseEvidence.PROVIDER_RESPONSE,
        )
        runtime = SimulatedRuntime(SimulationPlan(model_calls=(call,)))

        async def emit(event: object) -> None:
            pass

        result = await runtime.execute(report_request(), emit)
        self.assertEqual(result.model_calls, (call,))
        self.assertIsNone(result.model_calls[0].usage)
        self.assertEqual(ModelCallResult(UsageGranularity.CALL).evidence, ResponseEvidence.UNKNOWN)
        empty = await SimulatedRuntime().execute(report_request(), emit)
        self.assertEqual(empty.model_calls, ())

    async def test_individual_calls_preserve_confirmed_cost(self) -> None:
        calls = (
            ModelCallResult(
                granularity=UsageGranularity.CALL,
                model="synthetic-model-a",
                usage=ModelUsage(
                    source=UsageSource.PROVIDER,
                    granularity=UsageGranularity.CALL,
                    cost=UsageCost(Decimal("0"), "USD"),
                ),
            ),
            ModelCallResult(granularity=UsageGranularity.CALL, model="synthetic-model-b"),
        )

        async def emit(event: object) -> None:
            pass

        result = (
            await SimulatedRuntime(SimulationPlan(model_calls=calls))
            .for_turn()
            .execute(report_request(), emit)
        )
        self.assertEqual(result.model_calls, calls)

    def test_rejects_mixed_granularity_and_negative_statistics(self) -> None:
        call = ModelCallResult(UsageGranularity.CALL)
        turn = ModelCallResult(UsageGranularity.TURN)
        with self.assertRaises(ValueError):
            Result("reply", model_calls=(call, turn))
        with self.assertRaises(ValueError):
            Result("reply", model_calls=(turn, turn))
        with self.assertRaises(ValueError):
            ModelCallResult(
                UsageGranularity.CALL,
                usage=ModelUsage(UsageSource.PROVIDER, UsageGranularity.TURN),
            )
        with self.assertRaises(ValueError):
            ModelUsage(UsageSource.PROVIDER, UsageGranularity.CALL, input_tokens=-1)
        with self.assertRaises(ValueError):
            ModelUsage(UsageSource.PROVIDER, UsageGranularity.CALL, output_tokens=-1)
        with self.assertRaises(ValueError):
            ModelUsage(UsageSource.PROVIDER, UsageGranularity.CALL, call_count=-1)
        with self.assertRaises(ValueError):
            UsageCost(Decimal("-1"), "USD")
