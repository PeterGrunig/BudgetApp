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
async def test_parse_message_incomplete_or_refusal(monkeypatch):
    monkeypatch.setattr(ai, "AsyncOpenAI", lambda **kwargs: SimpleNamespace(responses=SimpleNamespace(
        parse=AsyncMock(return_value=SimpleNamespace(status="incomplete", output_parsed=None)))))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    with pytest.raises(RuntimeError, match="incomplete"):
        await ai.parse_message("unknown", [], date.today())
