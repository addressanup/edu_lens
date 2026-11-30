"""Loopback development service for the Android companion."""
import os

from dotenv import load_dotenv
from fastapi import FastAPI

from src.ai.realtime_lesson import MODEL
from src.api import glasses, learning_records

load_dotenv()
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(glasses.router)
app.include_router(learning_records.router)


@app.get("/health")
def health():
    configured = bool(os.getenv("OPENAI_API_KEY"))
    return {"status": "healthy" if configured else "degraded",
            "glasses_model": MODEL, "glasses_key_configured": configured}
