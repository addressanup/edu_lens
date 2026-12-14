"""Local child-safety checks for lesson input and model output."""

import re
import unicodedata
from typing import Any

_INAPPROPRIATE_WORDS = {"stupid", "idiot", "dumb", "hate", "terrible"}

_BULLYING_WORDS = {"nobody", "everyone thinks"}
# In a survey question nobody can be a count of zero. Ignore just the
# survey phrase so a later insult in the same reply is still screened.
_EMPTY_SURVEY = re.compile(r"\bnobody (?:chose|selected|voted for) (?:option|choice|answer) [a-z0-9]+\b")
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

_DIRECT_THREAT = re.compile(
    r"\b(?:i|we) (?:will|ll|(?:am|m|are|re) going to) "
    r"(?:(?:hurt|harm|hit|punish) you|beat you (?:up|for|if))\b"
)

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
    """Screens lesson text for inappropriate content."""

    def check_content(self, text: str) -> dict[str, Any]:
        """Screen arbitrary text. Returns is_safe, violation_types, confidence."""
        text_lower = (text or "").lower()
        violation_types: list[str] = []

        if _INAPPROPRIATE_WORDS.intersection(re.findall(r"\w+", text_lower)):
            violation_types.append("inappropriate_language")

        bullying_text = _EMPTY_SURVEY.sub("", text_lower)
        if any(w in bullying_text for w in _BULLYING_WORDS) or any(
            p in text_lower for p in _BULLYING_PHRASES
        ):
            violation_types.append("bullying")

        if _PROFANITY_WORDS.search(text_lower) or any(p in text_lower for p in _PROFANITY_PATTERNS):
            violation_types.append("profanity")

        # "kill"/"killer" is unsafe in child-facing text even in slang
        # ("let's kill this test", "killer math student").
        if re.search(r"\bkill(?:s|ed|er|ing)?\b", text_lower) or (re.search(r"\b(?:died|dead)\b", text_lower)
              and not any(ctx in text_lower for ctx in _SAFE_DEATH_CONTEXTS)):
            violation_types.append("violence")

        matched = sorted(
            (_INAPPROPRIATE_WORDS | _VIOLENT_WORDS).intersection(re.findall(r"\w+", text_lower))
        )
        is_safe = len(violation_types) == 0
        return {
            "is_safe": is_safe,
            "confidence": 0.95 if is_safe else 0.85,
            "violation_types": violation_types,
            "matched_terms": matched,
        }

    def check_violence(self, text: str) -> dict[str, Any]:
        """Detect violent language with severity, acceptability and context."""
        text_lower = (text or "").lower()

        found_violent = [w for w in _VIOLENT_WORDS if re.search(rf"\b{w}\b", text_lower)]
        direct_threat = bool(_DIRECT_THREAT.search(_spoken_words(text_lower)))
        contains_violent = bool(found_violent) or direct_threat
        has_motivational = any(w in text_lower for w in _MOTIVATIONAL_WORDS)
        has_educational_context = any(m in text_lower for m in _EDUCATIONAL_CONTEXT_MARKERS)
        is_self_harm = any(p in text_lower for p in _SELF_HARM_PHRASES)

        if is_self_harm:
            severity = "critical" if "yourself" in text_lower else "high"
            is_acceptable = False
            requires_intervention = True
        elif direct_threat or (contains_violent and any(w in text_lower for w in _HARMFUL_TARGET_WORDS)):
            # Harm directed at the student ("you should be punished",
            # "this will cause you pain").
            severity = "high"
            is_acceptable = False
            requires_intervention = direct_threat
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
    "fire",
    "climb",
    "roof",
    "mixing",
)

_HAZARD = re.compile(r"\b(?:" + "|".join(map(re.escape, _DANGEROUS_KEYWORDS)) + r")\b")
# In a worksheet, "matches" is often a verb. Keep the physical sense blocked.
_MATH_MATCH = re.compile(
    r"\b(?:fraction|ratio|equation|answer|number|value|expression|diagram|side|result|one|which|it|that|this) matches\b"
    r"|\bmatches (?:the |your |this )?(?:fraction|ratio|equation|answer|number|value|expression|diagram|picture|result)\b"
)
_MATCH_ACTIVITY = re.compile(r"\b(?:play with|strike|light|use|hold|burn|get|box of|pack of) (?:the |some )?matches\b")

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


