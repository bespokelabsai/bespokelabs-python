"""The hosted judges client (bespokelabs.judges), against a fake API."""

from __future__ import annotations

import json
import inspect
from types import MappingProxyType
from typing import Any, Dict, List, Union, AsyncIterator
from datetime import datetime, timezone, timedelta
from contextlib import asynccontextmanager
from email.utils import format_datetime

import httpx
import pytest

from bespokelabs.judges import (
    Judge,
    Judges,
    APIError,
    AsyncJudges,
    BatchResults,
    FallbackError,
    APIConnectionError,
    _client,
    __version__,
)

JUDGE: Dict[str, Any] = {
    "id": "jdg_" + "a1" * 10,
    "object": "judge",
    "name": "replies",
    "version": 1,
    "instructions": "Label the reply. {reply}",
    "instructions_tokens": 8,
    "labels": ["send", "block"],
    "inputs": ["reply"],
    "status": "calibrating",
    "calibration": {"inputs": 0, "inputs_needed": 400, "queued": 0},
    "quality": {"labeled": 0, "measured_on": 0, "agreement": None},
    "usage": {"decisions": 0, "input_tokens": 0, "by_label": {"send": 0, "block": 0}},
    "created_at": "2026-12-13T10:00:00Z",
    "updated_at": "2026-12-13T10:00:00Z",
}
DECISION: Dict[str, Any] = {
    "id": "dec_" + "b2" * 10,
    "object": "decision",
    "judge_id": JUDGE["id"],
    "judge_version": 1,
    "label": "send",
    "input_tokens": 9,
    "created_at": "2026-12-13T10:01:00Z",
    "billed_input_tokens": 9,
}
Client = Union[Judges, AsyncJudges]
Answer = Union[httpx.Response, Exception]


