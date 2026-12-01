"""Oversized tool results are cut before they go back to the model; scoring keeps the full result."""

import json

from app.ai import ollama_provider
from scripts import model_eval as me

LIMIT = 500


def big_rows(count: int) -> dict[str, object]:
    rows = [{"id": index, "merchant": f"Merchant {index}", "amount": "₹1,234.00"} for index in range(count)]
    return {"period": "2026-11", "rows": rows}


def dumped(payload: object) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


def test_short_result_is_returned_unchanged() -> None:
    # Arrange
    text = dumped({"rows": [1, 2, 3]})

    # Act
    fitted = me.fit_tool_result(text, LIMIT)

    # Assert
    assert fitted == text


def test_oversized_list_is_cut_to_fit_with_truncation_metadata() -> None:
    # Arrange
    text = dumped(big_rows(100))

    # Act
    fitted = me.fit_tool_result(text, LIMIT)

    # Assert
    body = json.loads(fitted)
    assert len(fitted) <= LIMIT
    assert body["truncated"] is True
    assert body["total"] == 100
    assert body["shown"] == len(body["rows"])
    assert 0 < body["shown"] < 100
    assert body["rows"] == big_rows(100)["rows"][: body["shown"]]
    assert body["period"] == "2026-11"


def test_shown_count_is_as_large_as_the_budget_allows() -> None:
    # Arrange
    text = dumped(big_rows(100))

    # Act
    fitted = me.fit_tool_result(text, LIMIT)

    # Assert
    shown = json.loads(fitted)["shown"]
    rows = big_rows(100)["rows"]
    one_more = {"rows": rows[: shown + 1], "truncated": True, "shown": shown + 1, "total": 100}
    assert len(dumped(one_more)) > LIMIT


def test_longest_list_is_the_one_cut() -> None:
    # Arrange
    payload = {"short": [1, 2], "long": [{"n": index, "label": "x" * 20} for index in range(200)]}
    text = dumped(payload)

    # Act
    fitted = me.fit_tool_result(text, LIMIT)

    # Assert
    body = json.loads(fitted)
    assert body["short"] == [1, 2]
    assert body["total"] == 200
    assert body["long"] == payload["long"][: body["shown"]]


def test_non_json_over_budget_returns_fallback_object() -> None:
    # Arrange
    text = "plain words " * 200

    # Act
    fitted = me.fit_tool_result(text, LIMIT)

    # Assert
    assert json.loads(fitted) == {"truncated": True, "error": "result too large for the model context"}


def test_dict_without_a_list_over_budget_returns_fallback_object() -> None:
    # Arrange
    text = dumped({"note": "y" * 1000})

    # Act
    fitted = me.fit_tool_result(text, LIMIT)

    # Assert
    assert json.loads(fitted) == {"truncated": True, "error": "result too large for the model context"}


def test_list_that_cannot_fit_even_empty_returns_fallback_object() -> None:
    # Arrange
    text = dumped({"rows": [1, 2, 3], "note": "z" * 1000})

    # Act
    fitted = me.fit_tool_result(text, LIMIT)

    # Assert
    assert json.loads(fitted) == {"truncated": True, "error": "result too large for the model context"}


def test_input_string_and_parsed_structure_are_not_changed() -> None:
    # Arrange
    payload = big_rows(100)
    text = dumped(payload)
    original_text = text

    # Act
    me.fit_tool_result(text, LIMIT)

    # Assert
    assert text == original_text
    assert payload == big_rows(100)


def test_tool_message_carries_the_fitted_content() -> None:
    # Arrange
    result = dumped(big_rows(400))
    outcome = me.CallOutcome("list_transactions", True, False, False, result)

    # Act
    message = me._tool_message(outcome)

    # Assert
    assert message == {"role": "tool", "content": me.fit_tool_result(result)}
    assert message["content"] != result
    assert len(message["content"]) <= me.TOOL_RESULT_MAX_CHARS


def test_outcome_result_keeps_the_full_result() -> None:
    # Arrange
    result = dumped(big_rows(400))
    outcome = me.CallOutcome("list_transactions", True, False, False, result)

    # Act
    me._tool_message(outcome)

    # Assert
    assert outcome.result == result


def test_context_window_is_8192_tokens() -> None:
    assert ollama_provider.NUM_CTX == 8192
    assert me.NUM_CTX == 8192