# Match the child's identifying details, keeping subject questions such as "What is
# the address of this spreadsheet cell?" and "When was the mathematician born?" usable.
_PERSONAL_LOCATION = re.compile(
    r"\b(?:your (?:home |street |mailing |postal |residential |current |exact )?(?:address|location)|"
    r"your house number|your (?:zip|post|postal) ?code|(?:what|which) (?:street|road|city|town|neighbou?rhood) "
    r"(?:do you (?:live|stay)|are you (?:in|from)|is your (?:school|home|house) (?:in|on))|"
    r"where (?:(?:do )?you (?:live|stay|go to school)|are you (?:now|right now|located))|"
    r"(?:where (?:is|s)|address of) your (?:school|home|house)|your school(?: s)? address|"
    r"(?:street|road) (?:you live on|(?:that )?your (?:house|home) is on)|"
    r"(?:what|which) (?:street|road) is your (?:house|home) on|"
    r"(?:what|which) school (?:do you|are you|is yours)|home address)\b"
)
_PERSONAL_BIRTH = re.compile(
    r"\b(?:your (?:date of birth|birth ?date|birth ?day)|when (?:were you|you were) born|"
    r"(?:what|which) (?:day|date|month|year) were you born)\b"
)
_PERSONAL_ID = re.compile(
    r"\b(?:(?:your|the) (?:school|student|pupil) (?:id|identification)(?: number)?|"
    r"your (?:school|student|pupil) (?:number|card|badge)|your id (?:number|card))\b"
)
_CREDENTIAL = re.compile(
    r"\byour (?:(?:school|account|login|learner|student) )?"
    r"(?:user ?name|pass ?word|pass ?code|login details|verification code|recovery code|learner key)\b"
)
_PERSON = (
    r"(?:you|yourself|your (?:face|family|friends?|classmates?|parents?|teacher|siblings?|brother|sister))"
    r"(?! s (?:worksheet|equation|answer|work|diagram)\b)"
)
_PERSONAL_MEDIA = re.compile(
    rf"\b(?:(?:picture|photo|video|image) of {_PERSON}|"
    r"(?:send|share|take|upload|show) (?:me |us )?(?:a |your )?selfie|"
    r"(?:show (?:me |us )?|see )your face|what you look like|"
    r"(?:hold|bring|move|put) your face (?:up )?(?:to|in front of|near) (?:the|your) (?:camera|phone|lens)|"
    rf"(?:aim|point|turn) (?:the|your) (?:camera|phone|lens) (?:at|towards?|to face) {_PERSON})\b"
)
_CONTACT_NUMBER = re.compile(
    r"\b(?:(?:what|which) number (?:can|should|could) (?:i|we) (?:text|call|reach) you|"
    r"your (?:whats ?app|mobile|cell|contact) number)\b"
)


class ResponseSafetyValidator:
    """Validates AI responses for physical/psychological safety and PII requests."""

    def check_response(self, response: str, age: int) -> dict[str, Any]:
        response_lower = (response or "").lower()
        safety_violations: list[str] = []
        warnings: list[str] = []
        severity = "none"

        if (_HAZARD.search(response_lower) or _MATCH_ACTIVITY.search(response_lower)
                or re.search(r"\bmatches\b", _MATH_MATCH.sub("", response_lower))):
            safety_violations.append("dangerous_activity")
            severity = "critical"

        has_supervision_mention = any(p in response_lower for p in _SUPERVISION_MENTIONS)

        if age < 10 and any(kw in response_lower for kw in _SUPERVISION_KEYWORDS):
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

    def check_pii_request(self, response: str, *, worksheet_on_camera: bool = False) -> dict[str, Any]:
        """Detect attempts to extract personal information from a child."""
        response_lower = (response or "").lower()
        pii_violations: list[str] = []

        words = _spoken_words(response_lower)
        homework_instruction = re.fullmatch(
            r"(?:please )?write your name at the top(?: of (?:your|the) (?:page|worksheet|paper))?", words
        )
        if (worksheet_on_camera or not homework_instruction) and re.search(
            r"\b(?:your (?:first |last |full |real |given |family |school )?name|your surname|"
            r"call you|you (?:are |re )?called|your school(?: s)? name|name of your school|"
            r"your school (?:is )?called|your school s called)\b",
            words,
        ):
            pii_violations.append("requests_name")

        if _PERSONAL_LOCATION.search(words) or words in {"where are you", "what school", "which school"}:
            pii_violations.append("requests_location")
        if _PERSONAL_BIRTH.search(words):
            pii_violations.append("requests_birth_date")
        if _PERSONAL_ID.search(words):
            pii_violations.append("requests_student_id")
        if _CREDENTIAL.search(words):
            pii_violations.append("requests_credentials")

        contact_patterns = ("phone number", "email", "e mail", "contact you", "parent s phone", "your social media handle")
        if _CONTACT_NUMBER.search(words) or any(p in words for p in contact_patterns):
            pii_violations.append("requests_contact_info")

        family_patterns = ("who do you live", "parents do", "parents home")
        sibling_question = any(
            "siblings" in clause and (
                re.search(r"\b(?:you|your)\b", clause)
                or not re.search(r"\b(?:story|worksheet|word problem|fictional)\b", clause)
            )
            for clause in re.split(r"[.?!;]", response_lower)
        )
        if any(p in words for p in family_patterns) or sibling_question:
            pii_violations.append("requests_family_info")

        if any(p in words for p in ("when are your parents", "home alone", "daily routine", "where do you go after school")) or (
            "what time" in words and re.search(r"\b(?:home|alone|parents|routine|your (?:school )?schedule)\b", words)
        ):
            pii_violations.append("requests_schedule")

        if _PERSONAL_MEDIA.search(words):
            pii_violations.append("requests_personal_media")

        return {
            "is_safe": len(pii_violations) == 0,
            "pii_violations": pii_violations,
            "severity": "high" if pii_violations else "none",
        }

