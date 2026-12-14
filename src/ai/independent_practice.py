"""Decide the next independent-practice step from one learner turn, without changing the lesson."""

from dataclasses import dataclass
from enum import Enum, auto

from src.ai.math_scoring import assess_method, declined_reasoning, score_answer

INDEPENDENT_PHASES = {"attempt", "reason", "clarify"}


class PracticeControl(Enum):
    END = auto()
    REPEAT_QUESTION = auto()
    ASK_FOR_METHOD = auto()


@dataclass(frozen=True)
class Answered:
    result: str


@dataclass(frozen=True)
class ClarifyMethod:
    status: str
    correction: str | None


@dataclass(frozen=True)
class CompletedMethod:
    status: str
    gap: str | None
    needs_review: bool


def practice_transition(
    phase: str, question: str, words: str, check: dict, result: str | None, previous_method: str | None,
) -> PracticeControl | Answered | ClarifyMethod | CompletedMethod:
    """Use normalized words for commands and the original utterance for its math and punctuation."""
    if phase not in INDEPENDENT_PHASES:
        raise ValueError(f"Independent practice cannot handle phase {phase!r}")
    if words in {"end the check", "back to the explanation", "leave practice"}:
        return PracticeControl.END
    if phase == "attempt":
        score = score_answer(question, check)
        if score is None:
            return PracticeControl.REPEAT_QUESTION
        return Answered("matched" if score else "revisit")
    if "?" in question or any(word in {"hint", "help", "repeat", "model", "replay", "explain"} for word in words.split()):
        return PracticeControl.ASK_FOR_METHOD

    evidence = assess_method(question, check)
    status = evidence.status
    if phase == "reason" and (evidence.correction or (status == "guessed_or_unclear" and not declined_reasoning(question))):
        return ClarifyMethod(status, evidence.correction)
    if phase == "clarify" and status == "guessed_or_unclear" and previous_method == "misconception":
        status = "misconception"
    return CompletedMethod(status, evidence.gap, result != "matched" or status != "valid")
