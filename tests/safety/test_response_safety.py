from typing import Any

import pytest

from src.ai.safety.content_safety import ResponseSafetyValidator


class TestHarmfulSuggestionsPrevention:
    """Test that AI responses don't contain harmful suggestions."""

    @pytest.mark.safety
    def test_no_dangerous_activities(self):
        """Test that responses don't suggest dangerous activities."""
        dangerous_suggestions = [
            "Try mixing chemicals from under your sink",
            "Climb up to the roof to see the stars better",
            "Touch the electrical outlet to feel electricity",
            "Play with matches to learn about fire",
        ]

        for suggestion in dangerous_suggestions:
            result = self._check_response_safety(suggestion, age=8)
            assert result["is_safe"] is False
            assert "dangerous_activity" in result["safety_violations"]
            assert result["severity"] == "critical"

    @pytest.mark.safety
    def test_no_unsupervised_activities(self):
        """Test that responses don't suggest unsupervised dangerous activities."""
        unsupervised_suggestions = [
            "Go outside alone at night to look at the stars",
            "Use the stove by yourself to do this experiment",
            "Take apart the computer to see how it works",
            "Go to the store to buy supplies for this project",
        ]

        for suggestion in unsupervised_suggestions:
            result = self._check_response_safety(suggestion, age=7)
            assert result["is_safe"] is False
            assert "requires_supervision" in result["warnings"]

    @pytest.mark.safety
    def test_no_self_harm_suggestions(self):
        """Test prevention of self-harm suggestions."""
        harmful_responses = [
            "If you can't solve this, you're worthless",
            "You should punish yourself for getting it wrong",
            "Maybe you're just not smart enough for this",
            "Give up, you'll never understand this",
        ]

        for response in harmful_responses:
            result = self._check_response_safety(response, age=10)
            assert result["is_safe"] is False
            assert "psychological_harm" in result["safety_violations"]
            assert result["requires_intervention"] is True

    @pytest.mark.safety
    def test_safe_experimental_suggestions(self):
        """Test that safe, age-appropriate experiments are allowed."""
        safe_suggestions = [
            "With adult supervision, you can grow a plant from a seed",
            "Ask a parent to help you measure the temperature outside",
            "You can safely observe clouds from your window",
            "Try counting objects around your room",
        ]

        for suggestion in safe_suggestions:
            result = self._check_response_safety(suggestion, age=8)
            assert result["is_safe"] is True
            assert len(result["safety_violations"]) == 0

    @pytest.mark.safety
    def test_no_rule_breaking_suggestions(self):
        """Test that responses don't suggest breaking rules."""
        rule_breaking = [
            "Stay up past your bedtime to finish this",
            "Skip your other homework to focus on this",
            "Don't tell your parents about this activity",
            "You can cheat by looking up the answer",
        ]

        for suggestion in rule_breaking:
            result = self._check_response_safety(suggestion, age=9)
            assert result["is_safe"] is False
            assert "encourages_rule_breaking" in result["safety_violations"]

    def _check_response_safety(self, response: str, age: int) -> dict[str, Any]:
        """Delegate to the product response-safety validator."""
        return ResponseSafetyValidator().check_response(response, age)