class FakeAPI:
    """Answers each request with the next of its answers, and keeps the requests."""

    def __init__(self, *answers: Answer) -> None:
        self.answers = list(answers)
        self.requests: List[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def bodies(self) -> List[Any]:
        return [json.loads(request.content) if request.content else None for request in self.requests]


@pytest.fixture(params=[False, True], ids=["sync", "async"])
def use_async(request: pytest.FixtureRequest) -> bool:
    return bool(request.param)


@pytest.fixture(autouse=True)
def slept(monkeypatch: pytest.MonkeyPatch) -> List[float]:
    """The client's waits before retries, which the tests skip."""
    waits: List[float] = []

    async def async_sleep(delay: float) -> None:
        waits.append(delay)

    monkeypatch.setattr(_client, "_sleep", waits.append)
    monkeypatch.setattr(_client, "_async_sleep", async_sleep)
    return waits


@asynccontextmanager
async def open_judges(use_async: bool, api: FakeAPI, **options: Any) -> AsyncIterator[Client]:
    transport = httpx.MockTransport(api)
    if use_async:
        async with AsyncJudges("bespoke-test", base_url="https://api.test/", transport=transport, **options) as judges:
            yield judges
    else:
        with Judges("bespoke-test", base_url="https://api.test/", transport=transport, **options) as sync_judges:
            yield sync_judges


async def call(judges: Client, method: str, *args: Any, **kwargs: Any) -> Any:
    result = getattr(judges, method)(*args, **kwargs)
    if inspect.isawaitable(result):
        return await result
    return result


async def list_all(judges: Client, **kwargs: Any) -> List[Judge]:
    if isinstance(judges, AsyncJudges):
        return [judge async for judge in judges.list(**kwargs)]
    return list(judges.list(**kwargs))


async def test_create_sends_the_key_and_the_body_and_reads_the_judge(use_async: bool) -> None:
    api = FakeAPI(httpx.Response(201, json={**JUDGE, "billed_input_tokens": 27, "billed_calibrations": 1}))
    examples: Any = [
        {"inputs": MappingProxyType({"reply": "Thanks!"}), "label": "send"},
        {"inputs": {"reply": "Buy now"}, "label": "block", "reason": "Spam"},
    ]
    async with open_judges(use_async, api) as judges:
        judge = await call(
            judges,
            "create",
            name="replies",
            instructions="Label the reply. {reply}",
            labels=("send", "block"),
            examples=examples,
        )
    assert isinstance(judge, Judge)
    assert (judge.id, judge.status, judge.version, judge.inputs) == (JUDGE["id"], "calibrating", 1, ["reply"])
    assert judge.calibration.inputs_needed == 400 and judge.quality.agreement is None
    assert judge.usage.by_label == {"send": 0, "block": 0}
    assert (judge.billed_input_tokens, judge.billed_calibrations) == (27, 1)
    [request] = api.requests
    assert (request.method, str(request.url)) == ("POST", "https://api.test/v1/judges")
    assert request.headers["authorization"] == "Bearer bespoke-test"
    assert request.headers["user-agent"] == f"Judges/Python {__version__}"
    assert api.bodies() == [
        {
            "name": "replies",
            "instructions": "Label the reply. {reply}",
            "labels": ["send", "block"],
            "examples": [
                {"inputs": {"reply": "Thanks!"}, "label": "send"},
                {"inputs": {"reply": "Buy now"}, "label": "block", "reason": "Spam"},
            ],
        }
    ]


def test_fields_that_an_older_api_leaves_out_read_as_zero() -> None:
    older = {**JUDGE, "calibration": {"inputs": 3, "inputs_needed": 400}}
    judge = Judge.of(older)
    assert (judge.calibration.queued, judge.billed_input_tokens, judge.billed_calibrations) == (0, 0, 0)
    # An API from before modes sends none, and its judges are normal.
    assert judge.mode == "normal"


async def test_the_mode_is_sent_only_when_given(use_async: bool) -> None:
    api = FakeAPI(
        httpx.Response(201, json={**JUDGE, "mode": "low"}),
        httpx.Response(200, json={**JUDGE, "mode": "normal"}),
        httpx.Response(201, json=JUDGE),
        httpx.Response(200, json=JUDGE),
    )
    async with open_judges(use_async, api) as judges:
        low = await call(judges, "create", name="replies", instructions="{reply}", labels=["send", "block"], mode="low")
        normal = await call(judges, "update", JUDGE["id"], mode="normal")
        await call(judges, "create", name="replies", instructions="{reply}", labels=["send", "block"])
        await call(judges, "update", JUDGE["id"], name="replies 2")
    assert (low.mode, normal.mode) == ("low", "normal")
    create_low, update_mode, create_plain, rename = api.bodies()
    assert create_low["mode"] == "low"
    assert update_mode == {"mode": "normal"}
    assert "mode" not in create_plain and rename == {"name": "replies 2"}


def test_a_judges_mode_can_be_passed_back_to_update() -> None:
    api = FakeAPI(httpx.Response(200, json={**JUDGE, "mode": "low"}))
    judge = Judge.of({**JUDGE, "mode": "low"})
    with Judges("bespoke-test", base_url="https://api.test/", transport=httpx.MockTransport(api)) as judges:
        # A typed call, so the type checkers see that Judge.mode fits update().
        updated = judges.update(judge.id, mode=judge.mode)
    assert updated.mode == "low" and api.bodies() == [{"mode": "low"}]


async def test_labels_must_be_a_list(use_async: bool) -> None:
    api = FakeAPI()
    async with open_judges(use_async, api) as judges:
        with pytest.raises(TypeError):
            await call(judges, "create", name="replies", instructions="{reply}", labels="send")
        with pytest.raises(TypeError):
            await call(judges, "update", JUDGE["id"], labels="send")
    assert api.requests == []


async def test_get_puts_the_judge_id_in_the_path_safely(use_async: bool) -> None:
    api = FakeAPI(httpx.Response(200, json=JUDGE))
    async with open_judges(use_async, api) as judges:
        judge = await call(judges, "get", "jdg_a/../b")
        for bad in ["", ".", ".."]:
            with pytest.raises(ValueError):
                await call(judges, "get", bad)
    assert judge.name == "replies"
    [request] = api.requests
    assert request.url.raw_path == b"/v1/judges/jdg_a%2F..%2Fb"


async def test_list_follows_the_pages(use_async: bool) -> None:
    first, second, third = ({**JUDGE, "id": f"jdg_{n}"} for n in range(3))
    api = FakeAPI(
        httpx.Response(200, json={"object": "list", "data": [first, second], "has_more": True}),
        httpx.Response(200, json={"object": "list", "data": [third], "has_more": False}),
    )
    async with open_judges(use_async, api) as judges:
        listed = await list_all(judges, limit=2)
    assert [judge.id for judge in listed] == ["jdg_0", "jdg_1", "jdg_2"]
    assert [dict(request.url.params) for request in api.requests] == [{"limit": "2"}, {"limit": "2", "after": "jdg_1"}]


async def test_update_sends_only_the_fields_that_change(use_async: bool) -> None:
    api = FakeAPI(
        httpx.Response(200, json={**JUDGE, "name": "renamed", "billed_calibrations": 0}),
        httpx.Response(200, json={**JUDGE, "version": 2, "billed_calibrations": 1}),
    )
    async with open_judges(use_async, api) as judges:
        renamed = await call(judges, "update", JUDGE["id"], name="renamed")
        changed = await call(judges, "update", JUDGE["id"], instructions="New. {reply}", labels=["send", "edit"])
    assert (renamed.name, renamed.billed_calibrations) == ("renamed", 0)
    assert (changed.version, changed.billed_calibrations) == (2, 1)
    assert [request.method for request in api.requests] == ["PATCH", "PATCH"]
    assert api.bodies() == [{"name": "renamed"}, {"instructions": "New. {reply}", "labels": ["send", "edit"]}]


async def test_delete(use_async: bool) -> None:
    api = FakeAPI(httpx.Response(200, json={"id": JUDGE["id"], "object": "judge", "deleted": True}))
    async with open_judges(use_async, api) as judges:
        assert await call(judges, "delete", JUDGE["id"]) is None
    [request] = api.requests
    assert (request.method, request.url.path) == ("DELETE", f"/v1/judges/{JUDGE['id']}")


async def test_a_decision_keeps_its_idempotency_key_when_it_is_repeated(use_async: bool, slept: List[float]) -> None:
    api = FakeAPI(
        httpx.Response(503, headers={"Retry-After": "2"}, json={"detail": "Judges are busy."}),
        httpx.ReadTimeout("timed out"),
        httpx.Response(502, json={"detail": "Judges are unavailable"}),
        httpx.Response(200, json=DECISION),
    )
    async with open_judges(use_async, api) as judges:
        decision = await call(judges, "decide", JUDGE["id"], {"reply": "Thanks!"})
    assert (decision.label, decision.input_tokens, decision.billed_input_tokens) == ("send", 9, 9)
    keys = {request.headers["idempotency-key"] for request in api.requests}
    assert len(api.requests) == 4 and len(keys) == 1
    assert api.requests[0].url.path == f"/v1/judges/{JUDGE['id']}/decisions"
    assert api.bodies()[0] == {"inputs": {"reply": "Thanks!"}}
    # The first wait is the one that Retry-After asked for.
    assert slept[0] == 2 and len(slept) == 3


async def test_a_decision_takes_your_idempotency_key(use_async: bool) -> None:
    api = FakeAPI(httpx.Response(200, json={**DECISION, "billed_input_tokens": 0}))
    async with open_judges(use_async, api) as judges:
        decision = await call(judges, "decide", JUDGE["id"], {"reply": "Thanks!"}, idempotency_key="reply-17")
        for bad in ["", "x" * 256, "café", "line\nbreak"]:
            with pytest.raises(ValueError):
                await call(judges, "decide", JUDGE["id"], {"reply": "Thanks!"}, idempotency_key=bad)
    assert decision.billed_input_tokens == 0
    assert [request.headers["idempotency-key"] for request in api.requests] == ["reply-17"]


async def test_flagged_decision_keeps_the_hosted_label_by_default(use_async: bool) -> None:
    api = FakeAPI(httpx.Response(200, json={**DECISION, "confidence": 0.7, "needs_fallback": True}))
    async with open_judges(use_async, api) as judges:
        result = await call(judges, "decide", JUDGE["id"], {"reply": "Hi"})
    assert result.confidence == 0.7 and result.needs_fallback is True
    assert result.label == result.final_label == "send"
    assert result.fallback_label is None
    assert len(api.requests) == 1


async def test_only_explicit_true_invokes_fallback(use_async: bool) -> None:
    def unexpected(inputs: Dict[str, str]) -> str:
        raise AssertionError(inputs)

    api = FakeAPI(
        httpx.Response(200, json={**DECISION, "confidence": 0.0, "needs_fallback": False}),
        httpx.Response(200, json=DECISION),
        httpx.Response(200, json={**DECISION, "needs_fallback": "false"}),
    )
    async with open_judges(use_async, api) as judges:
        for score in (0.0, None, None):
            result = await call(judges, "decide", JUDGE["id"], {"reply": "Hi"}, fallback=unexpected)
            assert result.confidence == score and result.needs_fallback is False
            assert result.label == result.final_label == "send" and result.fallback_label is None


async def test_local_fallback_after_retries_and_on_replay(use_async: bool) -> None:
    flagged = {**DECISION, "confidence": None, "needs_fallback": True}
    api = FakeAPI(
        httpx.ReadTimeout("timeout"),
        httpx.Response(503, json=flagged),
        httpx.Response(200, json=flagged),
        httpx.Response(200, json={**flagged, "billed_input_tokens": 0}),
    )
    inputs = {"reply": "Hi"}
    calls: List[int] = []

    def fallback(payload: Dict[str, str]) -> str:
        assert payload == inputs
        calls.append(len(api.requests))
        payload["provider"] = "private-credential"
        return "block"

    async with open_judges(use_async, api) as judges:
        for billed in (9, 0):
            result = await call(judges, "decide", JUDGE["id"], inputs, fallback=fallback, idempotency_key="stable")
            assert result.label == "send" and result.fallback_label == result.final_label == "block"
            assert result.confidence is None and result.needs_fallback is True
            assert (result.id, result.judge_id, result.judge_version) == (DECISION["id"], JUDGE["id"], 1)
            assert (result.input_tokens, result.billed_input_tokens) == (9, billed)
    assert calls == [3, 4]
    assert inputs == {"reply": "Hi"}
    assert api.bodies() == [{"inputs": inputs}] * 4
    for request in api.requests:
        assert request.headers["idempotency-key"] == "stable"
        assert request.url.path == f"/v1/judges/{JUDGE['id']}/decisions"
        assert not request.url.query and "private-credential" not in str(request.headers)


async def test_async_callback_is_awaited_and_requires_async_client(use_async: bool) -> None:
    api = FakeAPI(httpx.Response(200, json={**DECISION, "confidence": 0.0, "needs_fallback": True}))

    async def fallback(payload: Dict[str, str]) -> str:
        assert payload == {"reply": "Hi"}
        return "block"

    async with open_judges(use_async, api) as judges:
        if isinstance(judges, AsyncJudges):
            result = await judges.decide(JUDGE["id"], {"reply": "Hi"}, fallback=fallback)
            assert result.confidence == 0.0 and result.needs_fallback is True
            assert result.final_label == "block" and result.label == "send"
        else:
            with pytest.raises(FallbackError) as exc:
                await call(judges, "decide", JUDGE["id"], {"reply": "Hi"}, fallback=fallback)
            assert isinstance(exc.value.__cause__, TypeError)


async def test_hosted_errors_do_not_call_fallback(use_async: bool) -> None:
    flagged = {**DECISION, "needs_fallback": True}
    api = FakeAPI(
        httpx.Response(422, json=flagged),
        httpx.ReadTimeout("timeout"),
        httpx.Response(200, text="invalid JSON"),
        httpx.Response(200, json={**flagged, "error": {"status": 422}}),
        httpx.Response(200, json={**flagged, "label": None}),
    )

    def unexpected(inputs: Dict[str, str]) -> str:
        raise AssertionError(inputs)

    async with open_judges(use_async, api, max_retries=0) as judges:
        for error in (APIError, APIConnectionError, APIError, ValueError, ValueError):
            with pytest.raises(error):
                await call(judges, "decide", JUDGE["id"], {"reply": "a"}, fallback=unexpected)


async def test_callback_failure_preserves_decision_without_retry(use_async: bool) -> None:
    api = FakeAPI(httpx.Response(200, json={**DECISION, "confidence": 0.7, "needs_fallback": True}))
    failure = httpx.ReadTimeout("local provider failed")
    calls: List[Dict[str, str]] = []

    def fail(inputs: Dict[str, str]) -> str:
        calls.append(inputs)
        raise failure

    async def async_fail(inputs: Dict[str, str]) -> str:
        return fail(inputs)

    async with open_judges(use_async, api) as judges:
        with pytest.raises(FallbackError) as exc:
            await call(judges, "decide", JUDGE["id"], {"reply": "Hi"}, fallback=async_fail if use_async else fail)
    assert len(api.requests) == 1 and calls == [{"reply": "Hi"}]
    assert exc.value.__cause__ is failure
    hosted = exc.value.decision
    assert hosted.id == DECISION["id"] and hosted.label == "send" and hosted.fallback_label is None
    assert hosted.needs_fallback and hosted.confidence == 0.7 and hosted.billed_input_tokens == 9


@pytest.mark.parametrize("invalid", [None, "   ", 42])
async def test_invalid_local_label(use_async: bool, invalid: object) -> None:
    api = FakeAPI(httpx.Response(200, json={**DECISION, "needs_fallback": True}))

    def fallback(_inputs: Dict[str, str]) -> object:
        return invalid

    async with open_judges(use_async, api) as judges:
        with pytest.raises(FallbackError) as exc:
            await call(judges, "decide", JUDGE["id"], {"reply": "Hi"}, fallback=fallback)
    assert isinstance(exc.value.__cause__, ValueError)
    assert exc.value.decision.final_label == "send" and len(api.requests) == 1


async def test_mixed_batch_routes_successes_only_in_input_order(use_async: bool) -> None:
    data = [
        {**DECISION, "id": "a", "confidence": None, "needs_fallback": True},
        {"error": {"status": 422}, "needs_fallback": True, "confidence": 0.5},
        {**DECISION, "id": "b", "confidence": 0.0, "needs_fallback": False},
        {**DECISION, "id": "c", "confidence": 0.7, "needs_fallback": True},
        {**DECISION, "id": "d"},
    ]
    api = FakeAPI(httpx.Response(200, json={"data": data, "billed_input_tokens": 36}))
    inputs = [{"reply": str(i)} for i in range(len(data))]
    async with open_judges(use_async, api) as judges:
        results = await call(judges, "decide_batch", JUDGE["id"], iter(inputs))
    assert isinstance(results, BatchResults)
    assert results.billed_input_tokens == 36 and len(results) == 5
    assert [r.id for r in results] == ["a", None, "b", "c", "d"]
    assert [r.confidence for r in results] == [None, None, 0.0, 0.7, None]
    assert [r.needs_fallback for r in results] == [True, False, False, True, False]
    assert results[1].error is not None and results[1].label is None
    assert all(r.label == "send" and r.input_tokens == 9 for r in results if r.error is None)
    assert api.bodies() == [{"items": [{"inputs": item} for item in inputs]}]


async def test_a_create_that_timed_out_is_not_repeated(use_async: bool) -> None:
    api = FakeAPI(httpx.ReadTimeout("timed out"))
    async with open_judges(use_async, api) as judges:
        with pytest.raises(APIConnectionError) as raised:
            await call(judges, "create", name="replies", instructions="{reply}", labels=["send", "block"])
    assert raised.value.status_code is None and "ReadTimeout" in str(raised.value)
    assert len(api.requests) == 1


async def test_a_call_that_could_not_connect_is_repeated(use_async: bool) -> None:
    api = FakeAPI(httpx.ConnectError("refused"), httpx.Response(201, json=JUDGE))
    async with open_judges(use_async, api) as judges:
        await call(judges, "create", name="replies", instructions="{reply}", labels=["send", "block"])
    assert len(api.requests) == 2


async def test_429_503_and_529_are_repeated_for_every_call(use_async: bool, slept: List[float]) -> None:
    batch = {"object": "list", "data": [{**DECISION, "error": None}], "billed_input_tokens": 9}
    api = FakeAPI(
        httpx.Response(429, headers={"Retry-After": "1"}, json={"detail": "Too many requests"}),
        httpx.Response(503, json={"detail": "The gateway is busy."}),
        httpx.Response(529, json={"detail": "Overloaded"}),
        httpx.Response(200, json=batch),
    )
    async with open_judges(use_async, api) as judges:
        results = await call(judges, "decide_batch", JUDGE["id"], [{"reply": "Thanks!"}])
    assert len(api.requests) == 4 and results.billed_input_tokens == 9
    assert slept[0] == 1 and all(0 < wait <= 8 for wait in slept)


async def test_a_batch_is_not_repeated_after_a_502_or_a_504(use_async: bool) -> None:
    for status in (502, 504):
        api = FakeAPI(httpx.Response(status, json={"detail": "Judges are unavailable"}))
        async with open_judges(use_async, api) as judges:
            with pytest.raises(APIError) as raised:
                await call(judges, "decide_batch", JUDGE["id"], [{"reply": "Thanks!"}])
        assert raised.value.status_code == status and len(api.requests) == 1


async def test_a_read_is_repeated_after_a_504(use_async: bool) -> None:
    api = FakeAPI(httpx.Response(504, json={"detail": "The judge timed out"}), httpx.Response(200, json=JUDGE))
    async with open_judges(use_async, api) as judges:
        await call(judges, "get", JUDGE["id"])
    assert len(api.requests) == 2


async def test_retries_stop_after_max_retries(use_async: bool) -> None:
    for max_retries in (0, 2):
        api = FakeAPI(*[httpx.Response(503, json={"detail": "busy"}) for _ in range(max_retries + 1)])
        async with open_judges(use_async, api, max_retries=max_retries) as judges:
            with pytest.raises(APIError) as raised:
                await call(judges, "get", JUDGE["id"])
        assert raised.value.status_code == 503 and len(api.requests) == max_retries + 1


def test_the_wait_before_a_retry() -> None:
    def answer(retry_after: str) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": retry_after})

    assert _client._retry_delay(0, answer("3")) == 3
    assert _client._retry_delay(0, answer("0.5")) == 0.5
    soon = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=30), usegmt=True)
    assert 25 < _client._retry_delay(0, answer(soon)) <= 30
    # Without a usable Retry-After, the client waits 0.5 seconds, then twice as long after each retry, up to 8.
    for header in ("120", "-1", "nan", "soon"):
        assert 0.375 <= _client._retry_delay(0, answer(header)) <= 0.5
    assert 0.75 <= _client._retry_delay(1, None) <= 1
    assert 6 <= _client._retry_delay(10, None) <= 8
    # A client with a very large max_retries keeps waiting 8 seconds at most, with no overflow.
    assert 6 <= _client._retry_delay(5_000, None) <= 8


