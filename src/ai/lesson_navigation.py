"""Choose a navigation action for one lesson turn before interpreting it as math."""

import re
from enum import Enum, auto
from typing import NamedTuple

from src.ai.independent_practice import INDEPENDENT_PHASES

NEW_PAGE = re.compile(r"(?:(?:can|could) you )?(?:please )?(?:read|scan|look at|switch to) "
                      r"(?:(?:my|the|a|this|another) )?(?:(?:new|next|different) )?(?:worksheet|page)(?: please)?")
_PAGE_CHANGE_WORDS = {"switch", "another", "different", "new", "next"}


class Navigation(Enum):
    READ_PAGE = auto()
    ACCEPT_PAGE = auto()
    PRACTISE_PAGE = auto()
    REJECT_PAGE = auto()
    PRACTISE = auto()
    REVIEW_EARLIER = auto()
    RECALL = auto()
    REPLAY = auto()
    STAY_IN_CHECK = auto()


class Example(NamedTuple):
    skill: str | None = None


_COMMANDS = {
    "start the example": Example(), "use the example": Example(),
    "ratio example": Example("ratio"), "equation example": Example("two_step"),
    "algebraic fraction example": Example("algebraic"),
    "my turn": Navigation.PRACTISE, "try another": Navigation.PRACTISE,
    "check my fractions": Navigation.PRACTISE, "independent practice": Navigation.PRACTISE,
    "review earlier practice": Navigation.REVIEW_EARLIER, "check what i remember": Navigation.RECALL,
    "explain again": Navigation.REPLAY, "show the model": Navigation.REPLAY,
    "replay the model": Navigation.REPLAY, "show the bar": Navigation.REPLAY,
}
_CONFIRM = {"yes", "yes please", "yes it is", "yes that s right", "that s right", "correct", "right"}


def navigation(phase: str, words: str) -> Navigation | Example | None:
    """None leaves the words available for independent scoring, page reading or a guided question."""
    if NEW_PAGE.fullmatch(words):
        if phase != "page" or not _PAGE_CHANGE_WORDS.isdisjoint(words.split()):
            return Navigation.READ_PAGE
        return None

    command = _COMMANDS.get(words)
    if phase in INDEPENDENT_PHASES:
        if phase == "clarify" and words in {"my turn", "try another", "review earlier practice", "check what i remember"}:
            return command
        return Navigation.STAY_IN_CHECK if command is not None else None

    if phase == "confirm":
        if isinstance(command, Example) or command is Navigation.REVIEW_EARLIER:
            return command
        if words in _CONFIRM:
            return Navigation.ACCEPT_PAGE
        if command in {Navigation.PRACTISE, Navigation.RECALL}:
            return Navigation.PRACTISE_PAGE
        return Navigation.REJECT_PAGE
    if command is Navigation.REPLAY and phase not in {"guided", "finished"}:
        return None
    return command
