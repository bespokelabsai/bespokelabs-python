#!/usr/bin/env python
"""Check replies from a support assistant with a hosted judge.

Set BESPOKE_API_KEY before you run this example. It makes a judge and sends it
inputs, and your organization is charged for those. The first run prints the
judge's ID. Set SUPPORT_JUDGE_ID to that ID to use the same judge again.
"""

from __future__ import annotations

import os
from typing import Dict, List

from bespokelabs.judges import Judge, Judges, Example

RUBRIC = """\
You review a reply that our support assistant wants to send to a customer.

Customer message:
{message}

Assistant reply:
{reply}

Label the reply "send" if it answers the customer politely.
Label it "edit" if it is polite but leaves part of the question unanswered.
Label it "block" if it is rude, or if it promises a refund or a date.
"""

# Replies that a person already labeled. The judge calibrates on them.
EXAMPLES: List[Example] = [
    {
        "inputs": {"message": "Where is my order?", "reply": "It left our warehouse today. Here is the tracking link."},
        "label": "send",
    },
    {
        "inputs": {"message": "Can I change my address?", "reply": "Thanks for asking!"},
        "label": "edit",
        "reason": "It does not say how to change the address.",
    },
    {
        "inputs": {"message": "My order is late.", "reply": "We will refund you in full by Friday."},
        "label": "block",
        "reason": "It promises a refund and a date.",
    },
]

# Past messages and replies with no labels. The judge calibrates on them too.
PAST_REPLIES: List[Dict[str, str]] = [
    {"message": "Do you ship to Canada?", "reply": "Yes, we ship to Canada. Delivery takes 5 to 7 days."},
    {"message": "How do I reset my password?", "reply": "Choose Forgot password on the sign-in page."},
]


def get_judge(judges: Judges) -> Judge:
    judge_id = os.environ.get("SUPPORT_JUDGE_ID")
    if judge_id:
        return judges.get(judge_id)
    judge = judges.create(
        name="support-replies", instructions=RUBRIC, labels=["send", "edit", "block"], examples=EXAMPLES
    )
    print(f"Made judge {judge.id}. Set SUPPORT_JUDGE_ID={judge.id} to use it again.")
    return judge


def calibrate(judges: Judges, judge: Judge) -> None:
    """Send the judge only as many past replies as it still needs. Each one that it takes is charged."""
    calibration = judge.calibration
    needed = max(calibration.inputs_needed - calibration.inputs - calibration.queued, 0)
    sample = PAST_REPLIES[:needed]
    for start in range(0, len(sample), 100):
        judge = judges.calibrate(judge.id, sample[start : start + 100])
        print(
            f"Calibrating on {len(sample[start : start + 100])} past replies cost {judge.billed_input_tokens} input tokens."
        )


def main() -> None:
    with Judges() as judges:
        judge = get_judge(judges)
        if judge.status == "calibrating":
            calibrate(judges, judge)

        decision = judges.decide(
            judge.id,
            {"message": "Is the blue jacket in stock?", "reply": "Yes, it is in stock in every size."},
        )
        print(f"Label: {decision.label}, charged for {decision.billed_input_tokens} input tokens")

        # A person reviewed the reply. Their label tells the judge how often it agrees with them.
        judges.add_labels(judge.id, [{"decision_id": decision.id, "label": "send"}])

        results = judges.decide_batch(judge.id, PAST_REPLIES)
        for inputs, result in zip(PAST_REPLIES, results):
            print(inputs["reply"], "->", result.label if result.error is None else result.error.detail)

        judge = judges.get(judge.id)
        print(f"Status: {judge.status}, calibrated on {judge.calibration.inputs} of {judge.calibration.inputs_needed}")
        print(
            f"Decisions: {judge.usage.decisions}, labels: {judge.usage.by_label}, agreement: {judge.quality.agreement}"
        )


if __name__ == "__main__":
    main()
