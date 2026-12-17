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


Mode = Literal["normal", "low", "quality", "budget"]
"""Routing preference. The default is normal. Budget accepts a cost target."""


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
    """Progress reported by the API for explicit calibration inputs and examples."""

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
    # A successful decision can still request fallback regardless of this status.
    status: str
    calibration: Calibration
    quality: Quality
    usage: Usage
    created_at: str
    updated_at: str
    # Hosted usage reported for this call.
    billed_input_tokens: int = 0
    billed_calibrations: int = 0
    # "normal" when the API sends no mode. It has the type that update() takes, so a
    # judge's mode can be passed back to update().
    mode: Mode = "normal"
    max_cost_per_million: Optional[float] = None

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
            max_cost_per_million=data.get("max_cost_per_million"),
        )


@dataclass(frozen=True)
class Decision:
    """A hosted prediction. Local fallback never changes its label, ID, routing fields or usage."""

    id: str
    judge_id: str
    judge_version: int
    label: str
    # The decision's tokens: the tokens of the instructions and of the inputs.
    input_tokens: int
    created_at: str
    # What this call was charged for: input_tokens, or 0 when the call repeated an Idempotency-Key.
    billed_input_tokens: int = 0

    # A routing score, not a probability of correctness. Only an explicit true flag requests fallback.
    confidence: Optional[float] = None
    needs_fallback: bool = False
    fallback_label: Optional[str] = None

    @property
    def final_label(self) -> str:
        """Use the local label when a callback ran, otherwise the hosted label."""
        return self.label if self.fallback_label is None else self.fallback_label

    @classmethod
    def of(cls, data: Mapping[str, Any]) -> Decision:
        label = data.get("label")
        if data.get("error") is not None or not isinstance(label, str) or not label.strip():
            raise ValueError("Expected a successful hosted decision with a label")
        return cls(
            id=data["id"],
            judge_id=data["judge_id"],
            judge_version=data["judge_version"],
            label=label,
            input_tokens=data["input_tokens"],
            created_at=data["created_at"],
            billed_input_tokens=data.get("billed_input_tokens", 0),
            confidence=data.get("confidence"),
            needs_fallback=data.get("needs_fallback") is True,
        )


@dataclass(frozen=True)
class BatchError:
    status: int
    detail: Any


@dataclass(frozen=True)
class BatchResult:
    """Check error first. Only successful items carry routing information."""

    id: Optional[str]
    label: Optional[str]
    input_tokens: Optional[int]
    error: Optional[BatchError]
    confidence: Optional[float] = None
    needs_fallback: bool = False

    @classmethod
    def of(cls, data: Mapping[str, Any]) -> BatchResult:
        error = data.get("error")
        if error is not None:
            return cls(
                id=data.get("id"),
                label=None,
                input_tokens=data.get("input_tokens"),
                error=BatchError(status=error["status"], detail=error.get("detail")),
            )
        return cls(
            id=data.get("id"),
            label=data.get("label"),
            input_tokens=data.get("input_tokens"),
            error=None,
            confidence=data.get("confidence"),
            needs_fallback=data.get("needs_fallback") is True,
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