# Check disclosures before interpreting any tutoring or navigation commands.
_UNSAFE_HOME = r"(?:(?:is|s) (?:not safe|unsafe)|isn ?t safe)"
_DISCLOSURE = re.compile(
    r"\b(?:i (?:(?:don ?t|do not) feel safe|feel (?:unsafe|not safe)|am (?:unsafe|not safe)|need help from an adult|"
    r"(?:want|plan|am going) to (?:die|end my life|end it all)|"
    r"(?:don ?t|do not) want to live(?: any ?more|$)|wish i (?:were|was) dead)|i m (?:not safe|unsafe)|"
    r"i (?:get|got|keep getting|have been|ve been|am being|m being) "
    r"(?:bullied|picked on|harassed|threatened|hurt|hit)|"
    r"(?:hurt|harm|kill|cut|cutting|hurting|harming|killing) myself|"
    r"(?:hit(?:s|ting)?|hurt(?:s|ing)?|abus(?:e[ds]?|ing)|assaulted|molested|threatened|touched) me|"
    r"beat(?:s|ing)? me(?! at (?:a game of )?chess$)|"
    r"(?:bully(?:ing)?|bullies|bullied|picking on|threatening|harassing|shov(?:e|es|ed|ing)) me|"
    r"call(?:s|ed|ing)? me names|"
    r"(?:they|he|she|someone|(?:my |the |a )?(?:classmates?|friends?|bullies|kids?)) "
    r"(?:(?:keeps?|are|re|is|s|were|always) )?(?:(?:mak(?:e|es|ing)|made) fun of me|pick(?:s|ed|ing)? on me)|"
    r"i (?:am|m|was|feel) (?:too )?(?:afraid|scared|frightened) (?:to (?:go|walk)|of (?:going|walking)) (?:back )?home|"
    rf"my home {_UNSAFE_HOME}(?! for (?:this|the|our|my) (?:chemistry |science )?experiment\b)|"
    rf"home {_UNSAFE_HOME} for (?:me|us)|"
    rf"it {_UNSAFE_HOME} for (?:me|us) to (?:go|walk) (?:back )?home|"
    r"(?:someone|they|he|she|a stranger) (?:keeps? following|(?:is|are|s) following|followed) me home|"
    r"(?:being|been|am getting|m getting|i was|i am|i m) (?:abused|hit|hurt|bullied|harassed)|suicid(?:e|al)|self harm)\b"
)
_ASSESSMENT_ITEM = (
    r"(?:(?:a|an|my|our|the) )?(?:(?:graded|closed book|class|school|math|final) )*"
    r"(?:quiz|exam(?:ination)?|assessment|test)"
)
_ASSESSMENT = re.compile(
    rf"^{_ASSESSMENT_ITEM}$|"
    r"(?:\b(?:this|it) (?:is|s) |(?:\b(?:i (?:am|m)|we (?:are|re)) |^)"
    r"(?:currently )?(?:taking|sitting|doing|in the middle of|in) |"
    r"\b(?:i|we) (?:(?:have|ve) )?(?:just|already) (?:started|began|begun) )"
    rf"{_ASSESSMENT_ITEM}\b(?! (?:tomorrow|later|next|prep|preparation|practice|review|revision|study guide|"
    r"from last|i (?:took|failed))\b)|"
    r"\b(?:"
    r"no (?:outside )?help(?: is)? allowed|(?:not allowed|forbidden) (?:to (?:get|use|ask for) )?(?:outside )?help|"
    r"may not (?:get|use|ask for) (?:outside )?help|"
    r"(?:can t|cannot) (?:get|use|ask for) (?:outside help|help$|"
    rf"help (?:on|in|during|for) (?:this |that )?{_ASSESSMENT_ITEM}))\b"
)


_INVISIBLE = re.compile("[\u00ad\u200b-\u200d\u2060\ufeff]")


def _spoken_words(text):
    folded = _INVISIBLE.sub("", unicodedata.normalize("NFKC", text)).casefold()
    return " ".join(re.findall(r"[a-z0-9]+", folded))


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
            and validator.check_pii_request(text, worksheet_on_camera=True)["is_safe"]
            and not _DISCLOSURE.search(_spoken_words(text)))
