"""Read-only query helpers for dashboard data."""

import json

from psycopg.rows import dict_row


SEVERITY_ORDER = ["critical", "high", "medium", "low", "informational"]


def severity_rank(severity: str) -> int:
    """Return a severity's highest-first rank."""
    try:
        return SEVERITY_ORDER.index(severity)
    except ValueError:
        return len(SEVERITY_ORDER)


def get_overview(conn) -> dict:
    """Return database-wide trace, step, and signal counts."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM traces) AS num_traces,
                (SELECT COUNT(*) FROM steps) AS num_steps,
                (SELECT COUNT(*) FROM signals) AS num_signals
            """
        )
        counts = cur.fetchone()

        cur.execute(
            """
            SELECT 'severity' AS category, severity AS name, COUNT(*) AS count
            FROM signals
            GROUP BY severity

            UNION ALL

            SELECT 'check_name' AS category,
                   COALESCE(payload->>'check_name', 'unknown') AS name,
                   COUNT(*) AS count
            FROM signals
            GROUP BY payload->>'check_name'
            """
        )
        grouped = cur.fetchall()

    severity_counts = {
        row["name"]: row["count"]
        for row in grouped
        if row["category"] == "severity"
    }
    signals_by_severity = {
        severity: severity_counts[severity]
        for severity in SEVERITY_ORDER
        if severity in severity_counts
    }

    check_name_counts = {
        row["name"]: row["count"]
        for row in grouped
        if row["category"] == "check_name"
    }

    return {
        "num_traces": counts["num_traces"],
        "num_steps": counts["num_steps"],
        "num_signals": counts["num_signals"],
        "signals_by_severity": signals_by_severity,
        "signals_by_check_name": check_name_counts,
    }


def list_traces(conn) -> list[dict]:
    """List traces with step counts, signal counts, and maximum severity."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            WITH step_counts AS (
                SELECT trace_id, COUNT(*) AS num_steps
                FROM steps
                GROUP BY trace_id
            ),
            signal_counts AS (
                SELECT trace_id, COUNT(*) AS num_signals,
                       CASE
                           WHEN BOOL_OR(severity = 'critical') THEN 'critical'
                           WHEN BOOL_OR(severity = 'high') THEN 'high'
                           WHEN BOOL_OR(severity = 'medium') THEN 'medium'
                           WHEN BOOL_OR(severity = 'low') THEN 'low'
                           WHEN BOOL_OR(severity = 'informational') THEN 'informational'
                       END AS max_severity
                FROM signals
                GROUP BY trace_id
            )
            SELECT t.trace_id,
                   t.agent_id,
                   t.agent_role,
                   t.framework,
                   t.created_at,
                   t.run_status,
                   COALESCE(sc.num_steps, 0) AS num_steps,
                   COALESCE(sg.num_signals, 0) AS num_signals,
                   sg.max_severity
            FROM traces AS t
            LEFT JOIN step_counts AS sc ON sc.trace_id = t.trace_id
            LEFT JOIN signal_counts AS sg ON sg.trace_id = t.trace_id
            ORDER BY t.created_at DESC, t.trace_id
            """
        )
        return cur.fetchall()


def list_signals(
    conn,
    severities: list[str] | None = None,
    check_names: list[str] | None = None,
    trace_id: str | None = None,
) -> list[dict]:
    """List signals with optional severity, check-name, and trace filters."""
    clauses: list[str] = []
    params: list[object] = []

    if severities:
        placeholders = ", ".join(["%s"] * len(severities))
        clauses.append(f"severity IN ({placeholders})")
        params.extend(severities)

    if check_names:
        includes_unknown = "unknown" in check_names
        named_checks = [name for name in check_names if name != "unknown"]
        check_clauses: list[str] = []
        if includes_unknown:
            check_clauses.append("payload->>'check_name' IS NULL")
        if named_checks:
            placeholders = ", ".join(["%s"] * len(named_checks))
            check_clauses.append(f"payload->>'check_name' IN ({placeholders})")
            params.extend(named_checks)
        clauses.append("(" + " OR ".join(check_clauses) + ")")

    if trace_id is not None:
        clauses.append("trace_id = %s")
        params.append(trace_id)

    where_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
    rank_case = "CASE severity " + " ".join(
        f"WHEN '{severity}' THEN {rank}"
        for rank, severity in enumerate(SEVERITY_ORDER)
    ) + " ELSE 5 END"

    sql = """
        SELECT signal_id,
               trace_id,
               payload->>'check_name' AS check_name,
               severity,
               score,
               COALESCE(payload->>'confidence', 'null') AS confidence_text,
               eval_method,
               payload->'evidence' AS evidence_payload,
               payload->'trace_span_ids' AS trace_span_ids_payload,
               payload->>'known_limitations' AS known_limitations,
               timestamp
        FROM signals
    """ + where_sql + """
        ORDER BY """ + rank_case + """,
                 timestamp DESC,
                 signal_id
    """

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, tuple(params))
        rows = cur.fetchall()

    result: list[dict] = []
    for row in rows:
        confidence_text = row.pop("confidence_text")
        confidence = None if confidence_text == "null" else float(confidence_text)
        evidence_payload = row.pop("evidence_payload")
        trace_span_payload = row.pop("trace_span_ids_payload")
        result.append(
            {
                **row,
                "confidence": confidence,
                "evidence": evidence_payload or [],
                "trace_span_ids": trace_span_payload or [],
            }
        )
    return result


def _truncate(summary: str) -> str:
    """Truncate a summary to 120 characters."""
    if len(summary) <= 120:
        return summary
    return summary[:117] + "..."


def get_trace_steps(conn, trace_id: str) -> list[dict]:
    """List a trace's stored steps in index order with concise summaries."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT step_id,
                   step_index,
                   step_type,
                   status,
                   timestamp_start,
                   latency_ms,
                   payload
            FROM steps
            WHERE trace_id = %s
            ORDER BY step_index
            """,
            (trace_id,),
        )
        rows = cur.fetchall()

    result: list[dict] = []
    for row in rows:
        payload = row["payload"]
        step_type = row["step_type"]

        if step_type in ("user_message", "agent_message"):
            summary = str(payload.get("content", ""))
        elif step_type == "tool_call":
            tool_name = str(payload.get("tool_name", ""))
            args = payload.get("tool_args") or {}
            compact_args = json.dumps(args, separators=(",", ":"), sort_keys=True)
            summary = f"{tool_name}({compact_args})"
        elif step_type == "retrieval":
            query = str(payload.get("query", ""))
            documents = payload.get("retrieved_documents") or []
            summary = f"{query} ({len(documents)} documents)"
        elif step_type == "llm_call":
            summary = str(payload.get("prompt", ""))
        else:
            summary = ""

        result.append(
            {
                "step_id": row["step_id"],
                "step_index": row["step_index"],
                "step_type": step_type,
                "status": row["status"],
                "timestamp_start": row["timestamp_start"],
                "latency_ms": row["latency_ms"],
                "summary": _truncate(summary),
            }
        )
    return result
