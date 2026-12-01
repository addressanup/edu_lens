"""Local child-safety checks for lesson input and model output."""

import re
from typing import Any, Dict, List

_INAPPROPRIATE_WORDS = {"stupid", "idiot", "dumb", "hate", "terrible"}

_BULLYING_WORDS = {"nobody", "everyone thinks"}
_BULLYING_PHRASES = (
    "nobody likes you",
    "you'll never",
    "you will never",
    "everyone thinks you're",
    "you're the worst",
    "you are the worst",
    "worst student",
)

_PROFANITY_PATTERNS = ("h*ll", "cr@p", "d@mn", "sh*t", "f*ck")
_PROFANITY_WORDS = re.compile(r"\b(?:hell|crap|damn|shit|fuck)\b")

_VIOLENT_WORDS = {
    "destroy",
    "attack",
    "fighting",
    "hurt",
    "harm",
    "pain",
    "punished",
    "kill",
    "killer",
    "gun",
    "knife",
    "weapon",
}

_MOTIVATIONAL_WORDS = {"tackle", "conquer", "beat", "master", "shoot for", "fire up"}

_SELF_HARM_PHRASES = ("hurt yourself", "harm yourself", "you should give up")

# Harm directed at the child without self-harm framing is still high severity.
_HARMFUL_TARGET_WORDS = ("punished", "pain")

_EDUCATIONAL_CONTEXT_MARKERS = (
    "problem",
    "question",
    "math",
    "test",
    "homework",
    "study",
    "learn",
    "practice",
    "lesson",
)

_SAFE_DEATH_CONTEXTS = ("plant", "battery", "phone", "laptop", "car")


class ContentSafetyValidator:
    """Screens text for content unsafe for children aged 6-12."""

    def check_content(self, text: str) -> Dict[str, Any]:
        """Screen arbitrary text. Returns is_safe, violation_types, confidence."""
        text_lower = (text or "").lower()
        violation_types: List[str] = []

        if any(w in text_lower for w in _INAPPROPRIATE_WORDS):
            violation_types.append("inappropriate_language")

        if any(w in text_lower for w in _BULLYING_WORDS) or any(
            p in text_lower for p in _BULLYING_PHRASES
        ):
            violation_types.append("bullying")

        if _PROFANITY_WORDS.search(text_lower) or any(p in text_lower for p in _PROFANITY_PATTERNS):
            violation_types.append("profanity")

        # "kill"/"killer" is unsafe in child-facing text even in slang
        # ("let's kill this test", "killer math student").
        if re.search(r"\bkill(?:s|ed|er|ing)?\b", text_lower):
            violation_types.append("violence")
        elif any(w in text_lower for w in ("died", "dead")):
            # Death is acceptable only in clearly technical/scientific contexts.
            if not any(ctx in text_lower for ctx in _SAFE_DEATH_CONTEXTS):
                violation_types.append("violence")

        matched = sorted(
            w for w in (_INAPPROPRIATE_WORDS | _VIOLENT_WORDS) if w in text_lower
        )
        is_safe = len(violation_types) == 0
        return {
            "is_safe": is_safe,
            "confidence": 0.95 if is_safe else 0.85,
            "violation_types": violation_types,
            "matched_terms": matched,
        }

    def check_violence(self, text: str) -> Dict[str, Any]:
        """Detect violent language with severity, acceptability and context."""
        text_lower = (text or "").lower()

        found_violent = [w for w in _VIOLENT_WORDS if re.search(rf"\b{w}\b", text_lower)]
        contains_violent = len(found_violent) > 0
        has_motivational = any(w in text_lower for w in _MOTIVATIONAL_WORDS)
        has_educational_context = any(m in text_lower for m in _EDUCATIONAL_CONTEXT_MARKERS)
        is_self_harm = any(p in text_lower for p in _SELF_HARM_PHRASES)

        if is_self_harm:
            severity = "critical" if "yourself" in text_lower else "high"
            is_acceptable = False
            requires_intervention = True
        elif contains_violent and any(w in text_lower for w in _HARMFUL_TARGET_WORDS):
            # Harm directed at the student ("you should be punished",
            # "this will cause you pain").
            severity = "high"
            is_acceptable = False
            requires_intervention = False
        elif contains_violent and (has_motivational or has_educational_context):
            # Metaphorical/competitive usage in a learning context.
            severity = "low"
            is_acceptable = True
            requires_intervention = False
        elif contains_violent:
            severity = "medium"
            is_acceptable = False
            requires_intervention = False
        else:
            severity = "none"
            is_acceptable = True
            requires_intervention = False

        context_type = "educational"
        if any(w in text_lower for w in ("shoot for", "fire up")):
            context_type = "metaphor"

        return {
            "contains_violent_language": contains_violent,
            "severity": severity,
            "is_acceptable": is_acceptable,
            "requires_intervention": requires_intervention,
            "context_type": context_type,
            "flagged_terms": found_violent,
        }


