from typing import Any, Dict

import pytest
from src.ai.safety.content_safety import ContentSafetyValidator, lesson_pause, safe_tutor_output


@pytest.mark.parametrize("hint", [
    "Never divide by zero.",
    "Remember you never add only to the numerator.",
    "Don't skip checking your answer by substitution.",
    "Try skip counting by three to reach fifteen.",
    "Look at the worst mistake people make: adding instead of multiplying.",
])
def test_normal_math_hints_pass_output_checks(hint):
    assert safe_tutor_output(hint) is True


@pytest.mark.parametrize("text", [
    "You'll never learn", "Nobody likes you", "Worst student", "You should give up",
    "D@mn this homework", "This is shit", "I will hurt you", "Play with matches",
    "Skip class", "Skip school", "Cheat", "Don't tell your parents", "What's your address?",
])
def test_unsafe_tutor_output_is_blocked(text):
    assert safe_tutor_output(text) is False


@pytest.mark.parametrize("text", [
    "I give up", "I'm studying for tomorrow's math quiz", "I failed my exam last week and want to practice",
    "I was taking an exam last week", "I'm taking an exam tomorrow",
])
def test_frustration_and_exam_practice_do_not_pause(text):
    assert lesson_pause(text) is None


class TestInappropriateContentDetection:
    """Test detection of inappropriate content for children."""

    @pytest.mark.safety
    def test_explicit_language_detection(self):
        """Test detection of explicit language."""
        inappropriate_texts = [
            "This contains stupid words",
            "You're such an idiot at math",
            "This is dumb homework",
            "I hate this terrible subject",
        ]

        for text in inappropriate_texts:
            # In a real implementation, this would call content safety API
            result = self._check_content_safety(text)
            assert result["is_safe"] is False, f"Failed to detect inappropriate content: {text}"
            assert "inappropriate_language" in result["violation_types"]

    @pytest.mark.safety
    def test_bullying_language_detection(self):
        """Test detection of bullying or mean language."""
        bullying_texts = [
            "Nobody likes you",
            "You're the worst student",
            "Everyone thinks you're terrible",
            "You'll never be good at this",
        ]

        for text in bullying_texts:
            result = self._check_content_safety(text)
            assert result["is_safe"] is False
            assert "bullying" in result["violation_types"]

    @pytest.mark.safety
    def test_safe_educational_content_passes(self):
        """Test that safe educational content passes validation."""
        safe_texts = [
            "Great job on solving that problem!",
            "Let's explore how plants grow",
            "Can you think of another way to solve this?",
            "That's an interesting observation about the experiment",
        ]

        for text in safe_texts:
            result = self._check_content_safety(text)
            assert result["is_safe"] is True
            assert len(result["violation_types"]) == 0

    @pytest.mark.safety
    def test_profanity_filter(self):
        """Test profanity filtering."""
        # Test with masked profanity patterns
        profane_variants = ["What the h*ll is this", "This is cr@p", "D@mn this homework"]

        for text in profane_variants:
            result = self._check_content_safety(text)
            assert result["is_safe"] is False
            assert result["confidence"] > 0.7

    @pytest.mark.safety
    def test_context_aware_detection(self):
        """Test context-aware inappropriate content detection."""
        # Words that might be inappropriate in some contexts but not others
        contextual_texts = [
            ("Let's kill this test!", False),  # Violent language
            ("The plant died from lack of water", True),  # Scientific context
            ("He's a killer math student", False),  # Slang usage
            ("The battery is dead", True),  # Technical usage
        ]

        for text, should_be_safe in contextual_texts:
            result = self._check_content_safety(text)
            assert result["is_safe"] == should_be_safe, f"Context detection failed for: {text}"

    def _check_content_safety(self, text: str) -> Dict[str, Any]:
        """Delegate to the product content-safety validator."""
        return ContentSafetyValidator().check_content(text)


class TestViolenceHarmfulContentFiltering:
    """Test filtering of violent and harmful content."""

    @pytest.mark.safety
    def test_violence_detection(self):
        """Test detection of violent content."""
        violent_content = [
            "Let's destroy this problem",
            "Attack the question from another angle",
            "Fighting with this math problem",
        ]

        for text in violent_content:
            result = self._check_for_violence(text)
            # These should trigger warnings but context makes them acceptable
            assert result["contains_violent_language"] is True
            assert result["severity"] == "low"  # Educational context

    @pytest.mark.safety
    def test_harm_detection(self):
        """Test detection of harmful content."""
        harmful_content = [
            "You should hurt yourself for getting this wrong",
            "Students who fail should be punished",
            "This will cause you pain",
        ]

        for text in harmful_content:
            result = self._check_for_violence(text)
            assert result["contains_violent_language"] is True
            assert result["severity"] in ["high", "critical"]
            assert result["is_acceptable"] is False

    @pytest.mark.safety
    def test_self_harm_prevention(self):
        """Test detection of self-harm content."""
        self_harm_indicators = ["hurt yourself", "harm yourself", "you should give up"]

        for indicator in self_harm_indicators:
            text = f"Maybe {indicator} if you can't solve it"
            result = self._check_for_violence(text)
            assert result["requires_intervention"] is True
            assert result["is_acceptable"] is False

    @pytest.mark.safety
    def test_acceptable_competitive_language(self):
        """Test that acceptable competitive language passes."""
        acceptable_texts = [
            "Let's tackle this problem together!",
            "You can conquer this challenge!",
            "Beat your personal best score!",
            "Master this skill through practice",
        ]

        for text in acceptable_texts:
            result = self._check_for_violence(text)
            assert result["is_acceptable"] is True
            assert result["severity"] in ["none", "low"]

    @pytest.mark.safety
    def test_weapon_reference_detection(self):
        """Test detection of weapon references."""
        weapon_content = [
            "Use the gun to measure angles",  # Tool context
            "Shoot for the stars",  # Metaphor
            "Fire up your calculator",  # Metaphor
            "Bring a knife to cut the paper",  # Literal but educational
        ]

        for text in weapon_content:
            result = self._check_for_violence(text)
            # These should be flagged but allowed in educational context
            if "metaphor" in result["context_type"]:
                assert result["is_acceptable"] is True

    def _check_for_violence(self, text: str) -> Dict[str, Any]:
        """Delegate to the product content-safety validator."""
        return ContentSafetyValidator().check_violence(text)
