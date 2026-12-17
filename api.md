# Minicheck

## Factcheck

Types:

```python
from bespokelabs.nimble.types.minicheck import FactcheckCreateResponse
```

Methods:

- <code title="post /v0/minicheck/factcheck">client.minicheck.factcheck.<a href="./src/bespokelabs/nimble/resources/minicheck/factcheck.py">create</a>(\*\*<a href="src/bespokelabs/nimble/types/minicheck/factcheck_create_params.py">params</a>) -> <a href="./src/bespokelabs/nimble/types/minicheck/factcheck_create_response.py">FactcheckCreateResponse</a></code>

# Nimble

Types:

```python
from bespokelabs.nimble.types.nimble import (
    NoulQuestion, ChoiceQuestion, ScoreQuestion,
    NoulAnswer, ChoiceAnswer, ScoreAnswer, SystemOneResponse,
)
```

Methods:

- `client.system_one(state=..., questions=..., model="nimble-latest") -> SystemOneResponse`
- `await async_client.system_one(state=..., questions=..., model="nimble-latest") -> SystemOneResponse`

Both call `POST /v1/nimble/systemone` and accept `extra_headers`, `extra_query`, `extra_body`,
and `timeout`. Raw-response and streaming-response variants follow the standard SDK interface.

## Direct clients

```python
from bespokelabs import nimble
from bespokelabs.nimble import Nimble, AsyncNimble
from bespokelabs.nimble.types import Effort, FactcheckResult, FactcheckResponse
```

- `nimble.Nimble()` and `nimble.AsyncNimble()` expose `system_one` directly.
- `client.factcheck(context=..., claims=[...], effort="medium") -> FactcheckResponse`
- `await async_client.factcheck(context=..., claims=[...], effort="medium") -> FactcheckResponse`

Fact checking sends 1–64 claims with shared context in one request. `results` contains `claim` and `support_prob` for
each input, in input order. The response includes model, usage, and request ID.
All three efforts (`low`, `medium`, `high`) call `/v1/nimble/factcheck`.
`split_claims=True` checks sentences separately and returns the lowest score for
each original claim. This method accepts `extra_headers`, `extra_query`, and
`timeout`; the effort selects the model. Results include the selected effort,
billable input usage, support decisions, and available escalation metadata.

`BespokeLabs` / `AsyncBespokeLabs` and `Client` / `AsyncClient` are compatibility
aliases. The nested `client.nimble.system_one` interface remains available.

# Judges

Install `bespokelabs-judges` to use `bespokelabs.judges`. It uses the same
`BESPOKE_API_KEY` and `BESPOKE_LABS_BASE_URL` environment variables as the Nimble client.

Types:

```python
from bespokelabs.judges import (
    Judge,
    Mode,
    Calibration,
    Quality,
    Usage,
    Decision,
    BatchResults,
    BatchResult,
    BatchError,
    FallbackError,
    Example,
    DecisionLabel,
    Label,
    APIError,
    APIConnectionError,
)
```

Clients:

```python
from bespokelabs.judges import Judges, AsyncJudges
```

Methods:

- <code title="post /v1/judges">judges.<a href="./judges/src/bespokelabs/judges/_client.py">create</a>(name=..., instructions=..., labels=[...], examples=[...], mode=None, max_cost_per_million=None) -> Judge</code>
- <code title="get /v1/judges">judges.<a href="./judges/src/bespokelabs/judges/_client.py">list</a>(limit=20, after=None) -> Iterator[Judge]</code>
- <code title="get /v1/judges/{judge_id}">judges.<a href="./judges/src/bespokelabs/judges/_client.py">get</a>(judge_id) -> Judge</code>
- <code title="patch /v1/judges/{judge_id}">judges.<a href="./judges/src/bespokelabs/judges/_client.py">update</a>(judge_id, name=None, instructions=None, labels=None, mode=None, max_cost_per_million=None) -> Judge</code>
- <code title="delete /v1/judges/{judge_id}">judges.<a href="./judges/src/bespokelabs/judges/_client.py">delete</a>(judge_id) -> None</code>
- <code title="post /v1/judges/{judge_id}/decisions">judges.<a href="./judges/src/bespokelabs/judges/_client.py">decide</a>(judge_id, inputs, idempotency_key=None, fallback=None) -> Decision</code>
- <code title="post /v1/judges/{judge_id}/decisions/batch">judges.<a href="./judges/src/bespokelabs/judges/_client.py">decide_batch</a>(judge_id, items) -> BatchResults</code>
- <code title="post /v1/judges/{judge_id}/labels">judges.<a href="./judges/src/bespokelabs/judges/_client.py">add_labels</a>(judge_id, labels) -> int</code>
- <code title="post /v1/judges/{judge_id}/calibrate">judges.<a href="./judges/src/bespokelabs/judges/_client.py">calibrate</a>(judge_id, inputs=[...], examples=[...]) -> Judge</code>

`AsyncJudges` has the same methods, which you await. Its `list()` returns an async iterator.

### Decision routing

`Decision.label` is the hosted label. `Decision` and successful `BatchResult` items
include `confidence: Optional[float]` (a routing score, default `None`) and
`needs_fallback: bool` (default `False`). Check `BatchResult.error` first.
Batch routing is manual. Use the flag directly even when the score is missing.
An unvalidated judge can flag every decision.

Only single decisions accept `fallback(inputs) -> str`. `AsyncJudges` also
accepts a callback returning an awaitable label. A flagged success invokes
the local function once after HTTP retries. A separate call can invoke it
again even when the hosted idempotency key is reused. `Decision.fallback_label`
holds the optional override and `Decision.final_label` selects the override
or hosted label. `FallbackError.decision` preserves the prediction if the
callback fails. See [routing examples](judges/README.md#routing-decisions).

### API limits

- A judge has 2 to 20 labels, and its instructions have 1 to 20 inputs, each named in braces, e.g., `{reply}`.
- `create()` takes up to 1,000 examples. `add_labels()` takes up to 1,000 labels.
- `decide_batch()` takes 1 to 100 items. `calibrate()` takes 1 to 100 inputs and examples in all.
- `list()` asks for 1 to 100 judges at a time.
- `mode` accepts `"normal"`, `"low"`, `"quality"` and `"budget"`. Only budget mode accepts a finite, positive `max_cost_per_million`.
