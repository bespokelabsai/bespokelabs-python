"""Clients for hosted judges at the Bespoke Labs API (/v1/judges)."""

from __future__ import annotations

import os
import sys
import math
import time
import uuid
import random
import inspect
from typing import (
    Any,
    Dict,
    List,
    Union,
    Mapping,
    Callable,
    Iterable,
    Iterator,
    Optional,
    Sequence,
    Awaitable,
    AsyncIterator,
    cast,
)
from datetime import datetime, timezone
from dataclasses import replace
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import anyio
import httpx

from ._types import Mode, Judge, Label, Example, Decision, BatchResults
from ._version import __version__

__all__ = ["Judges", "AsyncJudges", "APIError", "APIConnectionError", "FallbackError"]

DEFAULT_BASE_URL = "https://api.bespokelabs.ai"
# The gateway stops waiting for a judge after 280 seconds and answers 504. The
# client waits longer, so that it gets that answer.
DEFAULT_TIMEOUT = 300.0
DEFAULT_MAX_RETRIES = 3
# The API answers 429, 503 and 529 only before a call does any work, so the
# client repeats any call after them.
RETRY_STATUSES = frozenset({429, 503, 529})
# A 502 or a 504 can come after the call did its work. The client repeats only
# reads and decisions after them, because a decision carries an Idempotency-Key.
IDEMPOTENT_RETRY_STATUSES = RETRY_STATUSES | {502, 504}
# The client waits as long as the API's Retry-After header asks, up to this many
# seconds. Otherwise it waits 0.5 seconds, then twice as long after each retry,
# up to 8 seconds.
MAX_RETRY_AFTER = 60.0
INITIAL_RETRY_DELAY = 0.5
MAX_RETRY_DELAY = 8.0

# The tests replace these.
_sleep = time.sleep
_async_sleep = anyio.sleep


class FallbackError(Exception):
    """The local callback failed. The hosted result is available as decision."""

    def __init__(self, decision: Decision) -> None:
        self.decision = decision
        super().__init__(f"Local fallback failed for decision {decision.id}")


def _with_fallback(decision: Decision, label: object) -> Decision:
    if inspect.iscoroutine(label):
        label.close()
        raise TypeError("Use AsyncJudges for an async fallback")
    if not isinstance(label, str) or not label.strip():
        raise ValueError("fallback must return a non-empty label string")
    return replace(decision, fallback_label=label)


class APIError(Exception):
    """The API answered with an error, or gave no answer (APIConnectionError)."""

    status_code: Optional[int]
    detail: Any
    request_id: Optional[str]

    def __init__(self, status_code: Optional[int], detail: Any, request_id: Optional[str] = None) -> None:
        if status_code is None:
            message = str(detail)
        else:
            message = f"{status_code}: {detail}" + (f" (request {request_id})" if request_id else "")
        super().__init__(message)
        self.status_code = status_code
        self.detail = detail
        self.request_id = request_id


class APIConnectionError(APIError):
    """No answer came from the API, e.g., because the connection failed or the call timed out.

    `status_code` is None. After a timeout, the call may still have run and been charged. Repeat a
    decision with the same `idempotency_key`, and the API returns the first decision without charging
    for it again.
    """

    def __init__(self, detail: str) -> None:
        super().__init__(None, detail)


def _api_key(api_key: Optional[str]) -> str:
    key = api_key if api_key is not None else os.environ.get("BESPOKE_API_KEY", "")
    if not key.strip():
        raise ValueError("Pass api_key or set the BESPOKE_API_KEY environment variable")
    return key.strip()


def _base_url(base_url: Optional[str]) -> str:
    url = base_url if base_url is not None else os.environ.get("BESPOKE_LABS_BASE_URL", "").strip()
    return (url or DEFAULT_BASE_URL).rstrip("/")


def _headers(api_key: Optional[str]) -> Dict[str, str]:
    return {"Authorization": f"Bearer {_api_key(api_key)}", "User-Agent": f"Judges/Python {__version__}"}


def _max_retries(max_retries: int) -> int:
    # Checked at run time too, for callers without a type checker.
    value = cast(object, max_retries)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("max_retries must be an integer of 0 or more")
    return value


