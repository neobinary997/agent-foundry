import json
import unittest
from pathlib import Path

import httpx
from openai import AsyncOpenAI
from opspilot.evidence.models import Replay
from opspilot.models.openai import OpenAIModel
from opspilot.runtime import Limits

from evals.runners.comparison import run_trial


def completion(message):
    return httpx.Response(
        200,
        json={
            "id": "dev",
            "created": 0,
            "model": "dev",
            "object": "chat.completion",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "tool_calls" if "tool_calls" in message else "stop",
                    "message": message,
                }
            ],
            "usage": {"prompt_tokens": 42, "completion_tokens": 5, "total_tokens": 47},
        },
    )


def sample():
    rows = (Path(__file__).parents[1] / "datasets/dev/orders.jsonl").read_text().splitlines()
    pair = Replay(baseline=json.loads(rows[0]), incident=json.loads(rows[1]))
    pair.incident.error_rate = 1
    return pair


class ComparisonTests(unittest.IsolatedAsyncioTestCase):
    async def test_fixed_order_even_when_policy_prioritizes_downstream(self):
        for _ in range(2):
            result = await run_trial(sample(), arm="A", diagnosis_id="dev", model=None)
            tools = [e.call_id for e in result.report.trace if e.kind == "tool"]
            self.assertCountEqual(tools[:2], ["baseline", "incident"])
            self.assertEqual(tools[2:], ["pool", "slow_sql", "downstream"])
            self.assertEqual(result.report.stop_reason, "evidence_sufficient")

    async def test_budget_and_missing_evidence(self):
        result = await run_trial(
            sample(), arm="A", diagnosis_id="dev", model=None, limits=Limits(calls=2)
        )
        self.assertEqual(result.report.stop_reason, "budget_exhausted")
        self.assertEqual(sum(e.kind == "tool" for e in result.report.trace), 2)
        pair = sample()
        pair.incident.tool_errors = {"inspect_pool": "timeout", "search_logs": "timeout"}
        result = await run_trial(pair, arm="A", diagnosis_id="dev", model=None)
        self.assertFalse(any(f.status == "已确认" for f in result.report.findings))
        self.assertTrue(result.report.gaps)
        self.assertEqual(result.report.outcome, "证据不足")

    async def test_summary_retry_charges_both_responses_and_marks_template(self):
        requests = []

        def respond(request):
            requests.append(json.loads(request.content))
            return completion({"role": "assistant", "content": "{}"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            model = OpenAIModel(AsyncOpenAI(api_key="synthetic", http_client=client), "dev")
            result = await run_trial(sample(), arm="A", diagnosis_id="dev", model=model)
        self.assertEqual(len(requests), 2)
        self.assertEqual((result.input_tokens, result.output_tokens), (84, 10))
        self.assertTrue(result.fallback)
        self.assertLess(requests[1]["max_completion_tokens"], requests[0]["max_completion_tokens"])

    async def test_only_b_spends_tokens_on_planning(self):
        summaries = []

        def respond(request):
            body = json.loads(request.content)
            payload = json.loads(body["messages"][-1]["content"])
            message = {"role": "assistant"}
            if "tools" in body:
                from opspilot.agent.investigator import query

                message["tool_calls"] = [
                    {
                        "type": "function",
                        "id": call.id,
                        "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
                    }
                    for call in map(query, ["downstream", "pool", "slow_sql"])
                ]
            else:
                summaries.append(payload)
                message["content"] = json.dumps(
                    {
                        "diagnosis_id": payload["diagnosis_id"],
                        "selections": [
                            {
                                "evidence_id": f["evidence"][0]["evidence_id"],
                                "action": f["actions"][0],
                            }
                            for f in payload["findings"]
                        ],
                    }
                )
            return completion(message)

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            model = OpenAIModel(AsyncOpenAI(api_key="synthetic", http_client=client), "dev")
            for arm, expected in (("A", (42, 5)), ("B", (84, 10))):
                result = await run_trial(
                    sample(), arm=arm, diagnosis_id="dev", model=model, limits=Limits(tokens=64000)
                )
                self.assertEqual((result.input_tokens, result.output_tokens), expected)
                self.assertFalse(result.fallback)
                self.assertIn("重点观察", result.report.summary)
        # Evidence IDs are generated afresh for each tool session.
        for summary in summaries:
            for finding in summary["findings"]:
                for evidence in finding["evidence"]:
                    self.assertTrue(evidence.pop("evidence_id"))
        self.assertEqual(summaries[0], summaries[1])

    async def test_summary_outage_preserves_findings_and_unknown_usage(self):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(503))
        ) as client:
            model = OpenAIModel(AsyncOpenAI(api_key="synthetic", http_client=client), "dev")
            result = await run_trial(sample(), arm="A", diagnosis_id="dev", model=model)
            self.assertTrue(result.fallback)
            self.assertEqual((result.input_tokens, result.output_tokens), (None, None))
            self.assertIn(result.report.findings[0].conclusion, result.report.summary)
            limited = await run_trial(
                sample(), arm="A", diagnosis_id="dev", model=model, limits=Limits(tokens=1)
            )
            self.assertTrue(limited.fallback)
            self.assertEqual((limited.input_tokens, limited.output_tokens), (0, 0))
