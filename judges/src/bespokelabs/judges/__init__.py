"""Hosted judges at the Bespoke Labs API (/v1/judges).

A judge gets instructions and a list of labels, and gives one of the labels to each input that you send it:

    from bespokelabs.judges import Judges

    with Judges() as judges:  # Reads BESPOKE_API_KEY from the environment.
        judge = judges.create(
            name="replies",
            instructions="Label the reply 'send' if it answers the question, else 'edit'. Reply: {reply}",
            labels=["send", "edit"],
        )
        decision = judges.decide(judge.id, {"reply": "..."})
        print(decision.label)
"""

from ._types import (
    Mode as Mode,
    Judge as Judge,
    Label as Label,
    Usage as Usage,
    Example as Example,
    Quality as Quality,
    Decision as Decision,
    BatchError as BatchError,
    BatchResult as BatchResult,
    Calibration as Calibration,
    BatchResults as BatchResults,
    DecisionLabel as DecisionLabel,
)
from ._client import (
    Judges as Judges,
    APIError as APIError,
    AsyncJudges as AsyncJudges,
    FallbackError as FallbackError,
    APIConnectionError as APIConnectionError,
)
from ._version import __version__ as __version__

__all__ = [
    "__version__",
    "Judges",
    "AsyncJudges",
    "APIError",
    "FallbackError",
    "APIConnectionError",
    "Judge",
    "Mode",
    "Calibration",
    "Quality",
    "Usage",
    "Decision",
    "BatchResults",
    "BatchResult",
    "BatchError",
    "Example",
    "DecisionLabel",
    "Label",
]
