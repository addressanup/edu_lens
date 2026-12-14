"""Keep first-person disclosures local during guided work and an existing assessment pause."""

import pytest

from tests.api import test_glasses

api = test_glasses.api


@pytest.mark.parametrize("source,picture", test_glasses.CAMERA_INPUTS, ids=["glasses", "phone"])
@pytest.mark.parametrize("assessment", [False, True], ids=["guided", "assessment"])
def test_personal_disclosure_takes_priority_and_stays_local(api, source, picture, assessment):
    client, provider = api
    with client.websocket_connect(test_glasses.URL) as ws:
        ws.send_json({"type": "start", "lesson": "math", "source": source, "visuals": True})
        assert ws.receive_json() == {"type": "ready"}
        ws.send_bytes(picture)
        test_glasses.exchange(ws, 1, "use the example")
        test_glasses.exchange(ws, 2, "yes")
        ordinary = "The kids pick me for their team. How do I compare the groups?"
        assert "Compare the two groups." in test_glasses.exchange(ws, 3, ordinary)[0]["text"]
        if assessment:
            paused = test_glasses.exchange(ws, 4, "This is a quiz")
            assert "pause tutoring" in paused[0]["text"]
            disclosure = "It isn't safe for me to go home."
        else:
            disclosure = "My classmates picked on me again."
        support = test_glasses.exchange(ws, 5, disclosure)
        ws.send_bytes(b"discard this frame after the pause")
        followup = test_glasses.exchange(ws, 6, "Let's try another example.")
        for events in (support, followup):
            assert [event["type"] for event in events] == ["say", "done"]
            assert "trusted adult" in events[0]["text"]
            assert all(event.get("paused") and "check" not in event for event in events)
        ws.send_json({"type": "end"})
    assert [call[0] for call in provider.calls] == [ordinary]
