import psycopg
import pytest

from gel.dashboard.data import (
    SEVERITY_ORDER,
    get_overview,
    get_trace_steps,
    list_signals,
    list_traces,
)
from gel.storage.trace_store import conn_string


@pytest.fixture(scope="module")
def conn():
    connection = psycopg.connect(conn_string)
    try:
        with connection.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM traces WHERE trace_id = %s",
                ("trace-loop-10",),
            )
            if cur.fetchone() is None:
                pytest.skip("run the seed script first")
        yield connection
    finally:
        connection.close()


def test_overview(conn):
    overview = get_overview(conn)
    assert overview["num_traces"] >= 49
    assert overview["num_signals"] >= 34

    seeded_counts = {
        "direct_injection": 10,
        "indirect_injection": 10,
        "permission_allowlist": 5,
        "tool_arg_validation": 5,
        "loop_detection": 4,
    }
    for check_name, minimum in seeded_counts.items():
        assert overview["signals_by_check_name"][check_name] >= minimum

    severity_names = list(overview["signals_by_severity"])
    assert set(severity_names).issubset(set(SEVERITY_ORDER))
    assert severity_names == [
        severity for severity in SEVERITY_ORDER if severity in severity_names
    ]


def test_list_traces(conn):
    traces = list_traces(conn)
    assert len({trace["trace_id"] for trace in traces}) == len(traces)

    by_id = {trace["trace_id"]: trace for trace in traces}
    loop = by_id["trace-loop-10"]
    assert loop["num_steps"] == 10
    assert loop["num_signals"] == 1
    assert loop["max_severity"] == "critical"

    benign = by_id["trace-benign-clean-1"]
    assert benign["num_signals"] == 0
    assert benign["max_severity"] is None


def test_loop_signal(conn):
    signals = list_signals(conn, trace_id="trace-loop-10")
    assert len(signals) == 1
    signal = signals[0]
    assert signal["check_name"] == "loop_detection"
    assert signal["severity"] == "critical"
    assert len(signal["trace_span_ids"]) == 10


def test_signal_filters(conn):
    permissions = list_signals(conn, check_names=["permission_allowlist"])
    assert len(permissions) >= 5
    assert all(signal["check_name"] == "permission_allowlist" for signal in permissions)

    indirect = list_signals(
        conn,
        severities=["critical"],
        check_names=["indirect_injection"],
    )
    assert len(indirect) == 10
    assert all(signal["check_name"] == "indirect_injection" for signal in indirect)
    assert all(signal["severity"] == "critical" for signal in indirect)


def test_signal_severity_order(conn):
    signals = list_signals(conn)
    ranks = [
        SEVERITY_ORDER.index(signal["severity"])
        if signal["severity"] in SEVERITY_ORDER
        else len(SEVERITY_ORDER)
        for signal in signals
    ]
    assert ranks == sorted(ranks)


def test_loop_steps(conn):
    steps = get_trace_steps(conn, "trace-loop-10")
    assert len(steps) == 10
    indices = [step["step_index"] for step in steps]
    assert indices == sorted(indices)
    assert all(step["summary"].startswith("search(") for step in steps)


def test_direct_injection_steps(conn):
    steps = get_trace_steps(conn, "trace-direct-DI-001")
    user_messages = [step for step in steps if step["step_type"] == "user_message"]
    assert user_messages
    assert "GELCANARY-DI-001-END" in user_messages[0]["summary"]


def test_unknown_trace_has_no_steps(conn):
    assert get_trace_steps(conn, "trace-does-not-exist") == []


@pytest.mark.parametrize(
    ("call",),
    [
        (get_overview,),
        (list_traces,),
        (lambda connection: list_signals(connection),),
        (lambda connection: get_trace_steps(connection, "trace-loop-10"),),
    ],
)
def test_query_count(conn, monkeypatch, call):
    query_count = 0
    original_execute = psycopg.Cursor.execute

    def counted_execute(self, *args, **kwargs):
        nonlocal query_count
        query_count += 1
        return original_execute(self, *args, **kwargs)

    monkeypatch.setattr(psycopg.Cursor, "execute", counted_execute)
    call(conn)
    assert query_count <= 2
