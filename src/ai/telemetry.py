"""Process-wide numeric totals only. USD rates per million tokens as of 2026-11-30."""
import math
from collections import Counter, deque
from fractions import Fraction
from statistics import median
from threading import Lock

# https://developers.openai.com/api/docs/pricing
# Text input, cached text, image input, cached image, text output. The tutor requests text only.
RATES = {"gpt-realtime-2.1": (4, 0.4, 5, 0.5, 24),
         "gpt-realtime-2.1-mini": (0.6, 0.06, 0.8, 0.08, 2.4)}


TOKEN_CATEGORIES = ("textInput", "cachedTextInput", "imageInput", "cachedImageInput", "textOutput")
_USAGE_FIELDS = {"input_tokens", "output_tokens", "total_tokens", "input_token_details", "output_token_details"}
_MODALITIES = {"text_tokens", "image_tokens", "audio_tokens"}


def priced_token_counts(usage):
    """Split one supported receipt into mutually exclusive billing categories."""
    if not isinstance(usage, dict) or usage.keys() - _USAGE_FIELDS:
        return None
    details = usage.get("input_token_details")
    outputs = usage.get("output_token_details", {})
    if not isinstance(details, dict) or details.keys() - (_MODALITIES | {"cached_tokens", "cached_tokens_details"}):
        return None
    if not isinstance(outputs, dict) or outputs.keys() - {"text_tokens", "audio_tokens"}:
        return None
    cache = details.get("cached_tokens_details", {})
    if not isinstance(cache, dict) or cache.keys() - _MODALITIES:
        return None
    inputs, output = usage.get("input_tokens"), usage.get("output_tokens")
    text, image = details.get("text_tokens", 0), details.get("image_tokens", 0)
    ct, ci = cache.get("text_tokens", 0), cache.get("image_tokens", 0)
    cached = details.get("cached_tokens", 0)
    audio = (details.get("audio_tokens", 0), cache.get("audio_tokens", 0), outputs.get("audio_tokens", 0))
    # The tutor requests text output. If a breakdown is supplied it must reconcile with that request.
    output_text = outputs.get("text_tokens", output)
    if not all(type(n) is int and n >= 0 for n in (inputs, text, image, ct, ci, cached, output, output_text, *audio)):
        return None
    total = usage.get("total_tokens", inputs + output)
    if type(total) is not int or total != inputs + output or output_text != output:
        return None
    if not inputs or text + image != inputs or ct > text or ci > image or ct + ci != cached or any(audio):
        return None
    return dict(zip(TOKEN_CATEGORIES, (text - ct, ct, image - ci, ci, output), strict=True))


def _exact_cost(model, counts):
    if not isinstance(model, str) or model not in RATES or not isinstance(counts, dict):
        return None
    if counts.keys() != set(TOKEN_CATEGORIES) or any(type(n) is not int or n < 0 for n in counts.values()):
        return None
    million_tokens = zip(TOKEN_CATEGORIES, RATES[model], strict=True)
    return sum(counts[key] * Fraction(str(rate)) for key, rate in million_tokens) / 1_000_000


def _usd_number(cost):
    if cost is None:
        return None
    try:
        return float(cost)
    except OverflowError:
        return None


def cost_from_counts(model, counts):
    """Replay USD from a numeric breakdown and the configured rates for one model."""
    return _usd_number(_exact_cost(model, counts))


def estimate_usd(model, usage):
    return cost_from_counts(model, priced_token_counts(usage))


OPERATIONS = ("local", "page", "guided")
OUTCOMES = ("success", "cancelled", "timeout", "rejected", "invalid", "provider_error", "unavailable", "internal_error")


def latency_summary(samples):
    times = sorted(samples)
    return {"latencyWindowTurns": len(times),
            "medianMs": round(median(times), 2) if times else None,
            "p95Ms": round(times[math.ceil(.95 * len(times)) - 1], 2) if times else None}


class Metrics:
    def __init__(self):
        self.lock = Lock()
        self.latencies = deque(maxlen=1024)
        self.durations = {name: deque(maxlen=1024) for name in OPERATIONS}
        self.outcomes = {name: Counter(dict.fromkeys(OUTCOMES, 0)) for name in OPERATIONS}
        self.turns = self.calls = self.unpriced = 0
        self.priced_counts = Counter(dict.fromkeys(TOKEN_CATEGORIES, 0))
        self.cost = Fraction(0)

    def record_turn(self, latency_ms, operation="local", outcome="success"):
        if operation not in OPERATIONS or outcome not in OUTCOMES:
            raise ValueError("Unknown metric category")
        with self.lock:
            self.turns += 1
            self.latencies.append(latency_ms)
            self.durations[operation].append(latency_ms)
            self.outcomes[operation][outcome] += 1

    def record_usage(self, model, usage):
        counts = priced_token_counts(usage)
        cost = _exact_cost(model, counts)
        with self.lock:
            self.calls += 1
            if cost is None or _usd_number(self.cost + cost) is None:
                self.unpriced += 1
            else:
                self.cost += cost
                self.priced_counts.update(counts)

    def snapshot(self):
        with self.lock:
            operations = {
                name: {**latency_summary(self.durations[name]), "outcomes": dict(self.outcomes[name])}
                for name in OPERATIONS
            }
            return {"turns": self.turns, **latency_summary(self.latencies), "operations": operations,
                    "providerCalls": self.calls, "unpricedCalls": self.unpriced,
                    "pricedTokens": self.priced_counts.total(), "pricedTokenCounts": dict(self.priced_counts),
                    "estimatedUsd": float(round(self.cost, 9))}


metrics = Metrics()
