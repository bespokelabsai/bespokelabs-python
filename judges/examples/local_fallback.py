"""Run with python judges/examples/local_fallback.py. All requests and labels are local."""

from __future__ import annotations

import asyncio
from typing import Mapping

import httpx

from bespokelabs.judges import Judges, AsyncJudges


def hosted_response(request: httpx.Request) -> httpx.Response:
    """Simulate a valid hosted label with no score and a referral on every request."""
    assert request.url.path == "/v1/judges/jdg_demo/decisions"
    return httpx.Response(
        200,
        json={
            "id": "dec_" + request.headers["Idempotency-Key"],
            "judge_id": "jdg_demo",
            "judge_version": 1,
            "label": "send",
            "confidence": None,
            "needs_fallback": True,
            "input_tokens": 12,
            "billed_input_tokens": 12,
            "created_at": "2026-12-01T00:00:00Z",
        },
    )


def review(inputs: Mapping[str, str]) -> str:
    """Example local policy for a judge with labels send and edit."""
    return "edit" if "guarantee" in inputs["reply"].lower() else "send"


async def async_review(inputs: Mapping[str, str]) -> str:
    # You can await your own provider here and validate its answer against the allowed labels.
    return review(inputs)


async def main() -> None:
    inputs = {"reply": "We guarantee delivery tomorrow."}
    transport = httpx.MockTransport(hosted_response)
    with Judges("offline", base_url="https://example.invalid", transport=transport) as client:
        hosted = client.decide("jdg_demo", inputs)
        selected = review(inputs) if hosted.needs_fallback else hosted.label
        print("Manual routing", hosted.id, hosted.label, hosted.confidence, selected)

        decision = client.decide("jdg_demo", inputs, fallback=review)
        print("Local callback", decision.id, decision.label, decision.fallback_label, decision.final_label)

    async with AsyncJudges("offline", base_url="https://example.invalid", transport=transport) as async_client:
        result = await async_client.decide("jdg_demo", inputs, fallback=async_review)
        print("Async callback", result.id, result.label, result.fallback_label, result.final_label)


if __name__ == "__main__":
    asyncio.run(main())
