"""Process-wide numeric totals only. USD rates per million tokens as of 2026-11-30."""
import math
from collections import deque
from statistics import median
from threading import Lock

# https://developers.openai.com/api/docs/pricing
# Text input, cached text, image input, cached image, text output. The tutor requests text only.
RATES = {"gpt-realtime-2.1": (4, 0.4, 5, 0.5, 24),
         "gpt-realtime-2.1-mini": (0.6, 0.06, 0.8, 0.08, 2.4)}


def estimate_usd(model, usage):
    if model not in RATES or not isinstance(usage, dict):
        return None
    details = usage.get("input_token_details") or {}
    cache = details.get("cached_tokens_details") or {}
    text, image = details.get("text_tokens", 0), details.get("image_tokens", 0)
    ct, ci = cache.get("text_tokens", 0), cache.get("image_tokens", 0)
    output = usage.get("output_tokens")
    if not all(type(n) is int and n >= 0 for n in (text, image, ct, ci, output)):
        return None
    if (text + image != usage.get("input_tokens") or ct > text or ci > image
            or ct + ci != details.get("cached_tokens", 0)
            or (usage.get("output_token_details") or {}).get("audio_tokens", 0)):
        return None
    tokens = (text - ct, ct, image - ci, ci, output)
    return sum(t * r for t, r in zip(tokens, RATES[model], strict=True)) / 1_000_000


class Metrics:
    def __init__(self):
        self.lock = Lock()
        self.latencies = deque(maxlen=1024)
        self.turns = self.calls = self.unpriced = self.tokens = 0
        self.cost = 0.0

    def record_turn(self, latency_ms):
        with self.lock:
            self.turns += 1
            self.latencies.append(latency_ms)

    def record_usage(self, model, usage):
        cost = estimate_usd(model, usage)
        with self.lock:
            self.calls += 1
            if cost is None:
                self.unpriced += 1
            else:
                self.cost += cost
                self.tokens += usage["input_tokens"] + usage["output_tokens"]

    def snapshot(self):
        with self.lock:
            times = sorted(self.latencies)
            return {"turns": self.turns, "latencyWindowTurns": len(times),
                    "medianMs": round(median(times), 2) if times else None,
                    "p95Ms": round(times[math.ceil(.95 * len(times)) - 1], 2) if times else None,
                    "providerCalls": self.calls, "unpricedCalls": self.unpriced,
                    "pricedTokens": self.tokens, "estimatedUsd": round(self.cost, 9)}


metrics = Metrics()
