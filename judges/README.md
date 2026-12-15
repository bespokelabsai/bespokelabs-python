# Bespoke Labs Judges for Python

A judge labels inputs according to your instructions. The package includes
synchronous and asynchronous clients for Python 3.8 and newer.

## Installation

```sh
pip install --upgrade bespokelabs-judges
```

Set `BESPOKE_API_KEY` to your API key. To use a custom API endpoint, set
`BESPOKE_LABS_BASE_URL`.

If you used Judges through `bespokelabs-nimble==0.5.0`, use a fresh virtual
environment or upgrade Nimble to 0.6.0 or later **before** installing Judges.
Version 0.5.0 bundled the same files, so uninstalling it after installing Judges
can remove your Judges client. Your existing imports still work.

## Create a judge and label an input

```python
from bespokelabs.judges import Judges

with Judges() as judges:  # Reads BESPOKE_API_KEY from the environment.
    judge = judges.create(
        name="support-replies",
        instructions=(
            "Customer message: {message}\n"
            "Assistant reply: {reply}\n"
            'Label the reply "send" if it answers the customer, and "edit" if it does not.'
        ),
        labels=["send", "edit"],
    )
    decision = judges.decide(
        judge.id,
        {"message": "Where is my order?", "reply": "It ships tomorrow from our Austin warehouse."},
    )
    print(decision.label)
```

Name each input in the instructions in braces, e.g., `{reply}`. Each decision
gives a value for every input. Keep the judge's ID, `judge.id`, to use the judge
again later.

A new judge calibrates before it is ready, and `judge.status` is `"calibrating"`
until then. It answers every decision while it calibrates, but more slowly.
`judge.calibration` says how many inputs it has seen, and about how many it
needs. Decisions count toward them. To get a judge ready sooner, you can do
either of these:

- Pass `examples` to `create()`. Each example is inputs with the label that you
  know is right. With 20 examples or more, the judge holds about 30% of them back
  to measure how often it agrees with you.
- Send past inputs, with or without labels, to `calibrate()`, up to 100 in each call.

```python
judge = judges.get(judge.id)
calibration = judge.calibration
needed = max(calibration.inputs_needed - calibration.inputs - calibration.queued, 0)
judges.calibrate(judge.id, past_inputs[: min(needed, 100)])
```

Send your own labels for the judge's decisions with `add_labels()`. Labels are
free. Once 20 labeled decisions exist, `judge.quality.agreement` says how often
the judge's labels matched yours.

```python
judges.add_labels(
    judge.id, [{"decision_id": decision.id, "label": "edit", "reason": "It gives no date."}]
)
```

`decide_batch()` takes up to 100 inputs in one call. Each result has a label or
an error, in the order of the inputs. `update()` renames a judge, or gives it new
instructions or labels. New instructions or labels make a new version, which
calibrates again. `delete()` deletes a judge and the inputs stored for it.

### Modes

Each judge has a `mode`. The default is `"normal"`. In low
mode, more of the judge's decisions are fast, and its labels may differ more
often from a careful reading of the instructions. Low mode allows that on up to
about 10% of inputs, and normal mode on up to about 5%. Low mode suits
high-volume screening, where a few more differences are acceptable. Check it on
labeled examples of your own.

```python
judge = judges.create(
    name="spam-screen",
    instructions='Label the message "spam" or "ok". Message: {message}',
    labels=["spam", "ok"],
    mode="low",
)
judge = judges.update(judge.id, mode="normal")
```

A new mode keeps the judge's version and what it learned. The judge calibrates
again on about 200 of its next inputs, and `judge.status` is `"calibrating"`
until it is ready. During part of a calibration, the API refuses a new mode with
a 409 error. Try again a few minutes later.

### Quality and budget preferences

Use `mode="quality"` to prioritize label quality during calibration. Use
`mode="budget"` to target a particular estimated inference cost per million
input tokens. The default budget target is USD 0.60. The target is a planning
estimate. It neither caps spending nor changes API charges.

```python
judge = judges.create(
    name="review", instructions="Does {reply} answer the question?",
    labels=["yes", "no"], mode="quality",
)
judge = judges.update(judge.id, mode="budget", max_cost_per_million=0.60)
print(judge.mode, judge.max_cost_per_million)
```

Both clients accept the same options. A budget target must be finite and
positive. Updating only the target is allowed on an existing budget judge.
Changing the preference or target starts recalibration. Switching away from
budget clears the target.

### Billing

Each decision is charged for its input tokens, which are the tokens of the
judge's instructions and of the decision's inputs. Each input or example that a
judge calibrates on is charged in the same way. Making a judge, or giving it new
instructions or labels, also starts a calibration that is charged. Reading,
renaming, labeling and deleting are free, and a call that gets an error is not
charged. Each billed call says what it was charged for:

- `decision.billed_input_tokens` for `decide()`.
- `results.billed_input_tokens` for `decide_batch()`. Only the items with a label
  are charged.
- `judge.billed_input_tokens` and `judge.billed_calibrations` for `create()`,
  `update()` and `calibrate()`.

`judge.usage` counts the decisions of the judge's current version, their input
tokens, and how many got each label.

### Retries and errors

The client repeats a call up to `max_retries` times (3 by default) after a 429,
503 or 529 answer, or when it could not connect. The API gives those answers
before a call does any work, so a repeated call is not charged twice. The client
also repeats reads and decisions after a timeout, a 502 or a 504. It waits as
long as the API's `Retry-After` header asks, up to 60 seconds.

Each decision carries an `Idempotency-Key` header. A decision with a key that
was used before returns the first decision, and is not charged again. To make a
decision safe to repeat after your program restarts, pass your own key:

```python
decision = judges.decide(judge.id, inputs, idempotency_key=f"reply-{reply_id}")
```

Errors raise `bespokelabs.judges.APIError`, which has `status_code`, `detail`
and `request_id`. A call that got no answer, e.g., because it timed out, raises
`APIConnectionError`, a kind of `APIError` whose `status_code` is `None`.
Import both error classes from `bespokelabs.judges`.

```python
from bespokelabs.judges import APIError

try:
    judges.get("jdg_unknown")
except APIError as error:
    print(error.status_code, error.detail, error.request_id)
```

### Async usage of judges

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
