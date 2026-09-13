from unittest.mock import AsyncMock, patch

import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError, TelegramServerError
from aiogram.methods import SendMessage

from app.services.telegram import TelegramDeliveryUnknown, TelegramError, TelegramService


@pytest.mark.asyncio
@pytest.mark.parametrize("error_type", [TelegramNetworkError, TelegramServerError, TimeoutError])
async def test_transport_failures_are_not_safe_to_retry(error_type):
    method = SendMessage(chat_id="123", text="Oferta")
    error = TimeoutError() if error_type is TimeoutError else error_type(method=method, message="lost response")
    bot = AsyncMock()
    bot.__aenter__.return_value = bot
    bot.send_message.side_effect = error
    with patch("app.services.telegram.Bot", return_value=bot):
        with pytest.raises(TelegramDeliveryUnknown):
            await TelegramService().send("token", "123", "Oferta", None)
    bot.send_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_explicit_rejection_remains_retryable():
    bot = AsyncMock()
    bot.__aenter__.return_value = bot
    bot.send_message.side_effect = TelegramBadRequest(
        method=SendMessage(chat_id="123", text="Oferta"), message="not enough rights")
    with patch("app.services.telegram.Bot", return_value=bot):
        with pytest.raises(TelegramError) as caught:
            await TelegramService().send("token", "123", "Oferta", None)
    assert not isinstance(caught.value, TelegramDeliveryUnknown)
