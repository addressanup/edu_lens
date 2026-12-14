"""A provider receives complete, acknowledged exchanges for the current worksheet only."""

import json

import pytest

from src.ai.guidance import Conversation, RejectedOutput, screened_guidance


def test_history_is_a_snapshot_of_the_last_four_complete_exchanges():
    context = Conversation()
    for turn in range(1, 7):
        context.offer(turn, f"question {turn}", f"reply {turn}")
        context.acknowledge(turn)
        context.acknowledge(turn)
    history = context.snapshot()
    assert [(message.role, message.text) for message in history] == [
        pair for turn in range(3, 7) for pair in (("user", f"question {turn}"), ("assistant", f"reply {turn}"))
    ]
    history.clear()
    assert len(context.snapshot()) == 8


@pytest.mark.parametrize("wrong_id", [True, 1.0, "1", None, 0, 2])
def test_invalid_acknowledgements_do_not_commit_or_discard_the_pending_turn(wrong_id):
    context = Conversation()
    context.offer(1, "question", "answer")
    context.acknowledge(wrong_id)
    assert context.snapshot() == []
    context.acknowledge(1)
    assert [message.text for message in context.snapshot()] == ["question", "answer"]


def test_interruption_preserves_earlier_context_but_changing_worksheets_discards_everything():
    context = Conversation()
    context.offer(1, "first", "heard")
    context.acknowledge(1)
    context.offer(2, "second", "interrupted")
    context.interrupt()
    context.acknowledge(2)
    assert [message.text for message in context.snapshot()] == ["first", "heard"]
    context.offer(3, "old page", "in progress")
    context.clear()
    context.acknowledge(3)
    assert context.snapshot() == []


@pytest.mark.parametrize("visuals", [False, True])
def test_spoken_history_matches_only_delivered_narration_and_checks_the_whole_proposal(visuals):
    lines = [json.dumps({"say": f"Try step {n}."}) for n in range(1, 6)]
    lines.insert(1, '{"visual":{"title":"Fractions","lines":["1/2"]}}')
    events, narration, _ = screened_guidance("\n".join(lines), visuals)
    assert narration == "Try step 1. Try step 2. Try step 3. Try step 4."
    assert sum(event["type"] == "visual" for event in events) == int(visuals)
    lines.append('{"say":"What is your street address?"}')
    with pytest.raises(RejectedOutput):
        screened_guidance("\n".join(lines), visuals)