def _path(judge_id: str, *parts: str) -> str:
    # A judge ID goes into the path, so it must not be empty or a dot segment, which would name another path.
    value = cast(object, judge_id)
    if not isinstance(value, str) or value in ("", ".", ".."):
        raise ValueError(f"Not a judge ID: {value!r}")
    return "/v1/judges/" + quote(value, safe="") + "".join("/" + part for part in parts)


def _idempotency_key(key: Optional[str]) -> str:
    if key is None:
        return str(uuid.uuid4())
    if not 1 <= len(key) <= 255 or any(not " " <= char <= "~" for char in key):
        raise ValueError("idempotency_key must be 1 to 255 printable ASCII characters")
    return key


def _labels(labels: Sequence[str]) -> List[str]:
    if isinstance(labels, str):
        raise TypeError("labels must be a list of strings, not a string")
    return list(labels)


def _example(example: Mapping[str, Any]) -> Dict[str, Any]:
    body = dict(example)
    if body.get("inputs") is not None:
        body["inputs"] = dict(body["inputs"])
    return body


def _routing(body: Dict[str, Any], mode: Optional[Mode], target: object) -> None:
    if mode is not None:
        body["mode"] = mode
    if target is not None:
        if mode is not None and mode != "budget":
            raise ValueError("max_cost_per_million requires budget mode")
        if isinstance(target, bool) or not isinstance(target, (int, float)) or not 0 < target <= sys.float_info.max:
            raise ValueError("max_cost_per_million must be finite and positive")
        body["max_cost_per_million"] = target


def _create_body(
    name: str,
    instructions: str,
    labels: Sequence[str],
    examples: Iterable[Example],
    mode: Optional[Mode],
    max_cost_per_million: Optional[float],
) -> Dict[str, Any]:
    body: Dict[str, Any] = {
        "name": name,
        "instructions": instructions,
        "labels": _labels(labels),
        "examples": [_example(example) for example in examples],
    }
    # Sent only when given, so that an API from before modes still takes the call.
    if mode is None and max_cost_per_million is not None:
        raise ValueError("max_cost_per_million requires budget mode")
    _routing(body, mode, max_cost_per_million)
    return body


def _update_body(
    name: Optional[str],
    instructions: Optional[str],
    labels: Optional[Sequence[str]],
    mode: Optional[Mode],
    max_cost_per_million: Optional[float],
) -> Dict[str, Any]:
    body: Dict[str, Any] = {}
    if name is not None:
        body["name"] = name
    if instructions is not None:
        body["instructions"] = instructions
    if labels is not None:
        body["labels"] = _labels(labels)
    _routing(body, mode, max_cost_per_million)
    return body


def _list_params(limit: int, after: Optional[str]) -> Dict[str, Any]:
    params: Dict[str, Any] = {"limit": limit}
    if after is not None:
        params["after"] = after
    return params


def _batch_body(items: Iterable[Mapping[str, str]]) -> Dict[str, Any]:
    return {"items": [{"inputs": dict(inputs)} for inputs in items]}


def _labels_body(labels: Iterable[Label]) -> Dict[str, Any]:
    return {"labels": [_example(label) for label in labels]}


def _calibrate_body(inputs: Iterable[Mapping[str, str]], examples: Iterable[Example]) -> Dict[str, Any]:
    body: Dict[str, Any] = {}
    sent_inputs = [dict(item) for item in inputs]
    sent_examples = [_example(example) for example in examples]
    if sent_inputs:
        body["inputs"] = sent_inputs
    if sent_examples:
        body["examples"] = sent_examples
    return body


def _may_repeat(error: httpx.TransportError, idempotent: bool) -> bool:
    # A call that could not connect sent nothing, so the client can repeat any
    # call. After other failures, e.g., a timeout, the call may have run.
    return idempotent or isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout))


def _should_retry(response: httpx.Response, idempotent: bool) -> bool:
    return response.status_code in (IDEMPOTENT_RETRY_STATUSES if idempotent else RETRY_STATUSES)


def _retry_after(response: httpx.Response) -> Optional[float]:
    value = response.headers.get("retry-after")
    if value is None:
        return None
    try:
        return float(value)
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (when - datetime.now(timezone.utc)).total_seconds()


