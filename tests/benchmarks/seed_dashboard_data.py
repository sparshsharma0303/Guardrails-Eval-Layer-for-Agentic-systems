import psycopg

from gel.redaction.patterns import redact_trace
from gel.storage.signal_store import load_signal, save_signal
from gel.storage.trace_store import (
    conn_string,
    load_trace,
    save_steps,
    save_trace_metadata,
)
from tests.benchmarks.security_catch_rate_benchmark import (
    build_cases,
    build_detectors,
    load_v1_payloads,
)


def seed(conn) -> dict:
    payloads = load_v1_payloads()
    cases = build_cases(payloads)
    detectors = build_detectors(payloads)

    traces_saved = 0
    traces_skipped = 0
    signals_saved_by_detector: dict[str, int] = {}
    signals_by_severity: dict[str, int] = {}

    for case in cases:
        trace_id = case.trace.metadata.trace_id
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM traces WHERE trace_id = %s", (trace_id,))
            exists = cur.fetchone() is not None

        if exists:
            traces_skipped += 1
            continue

        redacted_trace, _ = redact_trace(case.trace)
        save_trace_metadata(conn, redacted_trace)
        save_steps(conn, redacted_trace)
        traces_saved += 1

        for detector_name, detector in detectors.items():
            signal = detector(redacted_trace)
            if signal is None:
                continue

            save_signal(conn, signal)
            signals_saved_by_detector[detector_name] = (
                signals_saved_by_detector.get(detector_name, 0) + 1
            )
            severity = signal.severity.value
            signals_by_severity[severity] = signals_by_severity.get(severity, 0) + 1

    return {
        "traces_saved": traces_saved,
        "traces_skipped": traces_skipped,
        "signals_saved_by_detector": signals_saved_by_detector,
        "signals_by_severity": signals_by_severity,
    }


def verify(conn, trace_ids: list[str]) -> dict:
    traces_checked = 0
    signals_checked = 0
    span_ids_checked = 0
    problems: list[str] = []

    for trace_id in trace_ids:
        traces_checked += 1
        try:
            loaded_trace = load_trace(conn, trace_id)
        except Exception as exc:
            problems.append(f"trace {trace_id}: load failed: {exc}")
            continue

        step_ids = {step.step_id for step in loaded_trace.steps}

        with conn.cursor() as cur:
            cur.execute(
                "SELECT signal_id, payload FROM signals WHERE trace_id = %s",
                (trace_id,),
            )
            signal_rows = cur.fetchall()

        for signal_id, saved_payload in signal_rows:
            signals_checked += 1
            try:
                loaded_signal = load_signal(conn, signal_id)
                if loaded_signal is None:
                    problems.append(
                        f"trace {trace_id}, signal {signal_id}: load_signal returned None"
                    )
                    continue

                if loaded_signal.model_dump(mode="json") != saved_payload:
                    problems.append(
                        f"trace {trace_id}, signal {signal_id}: payload differs after round-trip"
                    )

                for span_id in loaded_signal.trace_span_ids:
                    span_ids_checked += 1
                    if span_id not in step_ids:
                        problems.append(
                            f"trace {trace_id}, signal {signal_id}: "
                            f"missing step_id {span_id}"
                        )
            except Exception as exc:
                problems.append(
                    f"trace {trace_id}, signal {signal_id}: "
                    f"verification failed: {exc}"
                )

    return {
        "traces_checked": traces_checked,
        "signals_checked": signals_checked,
        "span_ids_checked": span_ids_checked,
        "problems": problems,
    }


if __name__ == "__main__":
    payloads = load_v1_payloads()
    all_cases = build_cases(payloads)
    all_trace_ids = [case.trace.metadata.trace_id for case in all_cases]

    with psycopg.connect(conn_string) as conn:
        seed_summary = seed(conn)
        verify_summary = verify(conn, all_trace_ids)

    print("Seed summary:")
    print(seed_summary)
    print("Verification summary:")
    print(verify_summary)

    problems = verify_summary["problems"]
    assert not problems, problems
