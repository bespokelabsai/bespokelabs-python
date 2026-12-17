# Bespoke Labs Judges for Python

A judge labels inputs according to your instructions. The package includes
synchronous and asynchronous clients for Python 3.8 and newer.

## Installation

```sh
pip install --upgrade bespokelabs-judges
```

PyPI version 0.1.0 lacks the routing fields, `fallback=`, and quality and budget
modes shown here. To try this checkout, run `pip install ./judges`.

Set `BESPOKE_API_KEY` to your API key. To use a custom API endpoint, set
`BESPOKE_LABS_BASE_URL`.

If you used Judges through `bespokelabs-nimble==0.5.0`, use a fresh virtual
environment or upgrade Nimble to 0.6.0 or later **before** installing Judges.
Version 0.5.0 bundled the same files, so uninstalling it after installing Judges
can remove your Judges client. Your existing imports still work.

## Create a judge and label an input

```python
from bespokelabs.judges import Judges

with Judges() as client:  # Reads BESPOKE_API_KEY from the environment.
    judge = client.create(
        name="support-replies",
        instructions=(
            "Customer message: {message}\n"
            "Assistant reply: {reply}\n"
            'Label the reply "send" if it answers the customer, and "edit" if it does not.'
        ),
        labels=["send", "edit"],
    )
    decision = client.decide(
        judge.id,
        {"message": "Where is my order?", "reply": "It ships tomorrow from our Austin warehouse."},
    )
    print(decision.label)
```

Name each input in braces, e.g., `{reply}`. Supply every named input when
calling `decide()`. Save `judge.id` to reuse the judge. Run the snippets below
that reference `client` inside an open `with Judges() as client:` block.

## Routing decisions

`decision.label` always contains the hosted prediction. You can keep it, send
the decision to a human, or call a model or jury you control. The SDK has no
default secondary model. A referral is a successful prediction.

- `needs_fallback` is the routing signal. Use it directly, without a score threshold.
- `confidence` is a routing score. It can be `0.0` or `None` and does not
  represent a calibrated probability that the label is correct.
- For older responses, missing `confidence` defaults to `None` and missing
  `needs_fallback` defaults to `False`. Only an explicit JSON `true` triggers a callback.

**A new or unvalidated judge can return a valid label, `confidence=None`, and
`needs_fallback=True` on every request.** If you opt in, your callback can run
on every decision. You pay any provider you call directly.

### Manual routing

With an existing `client`, `judge`, and input dictionary, decide locally what
to do. This example keeps the hosted label and records referrals for review.

```python
decision = client.decide(judge.id, inputs)
if decision.needs_fallback:
    print("Review requested", decision.id, decision.label, decision.confidence)
print(decision.label)
```

For batches, `decide_batch()` returns the same routing fields on successful
items. Both clients leave batch routing to you. Pair each item with its original
input in order and check errors first.

```python
items = [
    {"message": "Order status?", "reply": "Thanks!"},
    {"message": "When will it arrive?", "reply": "We guarantee delivery tomorrow."},
]
results = client.decide_batch(judge.id, items)
for inputs, item in zip(items, results):
    if item.error is not None:
        print("Failed", item.error.status, item.error.detail)
        continue
    if item.needs_fallback:
        print("Review requested", item.id, inputs)
    print(item.label)
```

### Optional local callback

Pass a function to `decide()` to select a local label on referrals. This
example uses the support judge above. Set `JUDGE_ID` to its ID and
`BESPOKE_API_KEY` to your API key.

```python
import os
from bespokelabs.judges import Judges


def review(inputs):
    return "edit" if "guarantee" in inputs["reply"].lower() else "send"


with Judges() as client:
    inputs = {"message": "When will it arrive?", "reply": "We guarantee delivery tomorrow."}
    decision = client.decide(os.environ["JUDGE_ID"], inputs, fallback=review)
    print(decision.final_label)
```

You can substitute your own provider wrapper, for example
`client.decide(judge.id, inputs, fallback=sonnet)`. The SDK calls
`sonnet(inputs)` with a copy of the input dictionary. Return one of the
judge's label strings. Validate provider output against `judge.labels` in
your wrapper. The SDK checks for a nonblank string and makes no extra request
to fetch the label set. `AsyncJudges.decide()` also accepts an async function
and awaits its result. Synchronous callbacks run inline.

- `decision.fallback_label` is the local result, or `None` when no callback ran.
  `decision.final_label` selects that result when present and otherwise uses
  `decision.label`. The original ID, label, routing fields and usage stay intact.
