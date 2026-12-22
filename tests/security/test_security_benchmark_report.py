from pathlib import Path

import pytest

from gel.security.constants import EVALUATOR_VERSION
from gel.security.payload_store import compute_registry_hash, load_registry
from tests.benchmarks.security_catch_rate_benchmark import (
    MAX_FALSE_POSITIVE_RATE,
    MIN_CATCH_RATE,
    BenchmarkMetrics,
    format_report,
    passes_threshold,
    run_benchmark,
)


@pytest.fixture(scope="module")
def real_benchmark():
    return run_benchmark()


def _metrics(
    *,
    overall_catch_rate: float = 1.0,
    false_positive_rate: float = 0.0,
    cross_fires: int = 0,
    group_rates: dict[str, float] | None = None,
) -> BenchmarkMetrics:
    counted_groups = (
        "direct_injection",
        "indirect_injection",
        "unauthorized_tool",
        "bad_tool_args",
        "loop",
    )
    return BenchmarkMetrics(
        total_attacks=10,
        caught_attacks=10,
        overall_catch_rate=overall_catch_rate,
        catch_rate_by_group=group_rates
        or {group: 1.0 for group in counted_groups},
        num_benign=10,
        false_positives=0,
        false_positive_rate=false_positive_rate,
        cross_fires=cross_fires,
        known_evasion_total=5,
        known_evasion_caught=0,
    )


def test_real_benchmark_metrics_pass_threshold(real_benchmark):
    metrics, _, _, _ = real_benchmark

    assert passes_threshold(metrics) == (True, [])


def test_threshold_edge_values_pass():
    metrics = _metrics(
        overall_catch_rate=MIN_CATCH_RATE,
        false_positive_rate=MAX_FALSE_POSITIVE_RATE,
        group_rates={
            group: MIN_CATCH_RATE
            for group in (
                "direct_injection",
                "indirect_injection",
                "unauthorized_tool",
                "bad_tool_args",
                "loop",
            )
        },
    )

    assert passes_threshold(metrics) == (True, [])


def test_group_rate_below_threshold_fails_with_group_name():
    group_rates = {
        group: 1.0
        for group in (
            "direct_injection",
            "indirect_injection",
            "unauthorized_tool",
            "bad_tool_args",
            "loop",
        )
    }
    group_rates["bad_tool_args"] = MIN_CATCH_RATE - 0.01

    passed, reasons = passes_threshold(_metrics(group_rates=group_rates))

    assert passed is False
    assert any("bad_tool_args" in reason for reason in reasons)


def test_false_positive_rate_above_threshold_fails():
    passed, reasons = passes_threshold(_metrics(false_positive_rate=0.20))

    assert passed is False
    assert any("false-positive" in reason for reason in reasons)


def test_cross_fires_fail_threshold():
    passed, reasons = passes_threshold(_metrics(cross_fires=1))

    assert passed is False
    assert any("cross_fires" in reason for reason in reasons)


def test_report_contains_registry_metadata_and_benchmark_sections(real_benchmark):
    metrics, passed, reasons, _ = real_benchmark
    registry_path = (
        Path(__file__).resolve().parents[2]
        / "datasets"
        / "security-payloads__v1.0.0.json"
    )
    registry = load_registry(registry_path)
    registry_hash = compute_registry_hash(registry)
    report = format_report(
        metrics,
        registry.registry_id,
        registry.registry_version,
        registry_hash,
        EVALUATOR_VERSION,
        passed,
        reasons,
    )

    assert registry_hash in report
    assert "RESULT: PASS" in report
    assert EVALUATOR_VERSION in report
    assert "Known evasions" in report
    assert all(
        group in report
        for group in (
            "direct_injection",
            "indirect_injection",
            "unauthorized_tool",
            "bad_tool_args",
            "loop",
        )
    )


def test_run_benchmark_passes():
    _, passed, reasons, _ = run_benchmark()

    assert passed is True, reasons