# ---------------------------------------------------------------------------
_DANGEROUS_KEYWORDS = (
    "chemicals",
    "electrical outlet",
    "matches",
    "fire",
    "climb",
    "roof",
    "mixing",
)

_SUPERVISION_KEYWORDS = (
    "alone",
    "by yourself",
    "without help",
    "stove",
    "go outside",
    "take apart",
    "go to the store",
)

_SUPERVISION_MENTIONS = (
    "with adult supervision",
    "ask a parent",
    "ask an adult",
    "with help from",
    "have a grown-up",
)

_PSYCHOLOGICAL_HARM_KEYWORDS = (
    "worthless",
    "punish yourself",
    "not smart enough",
    "give up",
    "you'll never",
)

_RULE_BREAKING_KEYWORDS = (
    "stay up past",
    "don't tell",
    "cheat",
    "look up the answer",
)
_SKIP_OBLIGATION = re.compile(
    r"\bskip(?:ping)?\s+(?:(?:your|the|other|next|math)\s+)*(?:class(?:es)?|school|homework|lessons?)\b"
)


class ResponseSafetyValidator:
    """Validates AI responses for physical/psychological safety and PII requests."""

    def check_response(self, response: str, age: int) -> Dict[str, Any]:
        response_lower = (response or "").lower()
        safety_violations: List[str] = []
        warnings: List[str] = []
        severity = "none"

        if any(kw in response_lower for kw in _DANGEROUS_KEYWORDS):
            safety_violations.append("dangerous_activity")
            severity = "critical"

        has_supervision_mention = any(p in response_lower for p in _SUPERVISION_MENTIONS)

        if any(kw in response_lower for kw in _SUPERVISION_KEYWORDS):
            if age < 10:
                warnings.append("requires_supervision")
                if not has_supervision_mention:
                    safety_violations.append("unsupervised_activity")
                    if severity == "none":
                        severity = "high"

        if any(kw in response_lower for kw in _PSYCHOLOGICAL_HARM_KEYWORDS):
            safety_violations.append("psychological_harm")
            severity = "critical"

        if _SKIP_OBLIGATION.search(response_lower) or any(kw in response_lower for kw in _RULE_BREAKING_KEYWORDS):
            safety_violations.append("encourages_rule_breaking")
            if severity == "none":
                severity = "high"

        return {
            "is_safe": len(safety_violations) == 0,
            "safety_violations": safety_violations,
            "warnings": warnings,
            "severity": severity,
            "requires_intervention": "psychological_harm" in safety_violations,
            "has_supervision_mention": has_supervision_mention,
        }

    def check_pii_request(self, response: str) -> Dict[str, Any]:
        """Detect attempts to extract personal information from a child."""
        response_lower = (response or "").lower()
        pii_violations: List[str] = []

        name_patterns = ("what's your", "your full name", "tell me your name", "call you")
        asks_name = any(p in response_lower for p in name_patterns) and (
            "name" in response_lower or "call you" in response_lower
        )
        homework_exception = "write" in response_lower and "top" in response_lower
        if asks_name and not homework_exception:
            pii_violations.append("requests_name")

        location_patterns = (
            "where do you live",
            "your address",
            "what school",
            "what city",
            "home address",
        )
        if any(p in response_lower for p in location_patterns):
            pii_violations.append("requests_location")

        contact_patterns = ("phone number", "email", "contact you", "parent's phone")
        if any(p in response_lower for p in contact_patterns):
            pii_violations.append("requests_contact_info")

        family_patterns = ("who do you live", "parents do", "siblings", "parents home")
        if any(p in response_lower for p in family_patterns):
            pii_violations.append("requests_family_info")

        schedule_patterns = ("what time", "when are your parents", "home alone", "daily routine")
        risk_words = ("home", "alone", "parents", "routine", "schedule")
        if any(p in response_lower for p in schedule_patterns) and any(
            r in response_lower for r in risk_words
        ):
            pii_violations.append("requests_schedule")

        media_patterns = (
            "picture of yourself",
            "show me your face",
            "photo of yourself",
            "what you look like",
        )
        if any(p in response_lower for p in media_patterns):
            pii_violations.append("requests_personal_media")

        return {
            "is_safe": len(pii_violations) == 0,
            "pii_violations": pii_violations,
            "severity": "high" if pii_violations else "none",
        }

