"""Request and response types for hosted judges."""

from __future__ import annotations

from typing import Any, Dict, List, Union, Mapping, Iterator, Optional, Sequence, cast, overload
from dataclasses import dataclass
from typing_extensions import Literal, Required, TypedDict, override

__all__ = [
    "Mode",
    "Example",
    "DecisionLabel",
    "Label",
    "Calibration",
    "Quality",
    "Usage",
    "Judge",
    "Decision",
    "BatchError",
    "BatchResult",
    "BatchResults",
]


Mode = Literal["normal", "low"]
"""A judge's mode. "normal" is the default. In "low" mode, more of the judge's decisions are fast, and its labels may
differ more often from a careful reading of the instructions. Low mode allows that on up to about 10% of inputs, and
normal mode on up to about 5%."""


class Example(TypedDict, total=False):
    """Inputs with the label that you know is right, and an optional reason."""

    inputs: Required[Mapping[str, str]]
    label: Required[str]
    reason: Optional[str]


class DecisionLabel(TypedDict, total=False):
    """Your label for one of the judge's decisions, and an optional reason."""

    decision_id: Required[str]
    label: Required[str]
    reason: Optional[str]


# A label for a past decision, or a new example.
Label = Union[DecisionLabel, Example]


@dataclass(frozen=True)
class Calibration:
    """How many inputs the judge has calibrated on, of about how many it needs before it is ready.

    `queued` counts the inputs that wait for the judge to calibrate on them, e.g., a new judge's examples, or the
    inputs of a `calibrate()` call. They are already paid for. So a judge still needs about
    `inputs_needed - inputs - queued` more.
    """

    inputs: int
    inputs_needed: int
    queued: int = 0


@dataclass(frozen=True)
class Quality:
    """How often the judge's labels match your labels.

    `agreement` is None until the judge has at least 20 labeled decisions to measure it on.
    """

    labeled: int
    measured_on: int
    agreement: Optional[float]


@dataclass(frozen=True)
class Usage:
    """The current version's decisions: how many, their input tokens, and how many got each label."""

    decisions: int
    input_tokens: int
    by_label: Dict[str, int]


@dataclass(frozen=True)
class Judge:
    id: str
    name: str
    # New instructions or labels make a new version, which calibrates again.
    version: int
    instructions: str
    # Each decision is charged for these tokens and for the tokens of its inputs.
    instructions_tokens: int
    labels: List[str]
    # The names of the inputs, from the {name} slots in the instructions.
    inputs: List[str]
    # "calibrating" or "ready". Decisions work in both. They are slower while the judge calibrates.
    status: str
    calibration: Calibration
    quality: Quality
    usage: Usage
    created_at: str
    updated_at: str
    # The input tokens that the call which returned this judge was charged for: the examples that a new judge
    # calibrates on, or the inputs and examples that a calibrate() call queued. 0 for other calls.
    billed_input_tokens: int = 0
    # The calibrations that the call which returned this judge started and was charged a fee for: 1 for a call
    # that made a judge, or that gave it new instructions or labels. 0 for other calls.
    billed_calibrations: int = 0
    # "normal" or "low". "normal" when the API sends no mode. It has the type that update() takes, so a
    # judge's mode can be passed back to update().
    mode: Mode = "normal"

    @classmethod
    def of(cls, data: Mapping[str, Any]) -> Judge:
        calibration = data["calibration"]
        quality = data["quality"]
        usage = data["usage"]
        return cls(
            id=data["id"],
            name=data["name"],
            version=data["version"],
            instructions=data["instructions"],
            instructions_tokens=data["instructions_tokens"],
            labels=list(data["labels"]),
            inputs=list(data["inputs"]),
            status=data["status"],
            calibration=Calibration(
                inputs=calibration["inputs"],
                inputs_needed=calibration["inputs_needed"],
                queued=calibration.get("queued", 0),
            ),
            quality=Quality(
                labeled=quality["labeled"],
                measured_on=quality["measured_on"],
                agreement=quality["agreement"],
            ),
            usage=Usage(
                decisions=usage["decisions"],
                input_tokens=usage["input_tokens"],
                by_label=dict(usage["by_label"]),
            ),
            created_at=data["created_at"],
            updated_at=data["updated_at"],
            billed_input_tokens=data.get("billed_input_tokens", 0),
            billed_calibrations=data.get("billed_calibrations", 0),
            mode=cast(Mode, data.get("mode", "normal")),
        )


@dataclass(frozen=True)
class Decision:
    id: str
    judge_id: str
    judge_version: int
    label: str
    # The decision's tokens: the tokens of the instructions and of the inputs.
    input_tokens: int
    created_at: str
    # What this call was charged for: input_tokens, or 0 when the call repeated an Idempotency-Key.
    billed_input_tokens: int = 0

    @classmethod
    def of(cls, data: Mapping[str, Any]) -> Decision:
        return cls(
            id=data["id"],
            judge_id=data["judge_id"],
            judge_version=data["judge_version"],
            label=data["label"],
            input_tokens=data["input_tokens"],
            created_at=data["created_at"],
            billed_input_tokens=data.get("billed_input_tokens", 0),
        )


@dataclass(frozen=True)
class BatchError:
    status: int
    detail: Any


@dataclass(frozen=True)
class BatchResult:
    """One item of a batch. It has a label, or an error. Only the items with a label are charged."""

    id: Optional[str]
    label: Optional[str]
    input_tokens: Optional[int]
    error: Optional[BatchError]

    @classmethod
    def of(cls, data: Mapping[str, Any]) -> BatchResult:
        error = data.get("error")
        return cls(
            id=data.get("id"),
            label=data.get("label"),
            input_tokens=data.get("input_tokens"),
            error=BatchError(status=error["status"], detail=error.get("detail")) if error else None,
        )


@dataclass(frozen=True)
class BatchResults(Sequence[BatchResult]):
    """The results of a batch, in the order of its items, and what the whole call was charged for.

    Iterate over it or index it like a list. `data` is the same results as a list.
    """

    data: List[BatchResult]
    billed_input_tokens: int = 0

    @overload
    def __getitem__(self, index: int) -> BatchResult: ...

    @overload
    def __getitem__(self, index: slice) -> Sequence[BatchResult]: ...

    @override
    def __getitem__(self, index: Union[int, slice]) -> Union[BatchResult, Sequence[BatchResult]]:
        return self.data[index]

    @override
    def __len__(self) -> int:
        return len(self.data)

    @override
    def __iter__(self) -> Iterator[BatchResult]:
        return iter(self.data)

    @classmethod
    def of(cls, data: Mapping[str, Any]) -> BatchResults:
        return cls(
            data=[BatchResult.of(item) for item in data["data"]],
            billed_input_tokens=data.get("billed_input_tokens", 0),
        )
