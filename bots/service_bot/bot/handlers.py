"""Commands and buttons. The bot answers only its owner, in the private chat; to everybody else it is silent."""

from __future__ import annotations

from collections.abc import Callable

from telebot import TeleBot
from telebot.apihelper import ApiTelegramException
from telebot.types import CallbackQuery, Message

from bot import menus
from bot.delivery import Delivery
from bot.emojis import emoji
from bot.texts import t
from bot.topics import AT_START, says


def only(owner_id: int) -> Callable[[Message | CallbackQuery], bool]:
    def check(update: Message | CallbackQuery) -> bool:
        message = update.message if isinstance(update, CallbackQuery) else update
        return update.from_user is not None and update.from_user.id == owner_id and message.chat.type == "private"

    return check


def custom_emoji(message: Message) -> list[str]:
    ids = [entity.custom_emoji_id for entity in message.entities or [] if entity.type == "custom_emoji"]
    return list(dict.fromkeys(ids))


def register(bot: TeleBot, delivery: Delivery, owner_id: int) -> None:
    owner = only(owner_id)
    router = delivery.router

    @bot.message_handler(commands=["start"], func=owner)
    def start(message: Message) -> None:
        router.try_now()
        made = [t(f"topic.{topic}") for topic in AT_START if router.ensure(topic)]
        lines = [f"{emoji('ok')} <b>{t('start.title')}</b>"]
        lines += [f"{'┗' if name == made[-1] else '┣'}━ {name}: {t('start.topic')}" for name in made]
        bot.send_message(message.chat.id, "\n".join(lines), parse_mode="HTML")

    @bot.message_handler(commands=["menu"], func=owner)
    def menu(message: Message) -> None:
        thread_id = message.message_thread_id
        shown = menus.screen(router.saved.find(message.chat.id, thread_id), delivery)
        bot.send_message(
            message.chat.id, shown.text, parse_mode="HTML", reply_markup=shown.buttons, message_thread_id=thread_id
        )

    @bot.message_handler(content_types=["text"], func=lambda message: owner(message) and custom_emoji(message))
    def emoji_ids(message: Message) -> None:
        rows = "\n".join(f"<code>{emoji_id}</code>" for emoji_id in custom_emoji(message))
        bot.reply_to(message, f"{t('emoji.ids')}\n{rows}", parse_mode="HTML")

    @bot.callback_query_handler(func=lambda call: owner(call) and (call.data or "").startswith(menus.REFRESH))
    def refresh(call: CallbackQuery) -> None:
        bot.answer_callback_query(call.id)
        shown = menus.screen(call.data.removeprefix(menus.REFRESH), delivery)
        try:
            bot.edit_message_text(
                shown.text, call.message.chat.id, call.message.message_id, parse_mode="HTML", reply_markup=shown.buttons
            )
        except ApiTelegramException as error:
            if not says(error, "message is not modified"):
                raise