def _retry_delay(retries: int, response: Optional[httpx.Response]) -> float:
    if response is not None:
        retry_after = _retry_after(response)
        if retry_after is not None and math.isfinite(retry_after) and 0 <= retry_after <= MAX_RETRY_AFTER:
            return retry_after
    # 0.5 seconds times 2 to the power 4 is already 8 seconds. A larger power can overflow a float after about 1,000
    # retries.
    delay = min(INITIAL_RETRY_DELAY * 2.0 ** min(retries, 4), MAX_RETRY_DELAY)
    return delay * (1 - 0.25 * random.random())


def _no_answer(error: httpx.TransportError) -> str:
    return f"No answer from the API: {type(error).__name__}: {error}"


def _parse(response: httpx.Response) -> Any:
    request_id = response.headers.get("x-request-id")
    if response.is_success:
        try:
            return response.json()
        except ValueError:
            raise APIError(response.status_code, "The API answered with invalid JSON", request_id) from None
    detail: Any = response.text
    try:
        body: Any = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        error = cast(Dict[str, Any], body)
        detail = error.get("detail", detail)
        if request_id is None and isinstance(error.get("request_id"), str):
            request_id = error["request_id"]
    raise APIError(response.status_code, detail, request_id)


class Judges:
    """A client for hosted judges.

    It reads the API key from the BESPOKE_API_KEY environment variable unless you pass `api_key`, and
    the API's URL from BESPOKE_LABS_BASE_URL unless you pass `base_url`. Close it when you are done,
    or use it in a `with` block.

    The client repeats a call that got a 429, 503 or 529, or that could not connect, up to
    `max_retries` times. The API gives those answers only before a call does any work, so a repeated
    call does not make, queue, decide or charge anything twice. The client also repeats reads and
    decisions after a timeout, a 502 or a 504. Each decision carries an Idempotency-Key, so a
    repeated decision is not charged twice. Other calls that time out raise APIConnectionError.
    """

    max_retries: int

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: Optional[str] = None,
        timeout: Union[float, httpx.Timeout] = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.max_retries = _max_retries(max_retries)
        self._http = httpx.Client(
            base_url=_base_url(base_url), headers=_headers(api_key), timeout=timeout, transport=transport
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Judges:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: Any = None,
        params: Optional[Mapping[str, Any]] = None,
        headers: Optional[Mapping[str, str]] = None,
        idempotent: bool = False,
    ) -> Any:
        retries = 0
        while True:
            try:
                response = self._http.request(method, path, json=body, params=params, headers=headers)
            except httpx.TransportError as error:
                if retries < self.max_retries and _may_repeat(error, idempotent):
                    _sleep(_retry_delay(retries, None))
                    retries += 1
                    continue
                raise APIConnectionError(_no_answer(error)) from error
            if retries < self.max_retries and _should_retry(response, idempotent):
                delay = _retry_delay(retries, response)
                response.close()
                _sleep(delay)
                retries += 1
                continue
            return _parse(response)

    def create(
        self,
        *,
        name: str,
        instructions: str,
        labels: Sequence[str],
        examples: Iterable[Example] = (),
        mode: Optional[Mode] = None,
        max_cost_per_million: Optional[float] = None,
    ) -> Judge:
        """Make a judge.

        Name each input in `instructions` in braces, e.g., {reply}, and say how to choose one of the
        `labels`. `examples` are optional: inputs with the labels that you know are right, e.g.,
        {"inputs": {"reply": "..."}, "label": "send", "reason": "..."}. The judge calibrates on them.

        `mode` can be "normal" (default), "low", "quality" or "budget". Only budget mode
        accepts `max_cost_per_million`, an estimated USD target per million input tokens.
        See the returned judge for the reported calibration status and usage.
        """
        body = _create_body(name, instructions, labels, examples, mode, max_cost_per_million)
        return Judge.of(self._request("POST", "/v1/judges", body=body))

    def get(self, judge_id: str) -> Judge:
        """Read a judge, with its status, calibration, quality and usage."""
        return Judge.of(self._request("GET", _path(judge_id), idempotent=True))

    def list(self, *, limit: int = 20, after: Optional[str] = None) -> Iterator[Judge]:
        """Every judge of your organization, newest first.

        The client asks for `limit` judges at a time, 1 to 100. Pass a judge's ID as `after` to start
        with the judge after it.
        """
        while True:
            page = self._request("GET", "/v1/judges", params=_list_params(limit, after), idempotent=True)
            data = page["data"]
            for item in data:
                yield Judge.of(item)
            if not page["has_more"] or not data:
                return
            after = data[-1]["id"]

    def update(
        self,
        judge_id: str,
        *,
        name: Optional[str] = None,
        instructions: Optional[str] = None,
        labels: Optional[Sequence[str]] = None,
        mode: Optional[Mode] = None,
        max_cost_per_million: Optional[float] = None,
    ) -> Judge:
        """Rename a judge, give it new instructions or labels, or change its mode.

        New instructions or labels create a new version. Use calibrate() to submit calibration data.
        """
        body = _update_body(name, instructions, labels, mode, max_cost_per_million)
        return Judge.of(self._request("PATCH", _path(judge_id), body=body))

    def delete(self, judge_id: str) -> None:
        """Delete a judge and every input stored for it."""
        self._request("DELETE", _path(judge_id))

    def decide(
        self,
        judge_id: str,
        inputs: Mapping[str, str],
        *,
        idempotency_key: Optional[str] = None,
        fallback: Optional[Callable[[Dict[str, str]], str]] = None,
    ) -> Decision:
        """Get a hosted decision. Pass a stable idempotency_key to replay the same hosted request.

        For a successful decision with needs_fallback=True, fallback(inputs) may return a local
        label. It runs once after HTTP retries, including on an explicit replay. Read final_label
        for the selected label. The hosted label is always label. If fallback raises or returns
        an invalid result, FallbackError.decision holds the hosted decision.
        """
        payload = dict(inputs)
        decision = Decision.of(
            self._request(
                "POST",
                _path(judge_id, "decisions"),
                body={"inputs": payload},
                headers={"Idempotency-Key": _idempotency_key(idempotency_key)},
                idempotent=True,
            )
        )
        if fallback is None or not decision.needs_fallback:
            return decision
        try:
            return _with_fallback(decision, fallback(payload))
        except Exception as exc:
            raise FallbackError(decision) from exc

    def decide_batch(self, judge_id: str, items: Iterable[Mapping[str, str]]) -> BatchResults:
        """Get the judge's labels for up to 100 inputs in one call.

        Results are ordered. Check each error before routing flagged labels locally. Batches
        have no callback or Idempotency-Key and are not retried after a timeout.
        """
        return BatchResults.of(self._request("POST", _path(judge_id, "decisions", "batch"), body=_batch_body(items)))

    def add_labels(self, judge_id: str, labels: Iterable[Label]) -> int:
        """Give the judge your labels, up to 1,000 per call, and return how many it took.

        Each label is for one of the judge's decisions, e.g., {"decision_id": "...", "label": "send"},
        or for new inputs, e.g., {"inputs": {"reply": "..."}, "label": "send"}. Keep human labels
        separate from local model predictions. For calibration, use the examples of calibrate().
        """
        return int(self._request("POST", _path(judge_id, "labels"), body=_labels_body(labels))["added"])

    def calibrate(
        self,
        judge_id: str,
        inputs: Iterable[Mapping[str, str]] = (),
        *,
        examples: Iterable[Example] = (),
    ) -> Judge:
        """Submit up to 100 calibration inputs and labeled examples in total.

        Use inputs for past inputs without labels and examples for known answers.
        """
        return Judge.of(self._request("POST", _path(judge_id, "calibrate"), body=_calibrate_body(inputs, examples)))