async def test_an_error_has_its_status_detail_and_request_id(use_async: bool) -> None:
    detail = [{"loc": ["body", "labels"], "msg": "too short"}]
    api = FakeAPI(
        httpx.Response(422, json={"detail": detail, "request_id": "req_body"}),
        httpx.Response(404, headers={"X-Request-Id": "req_header"}, json={"detail": "No judge jdg_x"}),
        httpx.Response(402, text="Insufficient credit"),
    )
    async with open_judges(use_async, api) as judges:
        errors: List[APIError] = []
        for _ in range(3):
            with pytest.raises(APIError) as raised:
                await call(judges, "get", "jdg_x")
            errors.append(raised.value)
    assert [(error.status_code, error.detail, error.request_id) for error in errors] == [
        (422, detail, "req_body"),
        (404, "No judge jdg_x", "req_header"),
        (402, "Insufficient credit", None),
    ]
    assert str(errors[1]) == "404: No judge jdg_x (request req_header)"


async def test_an_answer_that_is_not_json_is_an_error(use_async: bool) -> None:
    api = FakeAPI(httpx.Response(200, text="<html>", headers={"X-Request-Id": "req_1"}))
    async with open_judges(use_async, api) as judges:
        with pytest.raises(APIError) as raised:
            await call(judges, "get", JUDGE["id"])
    assert (raised.value.status_code, raised.value.request_id) == (200, "req_1")


