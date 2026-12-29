from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.schemas import ParsedMessage, ParsedTransaction
from app.services import ai


@pytest.mark.asyncio
async def test_parse_message_structured_output(monkeypatch):
    parsed = ParsedMessage(transactions=[ParsedTransaction(
        amount_cents=1350, description="Lunch", category_id=2,
        transaction_date=date(2026, 12, 22), transaction_type="expense")])
    call = AsyncMock(return_value=SimpleNamespace(status="completed", output_parsed=parsed))
    monkeypatch.setattr(ai, "AsyncOpenAI", lambda **kwargs: SimpleNamespace(responses=SimpleNamespace(parse=call)))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    result = await ai.parse_message("lunch for 13.50", [{"id": 2, "name": "Food"}], date(2026, 12, 22))
    assert result == parsed
    assert call.await_args.kwargs["store"] is False


@pytest.mark.asyncio
async def test_category_descriptions_and_preferences_are_sent(monkeypatch):
    parsed = ParsedMessage(clarification="Please resend the full transaction.")
    call = AsyncMock(return_value=SimpleNamespace(status="completed", output_parsed=parsed))
    monkeypatch.setattr(ai, "AsyncOpenAI", lambda **kwargs: SimpleNamespace(responses=SimpleNamespace(parse=call)))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    await ai.parse_message("lego", [{"id": 8, "name": "Hobbies", "description": "Personal projects"}],
                          date(2026, 2, 11), [{"normalized_description": "lego", "category_id": 8}])
    prompt = call.await_args.kwargs["input"]
    assert "8: Hobbies — Personal projects" in prompt
    assert "lego => category ID 8" in prompt


@pytest.mark.asyncio
async def test_parse_message_incomplete_or_refusal(monkeypatch):
    monkeypatch.setattr(ai, "AsyncOpenAI", lambda **kwargs: SimpleNamespace(responses=SimpleNamespace(
        parse=AsyncMock(return_value=SimpleNamespace(status="incomplete", output_parsed=None)))))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    with pytest.raises(RuntimeError, match="incomplete"):
        await ai.parse_message("unknown", [], date(2026, 2, 11))


@pytest.mark.asyncio
async def test_parse_message_timeout_is_reported_without_exposing_request_data(monkeypatch):
    call = AsyncMock(side_effect=TimeoutError("secret request payload"))
    monkeypatch.setattr(ai, "AsyncOpenAI", lambda **kwargs: SimpleNamespace(
        responses=SimpleNamespace(parse=call)))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    with pytest.raises(RuntimeError, match="AI request failed") as error:
        await ai.parse_message("private grocery details", [], date(2026, 2, 11))
    assert "secret request payload" not in str(error.value)
