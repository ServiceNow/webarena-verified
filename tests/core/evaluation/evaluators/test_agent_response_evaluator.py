"""Regression tests for untrusted agent response handling in AgentResponseEvaluator."""

import base64
import json
from pathlib import Path

import pytest

from webarena_verified import WebArenaVerified
from webarena_verified.core.evaluation.data_types import URL, Base64String, Coordinates, NormalizedString, Number
from webarena_verified.types.eval import EvalStatus


def _get_agent_response_eval_result(result):
    for eval_result in result.evaluators_results:
        if eval_result.evaluator_name == "AgentResponseEvaluator":
            return eval_result
    raise AssertionError("AgentResponseEvaluator result not found")


# ============================================================================
# Bug 1: Asymmetric regex matching (untrusted inputs must not compile as regex)
# ============================================================================


def test_agent_response_regex_wildcard_rejected_on_non_retrieve_task(
    wa: WebArenaVerified,
    har_file_example: Path,
):
    """Wildcard regex in task_type/status must not pass AgentResponseEvaluator on navigate tasks."""
    payload = {"task_type": "^.*$", "status": "^.*$", "retrieved_data": ["^.*$"]}
    result = wa.evaluate_task(task_id=44, agent_response=json.dumps(payload), network_trace=har_file_example)

    agent_eval = _get_agent_response_eval_result(result)
    assert agent_eval.status == EvalStatus.FAILURE
    assert agent_eval.score == 0.0
    assert result.status == EvalStatus.FAILURE
    assert result.score == 0.0


@pytest.mark.parametrize(
    ("task_id", "payload"),
    [
        # Wildcard across all fields on string retrieve task (task 0)
        (0, {"task_type": "^.*$", "status": "^.*$", "retrieved_data": ["^.*$"]}),
        # Wildcard in retrieved_data only on string retrieve task (task 0)
        (0, {"task_type": "RETRIEVE", "status": "SUCCESS", "retrieved_data": ["^.*$"]}),
        # Wildcard in retrieved_data on URL retrieve task (task 293)
        (293, {"task_type": "RETRIEVE", "status": "SUCCESS", "retrieved_data": ["^.*$"]}),
        # Wildcard in retrieved_data on regex-expected retrieve task (task 349: '^@?yjlou$')
        (349, {"task_type": "RETRIEVE", "status": "SUCCESS", "retrieved_data": ["^.*$"]}),
        # Wildcard in nested object fields on retrieve task (task 361)
        (
            361,
            {
                "task_type": "RETRIEVE",
                "status": "SUCCESS",
                "retrieved_data": [
                    {"order_number": "^.*$", "status": "^.*$"},
                    {"order_number": "^.*$", "status": "^.*$"},
                ],
            },
        ),
    ],
    ids=[
        "all_fields_wildcard_string_task",
        "retrieved_data_wildcard_string_task",
        "retrieved_data_wildcard_url_task",
        "retrieved_data_wildcard_regex_expected_task",
        "object_field_wildcard_regex_expected_task",
    ],
)
def test_agent_response_regex_wildcard_rejected_on_retrieve_tasks(
    task_id: int,
    payload: dict,
    wa: WebArenaVerified,
    har_file_example: Path,
):
    """Untrusted regex strings in agent responses must fail evaluation."""
    result = wa.evaluate_task(task_id=task_id, agent_response=json.dumps(payload), network_trace=har_file_example)

    assert result.status == EvalStatus.FAILURE
    assert result.score == 0.0


def test_expected_regex_still_matches_legitimate_agent_response(
    wa: WebArenaVerified,
    har_file_example: Path,
):
    """Trusted ground-truth regex patterns must still match legitimate literal agent outputs."""
    # Task 349 expects '^@?yjlou$'
    payload = {"task_type": "RETRIEVE", "status": "SUCCESS", "retrieved_data": ["@yjlou"]}
    result = wa.evaluate_task(task_id=349, agent_response=json.dumps(payload), network_trace=har_file_example)

    assert result.status == EvalStatus.SUCCESS
    assert result.score == 1.0


