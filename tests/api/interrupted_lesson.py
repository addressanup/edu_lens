"""Serve the normal rehearsal endpoints and disconnect after the first valid reasoning score."""

import json

from src.api.main import app as live


async def app(scope, receive, send):
    closed = False

    async def send_until_score(message):
        nonlocal closed
        if closed:
            return
        await send(message)
        if message["type"] != "websocket.send":
            return
        event = json.loads(message["text"])
        if event["type"] == "say" and event.get("check", {}).get("reasoningStatus") == "valid":
            closed = True
            # WebSocket ordering delivers the score before the close and withholds the later done.
            await send({"type": "websocket.close", "code": 1011})

    await live(scope, receive, send_until_score)