class AsyncJudges:
    """An async client for hosted judges. It works like Judges.

    Close it when you are done, or use it in an `async with` block.
    """

    max_retries: int

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: Optional[str] = None,
        timeout: Union[float, httpx.Timeout] = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self.max_retries = _max_retries(max_retries)
        self._http = httpx.AsyncClient(
            base_url=_base_url(base_url), headers=_headers(api_key), timeout=timeout, transport=transport
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> AsyncJudges:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        body: Any = None,
        params: Optional[Mapping[str, Any]] = None,
        headers: Optional[Mapping[str, str]] = None,
        idempotent: bool = False,
    ) -> Any:
        retries = 0
        while True:
            try:
                response = await self._http.request(method, path, json=body, params=params, headers=headers)
            except httpx.TransportError as error:
                if retries < self.max_retries and _may_repeat(error, idempotent):
                    await _async_sleep(_retry_delay(retries, None))
                    retries += 1
                    continue
                raise APIConnectionError(_no_answer(error)) from error
            if retries < self.max_retries and _should_retry(response, idempotent):
                delay = _retry_delay(retries, response)
                await response.aclose()
                await _async_sleep(delay)
                retries += 1
                continue
            return _parse(response)

    async def create(
        self,
        *,
        name: str,
        instructions: str,
        labels: Sequence[str],
        examples: Iterable[Example] = (),
        mode: Optional[Mode] = None,
        max_cost_per_million: Optional[float] = None,
    ) -> Judge:
        """Make a judge. See Judges.create()."""
        body = _create_body(name, instructions, labels, examples, mode, max_cost_per_million)
        return Judge.of(await self._request("POST", "/v1/judges", body=body))

    async def get(self, judge_id: str) -> Judge:
        """Read a judge, with its status, calibration, quality and usage."""
        return Judge.of(await self._request("GET", _path(judge_id), idempotent=True))

    async def list(self, *, limit: int = 20, after: Optional[str] = None) -> AsyncIterator[Judge]:
        """Every judge of your organization, newest first. See Judges.list()."""
        while True:
            page = await self._request("GET", "/v1/judges", params=_list_params(limit, after), idempotent=True)
            data = page["data"]
            for item in data:
                yield Judge.of(item)
            if not page["has_more"] or not data:
                return
            after = data[-1]["id"]

    async def update(
        self,
        judge_id: str,
        *,
        name: Optional[str] = None,
        instructions: Optional[str] = None,
        labels: Optional[Sequence[str]] = None,
        mode: Optional[Mode] = None,
        max_cost_per_million: Optional[float] = None,
    ) -> Judge:
        """Rename a judge, give it new instructions or labels, or change its mode. See Judges.update()."""
        body = _update_body(name, instructions, labels, mode, max_cost_per_million)
        return Judge.of(await self._request("PATCH", _path(judge_id), body=body))

    async def delete(self, judge_id: str) -> None:
        """Delete a judge and every input stored for it."""
        await self._request("DELETE", _path(judge_id))

    async def decide(
        self,
        judge_id: str,
        inputs: Mapping[str, str],
        *,
        idempotency_key: Optional[str] = None,
        fallback: Optional[Callable[[Dict[str, str]], Union[str, Awaitable[str]]]] = None,
    ) -> Decision:
        """Get a decision as in Judges.decide(). The fallback may return a label or an awaitable.

        Synchronous callbacks run inline. Use an async callback for provider I/O.
        """
        payload = dict(inputs)
        decision = Decision.of(
            await self._request(
                "POST",
                _path(judge_id, "decisions"),
                body={"inputs": payload},
                headers={"Idempotency-Key": _idempotency_key(idempotency_key)},
                idempotent=True,
            )
        )
        if fallback is None or not decision.needs_fallback:
            return decision
        try:
            label = fallback(payload)
            if inspect.isawaitable(label):
                label = await label
            return _with_fallback(decision, label)
        except Exception as exc:
            raise FallbackError(decision) from exc

    async def decide_batch(self, judge_id: str, items: Iterable[Mapping[str, str]]) -> BatchResults:
        """Get the judge's labels for up to 100 inputs in one call. See Judges.decide_batch()."""
        body = _batch_body(items)
        return BatchResults.of(await self._request("POST", _path(judge_id, "decisions", "batch"), body=body))

    async def add_labels(self, judge_id: str, labels: Iterable[Label]) -> int:
        """Give the judge your labels, and return how many it took. See Judges.add_labels()."""
        return int((await self._request("POST", _path(judge_id, "labels"), body=_labels_body(labels)))["added"])

    async def calibrate(
        self,
        judge_id: str,
        inputs: Iterable[Mapping[str, str]] = (),
        *,
        examples: Iterable[Example] = (),
    ) -> Judge:
        """Submit up to 100 calibration inputs and examples. See Judges.calibrate()."""
        body = _calibrate_body(inputs, examples)
        return Judge.of(await self._request("POST", _path(judge_id, "calibrate"), body=body))
