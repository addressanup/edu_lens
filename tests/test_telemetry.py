import json

import pytest

from src.ai.telemetry import Metrics


def test_latency_is_bounded_per_operation_while_totals_are_cumulative():
    metrics = Metrics()
    for n in range(1025):
        metrics.record_turn(n, "local")
    metrics.record_turn(500, "guided", "cancelled")
    metrics.record_turn(700, "guided", "provider_error")
    metrics.record_turn(300, "page", "timeout")
    metrics.record_turn(100, "page", "invalid")
    with pytest.raises(ValueError, match="category"):
        metrics.record_turn(50, "guided", "private reply")

    summary = metrics.snapshot()
    assert "private reply" not in json.dumps(summary)
    assert summary["turns"] == 1029
    local = summary["operations"]["local"]
    assert local["outcomes"]["success"] == 1025
    assert (local["latencyWindowTurns"], local["medianMs"], local["p95Ms"]) == (1024, 512.5, 973)
    guided = summary["operations"]["guided"]
    assert guided["outcomes"]["cancelled"] == guided["outcomes"]["provider_error"] == 1
    assert guided["medianMs"] == 600
    page = summary["operations"]["page"]
    assert page["outcomes"]["timeout"] == page["outcomes"]["invalid"] == 1
    assert page["medianMs"] == 200


@pytest.mark.parametrize("usage", [
    {"input_tokens": 3, "output_tokens": 0, "input_token_details": "not an object"},
    {"input_tokens": 3, "output_tokens": 0, "input_token_details": {"text_tokens": 3, "cached_tokens_details": [1]}},
    {"input_tokens": 3, "output_tokens": 0, "input_token_details": {"text_tokens": 3}, "output_token_details": [1]},
    {"input_tokens": 0, "output_tokens": 0, "input_token_details": {"text_tokens": 0}},
    {"input_tokens": True, "output_tokens": 0, "input_token_details": {"text_tokens": 1}},
    {"input_tokens": 10**400, "output_tokens": 0, "input_token_details": {"text_tokens": 10**400}},
])
def test_malformed_or_empty_input_billing_counts_the_submitted_call_as_unpriced(usage):
    metrics = Metrics()
    metrics.record_usage("gpt-realtime-2.1", usage)
    measured = metrics.snapshot()
    assert measured["providerCalls"] == measured["unpricedCalls"] == 1
    assert measured["pricedTokens"] == measured["estimatedUsd"] == 0


def test_zero_output_can_still_account_for_valid_input_on_an_unsuccessful_reply():
    metrics = Metrics()
    metrics.record_usage("gpt-realtime-2.1", {"input_tokens": 3, "output_tokens": 0, "input_token_details": {"text_tokens": 3}})
    measured = metrics.snapshot()
    assert measured["providerCalls"] == 1 and measured["unpricedCalls"] == 0
    assert measured["pricedTokens"] == 3 and measured["estimatedUsd"] > 0


def receipt():
    return {
        "total_tokens": 200, "input_tokens": 150, "output_tokens": 50,
        "input_token_details": {"text_tokens": 100, "image_tokens": 50, "cached_tokens": 22,
                                "cached_tokens_details": {"text_tokens": 18, "image_tokens": 4, "audio_tokens": 0}},
        "output_token_details": {"text_tokens": 50, "audio_tokens": 0},
    }


def test_receipt_counters_are_disjoint_and_replay_at_each_models_rates():
    from src.ai.telemetry import cost_from_counts, priced_token_counts

    counts = {"textInput": 82, "cachedTextInput": 18, "imageInput": 46, "cachedImageInput": 4, "textOutput": 50}
    assert priced_token_counts(receipt()) == counts
    assert cost_from_counts("gpt-realtime-2.1", counts) == .0017672
    assert cost_from_counts("gpt-realtime-2.1-mini", counts) == .0002074
    assert cost_from_counts("gpt-realtime-2.1", dict.fromkeys(counts, 0)) == 0


@pytest.mark.parametrize("changes", [
    {"total_tokens": 201}, {"total_tokens": None}, {"total_tokens": True},
    {"output_token_details": {"text_tokens": 49, "audio_tokens": 0}},
    {"output_token_details": {"text_tokens": False}},
    {"output_token_details": {"text_tokens": 49, "image_tokens": 1}},
    {"output_token_details": {"text_tokens": 49, "audio_tokens": 1}},
    {"output_token_details": {"text_tokens": 50, "new_billable_units": 1}},
    {"tool_tokens": 2},
])
def test_incomplete_or_unsupported_receipt_cannot_contribute_priced_tokens(changes):
    metrics = Metrics()
    metrics.record_usage("gpt-realtime-2.1", receipt() | changes)
    result = metrics.snapshot()
    assert result["providerCalls"] == result["unpricedCalls"] == 1
    assert result["estimatedUsd"] == result["pricedTokens"] == sum(result["pricedTokenCounts"].values()) == 0


def test_receipt_rejects_unrecognized_input_and_cache_categories():
    from src.ai.telemetry import estimate_usd

    for group in ("input", "cache"):
        usage = receipt()
        details = usage["input_token_details"]
        (details if group == "input" else details["cached_tokens_details"])["tool_tokens"] = 1
        assert estimate_usd("gpt-realtime-2.1", usage) is None


def test_mixed_model_costs_and_snapshot_independence():
    metrics = Metrics()
    for model in ("gpt-realtime-2.1", "gpt-realtime-2.1-mini", "unknown"):
        metrics.record_usage(model, receipt())
    result = metrics.snapshot()
    assert result["providerCalls"] == 3 and result["unpricedCalls"] == 1
    assert result["pricedTokenCounts"] == {
        "textInput": 164, "cachedTextInput": 36, "imageInput": 92, "cachedImageInput": 8, "textOutput": 100,
    }
    assert result["pricedTokens"] == sum(result["pricedTokenCounts"].values()) == 400
    assert result["estimatedUsd"] == .0019746
    result["pricedTokenCounts"]["textInput"] = 0
    assert metrics.snapshot()["pricedTokenCounts"]["textInput"] == 164


@pytest.mark.parametrize("changes", [{"imageInput": True}, {"imageInput": -1}, {"imageInput": .5},
                                     {"other": 0}, {"textInput": 10**400}])
def test_replay_rejects_invalid_token_counts(changes):
    from src.ai.telemetry import TOKEN_CATEGORIES, cost_from_counts

    assert cost_from_counts("gpt-realtime-2.1", dict.fromkeys(TOKEN_CATEGORIES, 0) | changes) is None


def test_token_replay_requires_every_category_and_a_priced_model():
    from src.ai.telemetry import TOKEN_CATEGORIES, cost_from_counts

    counts = dict.fromkeys(TOKEN_CATEGORIES, 0)
    assert cost_from_counts("unknown", counts) is None
    del counts["textInput"]
    assert cost_from_counts("gpt-realtime-2.1", counts) is None


def test_unrepresentable_total_keeps_previous_budget_evidence_readable():
    metrics = Metrics()
    count = 4 * 10**313
    usage = {"input_tokens": count, "output_tokens": 0, "input_token_details": {"text_tokens": count}}
    metrics.record_usage("gpt-realtime-2.1", usage)
    metrics.record_usage("gpt-realtime-2.1", usage)
    result = metrics.snapshot()
    assert result["providerCalls"] == 2 and result["unpricedCalls"] == 1
    assert result["pricedTokenCounts"]["textInput"] == count
    assert result["estimatedUsd"] == 1.6e308