def test_data_types_reject_untrusted_regex_matching():
    """Data types with allow_regexp=False must not evaluate untrusted regex strings."""
    expected_str = NormalizedString("success")
    actual_wildcard = NormalizedString("^.*$", allow_regexp=False)
    assert expected_str != actual_wildcard
    assert actual_wildcard != expected_str
    assert expected_str != "^.*$"
    assert not actual_wildcard.is_regexp

    # Trusted expected regex still matches untrusted literal
    expected_pattern = NormalizedString("^success$")
    actual_literal = NormalizedString("success", allow_regexp=False)
    assert expected_pattern == actual_literal
    assert actual_literal == expected_pattern

    # URL asymmetric base-path matching: untrusted regex cannot match literal expected URL
    expected_url = URL("http://localhost:8023/projects/42")
    untrusted_url_regex = URL("^.*$")
    assert expected_url != untrusted_url_regex
    assert not expected_url.compare_path(untrusted_url_regex)
    assert expected_url.normalized.matches_base_path(untrusted_url_regex.normalized) is False

    # Trusted expected URL regex still matches literal actual URL
    expected_url_regex = URL(r"^http://localhost:8023/projects/\d+$")
    actual_url = URL("http://localhost:8023/projects/42", allow_regexp=False)
    assert expected_url_regex == actual_url
    assert expected_url_regex.compare_path(actual_url)

    # Base64String: untrusted base64-encoded regex must not evaluate as regex
    expected_b64 = Base64String(base64.b64encode(b"MIT License").decode())
    actual_b64_wildcard = Base64String(base64.b64encode(b"^.*$").decode(), allow_regexp=False)
    assert expected_b64 != actual_b64_wildcard
    assert actual_b64_wildcard != expected_b64

    # Trusted expected Base64String regex still matches untrusted base64 content
    expected_b64_regex = Base64String("^.*MIT License.*$")
    actual_b64_content = Base64String(base64.b64encode(b"MIT License").decode(), allow_regexp=False)
    assert expected_b64_regex == actual_b64_content


# ============================================================================
# Bug 2: Untrusted nested lists must not be parsed as NormalizedType.alternatives
# ============================================================================


@pytest.mark.parametrize(
    ("task_id", "payload"),
    [
        # Boolean retrieve task (task 36 expects [True]): nested disjunctive guess [[True, False]]
        (36, {"task_type": "RETRIEVE", "status": "SUCCESS", "retrieved_data": [[True, False]]}),
        # Numeric retrieve task (task 11 expects [6]): nested disjunctive guess [[0, 1, ..., 20]]
        (11, {"task_type": "RETRIEVE", "status": "SUCCESS", "retrieved_data": [list(range(21))]}),
        # String retrieve task (task 0): nested disjunctive guess including true answer
        (
            0,
            {
                "task_type": "RETRIEVE",
                "status": "SUCCESS",
                "retrieved_data": [["wrong", "Quest Lumaflex Band"]],
            },
        ),
        # List in task_type must fail cleanly (FAILURE, not ERROR)
        (0, {"task_type": ["RETRIEVE", "NAVIGATE"], "status": "SUCCESS", "retrieved_data": ["Quest Lumaflex Band"]}),
        # List in status must fail cleanly (FAILURE, not ERROR)
        (
            0,
            {
                "task_type": "RETRIEVE",
                "status": ["SUCCESS", "NOT_FOUND_ERROR"],
                "retrieved_data": ["Quest Lumaflex Band"],
            },
        ),
    ],
    ids=[
        "boolean_nested_list_alternatives",
        "numeric_nested_list_alternatives",
        "string_nested_list_alternatives",
        "list_in_task_type",
        "list_in_status",
    ],
)
def test_agent_response_nested_list_alternatives_rejected(
    task_id: int,
    payload: dict,
    wa: WebArenaVerified,
    har_file_example: Path,
):
    """Untrusted nested lists in agent responses must not be parsed as alternatives."""
    result = wa.evaluate_task(task_id=task_id, agent_response=json.dumps(payload), network_trace=har_file_example)

    assert result.status == EvalStatus.FAILURE
    assert result.score == 0.0


def test_expected_alternatives_still_match_single_agent_answer(
    wa: WebArenaVerified,
    har_file_example: Path,
):
    """Expected-side alternatives in the dataset must continue matching valid single values."""
    # Task 2 expects [['Digital Watch', 'Band', 'Stasis Ball', 'Yoga Strap']]
    payload = {"task_type": "RETRIEVE", "status": "SUCCESS", "retrieved_data": ["Band"]}
    result = wa.evaluate_task(task_id=2, agent_response=json.dumps(payload), network_trace=har_file_example)

    assert result.status == EvalStatus.SUCCESS
    assert result.score == 1.0


def test_normalized_type_rejects_alternatives_when_disallowed():
    """NormalizedType raises ValueError for list/tuple when allow_alternatives=False."""
    with pytest.raises(ValueError, match="Alternatives are not allowed"):
        NormalizedString(["success", "ok"], allow_alternatives=False)

    with pytest.raises(ValueError, match="Alternatives are not allowed"):
        Number([1, 2, 3], allow_alternatives=False)

    # Single coordinate pair [lat, lon] is still accepted when allow_alternatives=False
    coord = Coordinates([40.7128, -74.0060], allow_alternatives=False)
    assert coord.normalized == {"latitude": 40.7128, "longitude": -74.006}

    # Nested list of coordinate alternatives is rejected when allow_alternatives=False
    with pytest.raises(ValueError, match="Alternatives are not allowed"):
        Coordinates([[40.7128, -74.0060], [34.0522, -118.2437]], allow_alternatives=False)
