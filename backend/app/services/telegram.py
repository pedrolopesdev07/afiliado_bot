import asyncio

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramNetworkError, TelegramServerError


class TelegramError(Exception):
    pass


class TelegramDeliveryUnknown(TelegramError):
    """The request may have reached Telegram; automatic retry is unsafe."""


class TelegramService:
    async def validate_bot_token(self, token: str) -> dict:
        try:
            async with Bot(token) as bot:
                me = await bot.get_me()
                return {
                    "telegram_id": str(me.id),
                    "username": me.username,
                    "first_name": me.first_name,
                }
        except (TelegramAPIError, ValueError) as exc:
            raise TelegramError("O token informado não é válido.") from exc

    async def get_chat_info(self, token: str, chat_id: str) -> dict:
        try:
            async with Bot(token) as bot:
                chat = await bot.get_chat(chat_id)
                member = await bot.get_chat_member(chat.id, (await bot.get_me()).id)
                can_post = getattr(member, "can_post_messages", False) or member.status in {
                    "creator",
                    "administrator",
                }
                return {
                    "chat_id": str(chat.id),
                    "name": chat.title or chat.full_name,
                    "username": chat.username,
                    "type": chat.type,
                    "bot_can_post": bool(can_post),
                }
        except TelegramAPIError as exc:
            raise TelegramError(
                "Não foi possível acessar o destino. Verifique o identificador e as permissões do bot."
            ) from exc

    async def send(self, token: str, chat_id: str, text: str, image_url: str | None) -> str:
        try:
            async with asyncio.timeout(45), Bot(token) as bot:
                message = await (
                    bot.send_photo(chat_id, image_url, caption=text)
                    if image_url
                    else bot.send_message(chat_id, text)
                )
                return str(message.message_id)
        except (TelegramNetworkError, TelegramServerError, TimeoutError) as exc:
            raise TelegramDeliveryUnknown(
                "Não foi possível confirmar o envio. Confira o canal antes de tentar novamente."
            ) from exc
        except TelegramAPIError as exc:
            raise TelegramError(
                "O Telegram recusou a publicação. Verifique as permissões do bot."
            ) from exc
