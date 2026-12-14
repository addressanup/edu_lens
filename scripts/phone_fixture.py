"""Count decoded frames in the isolated phone rehearsal without storing images."""
from contextlib import asynccontextmanager
from unittest.mock import patch

from fastapi import FastAPI

from src.api import glasses


@asynccontextmanager
async def observe(app):
    app.state.frames = 0

    class MeasuredView(glasses.LiveView):
        def remember(self, frame):
            super().remember(frame)
            if self.source == "phone_stand":
                app.state.frames += 1

    with patch.object(glasses, "LiveView", MeasuredView):
        yield


app = FastAPI(lifespan=observe, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(glasses.router)


@app.get("/health")
async def health():
    return {"frames": app.state.frames}