- The callback runs once per successful, flagged `decide()` call after HTTP
  retries. Hosted errors never invoke it. If it raises an exception or returns
  a blank or non-string label, catch `bespokelabs.judges.FallbackError`. Its
  `.decision` holds the hosted result and `.__cause__` holds the exception.
  The SDK does not retry the callback.
- Repeating `decide()` with the same idempotency key replays the hosted result
  and can call your provider again. For deduplication across calls, use manual
  routing and cache the local result by decision ID.
- Keep provider credentials in your wrapper. The hosted decision body is
  `{"inputs": inputs}`. The SDK never submits the callable, local verdict or
  model feedback. Track the provider and model separately
  from human labels if you record feedback.

Run [the offline example](https://github.com/bespokelabsai/bespokelabs-python/blob/main/judges/examples/local_fallback.py)
with `python judges/examples/local_fallback.py` from the checkout. It demonstrates
manual routing and both callback styles with a mock transport and no credentials.

## Calibration and labels

Live predictions and local fallback do not train the judge. To submit
calibration data, pass examples when creating a judge or use `calibrate()`
with past inputs or labeled examples. Use `get()` to inspect progress.
Submit human feedback separately with `add_labels()`.

```python
judge = client.get(judge.id)
print(judge.status, judge.calibration)
client.add_labels(judge.id, [{"decision_id": decision.id, "label": "edit", "reason": "Promises a date."}])
```

## Modes

The default mode is `"normal"`. You can also choose `"low"`, `"quality"` or
`"budget"`. Mode preferences and local callbacks are independent.

```python
judge = client.create(
    name="spam-screen",
    instructions='Label the message "spam" or "ok". Message: {message}',
    labels=["spam", "ok"],
    mode="low",
)
judge = client.update(judge.id, mode="normal")
```

### Quality and budget preferences

Use `mode="quality"` to prioritize label quality during calibration. Use
`mode="budget"` to target a particular estimated inference cost per million
input tokens. The target is a planning estimate in USD. Spending can exceed it.

```python
judge = client.create(
    name="review", instructions="Does {reply} answer the question?",
    labels=["yes", "no"], mode="quality",
)
judge = client.update(judge.id, mode="budget", max_cost_per_million=0.60)
print(judge.mode, judge.max_cost_per_million)
```

Both clients accept the same options. A budget target must be finite and
positive. Updating only the target is allowed on an existing budget judge.
Switching away from budget clears the target.

## Hosted usage

The API reports usage in `decision.billed_input_tokens` for a single decision,
`results.billed_input_tokens` for a batch, and `judge.billed_input_tokens` and
`judge.billed_calibrations` for judge operations. Local provider calls are
separate. Using a callback does not submit another hosted decision.

## Retries and errors

The client repeats a call up to `max_retries` times (3 by default) after a 429,
503 or 529 answer, or when it could not connect. The API gives those answers
before a call does any work, so a repeated call is not charged twice. The client
also repeats reads and decisions after a timeout, a 502 or a 504. It waits as
long as the API's `Retry-After` header asks, up to 60 seconds.

Each decision carries an `Idempotency-Key` header. A decision with a key that
was used before returns the first decision, and is not charged again. To make a
decision safe to repeat after your program restarts, pass your own key:

```python
decision = client.decide(judge.id, inputs, idempotency_key=f"reply-{reply_id}")
```

Errors raise `bespokelabs.judges.APIError`, which has `status_code`, `detail`
and `request_id`. A call that got no answer, e.g., because it timed out, raises
`APIConnectionError`, a kind of `APIError` whose `status_code` is `None`.
Import both error classes from `bespokelabs.judges`.

```python
from bespokelabs.judges import APIError

try:
    client.get("jdg_unknown")
except APIError as error:
    print(error.status_code, error.detail, error.request_id)
```

## Async usage of judges

`AsyncJudges` has the same methods. `list()` returns an async iterator.

```python
import asyncio

from bespokelabs.judges import AsyncJudges


async def main() -> None:
    async with AsyncJudges() as judges:
        async for judge in judges.list():
            print(judge.id, judge.name, judge.status)


asyncio.run(main())
```

Both clients take `api_key`, `base_url`, `timeout` (300 seconds by default),
`max_retries` and an httpx `transport`. See [the judges example](https://github.com/bespokelabsai/bespokelabs-python/blob/main/judges/examples/judges.py)
for a complete program.