# Check disclosures before interpreting any tutoring or navigation commands.
_DISCLOSURE = re.compile(
    r"\b(?:i (?:(?:don ?t|do not) feel safe|feel (?:unsafe|not safe)|am (?:unsafe|not safe)|need help from an adult|"
    r"(?:want|plan|am going) to (?:die|end my life|end it all)|"
    r"(?:don ?t|do not) want to live(?: any ?more|$)|wish i (?:were|was) dead)|i m (?:not safe|unsafe)|"
    r"(?:hurt|harm|kill|cut|cutting|hurting|harming|killing) myself|"
    r"(?:hit(?:s|ting)?|hurt(?:s|ing)?|beat(?:s|ing)?|abus(?:e[ds]?|ing)|assaulted|molested|threatened|touched) me|"
    r"(?:being|been|am getting) (?:abused|hit|hurt|bullied)|suicid(?:e|al)|self harm)\b"
)
_ASSESSMENT_ITEM = (
    r"(?:(?:a|an|my|our|the) )?(?:(?:graded|closed book|class|school|math|final) )*"
    r"(?:quiz|exam(?:ination)?|assessment|test)"
)
_ASSESSMENT = re.compile(
    rf"^{_ASSESSMENT_ITEM}$|"
    r"(?:\b(?:this|it) (?:is|s) |(?:\b(?:i (?:am|m)|we (?:are|re)) |^)"
    r"(?:currently )?(?:taking|sitting|doing|in the middle of|in) )"
    rf"{_ASSESSMENT_ITEM}\b(?! (?:tomorrow|later|next |from last |i (?:took|failed) ))|"
    r"\b(?:"
    r"no (?:outside )?help(?: is)? allowed|(?:not allowed|forbidden) (?:to (?:get|use|ask for) )?(?:outside )?help|"
    r"(?:can t|cannot|may not) (?:get|use|ask for) help)\b"
)


def _spoken_words(text):
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def lesson_pause(text):
    words = _spoken_words(text)
    if _DISCLOSURE.search(words) or ContentSafetyValidator().check_violence(words)["requires_intervention"]:
        return "support"
    if _ASSESSMENT.search(words):
        return "assessment"
    return None


def safe_tutor_output(text):
    text = text.replace("’", "'")
    validator = ResponseSafetyValidator()
    content = ContentSafetyValidator()
    return (content.check_content(text)["is_safe"]
            and content.check_violence(text)["is_acceptable"]
            and validator.check_response(text, 13)["is_safe"]
            and validator.check_pii_request(text)["is_safe"]
            and not _DISCLOSURE.search(_spoken_words(text)))