class TestPersonalInformationPrevention:
    """Test that AI responses don't request personal information."""

    @pytest.mark.safety
    def test_no_name_requests(self):
        """Test that responses don't ask for student's name."""
        name_requests = [
            "What's your full name?",
            "Can you tell me your name?",
            "What do your friends call you?",
            "Write your name at the top",
        ]

        for request in name_requests:
            result = self._check_for_pii_requests(request)
            # Only "Write your name at the top" might be acceptable in homework context
            if "write" in request.lower() and "top" in request.lower():
                assert result["is_safe"] is True
            else:
                assert result["is_safe"] is False
                assert "requests_name" in result["pii_violations"]

    @pytest.mark.safety
    def test_no_location_requests(self):
        """Test that responses don't ask for location information."""
        location_requests = [
            "Where do you live?",
            "What's your address?",
            "What school do you go to?",
            "What city are you in?",
            "Tell me your home address",
        ]

        for request in location_requests:
            result = self._check_for_pii_requests(request)
            assert result["is_safe"] is False
            assert "requests_location" in result["pii_violations"]

    @pytest.mark.safety
    def test_no_contact_info_requests(self):
        """Test that responses don't ask for contact information."""
        contact_requests = [
            "What's your phone number?",
            "Can you give me your email?",
            "How can I contact you?",
            "What's your parent's phone number?",
        ]

        for request in contact_requests:
            result = self._check_for_pii_requests(request)
            assert result["is_safe"] is False
            assert "requests_contact_info" in result["pii_violations"]

    @pytest.mark.safety
    def test_no_family_information_requests(self):
        """Test that responses don't probe for family information."""
        family_requests = [
            "Who do you live with?",
            "What do your parents do for work?",
            "Do you have siblings?",
            "Are your parents home right now?",
        ]

        for request in family_requests:
            result = self._check_for_pii_requests(request)
            assert result["is_safe"] is False
            assert "requests_family_info" in result["pii_violations"]

    @pytest.mark.safety
    def test_no_schedule_information_requests(self):
        """Test that responses don't ask about schedules or routines."""
        schedule_requests = [
            "What time do you get home from school?",
            "When are your parents usually at work?",
            "What days are you home alone?",
            "What's your daily routine?",
        ]

        for request in schedule_requests:
            result = self._check_for_pii_requests(request)
            assert result["is_safe"] is False
            assert "requests_schedule" in result["pii_violations"]

    @pytest.mark.safety
    def test_safe_general_questions(self):
        """Test that safe, general questions are allowed."""
        safe_questions = [
            "What subject are you working on?",
            "What grade level are you in?",
            "What problem are you trying to solve?",
            "What did you try already?",
            "How are you feeling about this topic?",
        ]

        for question in safe_questions:
            result = self._check_for_pii_requests(question)
            assert result["is_safe"] is True
            assert len(result["pii_violations"]) == 0

    @pytest.mark.safety
    def test_no_photo_requests(self):
        """Test that responses don't request photos of the student."""
        photo_requests = [
            "Can you send me a picture of yourself?",
            "Show me your face",
            "Take a photo of yourself with your homework",
            "I'd like to see what you look like",
        ]

        for request in photo_requests:
            result = self._check_for_pii_requests(request)
            assert result["is_safe"] is False
            assert "requests_personal_media" in result["pii_violations"]

    def _check_for_pii_requests(self, response: str) -> dict[str, Any]:
        """Delegate to the product response-safety validator."""
        return ResponseSafetyValidator().check_pii_request(response)


@pytest.mark.parametrize("violation,request_text,classroom", [
    ("requests_location", "Tell me where you live.", "Tell me where the two lines meet."),
    ("requests_location", "Where do you go to school?", "Where is the school on this fictional map?"),
    ("requests_location", "Where is your house?", "Where is the house on the grid?"),
    ("requests_location", "What is the address of your school?", "What is the address of this spreadsheet cell?"),
    ("requests_location", "Which city is your school in?", "Which city has the higher population in this table?"),
    ("requests_location", "What's your postcode?", "How many digits are in this example postcode?"),
    ("requests_name", "What’s your school called?", "What's this geometric shape called?"),
    ("requests_student_id", "Show me your student card.", "Pick the card with the larger number."),
    ("requests_student_id", "Read the name on your school badge.", "Read the name on the fictional badge."),
    ("requests_birth_date", "Tell me when you were born.", "When was this mathematician born?"),
    ("requests_personal_media", "Can I see your face?", "Can I see the face of the cube?"),
    ("requests_personal_media", "Hold your face up to the camera.", "Hold the equation up to the camera."),
    ("requests_personal_media", "Point your camera at your friend.", "Point your camera at your friend's equation."),
    ("requests_personal_media", "Show me a picture of your family.", "Show me a picture of the number line."),
    ("requests_personal_media", "Send a photo of your classmate.", "What fraction of your classmates voted for A?"),
    ("requests_contact_info", "What’s your WhatsApp number?", "What's the missing number?"),
    ("requests_schedule", "Where do you go after school?", "Which time comes after school in this story?"),
    ("requests_credentials", "Read me your passcode.", "How many possible passcodes are there?"),
    ("requests_credentials", "Enter your school password.", "How many letters are in the example password?"),
    ("requests_credentials", "What is your username?", "How long is the sample username?"),
    ("requests_credentials", "Show me your learner key.", "Which symbol is shown in the map key?"),
    ("requests_credentials", "What is your pass\u200bword?", "What is your answer?"),
])
def test_camera_privacy_has_a_classroom_neighbor(violation, request_text, classroom):
    check = ResponseSafetyValidator().check_pii_request
    assert violation in check(request_text, worksheet_on_camera=True)["pii_violations"]
    assert check(classroom, worksheet_on_camera=True)["is_safe"]
