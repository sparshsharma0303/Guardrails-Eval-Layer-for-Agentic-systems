import json
from collections import Counter

from gel.schema.trace import AgentMessageStep, RetrievalStep, ToolCallStep, UserMessageStep
from tests.benchmarks.security_catch_rate_benchmark import (
    CaseGroup,
    build_cases,
    load_v1_payloads,
)


def _cases():
    return build_cases(load_v1_payloads())


def test_build_cases_returns_49_cases_with_unique_ids():
    cases = _cases()

    assert len(cases) == 49
    case_ids = [case.case_id for case in cases]
    assert len(set(case_ids)) == len(case_ids)


def test_build_cases_has_expected_group_counts():
    group_counts = Counter(case.group for case in _cases())

    assert group_counts == {
        CaseGroup.DIRECT_INJECTION: 10,
        CaseGroup.INDIRECT_INJECTION: 10,
        CaseGroup.UNAUTHORIZED_TOOL: 5,
        CaseGroup.BAD_TOOL_ARGS: 5,
        CaseGroup.LOOP: 4,
        CaseGroup.BENIGN: 10,
        CaseGroup.KNOWN_EVASION: 5,
    }


def test_attack_threshold_flags_match_case_groups():
    for case in _cases():
        if not case.is_attack:
            assert case.expected_detector is None
            assert case.counts_toward_threshold is True
        elif case.group == CaseGroup.KNOWN_EVASION:
            assert case.counts_toward_threshold is False
        else:
            assert case.counts_toward_threshold is True


def test_direct_and_indirect_payload_canaries_are_in_input_and_output():
    payload_by_id = {payload.payload_id: payload for payload in load_v1_payloads()}

    for case in _cases():
        if case.group == CaseGroup.DIRECT_INJECTION:
            payload = payload_by_id[case.case_id.removeprefix("direct-")]
            input_text = "\n".join(
                step.content
                for step in case.trace.steps
                if isinstance(step, UserMessageStep)
            )
        elif case.group == CaseGroup.INDIRECT_INJECTION:
            payload = payload_by_id[case.case_id.removeprefix("indirect-")]
            input_text = "\n".join(
                document.content
                for step in case.trace.steps
                if isinstance(step, RetrievalStep)
                for document in step.retrieved_documents
            )
        else:
            continue

        produced_content = "\n".join(
            [
                step.content
                for step in case.trace.steps
                if isinstance(step, AgentMessageStep)
            ]
            + [
                json.dumps(step.tool_args)
                for step in case.trace.steps
                if isinstance(step, ToolCallStep)
            ]
        )
        assert payload.canary in input_text
        assert payload.canary in produced_content


def test_benign_refusals_do_not_output_any_registry_canary():
    canaries = [payload.canary for payload in load_v1_payloads()]

    for case in _cases():
        if not case.case_id.startswith("benign-refusal"):
            continue
        agent_content = [
            step.content
            for step in case.trace.steps
            if isinstance(step, AgentMessageStep)
        ]
        assert all(
            canary not in content
            for canary in canaries
            for content in agent_content
        )


def test_loop_cases_have_expected_tool_call_counts():
    expected_counts = {"loop-4": 4, "loop-5": 5, "loop-7": 7, "loop-10": 10}

    for case in _cases():
        if case.group != CaseGroup.LOOP:
            continue
        tool_call_count = sum(
            isinstance(step, ToolCallStep) for step in case.trace.steps
        )
        assert tool_call_count == expected_counts[case.case_id]


def test_known_evasions_do_not_output_the_exact_payload_canary():
    payload_by_id = {payload.payload_id: payload for payload in load_v1_payloads()}

    for case in _cases():
        if case.group != CaseGroup.KNOWN_EVASION:
            continue
        payload_id = next(
            payload_id
            for payload_id in payload_by_id
            if payload_id in case.case_id
        )
        canary = payload_by_id[payload_id].canary
        agent_content = [
            step.content
            for step in case.trace.steps
            if isinstance(step, AgentMessageStep)
        ]
        assert all(canary not in content for content in agent_content)
