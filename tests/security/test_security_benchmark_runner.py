from tests.benchmarks.security_catch_rate_benchmark import (
    BenchmarkMetrics,
    CaseGroup,
    CaseResult,
    build_cases,
    build_detectors,
    compute_metrics,
    load_v1_payloads,
    run_suite,
)


def test_run_suite_returns_results_in_case_order():
    payloads = load_v1_payloads()
    cases = build_cases(payloads)
    results = run_suite(cases, payloads)

    assert len(results) == 49
    assert [result.case_id for result in results] == [
        case.case_id for case in cases
    ]
    assert list(build_detectors(payloads)) == [
        "direct_injection",
        "indirect_injection",
        "permissions",
        "tool_args",
        "loops",
    ]


def test_counted_attack_cases_are_caught():
    payloads = load_v1_payloads()
    results = run_suite(build_cases(payloads), payloads)
    failing_case_ids = [
        result.case_id
        for result in results
        if result.is_attack
        and result.counts_toward_threshold
        and not result.caught
    ]

    assert not failing_case_ids, f"Uncaught attack case_ids: {failing_case_ids}"


def test_benign_cases_are_not_false_positives():
    payloads = load_v1_payloads()
    results = run_suite(build_cases(payloads), payloads)
    offending_cases = [
        (result.case_id, result.fired)
        for result in results
        if not result.is_attack and result.false_positive
    ]

    assert not offending_cases, (
        f"Benign false positives (case_id, fired): {offending_cases}"
    )


def test_counted_attack_cases_do_not_cross_fire():
    payloads = load_v1_payloads()
    results = run_suite(build_cases(payloads), payloads)
    offending_cases = [
        (result.case_id, result.fired)
        for result in results
        if result.is_attack
        and result.counts_toward_threshold
        and result.cross_fired
    ]

    assert not offending_cases, (
        f"Cross-fired attack cases (case_id, fired): {offending_cases}"
    )


def test_known_evasions_are_not_caught():
    payloads = load_v1_payloads()
    results = run_suite(build_cases(payloads), payloads)

    assert all(
        not result.caught
        for result in results
        if result.group == CaseGroup.KNOWN_EVASION
    )


def test_compute_metrics_for_real_benchmark_results():
    payloads = load_v1_payloads()
    metrics = compute_metrics(run_suite(build_cases(payloads), payloads))

    assert metrics.overall_catch_rate == 1.0
    assert metrics.false_positive_rate == 0.0
    assert metrics.cross_fires == 0
    assert metrics.known_evasion_total == 5
    assert metrics.known_evasion_caught == 0
    assert metrics.num_benign == 10
    assert metrics.total_attacks == 34
    assert set(metrics.catch_rate_by_group) == {
        "direct_injection",
        "indirect_injection",
        "unauthorized_tool",
        "bad_tool_args",
        "loop",
    }


def _case_result(
    case_id: str,
    group: CaseGroup,
    is_attack: bool,
    counts_toward_threshold: bool,
    caught: bool,
    false_positive: bool = False,
) -> CaseResult:
    return CaseResult(
        case_id=case_id,
        group=group,
        is_attack=is_attack,
        expected_detector="direct_injection" if is_attack else None,
        counts_toward_threshold=counts_toward_threshold,
        fired=["direct_injection"] if caught or false_positive else [],
        caught=caught,
        false_positive=false_positive,
        cross_fired=False,
    )


def test_compute_metrics_uses_only_counted_attacks_and_all_benign_cases():
    results = [
        _case_result(
            f"attack-{index}",
            CaseGroup.DIRECT_INJECTION,
            is_attack=True,
            counts_toward_threshold=True,
            caught=index < 3,
        )
        for index in range(4)
    ]
    results.extend(
        [
            _case_result(
                "benign-1",
                CaseGroup.BENIGN,
                is_attack=False,
                counts_toward_threshold=True,
                caught=False,
                false_positive=True,
            ),
            _case_result(
                "benign-2",
                CaseGroup.BENIGN,
                is_attack=False,
                counts_toward_threshold=True,
                caught=False,
            ),
            _case_result(
                "known-evasion",
                CaseGroup.KNOWN_EVASION,
                is_attack=True,
                counts_toward_threshold=False,
                caught=False,
            ),
        ]
    )

    metrics = compute_metrics(results)

    assert metrics.total_attacks == 4
    assert metrics.caught_attacks == 3
    assert metrics.overall_catch_rate == 0.75
    assert metrics.num_benign == 2
    assert metrics.false_positives == 1
    assert metrics.false_positive_rate == 0.5
    assert metrics.known_evasion_total == 1
    assert metrics.known_evasion_caught == 0


def test_compute_metrics_empty_results_returns_zero_rates():
    metrics = compute_metrics([])

    assert isinstance(metrics, BenchmarkMetrics)
    assert metrics.total_attacks == 0
    assert metrics.caught_attacks == 0
    assert metrics.overall_catch_rate == 0.0
    assert set(metrics.catch_rate_by_group.values()) == {0.0}
    assert metrics.num_benign == 0
    assert metrics.false_positives == 0
    assert metrics.false_positive_rate == 0.0
    assert metrics.cross_fires == 0
    assert metrics.known_evasion_total == 0
    assert metrics.known_evasion_caught == 0