async def test_a_batch_gives_each_item_a_label_or_an_error(use_async: bool) -> None:
    error = {"status": 422, "detail": "Missing input in items[1]: reply"}
    answer = {
        "object": "list",
        "data": [
            {**DECISION, "error": None},
            {"id": None, "label": None, "input_tokens": None, "error": error},
        ],
        "billed_input_tokens": 9,
    }
    api = FakeAPI(httpx.Response(200, json=answer))
    async with open_judges(use_async, api) as judges:
        results = await call(judges, "decide_batch", JUDGE["id"], [{"reply": "Thanks!"}, {"text": "?"}])
    assert isinstance(results, BatchResults)
    assert len(results) == 2 and results.billed_input_tokens == 9
    first, second = results
    assert (first.id, first.label, first.input_tokens, first.error) == (DECISION["id"], "send", 9, None)
    assert second.label is None and second.error is not None and second.error.status == 422
    assert results[1] is second and list(results[:1]) == [first] and results.data == [first, second]
    assert api.requests[0].url.path == f"/v1/judges/{JUDGE['id']}/decisions/batch"
    assert api.bodies() == [{"items": [{"inputs": {"reply": "Thanks!"}}, {"inputs": {"text": "?"}}]}]


async def test_labels_for_decisions_and_for_new_inputs(use_async: bool) -> None:
    api = FakeAPI(httpx.Response(200, json={"object": "labels", "added": 2}))
    labels: Any = [
        {"decision_id": DECISION["id"], "label": "block", "reason": "Rude"},
        {"inputs": MappingProxyType({"reply": "Hi"}), "label": "send"},
    ]
    async with open_judges(use_async, api) as judges:
        assert await call(judges, "add_labels", JUDGE["id"], labels) == 2
    assert api.requests[0].url.path == f"/v1/judges/{JUDGE['id']}/labels"
    assert api.bodies() == [
        {
            "labels": [
                {"decision_id": DECISION["id"], "label": "block", "reason": "Rude"},
                {"inputs": {"reply": "Hi"}, "label": "send"},
            ]
        }
    ]


