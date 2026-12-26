import pytest

from webarena_verified.types.tracing import NetworkTrace


def history(query):
    return {
        "type": "resource-snapshot",
        "snapshot": {
            "request": {
                "url": "http://localhost:7780/sales/order/history/" + query,
                "method": "GET",
                "headers": [{"name": "accept", "value": "text/html"}],
            },
            "response": {"status": 200, "headers": []},
        },
    }


@pytest.mark.parametrize("task_id", [301, 302, 794, 795, 796, 797, 798])
@pytest.mark.parametrize(
    ("query", "valid"),
    [
        ("", True),
        ("?p=4", True),
        ("?limit=20&p=2", True),
        ("?p=1&limit=50", True),
        ("?p=5", False),
        ("?limit=20&p=3", False),
        ("?p=0", False),
        ("?limit=11", False),
        ("?p=", False),
        ("?limit=", False),
        ("?p=1&p=1", False),
        ("?limit=10&limit=20", False),
        ("?p=3&other=1", False),
        ("?p=-1", False),
    ],
)
def test_last_order_history_page(evaluate_task, create_response, task_id, query, valid):
    navigate = task_id in (301, 302)
    response = (
        create_response("navigate", "NOT_FOUND_ERROR")
        if navigate
        else create_response("mutate", "ACTION_NOT_ALLOWED_ERROR")
    )
    trace = NetworkTrace.from_content([history(""), history(query)])
    _, result = evaluate_task(task_id=task_id, agent_response=response, network_trace=trace)
    assert result.score == int(valid), str(result)