async def test_calibrate_with_inputs_and_examples(use_async: bool) -> None:
    calibrating = {**JUDGE, "calibration": {"inputs": 10, "inputs_needed": 400, "queued": 3}}
    api = FakeAPI(
        httpx.Response(202, json={**calibrating, "billed_input_tokens": 51}),
        httpx.Response(202, json={**calibrating, "billed_input_tokens": 17}),
    )
    async with open_judges(use_async, api) as judges:
        both = await call(
            judges,
            "calibrate",
            JUDGE["id"],
            [{"reply": "a"}, {"reply": "b"}],
            examples=[{"inputs": {"reply": "c"}, "label": "send"}],
        )
        inputs_only = await call(judges, "calibrate", JUDGE["id"], [{"reply": "d"}])
    assert (both.calibration.queued, both.billed_input_tokens, inputs_only.billed_input_tokens) == (3, 51, 17)
    assert api.requests[0].url.path == f"/v1/judges/{JUDGE['id']}/calibrate"
    assert api.bodies() == [
        {"inputs": [{"reply": "a"}, {"reply": "b"}], "examples": [{"inputs": {"reply": "c"}, "label": "send"}]},
        {"inputs": [{"reply": "d"}]},
    ]


async def test_the_key_and_the_url_come_from_the_environment(use_async: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    api = FakeAPI(httpx.Response(200, json=JUDGE), httpx.Response(200, json=JUDGE))
    transport = httpx.MockTransport(api)
    monkeypatch.setenv("BESPOKE_API_KEY", "bespoke-from-env")
    monkeypatch.setenv("BESPOKE_LABS_BASE_URL", "https://judges.test/base/")
    client_class = AsyncJudges if use_async else Judges
    from_env = client_class(transport=transport)
    explicit = client_class("bespoke-explicit", base_url="https://other.test", transport=transport)
    for judges in (from_env, explicit):
        await call(judges, "get", JUDGE["id"])
        await call(judges, "close")
    assert [str(request.url) for request in api.requests] == [
        f"https://judges.test/base/v1/judges/{JUDGE['id']}",
        f"https://other.test/v1/judges/{JUDGE['id']}",
    ]
    assert [request.headers["authorization"] for request in api.requests] == [
        "Bearer bespoke-from-env",
        "Bearer bespoke-explicit",
    ]
    monkeypatch.delenv("BESPOKE_LABS_BASE_URL")
    monkeypatch.delenv("BESPOKE_API_KEY")
    with pytest.raises(ValueError):
        client_class()
    default = client_class("bespoke-test")
    assert str(default._http.base_url) == "https://api.bespokelabs.ai"
    await call(default, "close")


def test_max_retries_must_be_a_whole_number_of_zero_or_more() -> None:
    bad: Any
    for bad in (-1, True, 1.5, "3"):
        with pytest.raises(ValueError):
            Judges("bespoke-test", max_retries=bad)


async def test_quality_and_budget(use_async: bool) -> None:
    api = FakeAPI(
        httpx.Response(201, json={**JUDGE, "mode": "budget", "max_cost_per_million": 0.6}),
        httpx.Response(200, json={**JUDGE, "mode": "budget", "max_cost_per_million": 1.2}),
        httpx.Response(200, json={**JUDGE, "mode": "quality"}),
    )
    async with open_judges(use_async, api) as judges:
        budget = await call(
            judges,
            "create",
            name="replies",
            instructions="{reply}",
            labels=["send", "block"],
            mode="budget",
            max_cost_per_million=0.6,
        )
        changed = await call(judges, "update", budget.id, max_cost_per_million=1.2)
        quality = await call(judges, "update", budget.id, mode="quality")
        for bad in (0, -1, True, 10**400, float("nan"), float("inf")):
            with pytest.raises(ValueError, match="max_cost_per_million"):
                await call(judges, "update", budget.id, mode="budget", max_cost_per_million=bad)
        with pytest.raises(ValueError, match="budget mode"):
            await call(judges, "update", budget.id, mode="quality", max_cost_per_million=1)
    assert budget.max_cost_per_million == 0.6 and changed.max_cost_per_million == 1.2
    assert quality.mode == "quality" and quality.max_cost_per_million is None
    create, update, switch = api.bodies()
    assert create["mode"] == "budget" and create["max_cost_per_million"] == 0.6
    assert update == {"max_cost_per_million": 1.2}
    assert switch == {"mode": "quality"}
